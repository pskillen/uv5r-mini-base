# Recovery and image checks

One test radio completed an update through the `mm9pdy` receiver at 9600 baud,
including flash writes, installer hand-over and a return to stock. See the
[trial results and limits](trial.md#observed-on-a-radio). That trial used another host.
See [install over a cable](install.md) for the public tool and its limits.

## Cable path

Hold PTT-A and `=` at power-on or call `mini_update()`. The [UPDATE screen](art.md)
shows WAITING FOR CABLE, RECEIVING, STARTING INSTALLER, FAILED / TRY AGAIN, NO FLASH / TRY AGAIN or the
settings warning below. Keep power connected throughout the hand-off and installation.
The display is optional. The code polls UART1 with interrupts off. It starts at 9600,
answers command 6 with empty command 1, and accepts command 1 for 9600 or 115200. The ping reply is empty,
so a sender cannot tell which receiver answered. Read the screen before sending a file. A changed rate
gets an echo at the new rate after 300 ms. The radio services the watchdog and display
during this interval, then discards any switch noise and arms reception again. The same rate starts reads immediately.

UART1 opens before panel setup. The console route turns off USB and selects TX pad 0x3D and
pulled-up RX pad 0x3E. The two clock selector fields follow stock. The bus keeps its
inherited rate of 48 MHz or 24 MHz. Receive DMA clears receive flags with 0x3400, then runs with CON 0x6D.
Idle or full events latch the count with 0x1480, issue `csync` and then read it.
Recovery rearms just before each data request or retry while no reply is outstanding.
A split reply keeps its cursor and count history across idle events. No transfer depends on
the panel acknowledging a byte.

Frames use AA 55, a little-endian 16-bit command-plus-data length, command, data and a little-endian
CRC-16/XMODEM over everything before the CRC. Each command 2 request has a 32-bit offset and count.
Replies must echo both and contain exactly the requested bytes. Each idle or full event
snapshots and clears a 544-byte DMA ring. The parser keeps partial frames across events and
searches past junk, bad CRCs and false lengths. It follows independent candidate streams for
a reset pointer and a continuing pointer with either count convention, including a restart
on buffer setup. One stream searches for sync on warm entry with an unknown cursor.
Another takes the difference of successive accumulated counts even when a latch
resets the write pointer. Each new request gives a count that accumulates since
buffer setup a fresh origin. Each event may supply at most one ring. An oversized
count discards the burst and rearms at the current rate to recover from counter
overflow. A physical overrun can lose bytes.
An unanswered read gets four attempts. Failure reports command 3 and returns to 9600.
Silence during negotiation returns a changed rate to 9600. An idle 9600 listener
stays armed, so a periodic reopen cannot interrupt an arriving ping. Junk alone keeps the negotiated rate.
The private tests run the owner's host Session in memory, including a delayed rate switch.

Only the fixed two-file L2 container is supported. The receiver checks the header and table CRCs,
file offsets and sizes, installed XIP layout and immutable raw header and directory bytes. It
downloads only the necessary metadata and OTA file. It checks OTA, directory and loader CRCs and the
packed loader SHA-256 before any write. The host checker validates the full image and the supplied
program. The radio does not authenticate the program or read the whole flash payload at this stage.

## Selecting the internal NOR

During the first raw read of each transfer the RAM driver suspends SFC and
tries PA13 first. It preloads the output high, drives it, then sends 0x9F
with a separate select pulse per answer. Two identical replies must have
manufacturer and type bytes other than 00 or FF and capacity 14 hex (1 MiB).
After an invalid, inconsistent or timed-out answer it restores the saved DIR
and OUT and tries PD3. The trial uses the same probe. A successful select
is driven high between commands and reused within that transfer.

With no usable select the driver sends no write enable, program or erase.
The screen shows **NO FLASH / TRY AGAIN** and command 3 returns **0x8A**.
The owner's cable tool describes this as a flash header mismatch with
nothing written. Here the header could not be verified. The base listens
again at 9600 and probes afresh on retry. A valid ID alone never authorises
a write. Directory, loader and settings checks still apply.

## Settings

VM banks start at 0x94000 and 0x9C000. Each holds up to 0x8000 bytes. The base selects by
the stock live, copy-finished and copy-in-progress marks. A finished copy in bank 1 takes
precedence over a live bank 0. Promotion changes the staged copy in RAM. Each item must fit
and pass the low-byte CRC check. For a live bank, the first bad or truncated item ends the
copy. Recovery stages the preceding good items and leaves both live banks untouched. If no
valid bank remains and the stage area is erased, it stages just the four-byte live mark.

If the only remaining copy fails validation, recovery shows **SETTINGS DAMAGED**
and refuses with 0x83 unless the exact reset chord is held. The owner's host may
describe 0x83 as a loader read-back failure and recommend a power cycle. The base
also uses this result for settings damage. Follow the displayed reason. A generic
FAILED message is not permission to discard settings.

To preserve the backup, stop here. To discard it, enter update mode normally
(PTT-A and `=` from off), release the entry keys, then hold **PTT-B and MENU alone**
through the end of the download and for two seconds afterwards. Release either
key early to cancel. This works on the first attempt, on a retry in place or after
a power cycle. Every attempt requires a new complete verified installer download.
No refusal or consent is stored. The keys have no effect on a healthy bank.

The override stages an empty bank. It cannot bypass a read or write failure, a bad
image or the loader pin. It can lose FM presets, volume and pairing data. Stock
regenerates missing self-trims. Radio channels live separately. The base does not
erase a conflicting bank 0. A base-only radio whose bank 0 cannot be restored
may therefore need the keys again on later updates.

## Hand-off

Recovery finishes drawing the installer warning and checks PB11 before the first write.
That write may be a repair of bank 0. If the switch is off, recovery waits for the normal
50 ms debounce before allowing any change. A steady off shuts down with flash untouched.
Before that first mutation, recovery holds IPMASK at 6 and applies the
[V0.27 protection sequence](SOURCES.md#v027-wiring-and-rom-entry-corrections).
It takes and gives the lock separately for each of the five groups, then
writes P33 0x32 with 8 if IOMC+0x1C bit 5 is set, otherwise 4. Failure to
take or release the lock or complete that frame returns 0x83 with no write
or RAM hand-off. A partial sequence can leave protection open. The listener
stays in recovery and retries the sequence on the next verified transfer.

Once writing starts, the base keeps PB10 asserted and feeds the watchdog without polling
the switch. After verified staging, including the RAM record, or a clean failure, it checks
PB11 again before entering ROM or reporting the failure. This deferral cannot protect
against battery removal, an independent reset or a NOR fault that prevents return to XIP.
Keep the switch on until the installer finishes.

The loader starts at `0xFE000 - align4K(used + 15848 + 0x120)`. Up to 248 bytes fit at
0xFA000. A full bank moves the start to 0xF2000. Only the calculated tail up to 0xFE000
exclusive is erased. Its 32-byte LOADER.BIN header has a self-pointer, size 0x3E08, data CRC
0xFFFF and attribute bytes 41 FF FF FF. The packed loader and used VM bytes follow.

Stock can erase the first bank sector before a verified backup exists. The base never erases
either bank. If stock left only a staged copy, recovery checks the record, pointer, header,
items, padding and placement. It compares the surviving bank 0 suffix and checks that the first
sector can be completed by clearing bits alone. It programs and verifies the missing data in
[0x94000, 0x95000), publishes the live mark last, then clears the old record pointer at +0x48.
Only then may the tail be reused. A cut during the data write leaves the backup for a retry.
A conflicting suffix or incompatible bit pattern triggers the same refusal as a damaged backup.

Each SPI0 read, sector erase and page program has its own ROM suspend/resume pair with argument 1.
The watchdog is fed outside each pair. The RAM driver preserves inherited control bits and BAUD,
bounds the status polls and verifies every programmed page through SPI0. It refuses continuous
SFC modes 6 and 7. No updated area is read via XIP before reset, so no cache flush is needed here.

The final NOR write is a verified 112-byte record at 0xFDF00. Its CRC covers
offsets 2 through 0x4F. The type is 0x5A04, magic 0x5A01 and 0x5441, IOs 0x3D and 0x3E, then
the active baud, stage address at +0x48 and `ota.bin` at +0x58.

Only now does recovery feed P33 0x80, write zero and write 0x0C. A timeout
attempts to restore 0x1C, leaves the RAM record clear and returns 0x83 for
retry. A dead P33 link can defeat that restoration. With the app directory
intact, the NOR record alone does not start an install. After all three
frames succeed the base stops feeding and publishes the RAM mirror at 0x2FF88.
This is the commit point. A switch-off then follows the same watchdog rule
through hold release and reset. Without an install to start both ordinary
shutdown and an unsafe NOR busy timeout retain the running watchdog as a
fallback if ROM hangs. ROM calls have no software timeout.

After stopping drivers, RAM code switches stacks, sets IPMASK to 6, disables the MMU, divides the clock, suspends with argument zero, leaves the PLL,
zeros registers and uses RTI to the low ROM entry 0x110000.

The real factory first stage must unpack the staged code to 0x9000. L2 then requests the image
again and rewrites [0x4000, 0x7C000), directory page last, clearing the record CRC on success.
L2 leaves the staged settings and pointer intact on a matching layout. A base program leaves
the banks as found. Stock can use a surviving live bank, stopping at a torn item and later
collecting the valid prefix. Its restore path checks type, pointer and header, copies the tail
into bank 0 and consumes the pointer. A mark-only copy supplies no items, so stock starts
from defaults. This is inferred from the stock routines and tested with a synthetic installer.
A torn directory page can still defeat cable recovery. Never infer power-cut safety from the
fixed prefix or from a successful synthetic session.

## Timing bounds

The [shared clock](startup.md#the-shared-clock) counts 375,000 ticks per second.
A qualified Timer 0 disambiguates wraps of Timer 2 or its crystal /64
fallback, Timer 1. The RAM driver uses the same clock during NOR operations.
Recovery polls within the 65,536-count fine period even if Timer 0 fails.
A program should sample at least every 100 ms to tolerate that failure.
Subtract unsigned timestamps across wrap. Except for the short settle and companion check, blocking polls have a second
limit of one million iterations per millisecond of allowance,
including the short waits rounded up to 1 ms. That is more than the number of clocks per
millisecond even at the traced 480 MHz PLL. It protects against a frozen counter. Checks
made at poll boundaries can overrun by one polling interval.

| Operation | Timer limit and response |
|---|---|
| RF data and clock settling, keypad row settling | Two ticks per change with a 2,048-pass backstop. With a working timer these are minimum delays, about 2.7–5.3 µs depending on counter phase. |
| Timer 0 qualification | 256 fine ticks with a 12,288-pass cap at clock setup and before adding inferred wraps. A failure disables extension. |
| P33 | 1 ms per byte. Abort the frame on timeout. Record the failure, keep listening and retry each feed. |
| Protection lock | 1 ms per take or give, with a one-million-pass backstop. |
| UART1 TX | 100 ms per frame, polling the watchdog and time every 128 polls. A 15-byte frame at 9600 needs 15.625 ms. |
| UART1 RX | 30 bit times to idle. One second of silence in negotiation, one second per data attempt, checked after drawing and at least every 128 passes. The listener keeps serving new sessions. |
| Baud change | 300 ms with polling and drawing, discard, then echo. |
| SPI0 | 1 ms per byte. After a write command, even a partial one, require ready before returning to XIP. |
| NOR busy | 1 s per operation plus at most the final two-byte status transaction. A timeout exits from RAM to ROM without fetching XIP. Mask-ROM calls themselves cannot be preempted here. |
| SPI1 | 24 ticks (64 µs) per byte before GPIO retry. Reset waits 2, 2 and 120 ms, then 120 ms after sleep-out. Recovery checks these deadlines cooperatively and keeps serving UART. |
| Final display passes | Up to 4 s each for the last progress and the installer warning, only after the last data reply. Disable the display on timeout. |
| Power and delays | 50 ms stable off, 100 ms before dropping hold, 500 ms before the reset request and 10 ms fallback. Delay slices use a 1 ms target plus one tick of margin. |
| Consent | Sample both keys together for 2 s, polling in 5 ms intervals. An interrupted hold refuses. |
| Trial | 1.5 s of quiet before text. Incoming traffic cancels it. The crystal check and each diagnostic TX byte have a 10 ms ceiling. The live counter steps every second, # measures 2 s and star times a one-second gap with Timer 1. See [trial](trial.md) for the independent feed and abort limits. |
| ROM exit | At least 100 loop iterations and eight crystal-derived timer ticks for PLL settling, then stop the timers used. |

These bounds cover software polling. The watchdog period, ROM latency and real peripheral
latencies still need measurement. GPIO pixel shifting has a fixed number of writes per byte.
Small fixed instruction spacers inside polling loops do not decide whether a device is ready.

## Test coverage

GitHub runs `make test-public` and `make sizes` for both themes. Alongside
the demo, board, trial, linker and prefix checks, it boots the synthetic
receiver in the emulator. A small in-memory peer answers only the requested
ranges at 115200 baud. The tests check the four sector erases, page writes,
staged test loader and arrival at ROM. They compare the RAM and NOR records,
check the fields and recompute the CRC over bytes 2 through 79.

Other probes check four attempts on silence, a damaged last byte on page
readback, flash limits and select pins, SPI timeouts and DMA handling.
The receiver must reject a bad frame CRC, an oversized OTA entry, a directory
mismatch and a changed loader with fresh CRCs. Run
`make -j4 mutants-erase mutants-receiver` locally to plant nine faults.

The public cable tests also rebuild the two patch stubs, make and check
full synthetic images and run the sender through the compiled receiver to
ROM. A stand-in handles installer requests, cut transfers and resume.
Only the private suite adds the owner's cable host, complete 9600 baud
receiver transfers, settings bank selection,
interrupted restore, reset consent, power cuts and a stand-in installer.
Neither suite runs a real installer on a radio.

## Recovery prefix

`make test-prefix` compares the first 12 KiB of `build/app.bin` with
[`tests/prefix.sha256`](../tests/prefix.sha256) for the chosen theme and pinned
compiler. Program changes after that boundary leave the digest alone. If it
changes, check the toolchain and review the recovery changes before replacing
that theme's build digest. **Accepting a build digest proves nothing about a radio.**

The production packer and checker hash the first 12 KiB of the supplied app after
checking that the reconstructed image contains those exact bytes. The `mm9pdy` prefix
is recorded after its [first radio update](trial.md#observed-on-a-radio). `plain` is still
**unproven**. Each command prints the SHA-256 and its status. Only record a
factory-entry digest in `PREFIX_SHA256` in `tools/check.py` after an actual
update on that theme. Check [the wider risks](trial.md#acceptance-before-sole-use)
before relying on it for recovery. Never use a
trial image, synthetic loader build or emulator result for a radio pin.

For the lower-level `pack.py` and `check.py` only, pass `--theme plain` or `--theme mm9pdy` to require a specific theme. Without a
selector either recorded digest can match. Once a digest is recorded, an unmatched
prefix requires `--allow-prefix-change` on both pack and check, including the first
test of a second theme. This flag leaves the prefix marked unproven and does not
relax any image, loader or write-range check. Both commands refuse synthetic
loader pins and trial builds even with the override. They require the production
loader digest words, a chord flag of 1 at app offset `0x40` and its address
`0x1e00140` at offset `0x62`. If the entry layout differs, run `make clean`
and rebuild with the pinned compiler and Makefile flags.

The prefix holds startup, drivers, receiver and artwork. A change to any of them or to the toolchain
can mean a new radio trial. The offline private chain also tests
stock as a target, so it checks image integrity separately from the base prefix.

## Public image checks

`tools/cable.py` has no prefix override. Only an exact return to stock can
omit the base prefix. Before opening a port the tool checks both the
selected file and the way back. L2 always rewrites the program, even if
the directory matches. The flash payload starts at 0x1000 and ends at
0x7C000 exclusive. A longer write could destroy a per-radio record.
Only the program slot and two directory CRC pairs can differ from stock.
The SDK bundle, extracted loader, unpacked code and finished L2 each have
a SHA-256 pin. The SDK loader alone is unsafe for the Bluetooth identity.

The public sender serves only reads inside the file. It keeps the receiver
at 9600 baud. On resume it listens at 9600 without pinging. It answers the
installer's command 1 at 9600, then switches to 19200. Command 4 must
announce 0x78000 bytes. Success needs a subsequent program read and
command 3 with result zero. If the hand-off is unclear, assume a partial
write. See [if it stops](install.md#if-it-stops).

## Private inputs

With `OWNER_TOOLS` unset, image checks use `tmp/inputs/mm9pdy/tools` if
present and public checks otherwise. Set `OWNER_TOOLS=` to force public
checks. A specified folder or an existing default must be complete.
The full tests and `private_check.py` need the following scripts and data.
`br23_crypt.py`, `br23_flash.py`, `br23_loader.py`, `br23_ufw.py`, `guard.py`,
`base_builds.json`, `layout_facts.py`, `layouts.json`, `patches/patchbase.py`,
`kplug_update.py`, `build.py`, `version_name.py`, `emu/spi.py` and `br23_synth.py`.
They are absent from the public source. Set `OWNER_TOOLS` to their directory
to override the default given in the [README](../README.md).

Use the matching, unmodified 1 MiB stock dump or the exact inert stock NRF V0.27 container.
The private chain needs the full dump. These lower-level commands also
take a packed L2 file. They use the chip value in `tools/chip.py` by
default. The optional `--key-fd` reads hexadecimal text from an open
descriptor instead. Each example opens a fresh descriptor.
This example builds the theme with a recorded prefix. The inputs and output stay private.

```sh
make THEME=mm9pdy
python3 -B tools/pack.py --stock "$STOCK" --app build/app.bin --loader "$L2" --out "$OUTPUT" --key-fd 3 3<"$KEY_FILE"
python3 -B tools/check.py --stock "$STOCK" --app build/app.bin --image "$OUTPUT" --key-fd 3 3<"$KEY_FILE"
python3 -B tools/private_check.py --stock "$DUMP" --app build/app.bin --loader "$L2" --key-fd 3 3<"$KEY_FILE"
```

The packer pads the program with erased bytes to the original slot length and repairs both directory
CRC pairs. It verifies before creating a new output. The checker independently parses the result,
checks padding, loader pin and contents, reconstructs the full flash and compares every protected
range with the reference. For the short stock input the absent bytes are placeholders and cannot
be included in the outgoing area. Keep the output private. The container includes original system
bytes.

The private checker runs the following sequence twice, once for each base
wiring. The separate stock and factory loader harnesses keep their PD3 setup.
These runs cannot establish how stock chooses its pin on PA13 hardware.
The checker runs stock → demo → same demo → stock, carrying the previous flash forward.
It checks writes as well as final byte differences and requires an erase of the whole expected area
even when reinstalling the same image. It uses synthetic external storage. The first stage is
extracted from the supplied dump and executed, with no fallback to a preloaded L2. An unknown ROM
callback, an unexpected hand-off, an external write or any missing rewrite fails the run.
The stock path uses its own directory. The checker decodes the first-stage header and body
separately and models the ROM callback, aliases and dual-read timing. Two extra demo runs
substitute a live bank 1 and a full bank 0 in memory. Their app write audits allow only their
calculated tails. Three further runs target stock from a torn live bank, an erased VM and a damaged sole
copy, including the refusal and held-key retry. Each requires the correct copy after the
complete rewrite and an unchanged bank area. The stock and L2 write lists stay fixed.
Local tests use synthetic inputs and a stand-in for the factory and L2 stages.
On 31 December 2026 the private chain passed with the real stock dump, first
stage and L2 loader on both flash wirings. That is still an emulator result.
