/* SPDX-License-Identifier: MIT */
#include <limits.h>
#include "mini/text.h"
#include "../draw/pixels.h"

static const uint8_t *lookup(const mini_font *f, int ch) {
    if (ch < f->first || ch > f->last) return 0;
    const uint8_t *g = f->glyphs + (ch - f->first) * (1 + f->height * f->pitch);
    return *g && *g <= 8 * f->pitch ? g : 0;
}

static const uint8_t *glyph(const mini_font *f, unsigned char ch) {
    const uint8_t *g = lookup(f, ch);
    if (!g && ch >= 'a' && ch <= 'z') g = lookup(f, ch - 'a' + 'A');
    return g ? g : lookup(f, '?');
}

int mini_width(const mini_font *f, const char *s, int scale) {
    if (scale != 1 && scale != 2) return 0;
    int width = 0;
    for (; *s; ++s) {
        const uint8_t *g = glyph(f, *s);
        if (!g) return 0;
        int advance = (*g + (width != 0)) * scale;
        if (width > INT_MAX - advance) return INT_MAX;
        width += advance;
    }
    return width;
}

static bool on(const mini_font *f, const uint8_t *g, int x, int y) {
    return x >= 0 && x < *g && y >= 0 && y < f->height &&
           (g[1 + y * f->pitch + x / 8] & (128u >> (x % 8)));
}

/* The two neighbours facing this corner must agree, their opposites
 * must disagree with them, and a solid diagonal blocks new ink. */
static bool corner(const mini_font *f, const uint8_t *g, int i, int j) {
    int x = i / 2, y = j / 2, dx = i % 2 ? 1 : -1, dy = j % 2 ? 1 : -1;
    bool p = on(f, g, x, y), side = on(f, g, x + dx, y);
    if (side == p || on(f, g, x, y + dy) != side ||
        on(f, g, x - dx, y) == side || on(f, g, x, y - dy) == side) return p;
    return side && !on(f, g, x + dx, y + dy);
}

void mini_text(mini_canvas *c, int x, int y, const mini_font *f,
               const char *s, int scale, uint16_t colour) {
    if ((scale != 1 && scale != 2) || !c->clip.w) return;
    int h = f->height * scale;
    if (y >= c->clip.y + c->clip.h || y <= c->clip.y - h) return;
    for (; *s && x < c->clip.x + c->clip.w; ++s) {
        const uint8_t *g = glyph(f, *s);
        if (!g) return;
        int w = *g * scale;
        mini_canvas part = *c;
        if (mini_clip(&part, (mini_rect){x, y, w, h})) {
            mini_rect a = part.clip;
            for (int v = a.y; v < a.y + a.h; ++v)
                for (int u = a.x; u < a.x + a.w; ++u)
                    if (scale == 1 ? on(f, g, u-x, v-y) : corner(f, g, u-x, v-y))
                        *pixel(c, u, v) = colour;
        }
        x += w + scale;
    }
}
