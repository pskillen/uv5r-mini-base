/* SPDX-License-Identifier: MIT */
#include <stdint.h>
extern const uint16_t colour;
volatile uint16_t buffer[128];
uint16_t right(void) { return colour + buffer[127]; }
