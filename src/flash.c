/* SPDX-License-Identifier: MIT */
/* This entire object runs through the instruction-bus alias. No XIP
 * references between suspend and resume. Watchdog calls bracket operations. */
#include "internal.h"

/* The fine counter supplies the exact low 16 bits. Each missing 65536
 * adds 1024 modulo Timer 0's 64512. Round away the read skew, then
 * recover up to 62 complete wraps between calls. Three periods keep
 * the subtraction unsigned even across both rollovers. */
_Static_assert(MINI_MAX_GAP_TICKS < 63u*65536, "clock phases would repeat");
static unsigned previous_aux, ticks;
bool companion_trusted;

/* Before trusting a wrap, force a terminal crossing within 256 fine
 * ticks. A three-tick allowance covers read skew and an inclusive PRD.
 * Anchor the next sample at the start so the check itself is counted. */
static bool prove(unsigned fine) {
    enum { HALF=128, SKEW=3 };
    previous_aux=COMPANION_PERIOD-HALF;
    REG(T0+4)=previous_aux;
    if (REG(T0+4)<COMPANION_PERIOD-HALF) return false;
    for (unsigned n=0; n<12288; n++) {
        unsigned elapsed=(uint16_t)(REG(timer_base+4)-fine);
        if (elapsed>=2*HALF)
            return REG(T0+4)+HALF+SKEW-elapsed<=2*SKEW;
    }
    return false;
}

void check_companion(void) {
    unsigned fine=REG(timer_base+4);
    ticks+=(uint16_t)(fine-ticks);
    companion_trusted=prove(fine);
}

uint32_t mini_ticks(void) {
    unsigned fine=REG(timer_base+4);
    unsigned low=(uint16_t)(fine-ticks);
    unsigned wraps=0;
    if (companion_trusted) {
        unsigned aux=REG(T0+4);
        unsigned predicted=previous_aux+low;
        unsigned diff=(aux+3*COMPANION_PERIOD+128-predicted)%COMPANION_PERIOD;
        if ((diff&1023)>256 || aux>COMPANION_PERIOD) companion_trusted=false;
        else if (diff>=1024) {
            companion_trusted=prove(fine);
            if (companion_trusted) wraps=diff>>10;
        } else {
            /* Keep accumulated drift visible even on sub-tick polls.
             * Resynchronise at the terminal count for inclusive PRD. */
            previous_aux=predicted>=COMPANION_PERIOD ? aux : predicted;
        }
    }
    ticks+=low+(wraps<<16);
    return ticks;
}

#define SPI 0x1e1c00
unsigned flash_port, flash_id;
static unsigned select_bit;
#define SELECT() (OUT(flash_port) &= ~select_bit)
#define RELEASE() (OUT(flash_port) |= select_bit)

static void suspend(void) {
    REG(0x10f1a8)=6;
    __asm__ volatile("csync" ::: "memory");
    ((void (*)(unsigned))0x21127d4)(1);
}

static void resume(void) {
    ((void (*)(unsigned))0x21127d8)(1);
    REG(0x10f1a8)=0;
}

static bool transfer(byte out, byte *in) {
    unsigned mode=REG(SPI)&~(BIT(12)|BIT(15));
    REG(SPI)=mode|BIT(14)|BIT(3)|(in ? BIT(12) : 0);
    REG(SPI+8)=out;
    unsigned start=TICKS, budget=BACKSTOP(1);
    while (!(REG(SPI)&BIT(15))) {
        if (!--budget || TICKS-start>=MS(1)) { budget=0; break; }
    }
    REG(SPI) |= BIT(14);
    if (budget && in) *in=REG(SPI+8);
    REG(SPI) &= ~BIT(3);
    return budget!=0;
}

static bool command(byte op, unsigned a, byte *data, unsigned n) {
    SELECT();
    bool good=transfer(op,0);
    if (op!=6 && op!=5 && op!=0x9f)
        good=good && transfer(a>>16,0) && transfer(a>>8,0) && transfer(a,0);
    for (unsigned i=0; good && i<n; i++)
        good=op==2 ? transfer(data[i],0) : transfer(0xff,data+i);
    RELEASE();
    return good;
}

/* Only while the SFC is suspended. Latch high before driving the pin.
 * On rejection restore direction before the saved output latch. */
static bool identify(unsigned port, unsigned bit) {
    unsigned out=OUT(port), dir=DIR(port);
    flash_port=port;
    select_bit=bit;
    RELEASE();
    DIR(port)=dir&~bit;
    unsigned last=0;
    for (unsigned i=0; i<2; i++) {
        byte b[3];
        if (!command(0x9f,0,b,3) || !b[0] || b[0]==255 || !b[1] || b[1]==255 || b[2]!=20) break;
        unsigned id=b[0]<<16|b[1]<<8|b[2];
        if (id==last) {
            flash_id=id;
            return true;
        }
        last=id;
    }
    DIR(port)=dir;
    OUT(port)=out;
    return false;
}

static bool detect(void) {
    if (!flash_id) return identify(PA,BIT(13)) || identify(PD,BIT(3));
    RELEASE();
    DIR(flash_port)&=~select_bit;
    return true;
}

static bool continuous(void) {
    unsigned mode=(REG(0x1f0200)>>8)&15;
    return mode==6 || mode==7;
}

void flash_probe(unsigned *values) {
    values[0]=REG(SPI);
    values[1]=REG(SPI+4);
    if (continuous()) return;
    suspend();
    values[2]=REG(SPI);
    values[3]=REG(SPI+4);
    detect();
    resume();
}

static bool ready(void) {
    unsigned start=TICKS;
    for (unsigned i=0; i<BACKSTOP(1000) && TICKS-start<MS(1000); i++) {
        byte sr;
        if (!command(5,0,&sr,1)) return false;
        if (!(sr&1)) return true;
        for (volatile unsigned delay=0; delay<8; delay++) {}
    }
    return false;
}

static bool operation(byte op, unsigned a, byte *p, unsigned n) {
    /* The first stage uses mode 2. Never leave an unknown continuous-read
     * setup that would need a controller-specific restart sequence. */
    if (continuous()) return false;
    mini_watchdog();
    suspend();
    bool ok=detect();
    if (ok && op==3) ok=command(op,a,p,n);
    else if (ok) {
        ok=command(6,0,0,0) && command(op,a,p,n);
        /* A partial page can still start a program on deselect. Do not
         * fetch from XIP until the NOR itself has reported ready. */
        if (!ready()) rom_exit();
    }
    resume();
    mini_watchdog();
    return ok;
}

bool flash_read(unsigned a, byte *p, unsigned n) {
    if (!n || a>=0x100000 || n>0x100000-a) return false;
    while (n) {
        unsigned size=n>256 ? 256 : n;
        if (!operation(3,a,p,size)) return false;
        n-=size; p+=size; a+=size;
    }
    return true;
}

bool flash_erase(unsigned a) {
    return a>=STAGE_MIN && a<VM_END && !(a&4095) && operation(0x20,a,0,0);
}

bool flash_program(unsigned a, byte *p, unsigned n) {
    if (!n || !((a>=STAGE_MIN && a<RECORD+RECORD_LEN && n<=RECORD+RECORD_LEN-a) ||
                (a>=VM_START && a<VM_START+4096 && n<=VM_START+4096-a))) return false;
    byte verify[256];
    while (n) {
        unsigned count=256-(a&255);
        if (count>n) count=n;
        if (!operation(2,a,p,count) || !flash_read(a,verify,count)) return false;
        for (unsigned i=0; i<count; i++) if (p[i]!=verify[i]) return false;
        n-=count; p+=count; a+=count;
    }
    return true;
}

/* Called after the stack switch in entry.S. There is no XIP return. */
_Noreturn void clock_exit(void) {
    REG(0x10f1a8)=6;
    REG(0x100300) &= ~1u;
    CLOCK(8)=(CLOCK(8)&~0x700u)|0x300;
    __asm__ volatile("csync" ::: "memory");
    ((void (*)(unsigned))0x21127d4)(0);
    REG(T0)=0x39;
    REG(T2)=0x39;  /* crystal / 64 while leaving the PLL */
    CLOCK(12) |= 3;
    unsigned start=TICKS;
    for (unsigned n=0; n<BACKSTOP(1) && (n<100 || TICKS-start<8); n++)
        __asm__ volatile("" ::: "memory");
    REG(T0)=BIT(14);
    REG(T2)=BIT(14);
    REG(T1)=BIT(14);
    CLOCK(12) &= ~0x1c0u;
    CLOCK(0x40) &= ~1u;
    CLOCK(8)=0;
    extern _Noreturn void rom_jump(void);
    rom_jump();
}
