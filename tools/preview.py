# SPDX-License-Identifier: MIT
"""Capture the checked program at offsets from the first backlight edge."""
from pathlib import Path
import re
import sys

from PIL import Image
from model import boot, spi_clock, until
from uv5rmini_emu.mini import KEYS

PTT = {"PTT-A": 4, "PTT-B": 12}
MS = 48_000
OUT = Path("build/preview")


def steps(path):
    if not path:
        return [(100, "picture", "screen")]
    events, held, names = [], set(), set()
    lines = Path(path).read_text().splitlines()
    for number, line in enumerate(lines, 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        where = f"{path} line {number}: "
        # A literal # in the third field is itself a key.
        fields = line.split(maxsplit=3)
        if len(fields) < 3 or (len(fields) == 4 and not fields[3].startswith("#")):
            sys.exit(where + "expected milliseconds, action and name")
        time, action, name = fields[:3]
        if not re.fullmatch("[0-9]+", time):
            sys.exit(where + "expected non-negative whole milliseconds")
        ms = int(time)
        if events and ms < events[-1][0]:
            sys.exit(where + "time goes backwards")
        if action == "picture":
            if not re.fullmatch("[A-Za-z0-9_-]+", name):
                sys.exit(where + f"invalid picture name {name}")
            pair = {name, name + "-4x"}
            if names & pair:
                sys.exit(where + f"repeated picture name {name}")
            names.update(pair)
        elif action in ("press", "release"):
            if name not in KEYS and name not in PTT:
                sys.exit(where + f"unknown key {name}")
            if action == "press":
                if name in held:
                    sys.exit(where + f"{name} already down")
                held.add(name)
            else:
                if name not in held:
                    sys.exit(where + f"{name} is not down")
                held.remove(name)
        else:
            sys.exit(where + f"unknown action {action}")
        events.append((ms, action, name))
    if not names:
        sys.exit(f"{path} line {len(lines) + 1}: end of file without a picture")
    return events


def capture(events):
    h = boot(Path("build/app.bin").read_bytes())
    spi_clock.enable_spi1(h, ticks_hz=48_000_000, source_hz=48_000_000)
    for line in Path("build/app.map").read_text().splitlines():
        if line.endswith((" mini_update", " run_update")):
            h.add_breakpoint(int(line.split()[0], 16))

    # End the batch just after the GPIO write, even for a picture at 0 ms.
    def stop_after_write():
        h.core.set_limit(h.core.steps + 1)

    waiting = True
    h.gpio.watch(0x17, lambda on: waiting and on and stop_after_write())
    h.gpio.watch(0x1a, lambda held: not held and stop_after_write())

    def check():
        if h.pc in h.breakpoints:
            sys.exit("program entered recovery")
        if not h.gpio.level(0x1a):
            sys.exit("program switched off")

    limit = 2000 * MS
    try:
        until(h, lambda: h.gpio.level(0x17) or h.now >= limit, limit, limit)
    except RuntimeError as error:
        check()
        sys.exit(f"program crashed: {error}")
    check()
    if not h.gpio.level(0x17) or h.now > limit:
        sys.exit("backlight did not turn on within 2 s")
    waiting = False
    h.core.set_limit(0)
    origin = h.now
    pictures = {}
    for ms, action, name in events:
        deadline = origin + ms * MS
        if deadline > h.now:
            _, why = h.run(deadline - h.now, until=deadline)
            check()
            if why not in ("steps", "time"):
                sys.exit(f"program crashed at {h.pc:#x}: {why} {h.error}")
        if action == "picture":
            pictures[name] = h.lcd.frame.copy()
        elif name in KEYS:
            h.keypad.set(name, action == "press")
        elif action == "press":
            h.gpio.inputs[PTT[name]] = 0
        else:
            h.gpio.inputs.pop(PTT[name])
    return pictures


def rgb(value):
    r, g, b = value >> 11, (value >> 5) & 63, value & 31
    return r << 3 | r >> 2, g << 2 | g >> 4, b << 3 | b >> 2


if __name__ == "__main__":
    try:
        pictures = capture(steps(sys.argv[1] if len(sys.argv) > 1 else ""))
        OUT.mkdir(exist_ok=True)
        for name, frame in pictures.items():
            image = Image.new("RGB", (128, 128))
            image.putdata(list(map(rgb, frame)))
            image.save(OUT / f"{name}.png")
            image.resize((512, 512), Image.Resampling.NEAREST).save(OUT / f"{name}-4x.png")
            print(OUT / f"{name}.png", OUT / f"{name}-4x.png")
    except (OSError, ValueError) as error:
        sys.exit(f"preview: {error}")
