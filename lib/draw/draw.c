/* SPDX-License-Identifier: MIT */
#include "pixels.h"

static const mini_rect screen = {0, 0, MINI_WIDTH, MINI_HEIGHT};

mini_canvas mini_canvas_init(uint16_t *pixels, unsigned words, mini_rect b) {
    if (!pixels || b.x < 0 || b.y < 0 || b.w <= 0 || b.h <= 0 ||
        b.x > MINI_WIDTH - b.w || b.y > MINI_HEIGHT - b.h || (unsigned)(b.w * b.h) > words)
        return (mini_canvas){0};
    return (mini_canvas){pixels, b, b};
}

/* a is already on screen. Widen the two untrusted sums before clipping. */
static mini_rect intersect(mini_rect a, mini_rect b) {
    int x = a.x > b.x ? a.x : b.x, y = a.y > b.y ? a.y : b.y;
    int right = a.x + a.w, bottom = a.y + a.h;
    if (b.w <= 0 || b.h <= 0) return (mini_rect){0};
    if ((int64_t)b.x + b.w < right) right = b.x + b.w;
    if ((int64_t)b.y + b.h < bottom) bottom = b.y + b.h;
    if (right <= x || bottom <= y) return (mini_rect){0};
    return (mini_rect){x, y, right - x, bottom - y};
}

bool mini_clip(mini_canvas *c, mini_rect r) {
    c->clip = intersect(c->clip, r);
    return c->clip.w != 0;
}

void mini_fill(mini_canvas *c, mini_rect r, uint16_t colour) {
    mini_rect a = intersect(c->clip, r);
    for (int y = a.y; y < a.y + a.h; ++y) {
        uint16_t *row = pixel(c, a.x, y);
        for (int i = 0; i < a.w; ++i) row[i] = colour;
    }
}

void mini_outline(mini_canvas *c, mini_rect r, int t, uint16_t colour) {
    if (t <= 0) return;
    mini_rect a = intersect(c->clip, r);
    for (int y = a.y; y < a.y + a.h; ++y)
        for (int x = a.x; x < a.x + a.w; ++x) {
            int i = x - r.x, j = y - r.y;
            if (i < t || j < t || i >= r.w - t || j >= r.h - t)
                *pixel(c, x, y) = colour;
        }
}

void mini_mask(mini_canvas *c, mini_rect r, const uint8_t *bits, unsigned bytes, uint16_t colour) {
    unsigned stride = pitch(r, bytes, 8);
    if (!bits || !stride) return;
    mini_rect a = intersect(c->clip, r);
    for (int y = a.y; y < a.y + a.h; ++y)
        for (int x = a.x; x < a.x + a.w; ++x) {
            unsigned i = x - r.x;
            if (bits[(y - r.y) * stride + i / 8] & (128u >> (i % 8)))
                *pixel(c, x, y) = colour;
        }
}

void mini_mark(mini_changes *s, mini_rect r) {
    mini_rect a = intersect(screen, r);
    if (!a.w) return;
    for (int i = a.y / 8; i <= (a.y + a.h - 1) / 8; ++i) {
        if (!s->right[i] || a.x < s->left[i]) s->left[i] = a.x;
        if (a.x + a.w > s->right[i]) s->right[i] = a.x + a.w;
    }
}

enum mini_result mini_step(mini_changes *s, mini_paint_fn paint, void *view) {
    for (int n = 0; n < 16; ++n) {
        int i = s->next;
        s->next = (i + 1) % 16;
        if (!s->right[i]) continue;
        mini_rect r = {s->left[i], i * 8, s->right[i] - s->left[i], 8};
        s->right[i] = 0;  /* New marks during paint belong to the next pass. */
        mini_canvas c = mini_canvas_init(s->pixels, 8 * MINI_WIDTH, r);
        paint(&c, view);
        if (mini_draw(r.x, r.y, r.w, r.h, s->pixels)) return MINI_SENT;
        mini_mark(s, r);
        return MINI_FAILED;
    }
    return MINI_IDLE;
}
