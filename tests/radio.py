# SPDX-License-Identifier: MIT
"""Shared setup for tests using only the public emulators."""
from binascii import crc_hqx
from pathlib import Path
import struct
import sys
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
APP = (ROOT / "build/app.bin").read_bytes()


# Test pattern selected by SYNTHETIC_LOADER in src/hash.c.
LOADER = bytes(i % 251 for i in range(15848))
APP_SLOT = 0x77ac8


def frame(command, payload):
    """docs/update.md, Cable path. CRC-16/XMODEM starts at zero."""
    body = struct.pack("<2sHB", b"\xaa\x55", 1+len(payload), command) + payload
    return body + struct.pack("<H", crc_hqx(body, 0))


class RadioTest(unittest.TestCase):
    def setUp(self):
        # Stable even when one test runs alone, in a different order, or
        # under the mutation runner. No shared sequence of previous boots.
        from model import timer_phase
        name=f"{type(self).__name__}.{self._testMethodName}"
        seed=zlib.crc32(name.encode())
        token=timer_phase.set((seed&65535,(seed>>16)&127))
        self.addCleanup(timer_phase.reset,token)
