# Writing one program

Implement `void program(void)` in one C translation unit. Build with
`make PROGRAM=path/to/my_program.c`. Use the default demo for `make test-public` and for
`make test`, which needs the [private scripts](update.md#private-inputs). There is no OS,
allocator, C library or background polling. The small memory helpers cover compiler-generated copies
and clears. Calls to `memcmp` and `memmove` fail to link. So does 64-bit
division that needs a runtime helper. Use ordinary functions and data.
Do not use constructors or custom sections. The linker rejects constructor
tables and sections the script does not list. The base reserves `.entry` and
`.handoff` for recovery. If linking from a parent project, name each program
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
  A direct key grounds its column, masking matrix keys on that column. Debounce in the program.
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
