/* SPDX-License-Identifier: MIT */
#include <stdint.h>
extern const uint16_t colour;
volatile uint16_t initial = 1;
uint16_t left(void) { return colour + initial; }
