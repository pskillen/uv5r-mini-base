# Install over a cable

**This tool has not been tried on a radio.** The [radio trial](trial.md#observed-on-a-radio)
used a different sender. A power cut during the last directory page can leave
the cable unable to recover the radio. Keep a full backup of this radio and
an external programmer. Recovery after a crash is [unproven](gaps.md).

## What you need

- A UV-5R Mini with original suffix **NRF**, Hardware **V1.7** and Firmware
  **V0.27**. Record all three before replacing stock. The cable cannot tell
  which radio answered. Stop if unsure. Never try files to find a match.
- Your own unmodified `stock-nrf-v0.27.ufw` (504,832 bytes). **Baofeng does
  not publish this file.** Copies in circulation are unofficial. The tool
  checks the full SHA-256. A matching 1 MiB stock dump also works. Keep
  both private. The short file cannot replace a full backup.
- A charged battery, a compatible K-plug programming cable and Python 3.
  Install pyserial for sending with `python3 -m pip install pyserial`.
  Making and checking files use only Python's standard library.
- Nothing to do for the chip key. Every known Mini uses the one in
  [chip.py](../tools/chip.py). If yours differs, the tool says "not for
  this radio" and you change it there.
- The original JieLi AC695N SDK 3.1.0 loader bundle. On first use the tool
  shows the pinned address and asks before downloading 217,882 bytes.
  **This is a third party's copy with no licence stated.** To work offline
  add `--sdk /path/to/ota_all.bin`. The tool checks the bundle, extracts and
  patches the loader, then checks the packed L2 hash. It rechecks downloads
  in `build/sdk/` on every use.

## Install your program

[Build](../README.md#build-and-test) with `make THEME=mm9pdy` and your usual
`PROGRAM=...` if needed. This theme shows the owner's callsign. Only its
first 12 KiB have completed an update on hardware. The sender refuses
`plain`, trial builds, synthetic builds and changed recovery code.

1. Plug the USB end into the computer. **Leave the radio end out.**
   Some drivers pulse the control lines when opening a port. That can
   key the transmitter even though the tool holds DTR and RTS low.
2. Run this from the repository root, replacing `FILE` with your stock path.

   ```sh
   python3 tools/cable.py install build/app.bin --stock FILE
   ```

   Add `--dry-run` to check the update and the return to stock without
   saving either file or opening a port. The SDK prompt still applies.
   With one port the tool names it. Otherwise check the list and use
   `--port PORT`. The default is 9600 baud. `--rate 115200` is unproven.
3. Check the port and the original version details. From off, hold PTT-A
   and `=`, switch on, then release. **Only when UPDATE is showing**, enter
   the three details followed by `yes` on one line. Sending to the normal
   program can have unknown effects. Wait for **Port open**, then connect
   the radio within a minute.
4. Leave power and cable connected through restart. Allow several minutes.
   Even a reinstall rewrites the whole program. Check the new program
   starts and check your settings. Settings can be lost.

The tool prints paths to the checked update and return file in
`build/cable/`. Keep them private. Save them elsewhere before `make clean`.
To make and send separately, use

```sh
python3 tools/cable.py make build/app.bin --stock FILE --out build/update.ufw
python3 tools/cable.py send build/update.ufw --stock FILE
```

## If it stops

- **No answer** — check the port, cable and screen. If UPDATE is still
  waiting, repeat the normal steps. Never send to a running program.
- **0x01, 0x8A, 0x8F or 0x90** — stop. Check the radio, stock file and
  flash layout. NO FLASH means the receiver could not identify the chip.
- **0x83** — read the screen. SETTINGS DAMAGED means the last settings
  copy may be at risk. Preserve it and read [settings recovery](update.md#settings).
  A read-back, protection or hand-off fault can give the same code.
  FAILED is never a reason to reset settings.
- **0x86, 0x87 or another transfer error** — check the cable and file.
  Once the installer announces a write, assume flash may be partly erased.
  Leave power on until activity stops. Follow the message for that stage.
- **Cut during the installer** — if the radio restarts into the installer
  it can show a blank screen. Use the exact file printed earlier and the
  original rate. With the radio off and disconnected, run
  `python3 tools/cable.py send UPDATE.ufw --stock FILE --resume`.
  Confirm the original details. When the port opens, connect the radio
  and switch on without keys. This listens without pinging and serves the
  file again from the start. If the installer never answers and UPDATE
  is unavailable, a torn directory may require opening the case and
  restoring this radio's own backup with a programmer.

## Return to stock

Use the same normal UPDATE steps with
`python3 tools/cable.py restore --stock FILE`. Or use `send` with the saved
`stock-….ufw` and `--stock FILE`, which needs no SDK. This restores the
program. It cannot recover lost settings or repair a torn directory.

## Writing your own flasher

Start with [cable.py](../tools/cable.py) for the order of checks.
[layout.py](../tools/layout.py) pins the stock slot, protected entries and
loader. [loader.py](../tools/loader.py) builds L2 from the SDK and the
[patch sources](../tools/loader_patches/). [pack.build](../tools/pack.py)
makes the image. [check.verify](../tools/check.py) independently reads it
back and compares it with stock and the supplied program. A saved file
contains the whole padded slot. Its checksums cannot prove who wrote it.
Send only your own files.

[sender.Session](../tools/sender.py) handles the [wire protocol](update.md#cable-path)
without serial I/O. See the [in-memory tests](../tests/cable_tool.py) for
the receiver, restart and refusal cases. Keep the exact program size check.
Some other versions share a layout and can erase the program before
detecting the wrong file.
