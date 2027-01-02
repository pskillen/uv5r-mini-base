# Install over a cable

**This tool has not been tried on a radio.** The [radio trial](trial.md#observed-on-a-radio)
used another sender. Keep a full backup of this radio and an external
programmer. A cut during the last directory page can make cable recovery
impossible. Recovery after a crash is [unproven](gaps.md).

## What you need

- A charged battery, a K-plug programming cable and Python 3. Install
  pyserial for sending with `python3 -m pip install pyserial`.
- Your own unmodified `stock-nrf-v0.27.ufw` (504,832 bytes). **Baofeng
  does not publish this file.** Copies in circulation are unofficial.
  A matching 1 MiB stock dump also works. Keep both private. The short
  file cannot replace a full backup.
- For the first download only, the tool shows the address and asks
  permission to fetch the JieLi AC695N SDK 3.1.0 loader bundle.
  **This is a third party's copy with no licence stated.**

## Install your program

1. [Build](../README.md#build-and-test) with `make THEME=mm9pdy` and your
   usual `PROGRAM=...` if needed. Only this theme's recovery code has
   completed an update on hardware. It shows the owner's callsign.
   **`make clean` removes the SDK cache and saved files under `build/`.**
2. Plug in USB only. Leave the radio end out. A driver pulse when the
   port opens can key the transmitter even with DTR and RTS held low.
3. Check and record the UV-5R Mini's original suffix **NRF**, hardware
   **V1.7** and firmware **V0.27**. The cable cannot identify the radio.
   Stop if unsure. From the repository root, replace `FILE` with your stock path.

   ```sh
   python3 tools/cable.py install build/app.bin --stock FILE
   ```

4. Check the port and file. Hold PTT-A and `=`, switch on, then release.
   **UPDATE must be showing.** Never send to the running program. Type
   `yes`, wait for **Port open**, then connect the radio within a minute.
5. Leave power and cable connected through restart. Allow about 5¼ minutes
   at 9600 baud for the receiver then 19200 for the installer. Even a
   reinstall rewrites the program. Check boot and settings. Settings can be lost.

Keep the printed return and update files in `build/cable/` private.
Copy them somewhere safe. With several ports, choose one with `--port PORT`.
Use `--sdk /path/to/ota_all.bin` to work offline. Add `--dry-run` to check
both files without saving them or opening a port. SDK permission still applies.

To choose an output path and send later, run these commands separately.

```sh
python3 tools/cable.py make build/app.bin --stock FILE --out build/update.ufw
python3 tools/cable.py send build/update.ufw --stock FILE
```

## If it stops

- **No answer** — check the port and cable. If UPDATE is still waiting,
  repeat the normal steps.
- **0x01, 0x0B, 0x8A, 0x8F or 0x90** — stop. Check the radio, stock file
  and layout. Never try another version. With 0x8F the installer may have
  written the settings copy back already.
- **0x83** — check the screen. SETTINGS DAMAGED means the last settings
  copy may be at risk. Preserve it and read [settings recovery](update.md#settings).
  Staging, protection or read-back can also fail. FAILED never authorises a reset.
- **Cut or transfer error** — flash may be partly erased. Keep power on
  until activity stops. Check the cable. If the installer restarts, the
  screen may stay blank. With the radio off and disconnected, run the
  printed `send --resume` command. Check the port, file and short SHA-256
  against the interrupted run, even for stock. The tool cannot tell which
  file you used before. Type `yes`. At **Port open**, connect and switch
  on without keys. The installer reads again from the start. If neither
  it nor UPDATE answers, you may need the programmer and this radio's backup.

## Return to stock

Follow the normal UPDATE steps with `python3 tools/cable.py send STOCK_RETURN --stock FILE`.
Use the saved `stock-….ufw` for `STOCK_RETURN`. This needs no SDK. If you lost it,
run `python3 tools/cable.py restore --stock FILE`. Neither route repairs a
torn directory or recovers lost settings.

## Writing your own flasher

Start with [cable.py](../tools/cable.py). [layout.py](../tools/layout.py) pins
the stock hash, exact program slot and protected entries. Other versions can
share a layout and erase the program before detecting a mismatch. The chip
key lives in [chip.py](../tools/chip.py). [loader.py](../tools/loader.py)
checks the bundle in `build/sdk/` on every use, verifies the packed and unpacked
loader, applies the [patches](../tools/loader_patches/) and checks the L2 hash.
[pack.py](../tools/pack.py) builds the file. [check.py](../tools/check.py)
independently checks the finished bytes. Checksums cannot prove authorship.
Send only your own files.

[sender.Session](../tools/sender.py) handles the [protocol](update.md#cable-path)
without serial I/O. See the [tests](../tests/cable_tool.py) for both stages,
interruptions and refusals.
