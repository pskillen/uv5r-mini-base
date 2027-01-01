# Decisions

What was chosen, why and when. The linked pages describe the behaviour.

| Date | Decision | Reason |
|---|---|---|
| 28 Dec 2026 | Write our own base in its own repository instead of building on Sean's Open UV-5R Mini. Consult no other firmware projects. | Any program can reuse it, and the project can be published with its own code only. |
| 28 Dec 2026 | Keep the factory first stage and replace only the app slot. | The first stage runs the installer that [recovery](update.md) depends on. |
| 28 Dec 2026 | Keep the inherited bus clock instead of copying stock's clock setup. | Fewer changes, and it matched the timer rate measured on a radio. Stock's dividers do not apply. |
| 28 Dec 2026 | The callsign artwork is a theme. `plain` is the default. | Other people should not build a radio that shows the owner's callsign. |
| 28 Dec 2026 | Hold power on during recovery, although stock's update mode releases it. | A released hold could drop the radio mid-update. The cost is that only polling can switch it off. |
| 28 Dec 2026 | Refuse an update when the only settings copy is damaged, with a [held-key override](update.md#settings) that needs no earlier refusal. | The copy may be the only one, so it is not discarded unasked. Settings are minor or regenerated, though, and losing cable recovery is worse. A refusal remembered in RAM died on power cycle. |
| 28 Dec 2026 | A watchdog or timer fault found at start-up goes to update mode, not to the ROM or the program. | The cable needs no P33. Leaving for the ROM guaranteed there was no cable. |
| 29 Dec 2026 | Probe the flash ID on PA13, then PD3, before any write. | Stock picks either from a byte whose source is unknown. |
| 29 Dec 2026 | Open the memory protection before the first write, not at the jump. | A failure there then costs no write and the listener can retry. |
| 30 Dec 2026 | The second timer must [prove itself](startup.md#the-shared-clock) before it counts wraps, and a stopped main timer must fall back. | In fault tests an unchecked second timer invented time, which broke updates and let the held-key settings reset pass too soon. |
| 31 Dec 2026 | Record a recovery prefix only after an update on a radio. | A build or an emulator pass cannot show that the receiver works. |
| 1 Jan 2027 | MIT licence. | Easy to build on, and usable inside a GPL program. |
| 1 Jan 2027 | [Releases](releasing.md) are source only. | An installable file holds stock bytes and a vendor loader. |
| 1 Jan 2027 | Start the public history with one clean commit. | To keep Open UV-5R Mini, the loader the project began on, out of the public history. A comparison found none of its code in this base's own history. |
| 1 Jan 2027 | Call it a base, not a loader. | Here "bootloader" means Baofeng's. |
