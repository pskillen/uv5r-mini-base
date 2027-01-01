# Gaps

What is missing or unproven, roughly in the order you would meet it. The
[radio results](trial.md#observed-on-a-radio) say what has been shown.

## Installing

- A public clone cannot install anything. Packing needs private scripts, exact
  stock, the loader and the radio's key. We publish no cable sender.
- Most tests need the same private scripts.

## Not shown on a radio

- A way back from a crashed or hung program. The one completed update is
  inferred to have started from PTT-A and `=` at power-on with a healthy demo
  installed, as the demo has no other way in. It has not been tried after a
  crash. The watchdog period is unmeasured.
- Settings and FM presets surviving an update.
- An update at 115200 baud.
- The `plain` build. Its recovery prefix is not recorded.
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
