/* SPDX-License-Identifier: MIT */
#include "internal.h"

extern byte _ram_image[], _ram_end[], _scratch[], _scratch_end[];
extern byte _data[], _data_end[], _image[], _bss[], _bss_end[];

static void pins(unsigned port, unsigned high, unsigned low, unsigned input,
                 unsigned pull, unsigned analog) {
    unsigned digital=high|low|input;
    OUT(port)=(OUT(port)|high)&~low;
    PULLDOWN(port) &= ~(digital|analog);
    PU(port)=(PU(port)&~(digital|analog))|pull;
    DIE(port)=(DIE(port)|digital)&~analog;
    DIR(port)=(DIR(port)|input|analog)&~(high|low);
}

bool peripheral_fault, install_pending;
#ifdef TRIAL
bool trial_p33_fault;
#endif
unsigned timer_base;

/* Reset both phases together. On fallback the accumulated low word is
 * also the new fine counter's origin. No program BSS is involved. */
static void start_clock(unsigned base, unsigned con, unsigned now) {
    timer_base=base;
    REG(T0)=BIT(14);
    REG(base)=BIT(14);
    REG(base+4)=now;
    REG(T0+8)=COMPANION_PERIOD;
    REG(base+8)=UINT32_MAX;
    REG(T0)=con;
    REG(base)=con;
    check_companion();
}

static void fallback(unsigned now) {
    peripheral_fault=true;
    start_clock(T1,0x39,now); /* 24 MHz crystal / 64 */
}

static void settle(void) {
    unsigned start=TICKS;
    for (unsigned i=0; i<2048; i++)
        if (TICKS-start>=2) return;
    if (timer_base==T2) fallback(TICKS);
}

/* Fixed 24-bit reset frames only. No general-purpose RF interface. */
static void reset_rf(void) {
    for (unsigned frame=0; frame<2; frame++) {
        OUT(PC) &= ~BIT(1);
        for (unsigned bit=0; bit<24; bit++) {
            if (!frame && bit==8) OUT(PC) |= BIT(0);
            else OUT(PC) &= ~BIT(0);
            settle();
            OUT(PA) |= BIT(10);
            settle();
            OUT(PA) &= ~BIT(10);
        }
        OUT(PC) |= BIT(1);
        settle();
    }
}

static void start_board(void) {
    /* Deselect before changing the mux, pulls or direction of a shared clock. */
    OUT(PB) |= BIT(5)|BIT(10);
    DIR(PB) &= ~(BIT(5)|BIT(10));
    OUT(PA) |= BIT(3);
    DIR(PA) &= ~BIT(3);
    OUT(PC) |= BIT(1);
    DIR(PC) &= ~BIT(1);
    REG(0x1e2100)=0;
    REG(0x1e1d00)=0;
    pins(PB,BIT(10)|BIT(5),0x3c0|BIT(4)|3,BIT(11)|BIT(2),BIT(11),BIT(3));
    pins(PC,BIT(1)|BIT(7),1,0x3c,0x3d,0);
    unsigned buttons=BIT(4)|BIT(12);
    pins(PA,BIT(3)|0x3c0,BIT(10),buttons,buttons,BIT(1));
    p33(0x40,0x8099,0xfc); /* R0 LED and R1 D/C only */
    p33(0x40,0x809a,0xfc);
    p33(0,0x809b,3);
    p33(0,0x80a5,0);
    reset_rf();
}

struct entry_state entry_state;

static void copy_driver(void) {
    const byte *src=_ram_image;
    for (byte *p=(byte *)0x100; p<_ram_end; p++) *p=*src++;
    __asm__ volatile("csync" ::: "memory");
}

static void prepare(void) {
    for (unsigned i=0; i<RECORD_LEN; i++) *(volatile byte *)(0x2ff88+i)=0;
    unsigned clocks[4];
    for (unsigned i=0; i<4; i++) clocks[i]=CLOCK(8+4*i);
    for (byte *p=_scratch; p<_scratch_end; p++) *p=0;
    copy_driver(); /* mini_ticks must be executable before the first settle */
    REG(T1)=BIT(14); /* retire a previous fallback on recovery entry */
    start_clock(T2,stock_bus() ? 0x31 : 0x71,0);
    settle();
    REG(0x1e3e08)=0;              /* discard an inherited partial P33 frame */
    bool read=p33(0x80,0x80,0);
    unsigned watchdog=read ? (REG(0x1e3e0c)&255) : 0x100;
    p33(0x40,0x80,0xef);
    p33(0,0x80,0);
    p33(0,0x80,0x0c);
    p33(0x20,0x80,0x10);
    mini_watchdog();
    start_board();
    entry_state.watchdog=watchdog;
    for (unsigned i=0; i<4; i++) entry_state.clock[i]=clocks[i];
}

__attribute__((section(".launch"),noinline)) static _Noreturn void launch(void);
_Noreturn void boot(void) {
    prepare();
    mini_watchdog();
    mini_delay(2);
    extern const unsigned _boot_chord;
    if (peripheral_fault || (_boot_chord && !(IN(PA)&BIT(4)) && !(IN(PC)&BIT(2))) ||
        (!_boot_chord && (mini_keys()&BIT(MENU)))) run_update();
    launch();
}

static _Noreturn void launch(void) {
    const byte *src=_image;
    for (byte *p=_data; p<_data_end; p++) *p=*src++;
    for (byte *p=_bss; p<_bss_end; p++) *p=0;
    program();
    mini_fault();
}

_Noreturn void mini_fault(void) { mini_update(); }
void restart_board(void) { prepare(); }

uint32_t mini_keys(void) {
    uint32_t direct=(~IN(PC)>>2)&15, keys=direct;
    for (unsigned row=1; row<=4; row++) {
        unsigned mask=BIT(5+row);
        OUT(PA) &= ~mask;
        settle();
        keys |= ((~IN(PC)>>2)&15&~direct) << (4*row);
        OUT(PA) |= mask;
    }
    unsigned p=IN(PA);
    if (!(p&BIT(4))) keys |= BIT(PTT_A);
    if (!(p&BIT(12))) keys |= BIT(PTT_B);
    return keys;
}

__attribute__((section(".program_text"))) const char *mini_name(unsigned key) {
    static const char names[KEY_COUNT][7] __attribute__((section(".program_names"))) = {
        "=", "A/B", "CENTRE", "V/M", "EXIT", "DOWN", "UP", "MENU",
        "#", "9", "8", "7", "0", "6", "5", "4", "*", "3", "2", "1", "PTT-A", "PTT-B"
    };
    return key<KEY_COUNT ? names[key] : "-";
}

/* The trial's unsampled interval must still feed the watchdog. Specialize
 * the same three-byte transaction for the independent Timer 1 there. */
static inline __attribute__((always_inline))
bool p33_frame(byte op, unsigned reg, byte value, bool gap) {
    byte data[]={op,reg,value};
    unsigned con=1|((reg>>7)&256);
    REG(0x1e3e08)=con;
    for (unsigned i=0; i<3; i++) {
        REG(0x1e3e0c)=data[i];
        REG(0x1e3e08)=con|16;
        unsigned start=gap ? REG(T1+4) : TICKS, budget=BACKSTOP(1);
        while (REG(0x1e3e08)&2)
            if (!--budget || (gap ? (uint16_t)(REG(T1+4)-start) : TICKS-start)>=MS(1)) {
                REG(0x1e3e08)=0;
                peripheral_fault=true;
#ifdef TRIAL
                trial_p33_fault=true;
#endif
                return false;
            }
    }
    REG(0x1e3e08)=0;
    return true;
}

bool p33(byte op, unsigned reg, byte value) {
    return p33_frame(op,reg,value,false);
}

#ifdef TRIAL
__attribute__((section(".program_text"))) bool trial_feed(void) {
    return p33_frame(0x20,0x80,0x40,true);
}
#endif

void mini_watchdog(void) {
    static unsigned last, stalled;
    unsigned now=TICKS;
    if ((uint16_t)now!=(uint16_t)last) stalled=0;
    else if (++stalled==16) {
        stalled=0;
        settle(); /* distinguish a stopped fine timer from exact wraps */
    }
    last=now;
    if (!install_pending) p33(0x20,0x80,0x40);
}
bool mini_off(void) { return (IN(PB)&BIT(11))!=0; }
static void millisecond(void) {
    unsigned start=TICKS;
    for (unsigned n=0; n<BACKSTOP(1) && TICKS-start<=MS(1); n++) {
        if ((n&4095)==4095) mini_watchdog();
        for (volatile unsigned i=0; i<8; i++) {}
    }
}

static void wait_ms(unsigned ms) {
    while (ms--) {
        millisecond();
        mini_watchdog();
    }
}

void mini_poll(void) {
    static bool pending;
    static unsigned since;
    mini_watchdog();
    if (!mini_off()) pending=false;
    else if (!pending) { pending=true; since=mini_ticks(); }
    else if (mini_ticks()-since >= MINI_HZ/20) {
        mini_light(false);
        wait_ms(100);
        OUT(PB) &= ~BIT(10);
        wait_ms(500);
        p33(0x20,0xa0,0x10);
        /* If still powered after the reset request, fall back to the ROM. */
        wait_ms(10);
        rom_exit();
    }
}

void mini_delay(unsigned ms) {
    while (ms--) {
        millisecond();
        mini_poll();
    }
}

void *memset(void *dst, int value, unsigned n) {
    byte *p=dst;
    while (n--) *p++=value;
    return dst;
}
void *memcpy(void *dst, const void *src, unsigned n) {
    byte *p=dst;
    const byte *q=src;
    while (n--) *p++=*q++;
    return dst;
}
