/* SPDX-License-Identifier: MIT */
#include "internal.h"

/* Aligned local buffers use native little-endian words. Wire offsets
 * and variable-length settings still use byte-wise helpers. */
static inline unsigned word(const byte *p) {
    unsigned value;
    __builtin_memcpy(&value,__builtin_assume_aligned(p,4),4);
    return value;
}
static inline void store(byte *p, unsigned value) {
    __builtin_memcpy(__builtin_assume_aligned(p,4),&value,4);
}

#define BLOCK 512
#define OTA 0x7b200
#define TOTAL (OTA+0x4000)
volatile unsigned dma[RXMAX/4];
static byte tx[16] __attribute__((aligned(4)));
_Alignas(4) static byte stage[32+LOADER_SIZE];
static unsigned baud;
static bool armed;

static uint16_t crc(const byte *p, unsigned n) {
    uint16_t v=0;
    while (n--) {
        v^=*p++ << 8;
        for (unsigned i=0; i<8; i++) v=(v<<1)^((v&0x8000) ? 0x1021 : 0);
    }
    return v;
}
static bool valid(const byte *p, unsigned n) { return get16(p)==crc(p+2,n-2); }
static bool same(const byte *a, const byte *b, unsigned n) {
    while (n--) if (*a++!=*b++) return false;
    return true;
}
static void copy(byte *d, const byte *s, unsigned n) { while (n--) *d++=*s++; }
static void decode(byte *p, unsigned n) {
    uint16_t state=0xffff;
    while (n--) {
        *p++^=state;
        state=(state<<1)^((state&0x8000) ? 0x1021 : 0);
    }
}

static void arm(void) {
    armed=true;
    UART(0)=0x3400;
    UART(0x1c)=(unsigned)dma;
    UART(0x20)=(unsigned)dma+RXMAX;
    UART(0x24)=RXMAX;
    UART(0)=0x6d;
}

static void open_uart(unsigned speed) {
    UART(0)=0;
    baud=speed;
    UART(4)=0; /* low two divisor bits are zero at both supported rates */
    UART(8)=speed==9600 ? 1249 : 103;
    UART(0x10)=(speed==9600 ? 150000 : 12500) >> stock_bus();
    arm();
}

void uart_listen(void) {
    UART(0)=0;
    CLOCK(0x10) &= ~0xc0cu;
    CLOCK(0x14) = (CLOCK(0x14)&~0xc0u) | 0x40;
    REG(0x1e1800)=0;
    REG(0x1e1804)=0;
    IOMC(0)=0xf88;
    IOMC(0x1c) |= 0xc;
    IOMC(0x24) = (IOMC(0x24)&~BIT(6)) | BIT(7);
    open_uart(9600);
}

unsigned uart_latch(void) {
    UART(0) |= 0x1480;
    __asm__ volatile("csync" ::: "memory");
    return UART(0x28);
}

static bool send(unsigned cmd, unsigned n) {
    if (n>sizeof tx-7) return false;
    tx[0]=0xaa; tx[1]=0x55;
    put16(tx+2,n+1);
    tx[4]=cmd;
    put16(tx+5+n,crc(tx,n+5));
    UART(0)=0x206d;
    __asm__ volatile("csync" ::: "memory");
    UART(0x14)=(unsigned)tx;
    UART(0x18)=n+7;
    unsigned start=TICKS;
    for (unsigned i=0; i<BACKSTOP(100); i++) {
        if (UART(0)&BIT(15)) return true;
        if (!(i&127)) {
            mini_poll();
            if (TICKS-start>=MS(100)) break;
        }
    }
    return false;
}

/* The count latch is documented, pointer reset is not. Follow both possible
 * write positions, with either per-latch counts or cumulative end indices.
 * A rewrite of RXSADR may independently restart a surviving cursor. Keep
 * each byte stream separate so a split in a string of zeroes is unambiguous.
 * This overlay belongs to the abandoned program, above VM and artwork. */
struct stream {
    unsigned pos, used;
    byte data[2*RXMAX];
};
enum { STREAMS=7 };
static struct stream *const streams=(struct stream *)0x18000;
static unsigned snapshot[RXMAX/4];
_Static_assert(0x18000+STREAMS*sizeof(struct stream)<=0x29d00, "parser overlaps stack");

static void discard(void) {
    for (unsigned i=0; i<STREAMS; i++) streams[i].used=0;
}

/* Snapshot and scrub in words before doing any parsing. DMA stays armed. */
static void collect(void) {
    unsigned count=uart_latch();
    __asm__ volatile("csync" ::: "memory");
    for (unsigned i=0; i<RXMAX/4; i++) {
        snapshot[i]=dma[i];
        dma[i]=0;
    }
    /* An accumulating counter cannot recover from overflow by latching
     * again. No byte in an oversized burst can safely extend a frame. */
    if (count>RXMAX) { discard(); arm(); return; }
    for (unsigned i=0; i<STREAMS; i++) {
        struct stream *s=streams+i;
        unsigned pos=s->pos, n=count;
        if (!i || (armed && i>=3)) pos=0;
        if (i && !(i&1)) n=count>pos ? count-pos : RXMAX-pos+count;
        /* A cumulative count can survive a latch even when the pointer
         * restarts. Take just the new bytes from the front in that case. */
        if (i==6) pos=0;
        /* A warm caller may leave the cursor anywhere in this ring.
         * Let one independent stream acquire sync at the first AA. */
        if (i==5 && !s->used) {
            pos=0;
            while (pos<RXMAX && ((byte *)snapshot)[pos]!=0xaa) pos++;
            if (pos==RXMAX) continue;
        }
        while (n--) {
            s->data[s->used++]=((byte *)snapshot)[pos];
            if (++pos==RXMAX) pos=0;
        }
        s->pos=i==6 ? count%RXMAX : pos;
    }
    armed=false;
}

/* Search every possible sync, including one hidden behind a bogus length.
 * Keep only an incomplete suffix between idle events. A data frame has
 * one acceptable length, offset and count for the outstanding request. */
static byte *parse_frame(struct stream *s, unsigned off, unsigned want) {
    unsigned keep=s->used;
    for (unsigned i=0; i<s->used; i++) {
        byte *p=s->data+i;
        unsigned left=s->used-i;
        if (*p!=0xaa || (left>1 && p[1]!=0x55)) continue;
        unsigned n=left<4 ? 0 : get16(p+2)+6;
        if (n && (want ? n!=want+15 : n!=7 && n!=11)) continue;
        if (!n || n>left) {
            if (keep>i) keep=i;
            continue;
        }
        if (want ? p[4]!=2 || get32(p+5)!=off || get32(p+9)!=want :
                   (n==7 ? p[4]!=6 : p[4]!=1)) continue;
        if (crc(p,n-2)==get16(p+n-2)) return p;
    }
    s->used-=keep;
    copy(s->data,s->data+keep,s->used);
    return 0;
}

static byte *receive(unsigned off, unsigned want) {
    unsigned start=mini_ticks();
    for (unsigned budget=0; budget<BACKSTOP(1000); budget++) {
        if (UART(0)&(BIT(14)|BIT(11))) {
            collect();
            for (unsigned i=0; i<STREAMS; i++) {
                byte *p=parse_frame(streams+i,off,want);
                if (!p) continue;
                /* A ping can share a burst with another command. Process
                 * that stream once, retaining even a partial next frame. */
                struct stream *s=streams+i;
                while (p && !want && p[4]==6) {
                    send(1,0);
                    unsigned left=s->used-(p+7-s->data);
                    discard();
                    s->used=left;
                    copy(s->data,p+7,left);
                    start=mini_ticks();
                    p=parse_frame(s,off,want);
                }
                if (!p) break;
                discard();
                return p;
            }
            if (!want) start=mini_ticks();  /* only silence abandons negotiation */
        }
        bool draw=art_pending && !(budget&7);
        if (draw) art_step();
        if (draw || !(budget&127)) {
            mini_poll();
            if (mini_ticks()-start>=MINI_HZ) break;
        }
        for (volatile unsigned i=0; i<20; i++) {}
    }
    discard();
    return 0;
}

static bool fetch(unsigned off, unsigned n, byte *dest) {
    if (!n || n>BLOCK || off>=TOTAL || n>TOTAL-off) return false;
    for (unsigned retry=0; retry<4; retry++) {
        put32(tx+5,off); put32(tx+9,n);
        arm();  /* no reply outstanding until the request goes out */
        if (!send(2,8)) continue;
        byte *p=receive(off,n);
        if (p) {
            copy(dest,p+13,n);
            return true;
        }
    }
    return false;
}

static bool entry(byte *p, unsigned type, unsigned index, unsigned off,
                  unsigned len, unsigned padded, const char *name) {
    decode(p,80);
    return get16(p)==type && get16(p+2)==index && !get16(p+6)
        && get32(p+8)==off && get32(p+12)==len && get32(p+16)==padded
        && same(p+64,(const byte *)name,16);
}

/* Both directories are scrambled on the wire. Compare their immutable bytes
 * directly against installed SPI0 bytes. Only the two CRC pairs may vary. */
static bool no_flash;
__attribute__((noinline)) static bool matching_radio(void) {
    const byte *dir=(const byte *)0x1e00000;
    for (unsigned i=0; i<160; i+=32) if (!valid(dir+i,32)) return false;
    const uint32_t *words=(const uint32_t *)dir;
    if (words[1]!=0x1e00100 || words[2]!=0x77bc8 || words[9]!=256 || words[10]!=0x77ac8 ||
        (uint16_t)words[16]!=0x2074 || words[17]!=VM_START || words[18]!=0x6a000 ||
        (uint16_t)words[24]!=0x48f9 || (uint16_t)words[32]!=0xf13a) return false;
    byte image[256], device[256];
    if (!fetch(512,160,image)) return false;
    if (!flash_read(0x1000,device,160)) {
        no_flash=!flash_id;
        return false;
    }
    if (!same(image,device,160)) return false;
    if (!fetch(0x3200,256,image) || !flash_read(0x4000,device,256)) return false;
    return same(image+4,device+4,28) && same(image+36,device+36,220);
}

__attribute__((noinline)) static bool download(void) {
    art_status(RECEIVING,0);
    _Alignas(4) byte meta[224];
    if (!fetch(0,sizeof meta,meta)) return false;
    decode(meta,64);
    if (!valid(meta,64) || get16(meta+2)!=crc(meta+64,160) || word(meta+4)!=TOTAL ||
        word(meta+8)!=(2u | 4u<<16) || get16(meta+12)!=512 ||
        !same(meta+16,(const byte *)"AC695N",7) ||
        !entry(meta+64,0,0,512,0x7b000,0x7b000,"flash.bin\0\0\0\0\0\0") ||
        !entry(meta+144,100,1,OTA,32+LOADER_SIZE,0x4000,"ota.bin\0\0\0\0\0\0\0\0") ||
        !matching_radio()) return false;
    for (unsigned i=0; i<32+LOADER_SIZE; i+=BLOCK) {
        unsigned left=32+LOADER_SIZE-i;
        unsigned n=left>BLOCK ? BLOCK : left;
        if (!fetch(OTA+i,n,stage+i)) return false;
        art_status(RECEIVING,i+n);
    }
    art_finish();  /* final block has no following receive */
    return crc(stage,32+LOADER_SIZE)==get16(meta+148) && valid(stage,32)
        && word(stage+4)==32 && word(stage+8)==LOADER_SIZE && word(stage+12)==0x41
        && same(stage+16,(const byte *)"uart_user.bin\0\0",16)
        && crc(stage+32,LOADER_SIZE)==get16(stage+2) && pinned(stage+32);
}

/* Recovery has abandoned the program. Its first 32 KiB are now VM scratch. */
static byte *const vm=(byte *)VM_SCRATCH;
enum { LIVE=0x55aaaa55, FINISHED=0xddeeaa55, MOVING=0xddeebb77 };

__attribute__((noinline)) static unsigned placement(unsigned used) {
    return VM_END-((used+LOADER_SIZE+0x120+4095)&~4095u);
}

/* Stock stops at the first incomplete item. For a sole copy the caller
 * also requires every remaining byte to be erased. */
static unsigned scan(unsigned limit) {
    unsigned pos=4;
    while (limit-pos>=4 && get32(vm+pos)!=UINT32_MAX) {
        unsigned n=get16(vm+pos+2)>>4;
        if (n>limit-pos-4 || (byte)crc(vm+pos+4,n)!=vm[pos]) break;
        pos+=4+n;
    }
    return pos;
}

static bool erased(const byte *p, unsigned n) {
    while (n--) if (*p++!=255) return false;
    return true;
}

static unsigned fresh(void) {
    store(vm,LIVE);
    return 4;
}

/* Only a damaged sole copy after a verified download reaches this gate. */
static bool warning;
static unsigned damaged(void) {
    art_status(DAMAGED,0);
    unsigned start=TICKS;
    for (unsigned i=0; i<BACKSTOP(2000); i++) {
        if (mini_keys()!=(BIT(PTT_B)|BIT(MENU))) break;
        if (TICKS-start>=MS(2000)) return fresh();
        if (art_pending) art_step();
        mini_delay(5);
    }
    warning=true;
    return 0;
}

/* Check the debounced switch immediately before the first mutation,
 * which can be a bank repair. No display or switch polls inside staging. */
static bool writing;
static bool power_ready(void) {
    if (!mini_off()) return true;
    mini_delay(51);
    return !mini_off();
}

/* V0.27 0x1E43130. Each pair has its own take/give. */
static bool lock(unsigned want) {
    unsigned start=TICKS;
    for (unsigned n=0; n<BACKSTOP(1) && TICKS-start<MS(1); n++) {
        REG(0x101044)=0xe7;
        if ((REG(0x101044)&1)==want) return true;
    }
    return false;
}

__attribute__((noinline)) static bool prepare_install(void) {
    if (!lock(1)) return false;
    REG(0x101000)&=0x80ffffff;
    REG(0x101040)=0;
    REG(0x10f0d0)=3;
    for (unsigned i=0; i<4; i++) {
        if (!lock(0) || !lock(1)) return false;
        unsigned pair=i<2 ? 0x101070+8*i : 0x10f0f0-8*i;
        if (i<2) REG(pair+4)=0;
        REG(pair)=0x1ffffff;
        if (i>=2) REG(pair+4)=0;
    }
    return lock(0) && p33(0,0x32,IOMC(0x1c)&32 ? 8 : 4);
}

static bool begin_stage(void) {
    if (writing) return true;
    art_status(STARTING,0);
    art_finish();
    if (!power_ready()) return false;
    REG(0x10f1a8)=6;
    writing=prepare_install();
    REG(0x10f1a8)=0;
    return writing;
}

static unsigned restore(void) {
    _Alignas(4) byte old[RECORD_LEN], header[32], page[256];
    if (!flash_read(RECORD,old,sizeof old)) return 0;
    if (erased(old,sizeof old)) {
        /* An erased record alone does not prove an empty tail. */
        for (unsigned a=STAGE_MIN; a<RECORD; a+=256) {
            if (!flash_read(a,page,256)) return 0;
            if (!erased(page,256)) return damaged();
        }
        return fresh();
    }
    unsigned at=word(old+0x48);
    if (get16(old+2)<0x5a00 || get16(old+2)>0x5a0a ||
        word(old+4)!=0x54415a01 ||
        (get16(old)!=0 && !valid(old,80)) ||
        at<STAGE_MIN || at>STAGE || (at&4095)) return damaged();
    if (!flash_read(at,header,32)) return 0;
    if (!valid(header,32) || word(header+4)!=at || word(header+8)!=sizeof stage ||
        !same(header+16,(const byte *)"LOADER.BIN",10)) return damaged();
    unsigned room=RECORD-at-sizeof stage;
    unsigned limit=room<BANK_SIZE ? room : BANK_SIZE;
    if (!flash_read(at+sizeof stage,vm,limit)) return 0;
    unsigned used=scan(limit);
    if ((word(vm)!=LIVE && word(vm)!=FINISHED) || placement(used)!=at ||
        !erased(vm+used,limit-used)) return damaged();
    store(vm,LIVE);

    /* Stock blanked sector zero only. Check the surviving suffix first.
     * Write the live mark last so a torn restore can resume from the tail. */
    for (unsigned i=4096; i<used; i+=256) {
        unsigned n=used-i<256 ? used-i : 256;
        if (!flash_read(VM_START+i,page,n)) return 0;
        if (!same(page,vm+i,n)) return damaged();
    }
    unsigned first=used<4096 ? used : 4096;
    for (unsigned i=0; i<4096; i+=256) {
        if (!flash_read(VM_START+i,page,256)) return 0;
        for (unsigned j=0; j<256; j++) {
            byte wanted=i+j<first ? vm[i+j] : 255;
            if ((page[j]&wanted)!=wanted) return damaged();
        }
    }
    if (!begin_stage()) return 0;
    if ((first>4 && !flash_program(VM_START+4,vm+4,first-4)) ||
        !flash_program(VM_START,vm,4)) return 0;
    store(old+0x48,0);
    if (!flash_program(RECORD+0x48,old+0x48,4)) return 0;
    return used;
}

__attribute__((noinline)) static unsigned settings(void) {
    _Alignas(4) byte mark[8];
    if (!flash_read(VM_START,mark,4) || !flash_read(VM_START+BANK_SIZE,mark+4,4)) return 0;
    unsigned a=word(mark), b=word(mark+4), address=VM_START;
    if (a!=FINISHED && (a!=LIVE || b==FINISHED)) {
        if (b!=LIVE && b!=FINISHED) return restore();
        address+=BANK_SIZE;
    }
    if (!flash_read(address,vm,BANK_SIZE) || word(vm)!=(address==VM_START ? a : b)) return 0;
    store(vm,LIVE);
    return scan(BANK_SIZE);
}

__attribute__((noinline)) static bool handoff(void) {
    _Alignas(4) byte record[RECORD_LEN]={0};
    writing=false;
    unsigned used=settings();
    if (!used) return false;
    unsigned at=placement(used);
    if (at<STAGE_MIN || at+sizeof stage+used>RECORD) return false;
    put16(stage+2,0xffff);
    store(stage+4,at);
    store(stage+8,sizeof stage);
    store(stage+12,0xffffff41);
    copy(stage+16,(const byte *)"LOADER.BIN\0\0\0\0\0",16);
    put16(stage,crc(stage+2,30));
    put16(record+2,0x5a04); store(record+4,0x54415a01);
    store(record+0x28,0x3d); store(record+0x2c,0x3e); store(record+0x30,baud);
    store(record+0x48,at);
    copy(record+0x58,(const byte *)"ota.bin",8);
    put16(record,crc(record+2,0x4e));
    if (!begin_stage()) return false;
    for (unsigned a=at; a<VM_END; a+=4096)
        if (!flash_erase(a)) return false;
    if (!flash_program(at,stage,sizeof stage) ||
        !flash_program(at+sizeof stage,vm,used) ||
        !flash_program(RECORD,record,sizeof record)) return false;
    /* A valid directory still boots the app until the RAM record is live.
     * Keep feeding during flash work. Stop only at this final commit point. */
    if (!p33(0x20,0x80,0x40) || !p33(0,0x80,0) || !p33(0,0x80,12)) {
        p33(0,0x80,0x1c);
        return false;
    }
    install_pending=true;
    for (unsigned i=0; i<sizeof record; i++) *(volatile byte *)(0x2ff88+i)=record[i];
    UART(0)=0x3400;
    REG(0x1e1d00)=0x4000;
    return true;
}

_Noreturn void recovery(void) {
    restart_board();
    run_update();
}

_Noreturn void run_update(void) {
    for (unsigned i=0; i<STREAMS; i++) streams[i].pos=0;
    discard();
    uart_listen();
#ifdef TRIAL
    if (peripheral_fault) trial_fault();
#endif
    art_status(WAITING,0);
    for (;;) {
        byte *rx=receive(0,0);
        if (!rx) { if (baud!=9600) open_uart(9600); }
        else if (get32(rx+5)==115200 || get32(rx+5)==9600) {
            unsigned speed=get32(rx+5);
            if (speed!=baud) {
                open_uart(speed);
                unsigned start=TICKS;
                for (unsigned i=0; i<BACKSTOP(300) && TICKS-start<MS(300); i++) {
                    if (art_pending) art_step();
                    mini_poll();
                    for (volatile unsigned j=0; j<128; j++) {}
                }
                if (UART(0)&(BIT(14)|BIT(11))) collect();
                discard();
                arm();
                put32(tx+5,speed);
                send(1,4);
            } else {
                flash_id=0;
                no_flash=false;
                bool good=download();
                warning=false;
                if (good) {
                    bool staged=handoff();
                    power_ready(); /* service shutdown, even on a staging error */
                    if (staged) rom_exit();
                }
                tx[5]=good ? 0x83 : no_flash ? 0x8a : 0x86;
                send(3,1);
                if (!warning) art_status(no_flash ? NO_FLASH : FAILED,0);
                if (baud!=9600) open_uart(9600);
            }
        }
    }
}
