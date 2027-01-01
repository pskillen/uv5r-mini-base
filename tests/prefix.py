# SPDX-License-Identifier: MIT
"""Build reproducibility only. Radio observations live in tools/check.py."""
from hashlib import sha256
from pathlib import Path
import sys

theme = sys.argv[1]
pins = Path("tests/prefix.sha256")
expected = {name: value for value, name in map(str.split, pins.read_text().splitlines())}
actual = sha256(Path("build/app.bin").read_bytes()[:0x3000]).hexdigest()
if actual != expected[theme]:
    sys.exit(f"{theme} recovery prefix changed (first 12 KiB of build/app.bin)\n"
             f"expected {expected[theme]}\n"
             f"actual   {actual}\n"
             f"Check the pinned toolchain and review the recovery changes. "
             f"To accept this build, replace only the {theme} digest in {pins}. "
             "This proves nothing about a radio.")
print(f"PASS {theme} recovery build SHA-256 {actual}")
