/* SPDX-License-Identifier: MIT */
#include "mini.h"

void show(void);
void program(void) {
    show();
    while (!mini_keys()) mini_poll();
    if (mini_keys() & (1u << MENU)) mini_update();
}
