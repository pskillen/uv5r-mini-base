/* SPDX-License-Identifier: MIT */
#include "mini/input.h"

enum { MS = MINI_HZ / 1000 };
_Static_assert(KEY_COUNT < 32, "key masks must fit in a word");

/* Each low bit grounds the same column in all four following nibbles. */
static uint32_t hidden(uint32_t raw) {
    return (raw & 15u) * 0x11110u;
}

static uint32_t sample(uint32_t raw) {
    /* Count hidden keys as down for release qualification only. */
    return (raw & ((1u << KEY_COUNT) - 1)) | hidden(raw);
}

void mini_input_reset(mini_input *s, uint32_t raw, uint32_t now) {
    s->blocked |= s->held | s->settling | sample(raw);
    s->candidate = sample(raw);
    s->settling = s->blocked;
    s->held = s->repeating = 0;
    for (unsigned k = 0; k < KEY_COUNT; ++k)
        s->since[k] = now;
    s->started = true;
}

mini_key_frame mini_input_step(mini_input *s, uint32_t raw, uint32_t now, uint32_t repeat) {
    if (!s->started)
        mini_input_reset(s, raw, now);

    uint32_t old = s->held, next = sample(raw);
    s->blocked |= hidden(raw);
    s->held &= ~s->blocked;
    s->settling |= next ^ s->candidate;
    for (unsigned k = 0; k < KEY_COUNT; ++k) {
        uint32_t bit = 1u << k;
        if (!(s->settling & bit)) continue;
        if ((next ^ s->candidate) & bit) {
            s->since[k] = now;
        } else if (now - s->since[k] >= 15 * MS) {
            s->settling &= ~bit;
            if (!(next & bit)) {
                s->blocked &= ~bit;
                s->held &= ~bit;
            } else if (!(s->blocked & bit)) {
                s->held |= bit;
            }
        }
    }
    s->candidate = next;
    mini_key_frame frame = {
        .held = s->held, .pressed = s->held & ~old, .released = old & ~s->held
    };

    /* Only a fresh, unambiguous press can start a repeat sequence. */
    if (frame.pressed) {
        s->repeating = (s->held & (s->held - 1)) ? 0 : frame.pressed;
        s->last = now;
        s->delay = 400 * MS;
    }
    s->repeating &= repeat & s->held;
    if (s->repeating && now - s->last >= s->delay) {
        frame.repeated = s->repeating;
        s->last = now;
        s->delay = 90 * MS;
    }
    return frame;
}
