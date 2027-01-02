# UV-5R Mini base

Run one freestanding C program on a Baofeng UV-5R Mini with the NRF V0.27 memory
map. The base provides a screen, keys, a clock, power control and a cable update
receiver. The plain UV-5R is a different, incompatible radio.

**Use at your own risk.** Losing power while the loader rewrites flash can leave
the radio needing an external programmer. Keep a backup and an independent way
to recover. This project is unsuitable for radio firmware. It has no RF or audio
drivers. Startup resets the RF chip, with no code to receive or transmit.
Silence on air is inferred and has never been measured.

## What has run on a radio

On one test radio the screen, keys, power switch and clock worked. Three
24-line diagnostic reports arrived in full over the cable at 9600 baud.
The flash responded on PA13.
The stock updater installed a program on the base, and Doom ran with sound.
The installed `mm9pdy` demo received stock at 9600, wrote flash and handed
over to the installer. Stock booted afterwards.

Only that recovery prefix has completed an update on hardware. Read the
[gaps](docs/gaps.md) before relying on it and the
[trial results](docs/trial.md#observed-on-a-radio) for the evidence.

## What a public clone can do

| Task | Available with public dependencies? | Requirements |
|---|---|---|
| Build either theme, inspect sizes, run `make test-link` | Yes | Linux, GNU Make, Python 3 with Pillow and [PI32v2 LLVM 23.1.6-2](https://github.com/tidelands/pi32v2-llvm/releases/tag/pi32v2-23.1.6-2). The linker tests reject initialised recovery data, constructors and unlisted or reserved program sections. They also check that linking from a parent project preserves the prefix. |
| [Preview a program](docs/program.md#preview-the-screen) with `make preview` | Yes | Add Python 3.11 or later, a host C compiler (`cc`) and both emulators below. Writes PNGs under `build/preview/`. |
| Run `make -j4 test-public` | Yes | Same requirements as preview. Checks the demo, preview, multi-file programs, cable tool, optional libraries, sizes, recovery prefix and parent link. |
| Run `make -j4 test`, the full `make -j4 mutants` or `make gallery` | No | The full suite adds the private host, settings recovery and installer tests. The gallery uses captures from these tests. |
| [Make, check or send an update](docs/install.md) | Needs external inputs | Exact NRF V0.27 stock and the SDK bundle. Sending needs pyserial and a cable. |

After `make THEME=mm9pdy`, run `python3 tools/cable.py install build/app.bin --stock FILE`.
**Read the [install guide](docs/install.md) first.** The sender has no radio trial yet.
It refuses unproven prefixes, including `plain`.
Releases contain [source only](docs/releasing.md).

## Build and test

From the repository root, run `make` and `make sizes`. The demo draws mountains
and shows the current key and frame count. Outputs are `build/app.elf`,
`build/app.map` and `build/app.bin`. Run `make THEME=mm9pdy` for the alternate
[artwork](docs/art.md). Pass the same theme to each Make invocation. The themes
share `build/`, so use separate checkouts to test both at once.
`make clean` removes only `build/`. The alternate design shows the owner's callsign.
Please use `plain` or your own design for your builds.

To [build your own program](docs/program.md), give Make one or more C files.
Define `void program(void)` once. For example, run
`make sizes PROGRAM="main.c view.c"`. Add `MODULES="x y"` to link libraries
listed by `make modules`. Use `MODULES=input` for [key events](docs/program.md#key-events).
Each build checks the first 12 KiB before it publishes `build/app.bin`.

The tests use two GPL-3.0 emulators by path. Neither is bundled.

| Variable | Default | Checkout |
|---|---|---|
| `PI32V2_LLVM` | `~/toolchains/pi32v2-llvm-23.1.6-2/pi32v2-llvm-23.1.6-2-linux-x64/bin` | Toolchain above |
| `CPU_EMU` | `~/git/pi32v2-emu` | [pi32v2-emu](https://github.com/pskillen/pi32v2-emu) at `2b37a8b597b3b59105198cf8f7b0113fed985dfc` |
| `MINI_EMU` | `~/git/uv5rmini-emu` | [uv5rmini-emu](https://github.com/pskillen/uv5rmini-emu) at `161aeb84c610e2bc383e315d44ce5cc5e14551c9` |
| `OWNER_TOOLS` | `tmp/inputs/mm9pdy/tools` | Private scripts, unused by the public checks |

Override paths on the command line or export them in your shell. For example,

```sh
make -j4 test-public PI32V2_LLVM=/opt/pi32v2/bin \
    CPU_EMU="$HOME/src/pi32v2-emu" MINI_EMU="$HOME/src/uv5rmini-emu"
```

GitHub runs `make test-public` and `make sizes` in both themes on every pull request
and every push to `main`. It checks the demo, display, keys, artwork, startup,
watchdog, timers and trial reports. A [synthetic update](docs/update.md#test-coverage)
checks the receiver through staging and ROM entry, including refusals for a
bad frame CRC, oversized entry, wrong radio layout or wrong loader. It also
checks read retries, flash limits, page readback, the hand-off record and
the first 12 KiB of each build. Public tests make and check complete synthetic
images and run the sender. Private tests add the owner's host, settings
recovery and interrupted writes.
GitHub runs neither the private suite nor the mutation groups.

The public groups are `test-public-input`, `test-modules`, `test-link`, `test-prefix`, `test-public-preview`,
`test-public-display` (also `test-display`), `test-public-board`, `test-quiet`, `test-public-guards`, `test-public-receiver`,
`test-public-cable`, `test-public-art`, `test-public-clock`, `test-clock-trial`, `test-gap`,
`test-gap-degraded` and `test-trust-report`. Public mutation groups are
`mutants-erase`, `mutants-receiver`, `mutants-trial`, `mutants-trust`, `mutants-gap`,
`mutants-gap-degraded`, `mutants-trust-report`,
`mutants-clock-trial`, `mutants-stopwatch`, `mutants-screen` and `mutants-report`.
Each checks that a deliberate fault fails its test after the original passes.

Read [writing a program](docs/program.md), [startup and memory](docs/startup.md),
[recovery](docs/update.md), the [decisions](docs/decisions.md),
the [gaps](docs/gaps.md) and the [source ledger](docs/SOURCES.md).

## Acknowledgements and licence

Thanks to Sean's [Open UV-5R Mini](https://github.com/MegaTheLEGEND/Open-UV5R-Mini)
for identifying PA13 as flash select and the watchdog reset during hand-over
(hardware findings, no code). See the [original findings](docs/SOURCES.md#v027-wiring-and-rom-entry-corrections).

[MIT licence](LICENSE).
