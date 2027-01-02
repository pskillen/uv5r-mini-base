# SPDX-License-Identifier: MIT
"""Timed scans of the public C API on the host. Times below are ticks."""
import ctypes as c
from pathlib import Path
import random
import subprocess
import tempfile

D, FIRST, NEXT = 5625, 150000, 33750
UP, DOWN, CENTRE, PTT = 1 << 6, 1 << 5, 1 << 2, 3 << 20
WRAP = 1 << 32


class Frame(c.Structure):
    _fields_ = [(name, c.c_uint32) for name in ("held", "pressed", "released", "repeated")]


def scan(s, t, raw, repeat=UP):
    f = lib.mini_input_step(s, raw, t, repeat)
    return f.held, f.pressed, f.released, f.repeated


def check(s, t, raw, held=0, press=0, release=0, pulse=0, repeat=UP):
    got = scan(s, t, raw, repeat)
    expected = held, press, release, pulse
    assert got == expected, (t, hex(raw), got, expected)


def boundaries():
    for start in (10, WRAP - 16, WRAP - D - 16, WRAP - D - FIRST - 16):
        for offset in (-1, 0, 1):
            for key in range(22):
                bit = 1 << key
                s = State()
                check(s, start - 1, 0)
                check(s, start, bit)
                at = start + D + offset
                down = bit if offset >= 0 else 0
                check(s, at, bit, down, down)
                check(s, at + 1, bit, bit, bit ^ down)
                check(s, at + 2, 0, bit)
                check(s, at + 2 + D + offset, 0, bit ^ down, release=down)
                check(s, at + 3 + D + offset, 0, release=bit ^ down)

            s = State()
            check(s, start - 1, 0)
            check(s, start, UP)
            t = start + D
            check(s, t, UP, UP, UP)
            for delay in (FIRST, NEXT):
                t += delay + offset
                check(s, t, UP, UP, pulse=UP if offset >= 0 else 0)
                if offset < 0:
                    t += 1
                    check(s, t, UP, UP, pulse=UP)
            t += 8 * NEXT
            check(s, t, UP, UP, pulse=UP)
            check(s, t, UP, UP)
            check(s, t + NEXT - 1, UP, UP)
            check(s, t + NEXT, UP, UP, pulse=UP)


def transitions():
    s, other = State(), State()
    check(s, 0, 0)
    check(s, 1, UP | DOWN)
    check(s, D, UP)
    check(s, D + 1, UP | DOWN, UP, UP)
    check(other, 0, UP)
    check(other, FIRST, UP)
    check(s, 2 * D + 1, UP | DOWN, UP | DOWN, DOWN)
    check(s, FIRST, UP, UP | DOWN)
    check(s, FIRST + D, UP, UP, release=DOWN)
    check(s, 2 * FIRST, UP, UP)
    check(s, 3 * FIRST, 0, UP)
    check(s, 3 * FIRST + D, 0, release=UP)
    check(s, 4 * FIRST, UP)
    check(s, 5 * FIRST, UP, UP, UP)  # 400 ms between samples
    check(s, 6 * FIRST, UP, UP, pulse=UP)
    check(s, 7 * FIRST, UP, UP, repeat=0)
    check(s, 8 * FIRST, UP, UP)
    check(s, 9 * FIRST, 0, UP)
    check(s, 10 * FIRST, 0, release=UP)
    check(s, 11 * FIRST, UP)
    check(s, 11 * FIRST + D, 0)  # contrary sample wins at the deadline
    check(s, 12 * FIRST, 1 << 31)
    check(s, 13 * FIRST, 1 << 31)


def cancellation():
    for end in (0, DOWN | UP, CENTRE, UP):
        s = State()
        check(s, 0, 0)
        check(s, 1, UP)
        check(s, 1 + D, UP, UP, UP)
        # Confirm a release or a conflicting press exactly when a pulse is due.
        check(s, 1 + FIRST, end, 0 if end == CENTRE else UP, release=UP if end == CENTRE else 0)
        t = 1 + D + FIRST
        check(s, t, end, end, end & ~UP, UP if end == 0 else 0, repeat=0 if end == UP else UP)
        check(s, t + FIRST, end, end)

    s = State()
    check(s, 0, 0)
    check(s, 1, DOWN)
    check(s, 1 + D, DOWN, DOWN, DOWN)
    check(s, 1 + D + FIRST, DOWN, DOWN, repeat=DOWN)  # enabling late cannot arm
    check(s, 2 * FIRST, 0, DOWN)
    check(s, 2 * FIRST + D, 0, release=DOWN)
    check(s, 3 * FIRST, DOWN, repeat=DOWN)
    check(s, 3 * FIRST + D, DOWN, DOWN, DOWN, repeat=DOWN)
    check(s, 4 * FIRST + D, DOWN, DOWN, pulse=DOWN, repeat=DOWN)


def columns():
    for column in range(4):
        direct = 1 << column
        keys = sum(1 << (column + row * 4) for row in range(1, 5))
        for offset in (-1, 0, 1):
            s = State()
            check(s, 0, 0)
            check(s, 1, keys | PTT)
            check(s, D + 1, keys | PTT, keys | PTT, keys | PTT)
            check(s, D + 2, direct | PTT, PTT, release=keys)
            check(s, 2 * D + 2, direct | PTT, direct | PTT, direct)
            check(s, 3 * D, keys | PTT, direct | PTT)
            check(s, 4 * D, keys | PTT, PTT, release=direct)
            t = WRAP - 10
            check(s, t, PTT, PTT)
            check(s, t + D + offset, PTT, PTT)
            check(s, t + 2 * D, keys | PTT, PTT)
            new = keys if offset >= 0 else 0
            check(s, t + 3 * D, keys | PTT, new | PTT, new)


def screens():
    for offset in (-1, 0, 1):
        for kind in ("startup", "held", "settling", "bounce", "raw", "hidden"):
            s = State()
            if kind == "startup":
                check(s, 0, UP)
            else:
                check(s, 0, 0)
                if kind in ("held", "settling", "bounce"):
                    check(s, 1, UP)
                if kind == "held":
                    check(s, D + 1, UP, UP, UP)
                if kind == "bounce":
                    check(s, 2, 0)
                if kind == "hidden":
                    check(s, 1, CENTRE)
                lib.mini_input_reset(s, UP if kind == "raw" else 0, D + 2)
            check(s, D + 3, UP)
            check(s, FIRST, UP)
            t = WRAP - 10
            check(s, t, 0)
            check(s, t + D + offset, 0)
            check(s, t + 2 * D, UP)
            new = UP if offset >= 0 else 0
            check(s, t + 3 * D, UP, new, new)


def compare():
    # Independent switch model. Each observation is True, False or unreadable.
    # Use absolute Python deadlines, including across wraps of the C clock.
    rng = random.Random(702)
    keys = range(22)
    previous = [False] * 22
    due = {}
    held, blocked = set(), set()
    owner = None
    s, now, raw = State(), WRAP - 10000, 0
    for i in range(20000):
        now += rng.choice([0, 1, D - 1, D, D + 1, NEXT, FIRST, rng.randrange(500000)])
        if rng.randrange(3):
            raw ^= 1 << rng.randrange(22)
        repeat = rng.choice([0, UP, (1 << 22) - 1, rng.getrandbits(22)])
        reset = not i or rng.randrange(100) == 0
        if reset:
            lib.mini_input_reset(s, raw, now)
            blocked.update(held, due)
            held.clear()
            owner = None
        old = held.copy()
        for k in keys:
            value = bool(raw & (1 << k))
            if 4 <= k < 20 and raw & (1 << (k % 4)):
                value = None
                held.discard(k)
                blocked.add(k)
            if reset and value:
                blocked.add(k)
            if reset or previous[k] != value:
                previous[k] = value
                if not reset or k in blocked:
                    due[k] = now + D
            elif k in due and now >= due[k]:
                del due[k]
                if value is False:
                    held.discard(k)
                    blocked.discard(k)
                elif value and k not in blocked:
                    held.add(k)
        pressed = held - old
        if pressed:
            owner = next(iter(pressed)) if len(held) == 1 else None
            deadline = now + FIRST
        if owner not in held or not (repeat & (1 << owner)):
            owner = None
        pulse = 0
        if owner is not None and now >= deadline:
            pulse = 1 << owner
            deadline = now + NEXT
        masks = [sum(1 << k for k in group) for group in (held, pressed, old - held)]
        check(s, now, raw, *masks, pulse, repeat)


with tempfile.TemporaryDirectory(dir="build") as directory:
    so = Path(directory) / "input.so"
    subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2", "-fPIC",
                    "-shared", "-Iinclude", "lib/input/input.c", "-x", "c", "-", "-o", so],
                   input='#include "mini/input.h"\nint state_size(void) { return sizeof(mini_input); }',
                   text=True, check=True)
    lib = c.CDLL(str(so))
    State = c.c_char * lib.state_size()
    lib.mini_input_step.argtypes = [c.c_void_p] + [c.c_uint32] * 3
    lib.mini_input_step.restype = Frame
    lib.mini_input_reset.argtypes = [c.c_void_p] + [c.c_uint32] * 2
    lib.mini_input_reset.restype = None
    boundaries()
    transitions()
    cancellation()
    columns()
    screens()
    compare()
    print(f"PASS input timing, rollover, columns, screens and 20000 model scans ({c.sizeof(State)} B state)")
