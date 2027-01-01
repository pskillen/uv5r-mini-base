# SPDX-License-Identifier: MIT
"""Shared setup for tests using only the public emulators."""
from pathlib import Path
import sys
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
APP = (ROOT / "build/app.bin").read_bytes()


class RadioTest(unittest.TestCase):
    def setUp(self):
        # Stable even when one test runs alone, in a different order, or
        # under the mutation runner. No shared sequence of previous boots.
        from model import timer_phase
        name=f"{type(self).__name__}.{self._testMethodName}"
        seed=zlib.crc32(name.encode())
        token=timer_phase.set((seed&65535,(seed>>16)&127))
        self.addCleanup(timer_phase.reset,token)
