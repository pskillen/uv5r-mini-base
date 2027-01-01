# SPDX-License-Identifier: MIT
"""Linked image probes that need no stock fixture or cable host."""
import os
from pathlib import Path
import unittest
from radio import RadioTest, ROOT
from model import board, boot, power_model, ready, until

IMAGES = Path(os.environ.get("MUTANT_DIR",ROOT/"build"))
SYNTH = (IMAGES/"synthetic.bin").read_bytes()
SYMS = {r[-1]:int(r[0],16) for r in
        map(str.split,(IMAGES/"synthetic.map").read_text().splitlines()[1:]) if len(r)>=5}


def call(h, name, *args, limit=20000000):
    """Call a scalar function after normal entry copied and prepared RAM."""
    for i,v in enumerate(args):
        h.core.set_reg(f"r{i}",v)
    h.core.set_reg("sp",0x2bd00)
    h.core.set_reg("rets",board.APP)
    h.pc=SYMS[name]
    _,why=h.run_until(board.APP,limit)
    if why!="break" or h.pc!=board.APP:
        raise AssertionError(f"{name} stopped at {h.pc:#x} ({why})")
    return h.core.get_reg("r0")


class Guards(RadioTest):
    def test_reset_waits(self):
        for recovery in (True,False):
            h=boot(SYNTH,chord=recovery)
            pulses,commands=[],[]
            h.gpio.watch(0x14,lambda v:pulses.append((v,h.now)))
            xfer=h.lcd.xfer
            def observe(value):
                if not h.lcd.data:
                    commands.append((value,h.now))
                return xfer(value)
            h.lcd.xfer=observe
            until(h,lambda:len(commands)>=2,20000000,50000)
            self.assertEqual([v for v,t in pulses[-3:]],[1,0,1])
            self.assertEqual([v for v,t in commands[:2]],[0x11,0xb1])
            a,b,c=[t for v,t in pulses[-3:]]
            d,e=[t for v,t in commands[:2]]
            for wait,ms in zip((b-a,c-b,d-c,e-d),(2,2,120,120)):
                self.assertGreaterEqual(wait,ms*48000)

    def test_chord_record_and_gates(self):
        for key in ("PTT-A","="):
            h=boot(SYNTH)
            h.poke(0x2ff88,b"\xa5"*112)
            h.core.set_reg("icfg",0x300)
            if key=="PTT-A":
                h.gpio.inputs[4]=0
            else:
                h.keypad.down("SK1")
            until(h,lambda:h.polling or h.lcd.pixels,18000000)
            self.assertFalse(h.polling)
            self.assertFalse(h.core.get_reg("icfg")&0x300)
            self.assertEqual(h.peek(0x2ff88,112),bytes(112))

    def test_watchdog(self):
        h=boot(SYNTH,chord=True,native=board.native_features()-{"p33"})
        power_model(h,p33_steps=5000,watchdog_steps=2400000)
        h.core.poke(SYMS["packed"],b"\x08")
        ready(h)
        h.run(6000000)
        self.assertGreater(h.p33.feed_count,20)
        self.assertFalse(h.p33.resets)
        self.assertEqual(h.p33.reg(0x80),0x5c)
        # A valid slow frame must also be allowed nearly the full 1 ms
        # per byte, independent of instructions spent taking a timestamp.
        until(h,lambda:h.p33.bank is None,50000,1)
        h.p33.delay=40000
        self.assertTrue(call(h,"p33",0x20,0x80,0x40))


if __name__=="__main__":
    unittest.main(verbosity=2)
