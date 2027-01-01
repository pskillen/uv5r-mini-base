/* SPDX-License-Identifier: MIT */
#include "internal.h"

#define SPI 0x1e1d00
enum { LCD_CLK=BIT(0), LCD_DATA=BIT(1) }; /* inferred order */
static bool slow;

void mini_light(bool on) {
    if (on) OUT(PB) |= BIT(7);
    else OUT(PB) &= ~BIT(7);
}

__attribute__((section(".program_text"))) bool lcd_gpio(void) { return slow; }

void lcd_select_gpio(bool enable) {
    REG(SPI)=0;
    OUT(PB) &= ~(LCD_CLK|LCD_DATA);
    slow=enable;
}

static bool send_byte(byte b) {
    if (!slow) {
        REG(SPI)=0x40b9;
        REG(SPI+8)=b;
        unsigned start=TICKS;
        for (unsigned i=0; i<BACKSTOP(1); i++) {
            if (REG(SPI)&BIT(15)) return true;
            if (TICKS-start>=24) break;  /* 64 us, 64 nominal byte times */
        }
        lcd_select_gpio(true);
        return false;
    }
    unsigned base=OUT(PB)&~(LCD_CLK|LCD_DATA);
    for (unsigned mask=128; mask; mask>>=1) {
        unsigned v=base | ((b&mask) ? LCD_DATA : 0);
        OUT(PB)=v;
        OUT(PB)=v|LCD_CLK;
        OUT(PB)=v;
    }
    return true;
}

static bool dc(bool data) { return data ? p33(0x20,0x8099,2) : p33(0x40,0x8099,0xfd); }

static bool single(bool data, byte b) {
    if (!dc(data)) return false;
    OUT(PB) &= ~BIT(5);
    bool ok=send_byte(b);
    OUT(PB) |= BIT(5);
    return ok;
}

static bool open_window(unsigned x, unsigned y, unsigned w, unsigned h) {
    byte setup[]={0x2a,0,x+32,0,x+w+31,0x2b,0,y,0,y+h-1,0x2c};
    for (unsigned i=0; i<sizeof setup; i++)
        if (!single(i!=0 && i!=5 && i!=10,setup[i])) return false;
    return dc(true);
}

static bool window(unsigned x, unsigned y, unsigned w, unsigned h, const uint16_t *p) {
    if (!open_window(x,y,w,h)) return false;
    OUT(PB) &= ~BIT(5);
    bool ok=true;
    for (unsigned i=0; ok && i<w*h; i++) {
        uint16_t v=p ? p[i] : 0;
        ok=send_byte(v>>8) && send_byte(v);
        if ((i&127)==127) mini_poll();
    }
    OUT(PB) |= BIT(5);
    return ok;
}

/* Recovery polls UART between steps, including the two long panel sleeps.
 * Program callers keep the synchronous API and one full-screen clear. */
static unsigned phase, setup_pos, cleared, deadline;
int lcd_part(bool sliced) {
    static const byte setup[]={
        0xb1,3,5,0x3a,0x3a, 0xb2,3,5,0x3a,0x3a,
        0xb3,6,5,0x3a,0x3a,5,0x3a,0x3a, 0xb4,1,3,
        0xc0,3,0x62,2,4, 0xc1,1,0xc0, 0xc2,2,0x0d,0,
        0xc3,2,0x8d,0x6a, 0xc4,2,0x8d,0xee, 0xc5,1,0x12,
        0xe0,16,3,0x1b,0x12,0x11,0x3f,0x3a,0x32,0x34,0x2f,0x2b,0x30,0x3a,0,1,2,5,
        0xe1,16,3,0x1b,0x12,0x11,0x32,0x2f,0x2a,0x2f,0x2e,0x2c,0x35,0x3f,0,0,1,5,
        0xfc,1,0x8c, 0x36,1,0xa8, 0x3a,1,5
    };
    if (sliced && phase && (int32_t)(mini_ticks()-deadline)<0) return 0;
    bool was_slow=slow;
    if (!phase) {
        mini_light(false);
        IOMC(0x1c) &= ~BIT(4);
        REG(SPI+4)=5;
        setup_pos=cleared=0;
    }
    if (phase<4) {
        if (phase==3) {
            if (!single(false,0x11)) goto failed;
        } else if (phase==1) OUT(PB) &= ~BIT(4);
        else OUT(PB) |= BIT(4);
        unsigned ms=phase<2 ? 2 : 120;
        phase++;
        if (sliced) deadline=mini_ticks()+MS(ms)+1;
        else mini_delay(ms);
    } else if (setup_pos<sizeof setup) {
        if (!single(false,setup[setup_pos++])) goto failed;
        for (unsigned n=setup[setup_pos++]; n; n--)
            if (!single(true,setup[setup_pos++])) goto failed;
    } else if (cleared<128*128) {
        unsigned w=sliced ? LCD_SLICE : 128, h=sliced ? 1 : 128;
        if (!window(cleared%128,cleared/128,w,h,0)) goto failed;
        cleared+=w*h;
    } else {
        if (!single(false,0x29)) goto failed;
        phase=0;
        return 1;
    }
    return 0;
failed:
    phase=0;
    return !was_slow && slow ? 0 : -1;
}

__attribute__((section(".program_text"))) bool mini_lcd(void) {
    int result;
    do result=lcd_part(false); while (!result);
    return result>0;
}

__attribute__((section(".program_text"))) bool mini_draw(unsigned x, unsigned y, unsigned w, unsigned h, const uint16_t *pixels) {
    if (!pixels || !w || !h || x>=128 || y>=128 || w>128-x || h>128-y) return false;
    return lcd_draw(x,y,w,h,pixels);
}

bool lcd_draw(unsigned x, unsigned y, unsigned w, unsigned h, const uint16_t *pixels) {
    bool was_slow=slow;
    return window(x,y,w,h,pixels) || (!was_slow && slow && window(x,y,w,h,pixels));
}

/* One address window for the whole stream. If SPI1 stalls, retain the
 * current row and restart at its first pixel on GPIO. */
__attribute__((section(".program_text")))
bool mini_rows(unsigned y, unsigned count, mini_row_fn fill, void *context) {
    if (!fill || !count || y>=128 || count>128-y) return false;
    uint16_t row[128];
    bool opened=false;
    while (count) {
        fill(y,row,context);
        for (;;) {
            bool was_slow=slow;
            bool ok=opened || open_window(0,y,128,count);
            if (ok) {
                OUT(PB)&=~BIT(5);
                for (unsigned i=0; ok && i<128; i++)
                    ok=send_byte(row[i]>>8) && send_byte(row[i]);
            }
            if (ok) break;
            OUT(PB)|=BIT(5);
            if (was_slow || !slow) return false;
            opened=false;
        }
        opened=true;
        mini_poll();
        y++;
        count--;
    }
    OUT(PB)|=BIT(5);
    return true;
}
