# SPDX-License-Identifier: MIT
"""Attribute LLD input sections once. Symbols within them overlap those bytes."""
from pathlib import Path
import sys

owners = dict(arg.split("=") for arg in sys.argv[1:])
cost = {name: [0, 0] for name in [*owners.values(), "helpers"]}
seen = set()
sections = {}
section = None
for line in Path("build/app.map").read_text().splitlines():
    fields = line.split()
    if len(fields) != 5:
        continue
    address, _, size, _, name = fields
    if name == ".symtab":
        break
    if name in (".program", ".data", ".fill", ".bss"):
        section = name
        sections[name] = int(address, 16), int(size, 16)
    if ":(" not in name:
        continue
    obj = name.split(":(")[0]
    size = int(size, 16)
    if section not in (".program", ".data", ".bss"):
        if obj in owners:
            sys.exit(f"{obj} in unexpected section {section}")
        continue
    if obj in owners:
        part = owners[obj]
        seen.add(obj)
    elif section == ".program" and obj in ("build/board.o", "build/lcd.o"):
        part = "helpers"
    else:
        sys.exit(f"Unknown input {name} in {section}")
    # Initialised data needs both a load image and a home in RAM.
    if section != ".bss":
        cost[part][0] += size
    if section != ".program":
        cost[part][1] += size

if seen != owners.keys():
    sys.exit(f"Missing from link map: {sorted(owners.keys() - seen)}")
start, code = sections[".program"]
data, initial = sections[".data"]
bss, zero = sections[".bss"]
flash = code + initial
ram = bss + zero - data
if Path("build/app.bin").stat().st_size != 0x3000 + flash:
    sys.exit("Program size in link map disagrees with build/app.bin")
# The .fill marker is at the last slot byte. Static RAM stops at the stack.
free = sections[".fill"][0] + 1 - start - flash, 0x29d00 - bss - zero
payload_flash, payload_ram = map(sum, zip(*cost.values()))
cost["padding"] = flash - payload_flash, ram - payload_ram
cost["used"] = flash, ram
cost["free"] = free
print(f"{'Bytes':16} {'Flash':>8} {'RAM':>8}")
for part, (f, r) in cost.items():
    print(f"{part:16} {f:8} {r:8}")
