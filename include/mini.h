/* SPDX-License-Identifier: MIT */
#ifndef MINI_H
#define MINI_H
#include <stdbool.h>
#include <stdint.h>

enum { MINI_WIDTH = 128, MINI_HEIGHT = 128, MINI_HZ = 375000 };
enum mini_key {
    EQUAL, AB, CENTRE, VM, EXIT_KEY, DOWN, UP, MENU, HASH, NINE, EIGHT, SEVEN,
    ZERO, SIX, FIVE, FOUR, STAR, THREE, TWO, ONE, PTT_A, PTT_B, KEY_COUNT
};
uint32_t mini_keys(void);  /* bit per enum mini_key, active high */
const char *mini_name(unsigned key);
/* Unsigned 375 kHz time, modulo 2^32. With a qualified Timer 0 the
 * maximum gap is 10 s. Otherwise whole wraps are lost. Sample at least
 * every 100 ms to tolerate a companion failure, even during computation.
 * mini_poll() also samples and services the watchdog, which may need
 * shorter gaps. Leave Timer 0, Timer 1 and Timer 2 to the base. */
#define MINI_MAX_GAP_TICKS (10u * MINI_HZ)
uint32_t mini_ticks(void);
void mini_delay(unsigned ms);
void mini_watchdog(void);
bool mini_off(void);
void mini_poll(void);     /* service watchdog and release hold after stable off */
bool mini_lcd(void);
bool mini_draw(unsigned x, unsigned y, unsigned w, unsigned h, const uint16_t *rgb565);
/* Fill one full row at a time. Do not issue LCD commands from fill. */
typedef void (*mini_row_fn)(unsigned y, uint16_t *pixels, void *context);
bool mini_rows(unsigned y, unsigned count, mini_row_fn fill, void *context);
void mini_light(bool on);
_Noreturn void mini_update(void);
_Noreturn void mini_fault(void);
#define MINI_ASSERT(condition) do { if (!(condition)) mini_fault(); } while (0)
void program(void);
#endif
