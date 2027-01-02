/* SPDX-License-Identifier: MIT */
#ifndef MINI_SPRITES_H
#define MINI_SPRITES_H
#include "mini/draw.h"

/* High nibble first, byte-aligned rows. Index zero leaves the pixel alone. */
void mini_sprite(mini_canvas *c, mini_rect r, const uint8_t *data, unsigned bytes,
                 const uint16_t palette[16]);
#endif
