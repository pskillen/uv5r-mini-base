/* SPDX-License-Identifier: MIT */
#include "mini.h"

uint16_t left(void), right(void);
void program(void) {
    unsigned start = mini_ticks();
    MINI_ASSERT(mini_lcd());
    unsigned ms = (mini_ticks() - start) / (MINI_HZ / 1000);
    uint16_t row[] = {left(), right(), ms};
    MINI_ASSERT(mini_draw(0, 0, 3, 1, row));
    mini_light(true);
    for (;;) {
        unsigned keys = mini_keys();
        uint16_t mask[] = {keys, keys >> 16};
        MINI_ASSERT(mini_draw(0, 1, 2, 1, mask));
        mini_delay(1);
    }
}
