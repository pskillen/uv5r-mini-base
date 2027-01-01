# Startup and memory

The factory first stage stays in place. It maps the directory at 0x1E00000 and jumps to
0x1E00100. Our entry ignores the loader arguments, masks both interrupt gates and sets SP and SSP
to 0x2BD00. The base clears the old RAM hand-off, snapshots the incoming clocks, clears scratch,
copies the RAM driver, starts Timers 0 and 2,
reads the P33 watchdog state, configures the watchdog, stops inherited UART1 and SPI1 activity
and drives the idle levels.
It asserts PB10, pulls up PB11 and keeps PB6–9 low. PA3 and PB5 deselect the external NOR and
LCD. PC7 stays high. PC1 selects the RF chip only for two writes to register 0, first 0x8000
then zero, to reset any state left over from a warm start. There is no transmit or audio setup.
The base masks only R0 (LED) and R1 (LCD D/C) in 0x8099 and 0x809A.
It selects P33 bank 1 throughout each port R frame, waits for busy to clear
after each byte and clears both select bits on completion or timeout. Watchdog,
reset and the install setting at 0x32 use bank 0.

After a short settling delay it samples PA4 and PC2 with the rows released. Both low take the
update path before program data is copied or cleared. Otherwise the fixed launch address leads
to the program's data copy, BSS clear and `program()`. Returning or calling `mini_fault()` starts
recovery on a fresh stack. A CPU trap may need a power cycle. No program code runs on a chord boot.

All end addresses here are exclusive.

| Address range | Use |
|---|---|
| Flash 0x0000–0x4000 | Factory system area, unchanged |
| 0x4000–0x4100 | App directory, only its first two entries' CRC pairs may change |
| 0x4100–0x7100 | Fixed 12 KiB prefix, including the RAM driver's load image |
| 0x7100–0x7BBC8 | Launch code, program-only LCD APIs and key names, program, constants and initial data |
| 0x7BBC8–0x7C000 | Original start of tone resources, preserved in the last rewritten sector |
| 0x7C000–0x94000 | Other resources and protected sector, including 0x93FE0–0x94000 |
| 0x94000–0xFE000 | VM. See [update](update.md) for the much smaller write limits |
| 0xFE000–0x100000 | BTIF and final sector, unchanged |
| RAM 0–0x100 | Reserved |
| 0x100–0x1000 | Flash driver, executes through the 0x02000000 alias |
| 0x1000–0x6000 | Base state, UART buffers and loader staging |
| 0x6000–0x29D00 | Program globals and static buffers. Recovery reuses 0x6000–0xE000 for a VM bank, 0xE000–0x17A00 for the update artwork and 0x18000–0x19DF8 for the receive streams after abandoning the program |
| 0x29D00–0x2BD00 | 8 KiB descending stack |
| 0x2BD00–0x30000 | Reserved for ROM, vectors, MMU and boot state, including the 112 bytes at 0x2FF88 |

The linker leaves at least 1 KiB free in the prefix and checks the driver, scratch, stack
reservation and slot boundaries. Only the program object may supply initialised data.
With the pinned toolchain `plain` uses 10,608 bytes of the 12,288 and `mm9pdy`
11,176. The branded demo can grow by 88 bytes before the linker refuses. The branded
trial, at 11,212, can grow by 52.
The recovery path runs before the launch code copies it. The ROM exit can reuse the artwork
memory for its stacks after the last draw. There is no memory isolation. A program with arbitrary MMIO access can damage the device. Recovery assumes an
intact prefix and factory boot path. Stack use beyond the reservation is not caught in hardware.

## The shared clock

The base keeps the inherited bus clock. Timers 0 and 2 divide the first stage's inferred 48 MHz
by 128 or the stock 24 MHz bus by 64. See the [trial contract](trial.md#caller-contract).
Both counters target 375 kHz. The clock and its checks run from the RAM
driver so that SPI0 timeouts still work without XIP. The accumulated count,
companion phase, trust flag and active timer live in base scratch. Boot and
`restart_board` clear scratch and recopy the driver before taking time.
Recovery stops any previous Timer 1 fallback and starts a new epoch.
Program BSS is never needed for the clock.

The fine timer supplies the low 16 bits even on a wider part. The base
always accumulates their unsigned change L. Without another observation
the elapsed time could be L plus any number of whole 65,536-count wraps.
**Timer 0 starts untrusted.** It cannot contribute a wrap until it passes
a short test at startup or when switching to Timer 1. The test loads
64,384 into its counter, checks the high reading and watches for a
crossing at 64,512. After 256 fine ticks (about 0.68 ms), Timer 0 should
read about 128. The check allows three ticks for sample skew and an
inclusive terminal count. It gives up after 12,288 passes even if the
fine timer is stopped.

Each missed fine wrap adds 1,024 to Timer 0's phase modulo 64,512.
The base subtracts the predicted phase and accepts only a residual
within 128 counts of a multiple of 1,024. It retains accumulated drift
between reads, resynchronising at the companion boundary to tolerate
PRD+1. An out-of-range reading or excessive drift revokes trust. Before
adding **any** inferred wraps the base repeats the crossing and rate
test. This catches a persistent fault even if its first sample looks
like an exact multiple. The next read includes time spent on the check.
No interrupt or overflow flag history is required.

With a working companion the nominal phases repeat after 4,128,768 ticks
(11.010048 s). Sample at least every **10 s**. A terminal count included
on Timer 0 changes the residual by at most 59 ticks over that interval.
The fine counter must wrap naturally at 65,536 or a multiple of it.
These checks cannot distinguish a transient that mimics a valid phase
then disappears before the test, or measure time while both clocks stop.
The test is good to three ticks in 256. A companion within about 1.6% of
the right rate can pass it, and one running fast can then add false wraps
across long gaps. A companion that stops once for more than about 2.4 ms
and carries on can add up to 10.8 s to the next read while still trusted.
Neither has been seen on a radio.

An ignored PRD, a stuck counter, an incorrect divider or a later failure
can disable extension until the next clock setup. The base keeps running
and adds only L. Its closely polled deadlines, consent hold and power
debounce still work. A program that goes a full fine period between
samples loses whole wraps, even on a wider counter. **Poll at least
every 100 ms** for margin when trust is unknown or can be lost. This
is independent of the watchdog limit. See the [trial checks](trial.md)
and [program contract](program.md).

## Watchdog and power

The base disables the watchdog through P33 0x80, writes zero then 0x0C, enables bit 4 and feeds with bit 6.
A P33 timeout sets a sticky fault for this entry. Each setup operation and each feed
is attempted independently. A fault during startup takes recovery even without the
chord. The listener keeps trying feeds. A real watchdog may still reset the CPU
if the physical link fails. A panel failure can disable drawing independently.

A short settle checks Timer 2 before P33 setup. Sixteen successive equal
low words at watchdog service trigger the same check. It waits for two
ticks over at most 2,048 tight polls. A running counter sampled at exact
wrap intervals passes. A stopped one selects Timer 1 at crystal /64 and
sets the sticky fault. The fallback keeps the accumulated count, reloads
the fine origin and qualifies Timer 0 again on the new divider. Time
while stopped cannot be recovered. Long delays feed the watchdog inside
a single millisecond wait. Reserve all three timers. The ROM exit stops
all three before the jump.

After PB11 stays high for 50 ms,
the base turns off the light, waits 100 ms, drops PB10 and requests a P33 reset after another
500 ms if still powered. Recovery defers switch handling during [staging](update.md#hand-off) and keeps
the hold asserted until shutdown. See the
[source ledger](SOURCES.md) for the inferred pin roles and clock evidence.
