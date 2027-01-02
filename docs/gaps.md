# Gaps

What is missing or unproven, roughly in the order you would meet it. The
[radio results](trial.md#observed-on-a-radio) say what has been shown.

## Installing

- The [cable tool](install.md) has no radio trial. It needs exact V0.27 stock,
  the SDK bundle and a configured chip value. An unset value stops the tool.
  The cable cannot identify the connected radio.
- Baofeng does not publish the stock file. The third-party SDK copy has no
  stated licence. Its availability and the real loader build need checking.

## What GitHub checks

- Both themes build. GitHub checks sizes, linker limits, the 12 KiB build
  digest, the demo, board and trial probes, and a [synthetic cable update](update.md#test-coverage)
  through staging and ROM entry. It checks read retries, flash bounds,
  page readback and the hand-off record. It tests rejection of a bad frame
  CRC, an oversized entry, a different layout and a different loader.
- Public tests also build and check synthetic files, run the sender and test
  resume with a stand-in installer. Only the private suite runs the owner's host,
  settings restore, interrupted writes and the simulated installer chain.
  Mutation groups run locally. No test here proves recovery on a radio.
- The `mm9pdy` prefix can grow by only 88 bytes before the linker refuses.

## Not shown on a radio

- A way back from a crashed or hung program. The one completed update is
  inferred to have started from PTT-A and `=` at power-on with a healthy demo
  installed, as the demo has no other way in. It has not been tried after a
  crash. The watchdog period is unmeasured.
- Settings and FM presets surviving an update.
- An update at 115200 baud.
- The `plain` build. It has a build digest only.
- A radio with flash select on PD3. PA13 is probed first with PD3 undriven, so
  such a radio could be misread.
- Power loss while the loader rewrites flash. Expect to need a programmer.
- Two [clock faults](startup.md#the-shared-clock) that can add false time. Neither
  has been seen.
- Memory protection at entry from a caller, DMA cursor behaviour, what the mask
  ROM does to SPI0, electrical levels and RF silence.

## Known trap

- Connect the cable after switching on. With the radio off and the cable in,
  key presses once restarted an update screen repeatedly. That was another
  firmware's, and the base has no recorded result.

## Missing tests

- MENU from the trial with Timer 0 stuck.
- A case showing that the emulator's P33 bank check can fail.
- A flash ID with capacity above 1 MiB, which recovery should refuse.
- `mini_rows` failing part way on a display control fault.
- IPMASK held at 6 during the protection writes before staging.
- The last release of the memory protection lock failing.
