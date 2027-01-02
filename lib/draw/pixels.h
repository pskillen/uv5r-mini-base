/* SPDX-License-Identifier: MIT */
#include "mini/draw.h"

/* Only for points inside the clip. */
static inline uint16_t *pixel(mini_canvas *c, int x, int y) {
    return c->pixels + ((y - c->bounds.y) * c->bounds.w + (x - c->bounds.x));
}

/* Packed rows, n pixels per byte. Check capacity without multiplying. */
static inline unsigned pitch(mini_rect r, unsigned bytes, unsigned n) {
    if (r.w <= 0 || r.h <= 0) return 0;
    unsigned stride = ((unsigned)r.w + n - 1) / n;
    return stride <= bytes / (unsigned)r.h ? stride : 0;
}
