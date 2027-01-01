# Chain-load diagnostics

Use the raw trial to check a caller-controlled slot while a separate recovery
route remains available. See [what one test radio showed](#observed-on-a-radio).
These example addresses belong to the emulator. Check the available space in
the installed image before choosing a slot.

```sh
make trial TRIAL_BASE=0x1e40100 TRIAL_SIZE=0x10000
```

The outputs are `build/trial.elf`, `build/trial.map` and `build/trial.bin`. The trial uses
the same startup and recovery sources as the demo. Its board and update objects are
compiled separately to record a P33 failure and call the trial's fault reporter.
The factory build omits both additions. Never pass this relocated binary to the
factory-slot packer.

## Caller contract

- Supply the aligned **XIP execution address** as `TRIAL_BASE` and capacity in bytes as
  `TRIAL_SIZE`. The slot must fit inside [0x1E00100, 0x1E77BC8) and contain the fixed 12 KiB
  prefix plus the program. Store the binary with the caller's normal SFC scrambling
  at the final physical offset, so the XIP mapping presents the exact linked bytes.
  Plain storage beneath a scrambled mapping cannot execute. Enter at byte zero of the XIP view.
  No arguments, caller stack or return address are needed. The trial takes over and never returns.
- `TRIAL_ENTRY=chord` (default) checks PTT-A plus equals before diagnostics.
  `TRIAL_ENTRY=direct` leaves that combination to the caller and checks MENU instead.
  The caller must pass the chosen keys through on a fresh entry. Both routes bypass the
  diagnostic loop, panel and SPI0 probe. MENU also works from the running diagnostics.
  The full update checks the original NRF V0.27 directory
  at 0x1E00000 and matching flash layout. It can replace the caller and its entire app slot.
  Preserve an independent recovery mechanism outside that area.
- **Launch before stock's `main`.** The caller must
  allow execution from the trial slot and the RAM alias, core and DMA writes
  throughout the RAM ranges below, and both the trial and exit stacks. Check the
  debug PC window at 0x101070/74, core RAM write protection at 0x101050/54,
  peripheral RAM write protection at 0x101058/5C and system stack limits at
  0x10F0D8/DC. Entry only reads these registers. The V0.27 protection
  sequence runs later, during [installation](update.md#hand-off). Restrictive settings may cause a fault before any
  diagnostic can appear. Stock clock support alone cannot establish safe entry.
- Keep valid, coherent XIP and executable RAM aliases, accessible MMIO and the factory ROM ABI.
  Provide stable power, ordinary SFC dual read and one of the two traced clock states.
  Factory entry uses a 48 MHz bus with zero divider fields and CLOCK+0x14 at 0x20.
  Stock entry uses a 24 MHz bus with CLOCK+8 at 0x101 and CLOCK+0x14 at 0x50.
  One test radio showed the factory rate with CLK08 zero and CLK14 at 0xCE0.
  The divider choice uses CLK08. Timers 0 and 2 use bus /128 or /64 respectively.
  Reserve Timer 1 for the crystal checks and fallback. UART idle counts scale with the bus.
  Both need the 24 MHz crystal and 48 MHz UART source. Other configurations are unsupported.
  Leave no outstanding flash operation, DMA or other master accessing these resources. The
  trial owns the machine and reinitialises the devices it uses. Incoming register values,
  UART, GPIO, panel and timer settings need no initialisation by the caller.
- SP and SSP start at 0x2BD00 with 8 KiB reserved below. Give up RAM [0x100, 0x2BD00) and
  the hand-off record [0x2FF88, 0x2FFF8). See [startup](startup.md) for the subdivisions.
  Recovery reuses program RAM for settings and artwork. The ROM exit uses SP/SSP 0x10C20 and USP
  0x11020. No caller state is preserved.

## Reading the screen and serial output

Listen at **9600 baud** from power-on. Send nothing to the radio while collecting the text.
All readings are hexadecimal.

**Startup fault.** If P33 times out or Timer 2 fails during setup, the trial skips the
diagnostic pages and ROM probe. It attempts one line before serving the update protocol.
For example, a read timeout can give

```text
FAULT P33 P33=100 CLK=00000000 000001C0 00000C0C 000000A0
```

The cause is P33, T2 or P33+T2. P33=100 means the read timed out and there is no
raw byte. A later P33 failure can leave a valid entry byte here. The four clock
words are CLK08, CLK0C, CLK10 and CLK14 in order. Save the line, then try a ping.
The normal diagnostic screen only runs after a successful startup.

**Normal entry.** The first screen shows the incoming state, timer reading and
**SPI0 ROM PROBE**. The trial sends both pages as 24 ASCII lines before calling
ROM. The marker stays on screen through the quiet wait, transmission, suspend and
resume. Drawing and serial reporting both pause while flash is suspended. A second
24-line report follows the probe. If the marker persists and the second report
never arrives on a quiet cable, save the first report and use early cable entry
on restart. Hold CENTRE at entry to force GPIO before the probe.

The first line shows SPI1 or GPIO and the raw entry byte at P33 0x80. CLK08,
CLK0C, CLK10 and CLK14 are CLOCK snapshots before UART setup. PRE CON and PRE DIV
show SPI0 CON and BAUD, sampled again immediately before suspension. SUS CON and
SUS DIV show dashes until the probe samples the same registers from RAM after
ROM suspend(1) and before resume(1). In modes 6 and 7 nothing is sampled, yet
the second report shows zeros there. Do not read them as register values.
In ordinary read mode the RAM probe issues only JEDEC ID reads. It tries
PA13 first and PD3 if necessary. Modes 6 and 7 skip suspension and probing.
On page two, the PB11 line shows dashes before the probe, then PA for PA13
or PD for PD3 followed by the six-digit ID. NO FLASH means neither select
yielded a usable ID or the mode was unsupported. Record that line with both
CON/DIV pairs. One test radio returned PA 856014.

**Timer trust.** Line ten on page one and in each cable report reads
`2MS T0Y 000002EE` or `2MS T0N 000002EE`. The last eight digits give
the Timer 2 delta over a 2 ms Timer 1 crystal period. Expect about
000002EE (750 ticks). FFFFFFFF means a timeout or Timer 1 already in
use as the fallback. The test leaves a running fallback alone.

- **T0Y** means Timer 0 passed a rate and terminal crossing check and the
  base still accepts its phase. Every inferred wrap requires another check.
- **T0N** means whole-wrap counting is unavailable. A stuck counter,
  ignored PRD, divider mismatch or later loss of agreement can cause this.
  Closely polled delays and cable recovery continue. A long unsampled
  interval loses whole fine wraps. Capture both reports and repeat the
  reading after a key press. The flag describes the current clock setup.

UART shows the last receive event (0800 idle, 4000 full) and N shows the low
16 bits of the latched byte count. The footer shows the key and the MENU shortcut.
CENTRE toggles SPI1 and GPIO and repeats panel initialisation, including when SPI1
reports success but the screen stays blank. A stalled SPI1 byte falls back automatically.
One test radio displayed both modes with PB0 clock and PB1 data in the software driver.

Press **A/B** to switch between the main readings and the protection and receive page.
PC, CORE, DMA and SSP show the eight raw register values listed in the caller contract,
low address then high. The trial snapshots them on program entry before the panel,
UART and flash probes. PB11 is the live switch level (1 means off in the model).
RX1C reads the RX DMA address at UART1+0x1C before latching. RX28 is the full count
at +0x28 after latching. RX FIRST gives the first nonzero byte offset in the DMA buffer
since the previous event, or FFFFFFFF for none. A leading zero does not leave a mark.
One test radio read zero for RX1C in both trials. It may be write-only.
The emulator normally returns the configured start. The updater only writes this register.
Compare two separated bursts of nonzero bytes to see where each lands and whether the
count restarts. The trial clears observed bytes but never rearms between events.

**Clock check.** Each ten-pixel text cell has nine ink rows and one
blank row. Both pages keep all twelve lines. The small SECONDS counter below
them advances once a second in hex. Compare it with a stopwatch over a minute.
After both reports, tap **#** on an idle cable and leave the other keys alone.
After the key report look for two extra lines, for example

```text
CLOCK START
CLOCK +2S 000B71B0 AUX 9DB0
```

Time the starts of the two lines. Expect about two seconds, including a
small polling delay. The first number on the second line is the elapsed
375 kHz count, at least 750,000 (0xB71B0). AUX is Timer 0's change modulo
64,512. Compare it with the first number modulo 64,512. Allow a few ticks
for sampling and about 12 more if the timer includes the terminal count.
A large difference calls the [long-gap clock](startup.md#the-shared-clock)
into question even if the seconds look right. Treat AUX as diagnostic
only, especially with T0N. Traffic can cancel the check. This test polls
throughout. Run the following test separately to exercise wrap counting.

**One second without sampling.** Tap **star (\*)** on an idle cable and
release it. After the usual key report the trial runs a busy loop for one
second without reading `mini_ticks()`. It counts Timer 1 crystal /64
ticks directly, including over low-word wraps, and sends the actual
difference between the two surrounding `mini_ticks()` calls. Expect
something close to one of these lines, allowing for loop overhead.

```text
GAP 1S 0005B8D8 T0 Y
GAP 1S 0000B8D8 T0 N
```

The first is about 375,000 ticks. The second is about 47,320 ticks after
five lost wraps. The display's SECONDS counter can consequently lag by
about 0.87 s per degraded test. An unexpected value with Y warrants a
timer investigation. This check cannot prove behaviour inside mask ROM.

Timer 1 is also the time source for the watchdog feed's 1 ms P33 byte
deadlines during this gap. Every 256 passes the trial checks receive
activity and PB11, then feeds. The independent limit is one million
passes with a 128-iteration spacer per pass. `GAP T1 BUSY` means fallback
owns Timer 1. `GAP ABORT` means an incomplete test, for example a P33
timeout, switch change or stalled Timer 1. Incoming bytes can suppress
the line entirely. Avoid pressing other keys during the test.

**Cable priority.** The trial arms receive DMA at 9600 before waiting for 1.5 s
of quiet. This allows 400 ms beyond the host's 1.1 s ping interval. A receive
event cancels queued text, even if the host then stops. Each outgoing character
checks for new bytes and receive flags. One character already in flight can
finish. A ping during fault reporting goes to the listener on the same DMA buffer.
The ASCII text contains no binary frame marker.

A new key press in the diagnostics requests both pages again, subject to the
same quiet interval since the last receive event. MENU goes to recovery.
Healthy early cable entry skips all reports. Host traffic can suppress the
fault line too. If both the panel and serial output are blank, try a ping.

## Observed on a radio

These results come from one test radio with NRF V0.27.

- On 30 and 31 December 2026 both screen buses, every key, PB11, power
  cycling and the PA13 flash probe worked. With the clock fix, MENU lit the
  cable screen both at power-on and while running. The panel stayed on SPI1.
- Timer 0 passed its check and stayed trusted for ten minutes. Three complete
  24-line reports arrived at 9600. The # reading was 2.0075 s against about
  2.03 s on the computer. Star measured 375,013 ticks across a one-second
  gap without samples. See the [clock readings](SOURCES.md#clock-trials).
- On 31 December the installed `mm9pdy` demo ran from the factory entry
  at about 32 frames per second for ten minutes. Its own UPDATE receiver
  took stock at 9600, wrote flash and started the installer at 19200.
  Stock booted. The whole update took 314 seconds. This is the evidence for
  the [recorded prefix](update.md#recovery-prefix).
- Plugging the cable in and out put a few stray bytes on the serial line.
  Ignore bytes before and after the report text.
- The stock updater installed a program on the base. Doom also ran with
  sound. The base provides no audio driver.

[Gaps](gaps.md) lists what no radio test has shown.

## Where the model misled

The emulator passed work that then failed, or would have failed, on a radio.

- The flash select, the port R register bank and the watchdog over hand-over
  were wiring assumptions taken from the model. The timers were modelled as
  32-bit. Each was wrong on the radio. Make the model reproduce a radio
  symptom before fixing it.
- Review found the model too kind: the host changed baud at once, the DMA
  pointer always reset, frames arrived whole, transmit completed at once, the
  flash was never busy and the watchdog never expired. Each let a real fault
  pass. Add the pessimistic behaviour to the model and test against it.
- Give paired timers different phases, and try both terminal-count rules.
- A passing install chain checks formats, write ranges and hand-over logic.
  It proves nothing about the mask ROM or the electronics.

## Acceptance before sole use

A recorded prefix identifies the tested bytes. It does not certify the whole
list below. Keep an **external flash programmer and this radio's own backup**
available. The launcher's independent way out must work even
if the trial never reaches its first instruction.

1. **Trial entry.** Observe no reset loop, a lit legible screen, the 2MS reading near
   000002EE and a completed SPI0 probe. Record the launcher and entry mode,
   P33 byte, all four clock words (CLK08, CLK0C, CLK10, CLK14) and the low and
   high words for each protection pair (PC, CORE, DMA, SSP). Keep leading zeroes.
   Save both reports, the T0 flag, the # lines and the star result. Compare the clocks with the caller's
   bus configuration. Check the protection pairs against the required entry access.
   Check SPI1 and GPIO, every key including PTT-A, `=`, PTT-B and MENU, the early
   update routes, switch off and on, and several minutes of stable operation.
   Confirm no RF transmission, audio, torch or LED activity. Check serial readings
   and the two-burst DMA behaviour.
2. **Trial updates.** Update to matching stock at 115200. This replaces both
   the launcher and trial. Reinstall the launcher and trial before repeating at
   9600. After each update observe installer success, a cold boot into stock
   and retention of FM presets and volume.
3. **First factory-entry boot.** With the base installed as the app, cold boot from
   the factory first stage into the program. Verify chord entry from off separately.
   The relocated trial cannot exercise this transition.
4. **Installed recovery.** Observe the first update through settings restore without
   a settings warning. Repeat with a live bank. A deliberately hung program must
   reset on its own and the chord must still work afterwards.

Power loss during an L2 rewrite remains unsafe.
