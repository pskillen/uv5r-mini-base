/* SPDX-License-Identifier: MIT */
#include "internal.h"

void program(void) {
    mini_light(true);
    mini_delay(5);
    OUT(PB) &= ~BIT(10);  /* Release the power hold after the first picture. */
    for (;;) mini_poll();
}
