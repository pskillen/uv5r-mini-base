# Source ledger

The board and stock references below are the owner's private notes, traces
and support files. Paths under `docs/reference`, `docs/hardware`, `docs/initial-re`
and the external tool names in the evidence tables refer to those inputs.
They are unavailable in a public clone. The [emulators](../README.md#build-and-test)
are separate public projects. Addresses in the first two sections refer to
V0.04 unless marked V0.27. The private `docs/initial-re/findings.md` compares
the shared board code and PTT inputs. Prefer the V0.27 traces where they differ.

## Processor and board

| Fact used | Evidence |
|---|---|
| AC695N, onboard NOR, separate RF and external memory | `docs/hardware/README.md`, RF side and One channel change |
| PI32v2 r3 compiler target and ABI | `docs/reference/toolchain.md`, Target, Calling convention, Building a patch |
| XIP entry, RAM alias, interrupt gates, ROM work area, vectors, MMU and boot block | `docs/reference/memory-map.md`, Address spaces, Start-up, RAM, RAM-code alias, Interrupt entry, ICFGn and IPMASK |
| GPIO banks, SPI0 select (PD3 emulator configuration), P33 serial framing, LCD select PB5, D/C, PA3, RF CS PC1, data PC0 and clock PA10 | Same file, Peripherals, SPI0 chip select, RF bus and P33 link. Also `docs/hardware/README.md`, One channel change |
| PB11 high for 50 ms and PB10 release | Same memory map, Power hold, inferred at 0x1E4CAEA |
| Key rows PA6–9, columns PC2–5, direct keys, PTT-A PA4 and PTT-B PA12 | Same map, Key matrix at 0x1E46D6A, `docs/reference/ui.md`, Key table and Watch modes, `docs/initial-re/findings.md` on PA4 and PA12 |
| PTT-A plus equals, direct PC2, UART1 IO pair | `docs/reference/update-path.md`, Entry points and In the emulator, `tools/emu/app_update_rig.py` PIN_PA4 and COMBO_KEY |
| 128 square RGB565, column offset 32, row window, inferred watchdog service | `docs/reference/ui.md`, Display. `docs/reference/emulator.md`, Peripheral models, LCD byte order |
| Timer 2 at 375 kHz, polling with interrupts off, SPI1 stall and successful software clocking on the same wires | Original radio observations supplied by the owner. See [clock trials](#clock-trials) |
| SPI0 RAM driver, ROM suspend and resume addresses | `docs/reference/memory-map.md`, Start-up, Mask-ROM helpers and SPI0 chip select. `docs/reference/emulator.md`, Peripheral models, NOR commands and page wrapping |

## Layout, protocol and boot

| Fact used | Evidence |
|---|---|
| Stock app entry, slot, adjacent resources, 1 MiB map, VM, record and BTIF | `docs/reference/flash-layout.md`, Map, NRF layout, File table and app directory, Where the app runs. `tools/layouts.json` L2 |
| Inert stock shape, checksum coverage and always-write sector end | `docs/reference/image-builder.md`, NRF stock file and What it checks. `tools/guard.py` head_crc and layout, `tools/br23_ufw.py` pack, check_contents and check_loaded |
| Exact stock and loader identities | `tools/stock_bases.json` nrf-v0.27, `tools/emu/pinned/uv5rmini_emu/radio.py` STOCK, `tools/loaders.json` L2 packed size and SHA-256 |
| UFW metadata, public ENC and CRC, SFC interoperability, OTA header | `docs/reference/flash-layout.md`, Ciphers and CRC. `tools/br23_crypt.py`, `tools/br23_ufw.py` pack and entries, `tools/br23_loader.py` ota_dir and unpack |
| Ping, baud, echo, frame lengths, reset, IO order, hand-off record | `docs/reference/update-path.md`, Entry points, What the app does, In the emulator, Starting the loader and The host tool. `tools/kplug_update.py` Session and `tools/emu/app_update_rig.py` record_fields |
| VM magic, item CRC, backup space and restore | `docs/reference/settings-and-identity.md`, VM bank description. `docs/reference/update-path.md`, Crossed-layout VM restore. `tools/loader_patches/d20b_layout_check.c` vm_restore. `tools/emu/app_update_rig.py` vm_bank |
| Staged header fields, ROM callback, dual output read, entry registers | `docs/initial-re/findings.md` on the loader hand-off, staged header, ROM callback and flash-ID read. `tools/emu/app_update_rig.py` Hooks gives V0.27 addresses |
| Boot model limits, loader reset, allowed rewrites and cut risk | `docs/reference/emulator.md`, The update loader and The app's update stage. `tools/emu/loader_rig.py` LoaderRig and WriteGuard. `docs/reference/update-path.md`, Area cap and Residual risk |
| External calibration and separation of ROM USB from cable | `docs/hardware/README.md`, RF side and One channel change. `docs/reference/uboot-dump.md`, What the pads are |

## NRF V0.27 instruction and emulator traces

These are the owner's V0.27 traces. Instruction addresses identify the evidence independently
of the local capture files. The traces establish writes and their ordering. They cannot measure
voltages, clocks or physical timing.

| Topic | Stock evidence and interpretation |
|---|---|
| First stage | Flash 0x1020 entry, 0x10A0 file. Restart ENC after the 16-byte header. Body at 0x4000, entry 0x02004000. The argument callback at +12 reads the file table and config, using context byte +4 as the decode flag. Dual read 0x3B has two dummy bytes. Cache RAM 0xF8000–0xFFFFF. Traced mask-ROM aliases 0x2112790–9C handle P33. A0, EC, F0 and F4 are modelled as no-ops. |
| Clocks | Factory stage at 0x4000 leaves CLOCK+0x0C at 0x1C0, +0x10 zero, +0x14 at 0x20 and +0x40/+0x44 at 0x3440002B/0x1FA030EE. Tables 0x1E658D8 and 0x1E654BA, code 0x1E6983C imply 48 MHz with zero dividers. Timer 1 at 0x1E3FB62 supports the independent crystal time base. |
| UART1 | 0x1E48318–0x1E483D6 console route, pad helpers 0x1E001B4–0x1E003DA, TX 0x3D and RX 0x3E at 0x1E493FE and 0x1E4942E. Clock fields 0x1E69D54 and 0x1E69D28, divisor 0x1E431DC and 0x1E493A8, DMA, CON and count latch 0x1E5949E. Bit 6 function inferred. Pads 0x3D and 0x3E are the processor's two USB pads, used here and by the cable as a serial port. |
| Watchdog | P33 0x80 disable, zero, 0x0C, enable at 0x1E476E0–0x1E476F8. Feed 0x1E3E1CC. Timeout duration unknown. |
| Internal NOR | 0x020001A0 and 0x02000474 suspend/resume with argument 1. Select 0x020001CA, sends 0x02000226, reads 0x020002BE, status 0x0200068E, writes 0x020006BC and 0x02000772, feeds 0x1E429AE. Factory SFC 0x280281, continuous modes 6/7 at 0x020004C8. Read-back over SPI0 avoids stale XIP cache lines. |
| ROM return | 0x1E435BA to 0x020011E6, new SP/SSP and USP, disable MMU, divide clock, suspend with argument zero, leave PLL, clear registers, RTI to 0x110000. |
| Board | 0x1E485EC GPIO trace, DIE at port +12. PB10 hold, PB11 pulled up and shutdown timing at 0x1E4C978. PB8 amplifier, PB6 lamp, PB9 and R0 LEDs, PC7 front end inferred at 0x1E400D6, 0x1E41906, 0x1E40CE0, 0x1E418E0 and 0x1E41382. Stock's update mode drives PB10 low on entry at 0x1E492F4. PA1/PB3 analogue at 0x1E4698A. R output, direction and enable at P33 0x8099–0x809B and 0x80A5. |
| RF | Board start trace from 0x1E485EC, PC1 select, PC0 pulled-up data, PA10 clock. Stock reset writes register zero with 0x8000 then zero. The base leaves TX controls at 0x1E3FC64, 0x1E4135C and 0x1E40D34 untouched. An inactive transmitter is inferred. No processor pin that enables the transmitter directly was found. Stock appears to key it through the RF chip's registers. |
| LCD | Group mux 0x1E481F8, SPI1 0x1E48946–0x1E489AA, table 0x1E661AD. PB0 clock and PB1 output inferred, PB2 input. PB4 pulse and panel bytes 0x1E48A18–0x1E48C4A, 2 ms delay units 0x1E3D150. PB5 and D/C 0x1E3E444 and 0x1E3E4A6, window 0x1E3E518, PB7 light 0x1E41CA8. |
| VM | Bank marks and geometry 0x1E56952, collection 0x1E42686, length and placement 0x1E42AF2, restore 0x1E42D30. Staged header at 0xFA000 for 0x66 used bytes, +13 through +15 erased, record at 0xFDF00 includes ota.bin at +0x58. |

The pi32v2-emu classes JlTimer, JlUartRx and JlP33 in ac695n.py and JlGpio, JlSpi,
SpiNor and Lcd in buses.py model the peripherals. The uv5rmini-emu board.py supplies
boot_harness and loader_devices, mini.py the stock keypad and RF wiring and spi_clock.py stall
injection. pi32v2.toml describes the interrupt gates, stack moves and RTI.

## Artwork and tables

- The seven-row Poster letters, digits and marks in [font.c](../lib/font/font.c)
  are original work for this project. They come from the owner's Poster
  design study (`glyphs.py`, `POSTER`), with added ASCII punctuation.
  The scale-two corner rule follows `Mask.double` in that study's `kit.py`.
  The token sprite in the program guide was drawn for this example.

- `demo/main.c` draws the mountains, sun and water from coordinates and colour
  arithmetic in `landscape`. The three-by-five glyphs in `demo/font.h` were drawn
  by hand for the demo and trial.
- The owner's private Spectrum design guide, homepage, mark and skyline are
  the references for the palette, double peak and Glasgow skyline in the
  `mm9pdy` theme. The lettering, title, callsign, decorative spectrum and
  layouts are original pixel drawings in `art/screens.py`. The gallery uses
  Pillow's default font for captions only. `art/convert.py` derives the
  palette, background, column, stamp and layout tables from those drawings.
  `tests/art.sha256` records the expected RGB565 frames, as described in
  [the artwork guide](art.md#reviewing-a-change).
- The key order and names in `include/mini.h` and `src/board.c` follow the
  matrix and key table above. The LCD setup and gamma values in `src/lcd.c`
  and `tests/hardware.py` follow the V0.27 panel trace at 0x1E48A18–0x1E48C4A.
  The trial register list follows the protection and UART sources below.
- In `src/hash.c`, the SHA-256 round constants and initial words are those
  in FIPS 180-4 sections 4.2.2 and 5.3.3. The expected digests identify the
  packed L2 listed above and the synthetic sequence in `tests/common.py`.
  `tools/layout.py` uses the stock identities and layout above.
  The `tools/check.py` prefix digest comes from the [tested build](trial.md#observed-on-a-radio).
- The linker reservations, trial labels, time budgets, generated test data,
  fault cases and mutation tables are project choices. The register values
  tested by the wiring models come from the board and ROM traces here.

## Radio observations

These are observations of one test radio. No trace backs them.

- 30 December 2026. With the radio off and the programming cable plugged in,
  pressing keys restarted another firmware's update screen again and again.
  Unplugging the cable stopped it. Power through the cable is the suspected
  cause and has not been measured.
- 31 December 2026. A cable capture held one stray byte from plugging the
  cable in and two from unplugging it, outside the report text.
- 31 December 2026. A complete update through the base, app stage and
  installer, took 314 seconds.

## Update display timing

The timing reference is the private `tools/kplug_update.py`. Its Session sends one reply per
request. PING_EVERY is one second and IDLE_TIMEOUT is 60 seconds. A new command cannot depend
on a fast display refresh. The receive path arms DMA and polls between pieces. The two-millisecond
test ceiling is an engineering budget in the 48 MHz model. The owner's `spi_clock.py` supplies
transfer deadlines and stall injection. The timing budget is independent of the observed 9600 transfer.

## Recovery checks and trial

- The V0.27 shutdown path at 0x1E4C978 requests reset by setting P33 0xA0 bit 4 after
  dropping PB10. The owner's `docs/reference/memory-map.md`, system reset at 0x0200010A,
  and `docs/reference/emulator.md`, P33 model, describe the same bit.
- V0.27 0x1E69BD0 and 0x1E69AAC, with clock variables at 0xD054 and 0xD058, give the
  96 MHz system and 24 MHz bus case with CLOCK+8 at 0x101 and CLOCK+0x14 at 0x50.
  The divided Timer 2 rates follow the owner's JlTimer divisor table. Using a crystal
  source for the final clock transition is inferred from Timer 1 at 0x1E3FB62.
  `docs/reference/flash-layout.md`, Ciphers and CRC, describes stored versus executable
  bytes and the position-dependent SFC transform.
- The UART idle threshold comes from V0.27 0x1E431A2 and the 75,000-cycle trace at 9600.
  `tools/kplug_update.py`, SerialTransport.set_baud, drains the request and adds a 20 ms
  margin. The owner's `docs/reference/update-path.md`, Hardware results, reports the
  roughly 0.3 s echo. The same tool's `PING_EVERY`, `IDLE_TIMEOUT` and `run_update`
  set a one-second ping interval and a default 60 s idle limit after the first reply.
  The 0.1 s read poll can stretch the ping interval to 1.1 s. The trial allows
  1.5 s of quiet for a 400 ms margin.
  Reset versus persistent DMA cursor and count semantics are model
  alternatives. The traces establish the latch order only.
- V0.27 0x1E56952 and 0x1E42686 give bank selection and collection. The owner's
  `docs/reference/settings-and-identity.md`, VM format and item IDs, gives the valid-prefix
  scan and regenerated settings. See `docs/reference/update-path.md`, What the app does,
  After the update and The loader, for record consumption versus restoration. The timings
  in [recovery](update.md#timing-bounds) are engineering limits unless attributed above.

## Protection, timers and DMA

- The owner's `docs/reference/memory-map.md`, Start-up and JL_DEBUG, identifies the
  PC window at 0x101070/74, core and peripheral write protection at 0x101050/54 and
  0x101058/5C, and SSP limits at 0x10F0D8/DC. The examples describe V0.04.
  The trial reads these addresses before the later V0.27 install sequence. JlDebug
  and CoreRegs store the readings in the emulator without enforcing these windows.
- The owner's `docs/reference/emulator.md`, Peripheral models, and the JlTimer
  divisors support Timer 1's 24 MHz crystal source. V0.27 0x1E3FB62 selects the
  crystal. Running it with CON 0x39 and a full period as a 375 kHz backup, including
  its counter width and behaviour during suspend, needs a radio check.
- UART1 at 0x1E2100 uses the RX buffer address at +0x1C and count at +0x28
  (V0.27 handler 0x1E5949E). No trace proves the address reads as a live cursor.
  The trial also observes nonzero DMA writes. The owner's JlUartRx models reset
  on the latch. Continuing, restarting and accumulating variants in the tests are
  hypotheses. The PI32v2 encoding table identifies csync. Its presence in the binary
  does not establish a silicon ordering guarantee.
- The private `tools/kplug_update.py`, CONFIRM_PROMPT and the app 0x83 result,
  allow for a power cycle before retry. The reset chord is a base policy.

## V0.27 wiring and ROM entry corrections

- V0.27 P33 routines at RAM 0x02000058, 0x020000A0 and 0x0200084A use
  register bit 15 to select CON bit 8 for the entire frame. Stock uses
  0x8099 for R OUT (0x1E57160), 0x809A for R DIR (0x1E463BE), and the same
  bank for 0x809B–0x809D and 0x80A5 (0x1E46398). R0 controls the LED and
  R1 is LCD D/C. The earlier trace omitted the bank. Watchdog 0x80, reset
  0xA0 and 0x31/0x32 are in the first bank.
- Stock 0x020001CA chooses PA13 for a nonzero byte at 0x19E39 and PD3
  otherwise. What sets the byte is unknown. On 21 November 2026 Sean's
  [Open UV-5R Mini](https://github.com/MegaTheLEGEND/Open-UV5R-Mini) first
  recorded PA13 as flash select with JEDEC 85 60 14 and a watchdog reset
  during installer hand-over. See commits [4135758](https://github.com/MegaTheLEGEND/Open-UV5R-Mini/commit/4135758)
  and [d3dcadf](https://github.com/MegaTheLEGEND/Open-UV5R-Mini/commit/d3dcadf).
  Credit is for hardware findings, no code. The base later read the same ID
  on PA13 on one test radio.
- The V0.27 **startup** trace at 0x1E476E0–0x1E476F8 clears bit 4
  of P33 0x80 with AND 0xEF, writes zero then 0x0C and enables with OR
  0x10. The feed at 0x1E3E1CC uses OR 0x40. This confirms the two middle
  writes. It does not establish the **hand-over** order. The base follows
  the reported radio finding there, feeding first, writing zero then 0x0C
  and leaving bit 4 clear.
- V0.27 0x1E435BA calls 0x1E43130, 0x0200083A and 0x020011E6. The first
  uses 0xE7 at 0x101044 for five lock sections covering the debug controls,
  both PC pairs, USP and SSP. The second writes P33 0x32 from IOMC+0x1C
  bit 5 (8 when set and 4 otherwise). Under the first lock, stock masks
  0x101000 with 0x80FFFFFF, clears 0x101040 and sets 0x10F0D0 to 3. The
  next sections write zero at 0x101074 then 0x01FFFFFF at 0x101070, repeat
  at 0x10107C/78, then write 0x01FFFFFF and zero at 0x10F0E0/E4 and
  0x10F0D8/DC respectively. Interrupt hold uses 0x10F1A8 = 6 at 0x020012BE.

## Clock trials

On 30 December 2026 one test radio returned CLK08/0C/10/14 values
00000000, 000001C3, 80000000 and 00000CE0, watchdog 1C and 753 ticks in
2 ms. Reports stopped at 152–155 characters, MENU stayed dark and SPI1
sometimes fell back to GPIO. Limiting the emulator to 65,536 counts
reproduced all three. Timer 2 behaves as a 16-bit counter. Which of CNT
and PRD is narrow is unknown. Timer 1's width is inferred.

With the [clock checks](startup.md#the-shared-clock) the radio showed
T0Y and 754 ticks in 2 ms. Timer 0 stayed trusted for ten minutes.
Both MENU routes lit the panel. On 31 December three complete 24-line
reports arrived. `CLOCK +2S 000B7C9F AUX A896` agreed with host timing
to within its roughly 30 ms precision. `GAP 1S 0005B8E5 T0 Y` showed
that the clock recovered missed wraps over one unsampled second.
RX1C read zero in both trials, possibly because it is write-only.
See the [radio results](trial.md#observed-on-a-radio) for the update
and the limits of this evidence.

The private `docs/reference/memory-map.md` records a one-off Timer 0
delay at 0x1E69E24 using 0x1E0400. The timer table in
`docs/reference/emulator.md` (0x1E69E8E and 0x1E3FB02) and JlTimer
describe CNT, PRD, restart and the dividers. V0.27 0x1E3FB62 selects
the Timer 1 crystal. Timer 0's shorter period, reloading CNT near PRD
and the one-second Timer 1 crystal /64 comparison are base designs.
The radio result does not establish the ten-second limit or continuous
operation during mask ROM calls.

## Clock failure tests

Offline fault injection on the **unchecked** paired clock showed that a
free-running Timer 0 ignoring PRD could add 62 false wraps at rollover.
A 9600 update failed, text stopped and a two-second consent hold could
succeed in about 0.17 s. A stopped Timer 0 could turn a 2 ms switch pulse
into shutdown. An incorrect rate or a failure in service could likewise
produce false time. With Timer 2 stopped, a running companion could
mask the stop at feed spacings of 600, 2,000 or 8,000 ticks.

The [clock checks](startup.md#the-shared-clock) and
[trial readings](trial.md#reading-the-screen-and-serial-output) address
these model failures. The tolerances, phase prediction and checks are
engineering choices. The repeated crossing test checks present behaviour.
A transient that leaves a plausible phase and then recovers cannot be
ruled out by sampling alone. Test the actual board before relying on
long gaps.
