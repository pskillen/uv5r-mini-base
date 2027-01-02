/* SPDX-License-Identifier: MIT */
#include "mini.h"

extern uint16_t left(void), right(void);
void show(void) {
    uint16_t pair[] = { left(), right() };
    MINI_ASSERT(mini_lcd());
    MINI_ASSERT(mini_draw(0, 0, 2, 1, pair));
    mini_light(true);
}
