# Writing one program

Define `void program(void)` in exactly one C file. List the files in link
order. Relative and absolute paths work, including files outside this tree.
Use only ASCII letters, digits and `. _ - + /` in program and library paths,
with no spaces or names starting with `-`. Two folders can each contain a `main.c`.

```sh
make PROGRAM=../my_program.c
make sizes PROGRAM="main.c view/main.c"
make modules
```

`make modules` lists optional libraries and their dependencies. To add
a library named `meter`, put its public header in `include/mini/meter.h`
and add these lines to [mk/modules.mk](../mk/modules.mk).

```make
available_modules += meter
meter_sources := lib/meter/meter.c
meter_help := Draw the signal meter
```

Build with `make sizes PROGRAM="main.c view/main.c" MODULES=meter`.
Separate multiple names with spaces. If `meter` needs another library,
set `meter_requires` to its name. Make links each selected library once,
in catalogue order. Omit a library to drop its code and data. No clean
is needed. Pass the same options each time you run Make.

`make sizes` shows flash and static RAM in bytes. Initialised data counts
in both. The totals include the base's program helpers and alignment
padding. Free RAM excludes the stack. Every build checks the theme's
[recovery prefix](update.md#recovery-prefix) before publishing `build/app.bin`.
A failed program build removes the old binary.

Run `make test-public` and `make test` with the default demo and no modules.
The latter needs the [private scripts](update.md#private-inputs).

## Preview the screen

With [both emulators](../README.md#build-and-test) installed, run `make preview`
for the demo or pass the same `PROGRAM`, `MODULES` and `THEME` as for a build.
Open `build/preview/screen.png` (128×128) or `screen-4x.png` (512×512).
The emulator takes the picture 100 ms after the backlight first comes on.
Each run removes the previous preview PNGs.

To take several pictures, save these steps as `my_keys.txt` and run
`make preview KEYS=my_keys.txt`.

```text
# Times are whole milliseconds from the first light.
100 press UP
150 picture held
180 release UP
400 picture menu
```

This writes `held.png` and `menu.png` with their 4× copies. Use unique names
made of ASCII letters, digits, `-` and `_`. Keep times in order. Steps at the
same time run in file order, with no drawing between them. Leave time for a
redraw. Hold several keys by pressing each before releasing any.
Use `SK1`, `A/B`, `SK2`, `V/M`, `EXIT`, `DOWN`, `UP`, `MENU`, `#`, `*`, `0`–`9`,
`PTT-A` or `PTT-B`. Blank lines and `#` comments are fine. In `press #` the
hash is the key.

The preview stops without pictures if the program crashes, enters recovery,
switches off or leaves the backlight off for the first two seconds.

## Key events

Save this as `dots.c` and use the `my_keys.txt` script above with
`make preview PROGRAM=dots.c MODULES=input KEYS=my_keys.txt`.
Each UP press or repeat draws a dot. After 128 dots the colour switches
between white and black.

```c
#include "mini/input.h"

void program(void) {
    static mini_input input;
    uint16_t colour = 0xffff;
    unsigned x = 0;
    uint32_t up = 1u << UP;
    MINI_ASSERT(mini_lcd());
    mini_light(true);
    for (;;) {
        uint32_t raw = mini_keys();
        mini_key_frame keys = mini_input_step(&input, raw, mini_ticks(), up);
        if ((keys.pressed | keys.repeated) & up) {
            MINI_ASSERT(mini_draw(x, 64, 1, 1, &colour));
            x = (x + 1) % MINI_WIDTH;
            if (!x) colour ^= 0xffff;
        }
        mini_delay(2);
    }
}
```

Zero-initialise one `mini_input` and keep it across calls. Each frame uses
one bit per `enum mini_key`. `held` is the current debounced mask. `pressed`,
`released` and `repeated` last one call. Two matching samples at least 15 ms
apart with no change between them confirm a press or release independently
for each key. A slow loop can miss a tap entirely or see it only once.
With regular 20 ms scans even a tap just under 40 ms can be missed.
Pass the unsigned `mini_ticks()` value directly, including across rollover.

The last argument enables repeat for a lone fresh press. The first pulse
comes 400 ms after confirmation, then 90 ms after each pulse, at most one
per call. Release, another press or losing eligibility cancels repeat until
a fresh press. Pass zero to disable it.

On a screen change, read `raw = mini_keys()` and call
`mini_input_reset(&input, raw, mini_ticks())`. Down or settling keys need a
clean release and fresh press, as do keys down at startup. A direct key
immediately releases any held matrix keys in its column. Each stays
blocked until it has been seen up for 15 ms with the column readable.
PTT inputs are independent.

## Drawing in steps

Save this as `tokens.c` and run
`make preview PROGRAM=tokens.c MODULES="input font sprites" KEYS=my_keys.txt`.
UP adds a token and DOWN takes one away, wrapping at 00 and 99. The first
picture needs the whole screen. After that only the two digits change.

```c
#include "mini/input.h"
#include "mini/font.h"
#include "mini/sprites.h"

static const mini_rect digits = {62, 56, 26, 14};

static void paint(mini_canvas *c, void *view) {
    static const uint16_t palette[16] = {0, 0xfe80, 0xffff, 0x0000};
    static const uint8_t token[] = {
        0x00,0x01,0x11,0x11,0x00,0x00,
        0x00,0x12,0x21,0x11,0x10,0x00,
        0x01,0x21,0x11,0x11,0x11,0x00,
        0x12,0x11,0x13,0x11,0x11,0x10,
        0x12,0x11,0x13,0x11,0x11,0x10,
        0x11,0x11,0x13,0x11,0x11,0x10,
        0x11,0x11,0x13,0x11,0x11,0x10,
        0x11,0x11,0x13,0x11,0x11,0x10,
        0x01,0x11,0x11,0x11,0x11,0x00,
        0x00,0x11,0x11,0x11,0x10,0x00,
        0x00,0x01,0x11,0x11,0x00,0x00
    };
    int n = *(int *)view;
    char number[] = {'0' + n / 10, '0' + n % 10, 0};
    int title = (128 - mini_width(&mini_poster, "Tokens", 2)) / 2;
    mini_fill(c, c->bounds, 0x0253);
    mini_text(c, title, 18, &mini_poster, "Tokens", 2, 0xfe80);
    mini_outline(c, (mini_rect){24, 44, 80, 38}, 2, 0xffff);
    mini_sprite(c, (mini_rect){40, 57, 11, 11}, token, sizeof token, palette);
    mini_text(c, digits.x, digits.y, &mini_poster, number, 2, 0xffff);
    mini_text(c, 30, 99, &mini_poster, "UP +   DOWN -", 1, 0xffff);
}

void program(void) {
    static mini_changes changes;
    static mini_input input;
    int count = 0;
    uint32_t up = 1u << UP, down = 1u << DOWN;
    MINI_ASSERT(mini_lcd());
    mini_mark(&changes, (mini_rect){0, 0, 128, 128});
    bool lit = false;
    for (;;) {
        mini_poll();
        uint32_t raw = mini_keys();
        mini_key_frame keys = mini_input_step(&input, raw, mini_ticks(), up | down);
        uint32_t move = (keys.pressed | keys.repeated) & (up | down);
        if (move == up || move == down) {
            count = (count + (move == up ? 1 : 99)) % 100;
            mini_mark(&changes, digits);
        }
        enum mini_result result = mini_step(&changes, paint, &count);
        MINI_ASSERT(result != MINI_FAILED);
        if (!lit && result == MINI_IDLE) {
            mini_light(true);
            lit = true;
        }
    }
}
```

Zero-initialise `mini_changes` once. It includes 2 KiB of scratch pixels.
`mini_mark` expands the pending span of each affected eight-row strip.
Mark both old and new bounds when moving something. Each `mini_step` takes
one pending strip in turn and returns `MINI_SENT`, `MINI_IDLE` when none
remain, or `MINI_FAILED` with the span still pending. Paint every pixel
from the current state, including the background. Keep paint short and
leave the LCD and further steps to the loop. New marks survive painting.

Use screen coordinates and native RGB565 words. For your own packed buffer
use `mini_canvas_init(pixels, word_count, bounds)`. Rectangles give x, y,
width and height. Invalid storage or off-screen bounds give an empty canvas.
Drawing clips to it. To narrow the clip temporarily, copy the canvas by
value and call `mini_clip` on the copy. Outlines sit inside the rectangle.
Masks (one bit) and sprites (four bits) start each row on a new byte, high
bits first. Zero leaves the background intact. Short pictures draw nothing.

`font` brings in `text` and `draw`. Poster covers printable ASCII with
capitals for lowercase, ▲ for `^` and ▼ for `~`. Other bytes draw as `?`.
`mini_width` counts pixels including gaps between letters, capped at
`INT_MAX`. Subtract it from the right edge for right alignment. Scale 2
smooths corners as it draws. Other scales besides 1 and 2 give zero width
and draw nothing. See [the font format](../include/mini/text.h).

## Writing the code

There is no OS, allocator, C library or background polling. The small memory
helpers cover compiler-generated copies and clears. Calls to `memcmp` and
`memmove` fail to link. So does 64-bit division that needs a runtime helper.
Use ordinary functions and data.
Do not use constructors or custom sections. The linker rejects constructor
tables and sections the script does not list. The base reserves `.entry`, `.handoff`,
`.launch`, `.program_text` and `.program_names`. Only the full-slot test uses
`.fill`. If linking from a parent project, name each program and library
object `*.program.o` so the linker can keep it out of the recovery prefix.
Check `build/app.map` for placement.

The program starts after the fixed [recovery prefix](startup.md#startup-and-memory).
The `mm9pdy` base has only **88 bytes** left before the linker's 1 KiB reserve.
Base functions used only by the program, such as `mini_name`, can use
`.program_text` to sit outside the prefix. Keep everything needed for startup
and recovery in the prefix, including any constants those paths use.
Ordinary program code already goes after the prefix.

```c
#include "mini.h"

void program(void) {
    static uint16_t row[128];
    MINI_ASSERT(mini_lcd());
    mini_light(true);
    for (;;) {
        uint32_t keys = mini_keys();
        if (keys & (1u << MENU)) mini_update();
        for (unsigned i = 0; i < 128; ++i)
            row[i] = keys ? 0xf800 : 0x07e0;
        MINI_ASSERT(mini_draw(0, 60, 128, 1, row));
        mini_delay(20);
    }
}
```

- `mini_rows(y,count,fill,context)` opens a single full-width RGB565 window.
  The callback `void fill(unsigned y, uint16_t *pixels, void *context)` receives
  each absolute row once, top to bottom. Fill all 128 words before returning.
  The buffer lives on the stack. Keep the callback short and leave the LCD alone
  until the call returns. The driver polls between rows. On SPI1 timeout it
  reopens the remaining window on GPIO and replays the buffered row. An empty or
  out-of-range span, missing callback or failed D/C transaction returns false.
  See `demo/main.c` for a full-screen example. Streaming lives in program space.
- `mini_draw(x,y,w,h,pixels)` takes w × h contiguous RGB565 words, left to right, top to bottom.
  Empty and out-of-bounds rectangles fail. It sends the high byte first. A bounded SPI1 timeout
  selects software clocking and replays the entire window. `mini_lcd()` resets PB4, configures
  the panel, clears it and leaves PB7 low. Use `mini_light(true)` after drawing the first picture.
  SPI1 uses the PB0–2 group, CON 0xB9 and BAUD 5. The software path assumes PB0 clock and PB1 data.
- `mini_keys()` returns a bit mask, including both PTT inputs. `mini_name(k)` takes a bit index.
  The side key marked `=` is SK1 in the emulator, and CENTRE is SK2. Inputs are raw.
  A direct key grounds its column, masking matrix keys on that column.
  For debouncing, use [key events](#key-events).
- `mini_ticks()` returns a 375 kHz unsigned count modulo 2³². Subtract unsigned
  samples for elapsed time over intervals shorter than 2³² ticks. Leave Timers
  0, 1 and 2 to the base. The [paired clock](startup.md#the-shared-clock)
  permits gaps up to **10 seconds** (`MINI_MAX_GAP_TICKS`, 3,750,000 ticks)
  when Timer 0 passes its checks. A failed or unproven companion disables
  whole-wrap counting. Then only the change modulo 65,536 is accumulated.
  One second without a sample advances time by roughly 47,320 ticks in
  that state. To tolerate a failure, sample at least every **100 ms**
  during simulation, drawing and long callbacks. Keep interrupts off
  and use one execution context.
  `mini_delay(ms)` polls during delays. Call `mini_poll()` frequently in long
  computations. It samples the clock and services the watchdog and switch.
  The watchdog may require much shorter gaps. Its actual timeout is unknown.
  `mini_off()` returns the raw switch state.
  The switch is handled in `mini_poll()`, which `mini_delay()` and the larger
  drawing calls also make. A program that only feeds with `mini_watchdog()`, and
  neither delays nor draws, cannot be switched off without pulling the battery.
- `mini_update()`, `mini_fault()` and a failed `MINI_ASSERT` abandon the program. Any writable state
  needed after power loss must be handled outside this base. There is no settings, RF or audio API.

Keep interrupts off. Leave the loader, flash control, reserved RAM and unrelated pins alone.
