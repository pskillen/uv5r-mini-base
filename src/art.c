/* SPDX-License-Identifier: MIT */
#include "internal.h"
#include ART_HEADER

/* The program is abandoned. Reserve separate space above the 32 KiB VM
 * overlay until the ROM takes over. Art offsets are relative to this atlas. */
static byte *const atlas=(byte *)ART_START;
enum { SIZE=128*(128-HEIGHT), TOTAL=SIZE+128*6*HEIGHT };
_Static_assert(TOTAL%256==0, "clear whole chunks");
_Static_assert(LCD_SLICE==32, "progress windows need 32 pixels");
_Static_assert(BAR_WIDTH<=120 && HEIGHT>=31, "invalid progress track");
_Static_assert(TOP+HEIGHT<=128 && ART_START+TOTAL<=0x18000, "art exceeds recovery RAM");
static unsigned input, output, next, end, progress, target;
static enum update_state state, painting;
static int panel;
bool art_pending;

/* At most eight bounded tokens per turn. A truncated or
 * malformed stream disables the display without affecting recovery. */
static bool unpack(void) {
    for (unsigned i=0; i<8 && output<SIZE; i++) {
        if (input>=sizeof packed) return false;
        unsigned v=packed[input++];
        if (v<8) {
            atlas[output++]=v;
            continue;
        }
        if (v<16) return false;
        unsigned distance=v<32 ? 1 : 128, n=(v&15)+1;
        if (v>=48) {
            if (input>=sizeof packed) return false;
            distance=((v&15)<<8) | packed[input++];
            n=v>>4;
            if (n==15) {
                if (input>=sizeof packed) return false;
                n+=packed[input++];
            }
        }
        if (!distance || distance>output || n>SIZE-output) return false;
        while (n--) {
            atlas[output]=atlas[output-distance];
            output++;
        }
    }
    return true;
}

/* Draw one stamp per turn. Both the column and destination are checked
 * before each run, including the last possible pixel in its 14 rows. */
static unsigned cursor, pos, color;
static bool stamp(void) {
    unsigned i=layout[cursor++];
    if (i==255) {
        if (cursor+3>sizeof layout) return false;
        pos=get16(layout+cursor);
        color=layout[cursor+2];
        cursor+=3;
    } else if (i>=240) pos+=255-i;
    else for (unsigned runs=0;;runs++) {
        if (runs==12 || i>=sizeof stamps) return false;
        /* The compiler knows the generated indices fit. Read from flash
         * as volatile so the corruption check survives optimisation. */
        unsigned code=((const volatile byte *)stamps)[i++], index=code&127;
        if (index>=sizeof columns/2 || pos>TOTAL-13*128-4) return false;
        unsigned col=columns[index];
        for (unsigned j=0; j<=col>>14; j++,pos++)
            for (unsigned k=0; k<14; k++)
                if (col&BIT(k)) atlas[pos+128*k]=color;
        if (code&128) { pos+=color>>3; break; }
    }
    return true;
}

/* Latch the latest request. Never restart a pass in flight, even when
 * another status arrives halfway through the strip. */
void art_status(enum update_state desired, unsigned received) {
    if (panel<0) return;
    state=desired;
    target=received*BAR_WIDTH/(32+LOADER_SIZE);
    art_pending=true;
}

static void disable(void) {
    panel=-1;
    art_pending=false;
    mini_light(false);
}

enum { PARTS=128/LCD_SLICE };
void art_step(void) {
    if (output<SIZE) {
        if (!unpack()) disable();
        return;
    }
    if (output<TOTAL) {
        __builtin_memset(atlas+output,0,256);
        output+=256;
        return;
    }
    if (cursor<sizeof layout) {
        if (!stamp()) disable();
        return;
    }
    if (!panel) {
        panel=lcd_part(true);
        if (panel<0) disable();
        painting=state;
        end=128*PARTS;
        return;
    }
    if (next==end && (painting!=state || progress>target)) {
        painting=state;
        progress=0;
        next=TOP*PARTS;
        end=(TOP+HEIGHT)*PARTS;
    }
    uint16_t pixels[LCD_SLICE];
    if (next<end) {
        unsigned y=next/PARTS, x=next%PARTS*LCD_SLICE;
        unsigned row=y;
        if (y>=TOP) row=y<TOP+HEIGHT ? 128-HEIGHT+painting*HEIGHT+y-TOP : y-HEIGHT;
        for (unsigned i=0; i<LCD_SLICE; i++)
            pixels[i]=palette[atlas[row*128+x+i]&7];
        if (!lcd_draw(x,y,LCD_SLICE,1,pixels)) { disable(); return; }
        if (++next<end) return;
        mini_light(true);
    } else if (progress<target) {
        /* The strip has a bare track. Fill it only after the entire pass,
         * in bounded windows even when many accepted blocks accumulated. */
        unsigned advance=target-progress;
        if (advance>4) advance=4;
        for (unsigned i=0; i<advance*8; i++) pixels[i]=palette[4];
        if (!lcd_draw(8+progress,TOP+23,advance,8,pixels)) { disable(); return; }
        progress+=advance;
    }
    art_pending=painting!=state || progress!=target;
}

/* Only after the last reply, with no outstanding cable request. A stopped
 * panel timer must not strand the installer. */
void art_finish(void) {
    unsigned start=TICKS;
    for (unsigned i=0; art_pending; i++) {
        if (i>=BACKSTOP(4000) || TICKS-start>=MS(4000)) { disable(); return; }
        art_step();
        mini_poll();
    }
}
