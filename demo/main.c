/* SPDX-License-Identifier: MIT */
#include "mini.h"

#include "font.h"

static uint16_t line[128];
static void label(unsigned x, unsigned y, const char *s, unsigned n) {
    for (unsigned row=0; row<5; row++) {
        const char *p=s;
        for (unsigned i=0; i<n; i++) {
            unsigned bits=glyph(*p ? *p++ : ' ')>>(12-3*row);
            for (unsigned j=0; j<8; j++)
                line[8*i+j]=(j<6 && (bits&(4>>(j/2)))) ? 0xff75 : 0x0885;
        }
        for (unsigned j=0; j<2; j++) mini_draw(x,y+2*row+j,n*8,1,line);
    }
}

static void landscape(unsigned row, uint16_t *pixels, void *context) {
    (void)context;
    int y=row;
    for (int x=0; x<128; x++) {
        int dx=x-86, dy=y-35;
        int ridge=x<46 ? 74-x : x-18;
        int hill=x<99 ? 110-x/2 : x-37;
        unsigned c=y<93 ? 0x2110+(y/6)*0x0820 : 0x0885;
        if (dx*dx+dy*dy<324) c=0xfeca;
        if (y>=ridge) c=y<39 ? 0xffdd : (x<46 ? 0x3c35 : 0x1970);
        if (y>=hill) c=0x11ed;
        if (y>=78) c=y<93 ? ((x+y*7)%23<7 ? 0x35b7 : 0x12b1) : 0x0885;
        pixels[x]=c;
    }
}

volatile unsigned frame;
volatile unsigned pressed;
static volatile unsigned initial=1;
void program(void) {
    MINI_ASSERT(!frame && initial==1);
    if (mini_lcd() && mini_rows(0,128,landscape,0)) mini_light(true);
    label(4,98,"KEY",3);
    label(4,113,"FRAME",5);
    for (;;) {
        pressed=mini_keys();
        unsigned k=0;
        while (k<KEY_COUNT && !(pressed&(1u<<k))) k++;
        label(64,98,mini_name(k),6);
        char count[7]={0};
        unsigned v=++frame;
        for (int i=5; i>=0; i--) { count[i]='0'+v%10; v/=10; }
        label(64,113,count,6);
        mini_delay(20);
    }
}
