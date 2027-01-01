# SPDX-License-Identifier: MIT
"""Synthetic stock fixtures for tests with the private support scripts."""
from dataclasses import replace
import os
import secrets
from radio import RadioTest, ROOT, APP
from layout import NRF, br23_ufw, digest, crc, END
import br23_synth

LOADER = bytes(i % 251 for i in range(15848))
BANK = b"\x55\xaa\xaa\x55" + bytes([crc(b"abc") & 255, 17, 48, 0]) + b"abc"


def fixture():
    secret = secrets.randbits(16)
    raw = bytearray(br23_synth.build(**br23_synth.V027, chipkey=secret))
    raw[0x94000:0x95000] = BANK.ljust(4096, b"\xff")
    raw[0x9c000:0xa4000] = b"\xff"*0x8000
    raw[0xfa000:0xfe000] = b"\xff"*0x4000
    raw = bytes(raw)
    inert = br23_ufw.pack(raw, END)
    spec = replace(NRF, stock_sha=digest(inert), loader_sha=digest(LOADER),
                   app_sha=digest(br23_synth.mk_app(NRF.slot)))
    return raw, inert, secret, spec


def prefix_flags():
    # Only the branded factory prefix has a radio observation.
    theme=os.environ.get("THEME","plain")
    return dict(theme=theme,allow_prefix_change=theme=="plain")
