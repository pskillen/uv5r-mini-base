# Recovery artwork

The reusable build and converter default to `plain`, with no callsign. Select the owner's
Glasgow design explicitly with `make THEME=mm9pdy`. The setting applies to the entire image,
including the chord and program-call paths. A fresh invocation without the setting reverts to
plain. The Glasgow artwork displays the owner's callsign. Please use `plain`
or your own design for your projects.

## What the screen means

- **Waiting for cable** means UART1 is listening at 9600. It starts listening before panel reset.
- **Receiving** shows how much of the 15,880-byte installer entry has arrived, including its
  header. The 112-pixel track advances on accepted replies. Metadata, retries and corrupt frames
  do not count. The installer later handles the full firmware transfer.
- **Starting installer** includes a warning to keep power on. This starts after the loader checks
  and VM selection. The base cannot display progress after control passes to the ROM.
- **Failed / Try again** means the app stage refused the transfer or staging failed. It listens
  again at 9600. A missing or unresponsive screen does not prevent that retry.
- **No flash / Try again** means the driver could not establish a usable flash
  connection. The cable reports 0x8A. No write has started.
- **Settings damaged** means no live bank was found and the remaining backup failed
  verification. Recovery has refused the update. See the [reset procedure](update.md#settings)
  before trying the displayed PTT-B and MENU combination.

## Replacing the pictures

The pixel source in `art/screens.py` uses a palette and integer coordinates. It draws its own
letters. No font or external branding file is needed at build time. To add a theme, supply
a 128×128 indexed image for each state in `paint` and register the top of its 36-row status
strip in `art/convert.py`. Keep the remaining pixels identical. The receiving track occupies
columns 8–119 and rows 23–30 within that strip. Index 4 fills it. The converter separates
the background from the six sets of lettering. Use one ink per horizontal
band, at most 14 pixels high, with blank space between glyphs. The RAM atlas
holds 92 shared rows followed by six 36-row strips. It emits a header under `build/` and the linker
enforces 1 KiB of space left in the 12 KiB recovery prefix.

The converter minimises the background token stream, then shares glyphs and
runs of identical columns across strips. The decoder in `src/art.c` processes
up to eight literal or copy tokens, clears 256 bytes, or paints one stamp per
turn. It checks input lengths, copy distances, stamp indices and output bounds.
Only the low three bits of each pixel select a palette entry. A structurally valid change can alter visible pixels. Artwork cannot change the
protocol, choose a destination or start the installer.

UART polling runs between drawing steps. A step handles one setup command group, 32 pixels
of a clear or repaint, or at most four progress columns by eight pixels. Reset delays use
shared clock deadlines. A stalled SPI1 transfer can replay one window over GPIO. A decoder or
panel failure turns off the light so that a stale picture cannot give misleading instructions.

A new request records the desired state and the number of accepted columns. The current
pass always finishes, even if the host was already pinging at reset. Restarting
the pass on each progress update could leave a slow panel dark for a whole
download. The first complete
pass lights the screen. Subsequent passes replace only the status strip. The renderer
fills the bare track in small increments after the pass, catching up to the latest count.
A slow screen can skip intermediate counts. It never credits a rejected block.

After the last installer reply, with no outstanding request, recovery finishes the progress
bar. It completes the installer warning before the first settings repair or staging write.
Each finish has a four-second ceiling for a faulty panel, with watchdog and switch service.
No artwork runs during staging. See [power handling](update.md#hand-off).

## Reviewing a change

With the [private test scripts](update.md#private-inputs), run `make -j2 gallery`
to generate the contact sheet and native and 4× PNGs in `tmp/reports/art/`.
Both shipped themes include the settings prompt in the sheet and as separate images.
The shipped designs come from emulator captures. The two alternatives use
the pixel source at the same RGB565 precision. The receiving sample follows 8,192 accepted bytes.

`make test-art` and `make test-plain` also need the private scripts. They exercise both buses,
failure and retry, progress and hand-off using a synthetic loader pin. The tests compare the actual panel to the source and
the fixed SHA-256 digests in `tests/art.sha256`. The slow-panel check uses the private cable host
from the start of panel setup, inserts a delay into each GPIO bit and measures both the
drawing steps and DMA service. Hash the 16,384 little-endian RGB565 words
in row order. Review changed pixels before accepting new digests. These checks measure time in
the 48 MHz emulator model. Check readability and cable timing on each board.
