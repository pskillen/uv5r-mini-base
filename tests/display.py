# SPDX-License-Identifier: MIT
import unittest
from radio import RadioTest, APP, ROOT
from model import boot, ready, until, cable_tool
from uv5rmini_emu.mini import KEYS


def read(h, name):
    symbols = (ROOT/"build/app.map").read_text().splitlines()
    (at,) = [int(line.split()[0],16) for line in symbols if line.endswith(" "+name)
             and 0x6000<=int(line.split()[0],16)<0x29d00]
    return int.from_bytes(h.peek(at, 4), "little")


def ping(h):
    cable = cable_tool()
    ready(h)
    uart = h.uarts[1]
    uart.receive(cable.frame(6, b""), 9600)
    until(h, lambda: bool(uart.tx), 2000000)
    assert uart.tx == cable.frame(1, b"")
    assert not h.int_flash.writes and not h.ext_flash.writes


class Board(RadioTest):
    def test_demo_and_keys(self):
        h = boot(APP)
        self.assertEqual(h.pc, 0x1e00100)
        h.poke(0x6000, b"\x5a"*268)
        until(h, lambda: read(h, "frame") == 2)
        self.assertEqual(read(h, "initial"), 1)
        self.assertEqual(h.core.get_reg("icfg") & 0x300, 0)
        self.assertEqual(h.lcd.frame[35*128+86], 0xfeca)
        self.assertGreater(len(set(h.lcd.frame)), 12)
        self.assertTrue(h.gpio.level(0x17))
        self.assertEqual(h.edges, 0)
        self.assertTrue(h.gpio.level(0x1a))
        self.assertTrue(h.p33.reg(0x80) & 64)
        self.assertEqual(len(KEYS), 20)
        labels = set()
        for key in [*KEYS, "PTT-A", "PTT-B"]:
            if key in KEYS:
                row, col = KEYS[key]
                bit = 4*row+col
                h.keypad.down(key)
            else:
                bit, pin = (20, 4) if key == "PTT-A" else (21, 12)
                h.gpio.inputs[pin] = 0
            until(h, lambda: read(h, "pressed") == 1 << bit, 3000000)
            h.run(200000)
            labels.add(tuple(tuple(h.lcd.frame[y*128+64:y*128+112]) for y in range(98,108)))
            h.keypad.up()
            h.gpio.inputs.pop(4, None)
            h.gpio.inputs.pop(12, None)
            until(h, lambda: not read(h,"pressed"), 3000000)
        self.assertEqual(len(labels), 22)
        self.assertEqual(h.rf.writes, [(0,0x8000),(0,0)])
        self.assertFalse(h.rf.tx_writes or h.int_flash.writes or h.ext_flash.writes)
        h.gpio.inputs[0x1b] = 1
        h.run(1500000)
        self.assertTrue(h.gpio.level(0x1a))
        until(h, lambda: not h.gpio.level(0x1a), 10000000)
        self.assertFalse(h.gpio.level(0x17))

    def test_stall_mid_pixel_redraws_entire_picture(self):
        normal = boot(APP)
        stalled = boot(APP, stall=32891)
        midway = boot(APP, stall=48991)
        for h in (normal, stalled, midway):
            until(h, lambda: read(h,"frame") >= 1, 60000000)
        self.assertEqual(midway.spi1.started,48991)
        self.assertGreater(midway.edges,128*64*16)
        self.assertEqual(normal.lcd.frame[:128*93],midway.lcd.frame[:128*93])
        self.assertEqual(stalled.spi1.started, 32891)
        self.assertGreater(stalled.edges, 128*128*16)
        self.assertEqual(normal.lcd.frame[:128*93], stalled.lcd.frame[:128*93])
        self.assertFalse(stalled.ext_flash.writes)

    def test_reset_and_fault(self):
        from layout import NRF
        crash, full, call = [(ROOT/f"build/{target}.bin").read_bytes() for target in ("crash","full","call")]
        self.assertEqual(len(full), NRF.slot)
        self.assertEqual(full[-1], 0xa5)
        h = boot(crash)
        self.assertEqual(h.run(2000000)[1], "fault")
        self.assertEqual(h.pc, 0x1800000)
        for app in (crash, full, call):
            self.assertEqual(app[:0x3000], APP[:0x3000])
            ping(boot(app, chord=True))
        ping(boot(call))
        ping(boot(full))  # mini_fault
        h = boot(APP, chord=True, broken_screen=True)
        ping(h)
        self.assertEqual(h.lcd.pixels, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
