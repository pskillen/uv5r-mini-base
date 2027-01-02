/* SPDX-License-Identifier: MIT */
#include "mini/sprites.h"
#include "../draw/pixels.h"

void mini_sprite(mini_canvas *c, mini_rect r, const uint8_t *data, unsigned bytes,
                 const uint16_t palette[16]) {
    unsigned stride = pitch(r, bytes, 2);
    mini_canvas part = *c;
    if (!data || !palette || !stride || !mini_clip(&part, r)) return;
    mini_rect a = part.clip;
    for (int y = a.y; y < a.y + a.h; ++y)
        for (int x = a.x; x < a.x + a.w; ++x) {
            unsigned i = x - r.x;
            unsigned pair = data[(y - r.y) * stride + i / 2];
            unsigned index = i % 2 ? pair & 15 : pair >> 4;
            if (index) *pixel(c, x, y) = palette[index];
        }
}
