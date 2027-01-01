/* SPDX-License-Identifier: MIT */
#include "internal.h"
#include "font.h"

static unsigned spi[4], ticks, event, count;
static uint16_t line[128];
static unsigned limits[8], pointer, first, pb11;
static char lines[24][17];
static const unsigned regs[]={0x101070,0x101074,0x101050,0x101054,
                              0x101058,0x10105c,0x10f0d8,0x10f0dc};

static unsigned timer_check(void) {
    const unsigned timer=T1;
    /* The panel delays may already have switched timekeeping to Timer 1. */
    if (timer_base==timer) return UINT32_MAX;
    REG(timer)=BIT(14);
    REG(timer+4)=0;
    REG(timer+8)=12000;
    unsigned start=mini_ticks();
    REG(timer)=0x19;                    /* crystal / 4, 2 ms */
    unsigned budget=BACKSTOP(10);
    while (!(REG(timer)&BIT(15))) {
        if (!(budget&4095)) {
            mini_watchdog();
            if (timer_base==timer) return UINT32_MAX;
        }
        if (!--budget || mini_ticks()-start>=MS(10)) { budget=0; break; }
    }
    unsigned elapsed=mini_ticks()-start;
    REG(timer)=BIT(14);
    return budget ? elapsed : UINT32_MAX;
}

static void hex(char *end, unsigned value, unsigned digits) {
    while (digits--) {
        *--end="0123456789ABCDEF"[value&15];
        value>>=4;
    }
}

/* Sixteen double-size characters. All register values are hexadecimal. */
static void format(unsigned y, const char *label, unsigned value, unsigned digits) {
    char *text=lines[y];
    text[16]='\n';
    for (unsigned i=0; i<16; i++) text[i]=*label ? *label++ : ' ';
    hex(text+16,value,digits);
}

static void draw(unsigned y, const char *text) {
    for (unsigned i=0; i<5; i++) {
        for (unsigned x=0; x<128; x++) {
            unsigned bits=glyph(text[x/8])>>(12-i*3);
            line[x]=(bits&(4>>((x%8)/2))) ? 0xffff : 0x0843;
        }
        /* Nine ink rows per ten-pixel cell. Row 12 is the small live clock. */
        if (y==12) mini_draw(0,121+i,128,1,line);
        else for (unsigned j=0; j<2 && i*2+j<9; j++)
            mini_draw(0,10*y+2*i+j,128,1,line);
    }
}

static void readings(unsigned key, bool probe) {
    format(0,lcd_gpio() ? "GPIO   P33" : "SPI1   P33",entry_state.watchdog,3);
    format(1,"CLK08",entry_state.clock[0],8);
    format(2,"CLK0C",entry_state.clock[1],8);
    format(3,"CLK10",entry_state.clock[2],8);
    format(4,"CLK14",entry_state.clock[3],8);
    format(5,"PRE CON",spi[0],8);
    format(6,"PRE DIV",spi[1],8);
    format(7,probe ? "SUS CON --------" : "SUS CON",spi[2],probe ? 0 : 8);
    format(8,probe ? "SUS DIV --------" : "SUS DIV",spi[3],probe ? 0 : 8);
    format(9,companion_trusted ? "2MS T0Y" : "2MS T0N",ticks,8);
    char rx[]="UART 0000 N";
    hex(rx+9,event,4);
    format(10,rx,count,4);
    char footer[]="        MENU=UPD";
    const char *name=mini_name(key);
    for (unsigned i=0; i<7 && name[i]; i++) footer[i]=name[i];
    format(11,probe ? "SPI0 ROM PROBE" : footer,0,0);
    static const char labels[][8]={"PC LO","PC HI","CORE LO","CORE HI",
                                   "DMA LO","DMA HI","SSP LO","SSP HI"};
    for (unsigned i=0; i<8; i++) format(12+i,labels[i],limits[i],8);
    format(20,probe ? "PB11   ---------" : !flash_id ? "PB11   NO FLASH" :
              flash_port==PA ? "PB11   PA" : "PB11   PD",flash_id,flash_id ? 6 : 0);
    hex(lines[20]+6,pb11,1);
    format(21,"RX1C",pointer,8);
    format(22,"RX28",count,8);
    format(23,"RX FIRST",first,8);
}

static void display(bool second) {
    bool gpio=lcd_gpio();
    for (unsigned y=0; y<12; y++) draw(y,lines[(second ? 12 : 0)+y]);
    if (!gpio && lcd_gpio()) {
        format(0,"GPIO   P33",entry_state.watchdog,3);
        if (!second) draw(0,lines[0]);
    }
    mini_light(true);
}

/* The host can go 1.1 s between pings. Suppress a pending report on RX, including
 * bytes already in RAM before the idle flag. Never queue more than a byte. */
enum { QUIET_MS=1500 };

static bool receiving(void) {
    for (unsigned i=0; i<RXMAX/4; i++) if (dma[i]) return true;
    return UART(0)&0x4800;
}

/* Leave the first ping in DMA for the listener. A stopped clock or a
 * failed transmitter must never hold up the probe or cable indefinitely. */
static bool quiet_window(unsigned start, bool fault) {
    for (unsigned i=0; i<QUIET_MS; i++) {
        if (receiving()) return false;
        if (!fault && (mini_keys()&BIT(MENU))) mini_update();
        if (TICKS-start>=MS(QUIET_MS)) return true;
        unsigned before=TICKS;
        mini_delay(1);
        if (TICKS==before) return false;
    }
    return false;
}

static bool report(const char *text, unsigned length, bool fault) {
    static unsigned ch;
    for (unsigned i=0; i<length; i++) {
        if (!fault && (mini_keys()&BIT(MENU))) mini_update();
        if (receiving()) return false;
        ch=text[i];
        UART(0)=0x206d;
        __asm__ volatile("csync" ::: "memory");
        UART(0x14)=(unsigned)&ch;
        UART(0x18)=1;
        unsigned start=TICKS, budget=BACKSTOP(10);
        while (!(UART(0)&BIT(15))) {
            if (!(budget&255)) mini_poll();
            if (!--budget || TICKS-start>=MS(10)) return false;
        }
        mini_poll();
    }
    return true;
}

/* Called before program BSS initialisation. Build the entire message on
 * the stack from the entry snapshot, even if later feeds succeed. */
void trial_fault(void) {
    const char *reason=timer_base==T1 ? (trial_p33_fault ? "P33+T2" : "T2") : "P33";
    char msg[72]="FAULT ";
    char *p=msg+6;
    while (*reason) *p++=*reason++;
    const char *label=" P33=";
    while (*label) *p++=*label++;
    p+=3;
    hex(p,entry_state.watchdog,3);
    label=" CLK=";
    while (*label) *p++=*label++;
    for (unsigned i=0; i<4; i++) {
        if (i) *p++=' ';
        p+=8;
        hex(p,entry_state.clock[i],8);
    }
    *p++='\n';
    if (quiet_window(TICKS,true)) report(msg,p-msg,true);
}

/* Use the independent crystal, including for the P33 byte deadlines.
 * The deliberately unsampled interval must expose lost wraps as-is. */
static void gap_test(void) {
    if (timer_base==T1) {
        report("GAP T1 BUSY\n",12,false);
        return;
    }
    REG(T1)=BIT(14);
    REG(T1+4)=0;
    REG(T1+8)=UINT32_MAX;
    unsigned elapsed=0, start=mini_ticks();
    REG(T1)=0x39;
    for (unsigned n=0; n<1000000 && elapsed<MINI_HZ; n++) {
        if (!(n&255) && (receiving() || mini_off() || !trial_feed())) break;
        for (volatile unsigned pause=0; pause<128; pause++) {}
        elapsed+=(uint16_t)(REG(T1+4)-elapsed);
    }
    REG(T1)=BIT(14);
    unsigned measured=mini_ticks()-start;
    if (elapsed<MINI_HZ) {
        report("GAP ABORT\n",10,false);
        return;
    }
    char line[]="GAP 1S 00000000 T0 N\n";
    hex(line+15,measured,8);
    if (companion_trusted) line[19]='Y';
    report(line,sizeof line-1,false);
}

void program(void) {
    for (unsigned i=0; i<8; i++) limits[i]=REG(regs[i]);
    pb11=mini_off();
    uart_listen();
    unsigned quiet=TICKS, second_start=quiet, seconds=0;
    pointer=UART(0x1c);
    first=UINT32_MAX;
    unsigned previous=mini_keys();
    if (previous&BIT(CENTRE)) lcd_select_gpio(true);
    mini_lcd();
    ticks=timer_check();
    spi[0]=REG(0x1e1c00);
    spi[1]=REG(0x1e1c04);
    readings(KEY_COUNT,true);
    display(false);
    bool pending=quiet_window(quiet,false);
    if (pending) {
        /* A fault during the quiet window must reach the first report. */
        readings(KEY_COUNT,true);
        pending=report((const char *)lines,sizeof lines,false);
    }
    flash_probe(spi);

    bool second=false, refresh=true, timing=false, shown=false;
    unsigned requested=0;
    unsigned began=0, aux=0;
    for (;;) {
        unsigned keys=mini_keys(), pressed=keys&~previous;
        if (keys&BIT(MENU)) mini_update();
        if (pressed&BIT(AB)) second=!second;
        if (pressed&BIT(CENTRE)) {
            lcd_select_gpio(!lcd_gpio());
            mini_lcd();
        }
        unsigned next=UART(0)&0x4800;
        if (next) {
            event=next;
            pointer=UART(0x1c);
            count=uart_latch();
            first=UINT32_MAX;
            volatile byte *bytes=(volatile byte *)dma;
            for (unsigned i=0; i<RXMAX; i++) {
                if (bytes[i] && first==UINT32_MAX) first=i;
                bytes[i]=0;
            }
            requested=timing=false;
            quiet=TICKS;
            pending=false;
        }
        unsigned off=mini_off();
        if (refresh || previous!=keys || next || off!=pb11 || shown!=companion_trusted) {
            shown=companion_trusted;
            refresh=false;
            unsigned key=0;
            while (key<KEY_COUNT && !(keys&BIT(key))) key++;
            pb11=off;
            readings(key,false);
            display(second);
            previous=keys;
        }
        if (pressed && !next) {
            pending=true;
            requested=pressed&(BIT(HASH)|BIT(STAR));
            timing=false;
        }
        if (pending && TICKS-quiet>=MS(QUIET_MS)) {
            pending=false;
            if (report((const char *)lines,sizeof lines,false)) {
                if (requested&BIT(STAR)) gap_test();
                else if (requested&BIT(HASH)) {
                    began=mini_ticks();
                    aux=REG(T0+4);
                    timing=report("CLOCK START\n",12,false);
                }
            }
        }
        unsigned now=mini_ticks();
        if (timing && now-began>=2*MINI_HZ) {
            char end[]="CLOCK +2S 00000000 AUX 0000\n";
            hex(end+27,(REG(T0+4)+COMPANION_PERIOD-aux)%COMPANION_PERIOD,4);
            hex(end+18,now-began,8);
            timing=false;
            report(end,sizeof end-1,false);
        }
        if (now-second_start>=MINI_HZ) {
            second_start+=MINI_HZ;
            char stamp[]="SECONDS 00000000";
            hex(stamp+16,++seconds,8);
            draw(12,stamp);
        }
        mini_delay(10);
    }
}
