/* SPDX-License-Identifier: MIT */
#ifndef MINI_INTERNAL_H
#define MINI_INTERNAL_H
#include "mini.h"
#define CLOCK(n) REG(0x1e0000+(n))
#define IOMC(n) REG(0x1e5100+(n))
#define DIE(p) REG((p)+12)
#define REG(a) (*(volatile uint32_t *)(a))
#define BIT(n) (1u << (n))
/* The paired clock runs from the copied SPI0 driver, even during erase. */
#define T0 0x1e0400
#define T1 0x1e0500
#define T2 0x1e0600
#define COMPANION_PERIOD (63u*1024)
extern unsigned timer_base;
extern bool companion_trusted;
void check_companion(void);
#define TICKS mini_ticks()
extern bool peripheral_fault, install_pending;
#ifdef TRIAL
extern bool trial_p33_fault;
void trial_fault(void);
bool trial_feed(void);
#endif
#define MS(n) (375u*(n))
#define BACKSTOP(ms) (1000000u*(ms))
static inline bool stock_bus(void) { return (CLOCK(8)&0x707)==0x101; }
#define PA 0x1e5000
#define PB 0x1e5040
#define PC 0x1e5080
#define PD 0x1e50c0
#define OUT(p) REG(p)
#define IN(p) REG((p)+4)
#define DIR(p) REG((p)+8)
#define PU(p) REG((p)+16)
#define PULLDOWN(p) REG((p)+20)
typedef uint8_t byte;
static inline uint16_t get16(const byte *p) { return p[0] | p[1]<<8; }
static inline uint32_t get32(const byte *p) { return get16(p) | (uint32_t)get16(p+2)<<16; }
static inline void put16(byte *p, unsigned n) { p[0]=n; p[1]=n>>8; }
static inline void put32(byte *p, unsigned n) { put16(p,n); put16(p+2,n>>16); }
bool p33(byte op, unsigned reg, byte value);
void restart_board(void);
int lcd_part(bool sliced);
bool lcd_draw(unsigned x, unsigned y, unsigned w, unsigned h, const uint16_t *pixels);
enum update_state { WAITING, RECEIVING, STARTING, FAILED, DAMAGED, NO_FLASH };
void art_status(enum update_state state, unsigned received);
void art_step(void);
void art_finish(void);
extern bool art_pending;
_Noreturn void run_update(void);
_Noreturn void recovery(void);
bool flash_read(unsigned addr, byte *p, unsigned n);
void flash_probe(unsigned *values);
extern unsigned flash_id, flash_port;
bool flash_erase(unsigned addr);
bool flash_program(unsigned addr, byte *p, unsigned n);
_Noreturn void rom_exit(void);
void uart_listen(void);
#define UART(n) REG(0x1e2100+(n))
#define RXMAX 544
extern volatile unsigned dma[RXMAX/4];
unsigned uart_latch(void);
struct entry_state { unsigned clock[4], watchdog; };
extern struct entry_state entry_state;
bool lcd_gpio(void);
void lcd_select_gpio(bool enable);
bool pinned(const byte *loader);
enum {
    VM_SCRATCH=0x6000, LCD_SLICE=32,
    LOADER_SIZE=15848, VM_START=0x94000, BANK_SIZE=0x8000,
    ART_START=VM_SCRATCH+BANK_SIZE,
    VM_END=0xfe000, RECORD=VM_END-256, STAGE_MIN=0xf2000, STAGE=0xfa000,
    RECORD_LEN=0x70
};
#endif
