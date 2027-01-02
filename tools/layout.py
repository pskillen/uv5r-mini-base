# SPDX-License-Identifier: MIT
"""Public layout facts. No per-radio data."""
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import os
import sys

import chip
from chip import enc, jl_crc16 as crc, sfc_cipher
from ufw import require

ROOT = Path(__file__).resolve().parents[1]

OWNER = os.environ.get("OWNER_TOOLS")
if OWNER is None:
    default = ROOT / "tmp/inputs/mm9pdy/tools"
    OWNER = str(default) if default.exists() else ""
PRIVATE = bool(OWNER)
if PRIVATE:
    # Same complete support tree as make test. A typo must never drop checks.
    files = """br23_crypt.py br23_flash.py br23_loader.py br23_ufw.py guard.py base_builds.json
               layout_facts.py layouts.json patches/patchbase.py kplug_update.py build.py
               version_name.py emu/spi.py br23_synth.py"""
    try:
        for name in files.split():
            if not (Path(OWNER) / name).is_file():
                raise ImportError(f"missing {name}")
        sys.path.insert(0, OWNER)
        import br23_ufw
        import guard
        IMAGE_ERRORS = (ValueError, guard.GuardError, br23_ufw.Fail, br23_ufw.Refused)
    except (ImportError, AttributeError, OSError, ValueError, SyntaxError) as error:
        raise SystemExit(f"Invalid OWNER_TOOLS folder {OWNER}: {error}") from None
else:
    import ufw as br23_ufw
    import ufw as guard
    IMAGE_ERRORS = (ValueError,)


@dataclass(frozen=True)
class Layout:
    slot: int
    app_sha: str
    stock_sha: str
    loader_sha: str
    loader_len: int
    protected: tuple


# Pin the exact slot too. Some other Minis (V0.04 and V0.05) share
# protected entries and a loader that cannot tell the two programs apart.
NRF = Layout(
    0x77ac8,
    "8bc3824add4b507ea4f467356d24e2e60bbe1f021b740d1838ef5e5980339c4b",
    "811b4b37253e0685c7efbd3ff0a24aac2bcad223e5453d95b5bfc3f42c089128",
    "957bb486bb1d8cb5c971e366cd5c45a6da3c64fe611203096b56bb799ab02372",
    15848,
    (("VM", 0x94000, 0x6a000, 0x2074), ("PRCT", 0x1000, 0x93000, 0x48f9),
     ("BTIF", 0xfe000, 0x1000, 0xf13a)))
START, END, SIZE = 0x4100, 0x7c000, 0x100000


def digest(data):
    return sha256(data).hexdigest()


def stock(source, secret, spec=NRF):
    """Accept the exact inert reference, or its full dump counterpart."""
    if len(source) == SIZE:
        raw = source
        reference = br23_ufw.pack(raw, END)
    else:
        reference = source
        require(digest(source) == spec.stock_sha, "wrong stock container")
        payload = br23_ufw.entries(source)["flash.bin"]["data"]
        raw = bytes([255])*4096 + payload + bytes([255])*(SIZE-END)
    require(digest(reference) == spec.stock_sha, "unrecognised stock flash area")
    try:
        layout = guard.layout(raw, secret)
    except ValueError:
        raise ValueError("not for this radio: chip key does not fit the stock file") from None
    p = layout["parsed"]
    require(layout["rt_base"] == 0x1e00100 and layout["app_at"] == START and
            layout["app_end"] == START + spec.slot and layout["app"]["at"] == 0x4020 and
            digest(p["app"]) == spec.app_sha, "expected stock NRF V0.27")
    require(tuple((e["name"], e["off"], e["size"], e["hcrc"]) for e in p["apps"][2:5])
            == spec.protected, "protected layout mismatch")
    require((START + spec.slot + 4095) & ~4095 == END <= 0x93000, "unsafe sector end")
    return raw, p


def credentials(ap):
    ap.add_argument("--stock", type=Path, required=True)
    ap.add_argument("--app", type=Path, required=True)
    ap.add_argument("--key-fd", type=int, help="override with an open descriptor containing hexadecimal text")


def read_secret(fd=None):
    if fd is None:
        require(chip.CHIP_KEY is not None, "chip key is unset in tools/chip.py. This checkout cannot make or check updates.")
        require(0 <= chip.CHIP_KEY < 65536, "invalid chip key in tools/chip.py")
        return chip.CHIP_KEY
    try:
        value = int(os.read(fd, 32).strip(), 16)
    except ValueError:
        raise ValueError("invalid descriptor contents") from None
    require(0 <= value < 65536, "invalid descriptor contents")
    return value
