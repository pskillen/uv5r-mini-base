/* SPDX-License-Identifier: MIT */
/* Host driver for drawing.py. The fake panel checks every window. */
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "mini/font.h"
#include "mini/sprites.h"

enum { guard = 0xa55a };
static uint16_t view[128][128], panel[128][128];
static bool pending[16][128], fail, during;
static struct { uint16_t before; mini_changes state; uint16_t after; } changes;
static mini_rect expected;
static unsigned sends, paints;

static void change(mini_rect r, uint16_t colour) {
    mini_mark(&changes.state, r);
    for (int y = 0; y < 128; ++y) {
        if (y < r.y || y >= (int64_t)r.y + r.h) continue;
        for (int x = 0; x < 128; ++x)
            if (x >= r.x && x < (int64_t)r.x + r.w) {
                view[y][x] = colour;
                pending[y / 8][x] = true;
            }
    }
}

static void paint(mini_canvas *c, void *context) {
    assert(context == view && ++paints == 1);
    mini_rect r = c->bounds;
    assert(r.x == expected.x && r.y == expected.y && r.w == expected.w && r.h == 8);
    for (int y = 0; y < 8; ++y)
        memcpy(c->pixels + y*r.w, &view[y+r.y][r.x], r.w * sizeof(uint16_t));
    if (during) change((mini_rect){0, r.y, 3, 1}, rand());
}

bool mini_draw(unsigned x, unsigned y, unsigned w, unsigned h, const uint16_t *pixels) {
    assert(++sends == 1 && paints == 1);
    assert((int)x == expected.x && (int)y == expected.y && (int)w == expected.w && h == 8);
    for (unsigned j = 0; j < (fail ? 3 : h); ++j)
        memcpy(&panel[y+j][x], pixels + j*w, w * sizeof(uint16_t));
    return !fail;
}

static bool step(bool broken, bool again) {
    static int next;
    fail = broken;
    during = again;
    sends = paints = 0;
    expected = (mini_rect){0};
    for (int n = 0; n < 16 && !expected.w; ++n) {
        int strip = (next + n) % 16;
        for (int x = 0; x < 128; ++x)
            if (pending[strip][x]) {
                if (!expected.w) expected = (mini_rect){x, strip*8, 1, 8};
                expected.w = x + 1 - expected.x;
                if (!fail) pending[strip][x] = false;
            }
        if (expected.w) next = (strip + 1) % 16;
    }
    changes.before = changes.after = guard;
    for (int i = 0; i < 1024; ++i) changes.state.pixels[i] = guard;
    enum mini_result result = mini_step(&changes.state, paint, view);
    assert(changes.before == guard && changes.after == guard);
    for (int i = 8*expected.w; i < 1024; ++i) assert(changes.state.pixels[i] == guard);
    if (!expected.w) {
        assert(result == MINI_IDLE && !paints && !sends);
        assert(!memcmp(view, panel, sizeof view));
        return false;
    }
    assert(result == (fail ? MINI_FAILED : MINI_SENT) && paints == 1 && sends == 1);
    return true;
}

static void tracking(void) {
    change((mini_rect){1, 1, INT32_MAX, INT32_MAX}, 1);
    for (int n = 0; n < 48; ++n) {
        change((mini_rect){127, 0, 1, 1}, n);
        step(n % 5 == 0, true);
    }
    for (int pass = 0; pass < 100; ++pass) {
        for (int i = 0; i < 40; ++i) {
            change((mini_rect){rand()%200-40, rand()%200-40, rand()%90-4, rand()%60-4}, rand());
            if (rand() % 3) step(rand()%7 == 0, rand()%5 == 0);
        }
        for (int n = 0; step(false, false); ++n) assert(n < 16);
        assert(!step(false, false));
    }
}

static int number(void) {
    int32_t value;
    assert(fread(&value, sizeof value, 1, stdin) == 1);
    return value;
}

static mini_rect rect(void) {
    mini_rect r;
    r.x = number();
    r.y = number();
    r.w = number();
    r.h = number();
    return r;
}

int main(void) {
    uint16_t palette[16];
    for (int i = 0; i < 16; ++i) palette[i] = 0x3000 + i;
    tracking();
    for (int count = number(); count; --count) {
        mini_rect b = rect();
        int words = number();
        uint16_t *buf = malloc((words + 2) * sizeof *buf);
        assert(buf);
        for (int i = 0; i < words+2; ++i) buf[i] = guard;
        mini_canvas c = mini_canvas_init(buf+1, words, b);
        for (int n = number(); n; --n) {
            int op = number();
            mini_rect r = rect();
            int arg = number();
            int size = number();
            uint8_t data[4096];
            assert(size >= 0 && size < (int)sizeof data);
            assert(fread(data, 1, size, stdin) == (unsigned)size);
            data[size] = 0;
            switch (op) {
            case 0: mini_clip(&c, r); break;
            case 1: mini_fill(&c, r, arg); break;
            case 2: mini_outline(&c, r, arg, 0x1111); break;
            case 3: mini_mask(&c, r, data, size, 0x2222); break;
            case 4: mini_sprite(&c, r, data, size, palette); break;
            case 5:
                assert(mini_width(&mini_poster, (char *)data, arg) == r.w);
                mini_text(&c, r.x, r.y, &mini_poster, (char *)data, arg, 0x4444);
                break;
            case 6: {
                mini_font wide = {'?', '?', 11, 4, data};
                assert(mini_width(&wide, "x", arg) == 32 * arg);
                mini_text(&c, r.x, r.y, &wide, "x", arg, 0x4444);
                break;
            }
            default: abort();
            }
            assert(buf[0] == guard && buf[words+1] == guard);
        }
        assert(fwrite(buf+1, sizeof *buf, words, stdout) == (unsigned)words);
        free(buf);
    }
}
