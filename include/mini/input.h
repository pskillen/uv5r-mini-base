/* SPDX-License-Identifier: MIT */
#ifndef MINI_INPUT_H
#define MINI_INPUT_H
#include "mini.h"

typedef struct {
    uint32_t held, pressed, released, repeated;
} mini_key_frame;

/* Start with {0}. Keep one instance across calls, including screen changes. */
typedef struct {
    uint32_t held, candidate, settling, blocked, since[KEY_COUNT];
    uint32_t repeating, last, delay;
    bool started;
} mini_input;

/* Pass mini_keys(), then mini_ticks(), and a mask of keys allowed to repeat. */
mini_key_frame mini_input_step(mini_input *s, uint32_t raw, uint32_t now, uint32_t repeat);
/* Discard pending actions and require a clean release on the new screen. */
void mini_input_reset(mini_input *s, uint32_t raw, uint32_t now);
#endif
