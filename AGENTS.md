# Working here

Keep UV-5R Mini base independent. Use the [source ledger](docs/SOURCES.md).
Do not consult other firmware projects, with two exceptions from the owner:
a coordinator may send someone to read the owner's stock firmware notes for
facts, never vendor code, and the owner's own code in the Doom port may be
reused. Its engine is other people's GPL code. Record new board evidence in
the ledger before changing pin assignments.

Work offline. Never open devices or commit dumps, loader bytes or
generated images. The chip key has one copy, in `tools/chip.py`. Refer to
it, never repeat it. Use the emulators by path and keep their caches in build/.
Keep [releases](docs/releasing.md) source only.

For startup or recovery changes, preserve the fixed prefix and the RAM-only
SPI0 call chain. Read [the write limits](docs/update.md) before changing any
address or length. Run `make sizes` and `make test-public`. Run `make test`
with the private support scripts. A build alone cannot produce a cable update.
