/* SPDX-License-Identifier: MIT */
#ifndef MINI_TEXT_H
#define MINI_TEXT_H
#include "mini/draw.h"

/* Each code from first through last has a width byte and height rows of
 * pitch bytes, high bit first. Width 0 means absent. Include '?' and use
 * 1..4 bytes per row for widths up to 32. Lowercase falls back to capitals. */
typedef struct {
    uint8_t first, last, height, pitch;
    const uint8_t *glyphs;
} mini_font;

/* NUL-terminated bytes, one column between letters, scale 1 or 2. */
int mini_width(const mini_font *font, const char *s, int scale);
void mini_text(mini_canvas *c, int x, int y, const mini_font *font,
               const char *s, int scale, uint16_t colour);
#endif
