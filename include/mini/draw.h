/* SPDX-License-Identifier: MIT */
#ifndef MINI_DRAW_H
#define MINI_DRAW_H
#include "mini.h"

typedef struct { int x, y, w, h; } mini_rect;
typedef struct {
    uint16_t *pixels;
    mini_rect bounds, clip;
} mini_canvas;

/* Packed RGB565 words, screen coordinates. Bad bounds or capacity give an empty canvas. */
mini_canvas mini_canvas_init(uint16_t *pixels, unsigned words, mini_rect bounds);
bool mini_clip(mini_canvas *c, mini_rect r);  /* narrow, return true if nonempty */
void mini_fill(mini_canvas *c, mini_rect r, uint16_t colour);
void mini_outline(mini_canvas *c, mini_rect r, int thickness, uint16_t colour);
/* One bit per pixel, high bit first. Each row starts on a fresh byte. */
void mini_mask(mini_canvas *c, mini_rect r, const uint8_t *bits, unsigned bytes, uint16_t colour);

/* Start with {0}. Paint the entire supplied canvas from the current view. */
typedef struct {
    uint8_t left[16], right[16], next;
    uint16_t pixels[8 * MINI_WIDTH];
} mini_changes;
typedef void (*mini_paint_fn)(mini_canvas *c, void *view);
enum mini_result { MINI_IDLE, MINI_SENT, MINI_FAILED };
void mini_mark(mini_changes *s, mini_rect r);
enum mini_result mini_step(mini_changes *s, mini_paint_fn paint, void *view);
#endif
