# SPDX-License-Identifier: MIT
"""Watch actual screen pixels and instruction counts during a complete retry and install."""
from hashlib import sha256
import struct
import sys
import unittest
from radio import RadioTest, ROOT, APP
from model import boot, ready, Host, until, cable_tool, wire
sys.path.insert(0,str(ROOT/"art"))
from gallery import reference, STATES, HALF
from convert import atlas

GOLD = {name: digest for digest,name in
        (line.split() for line in (ROOT/"tests/art.sha256").read_text().splitlines())}
BUILD = ROOT/"build"
LIMIT = 96000  # 2 ms at the modelled 48 MHz, including one stalled SPI1 window and replay


def symbols(theme):
    entries=(BUILD/f"screen-{theme}.map").read_text().splitlines()
    return {fields[-1]:int(fields[0],16) for fields in map(str.split,entries[1:]) if len(fields)>=5}


class Trace:
    def __init__(self,h,syms):
        self.frames={}
        self.worst=0
        self.suspended=False
        self.latency=0
        self.arrival=None
        uart=h.uarts[1]
        tick,write=uart.tick,uart.write
        def incoming():
            if uart.incoming and uart.incoming[0][0]<=h.now:
                self.arrival=uart.incoming[0][0]
            tick()
        def latch(off,size,value):
            if off==0 and value&0x80 and self.arrival is not None:
                self.latency=max(self.latency,h.now-self.arrival)
                self.arrival=None
            write(off,size,value)
        uart.tick,uart.write=incoming,latch
        def finished(machine):
            h.del_breakpoint(h.pc)
            h.add_breakpoint(syms["art_step"],begin)
            self.worst=max(self.worst,h.now-self.start)
            if not h.peek(syms["art_pending"],1)[0]:
                state=int.from_bytes(h.peek(syms["state"],4),"little")
                progress=int.from_bytes(h.peek(syms["progress"],4),"little")
                self.frames[state,progress]=struct.pack("<16384H",*h.lcd.frame)
            return True
        def begin(machine):
            if self.suspended:
                raise AssertionError("drawing with SFC suspended")
            self.start=h.now
            h.del_breakpoint(h.pc)
            h.add_breakpoint(h.core.get_reg("rets"),finished)
            return True
        h.add_breakpoint(syms["art_step"],begin)
        fault=h.on_fault
        def rom(machine):
            if h.pc in (0x21127d4,0x21127d8):
                self.suspended=h.pc==0x21127d4
            return fault(machine)
        h.on_fault=rom


class Sessions:
    @classmethod
    def setUpClass(cls):
        cls.syms=symbols(cls.theme)
        cls.app=(BUILD/f"screen-{cls.theme}.bin").read_bytes()

    def prepare_image(self):
        from common import LOADER, fixture
        from layout import guard
        from pack import build
        self.raw,_,key,spec=fixture()
        self.directory=guard.layout(self.raw,key)["parsed"]["plain"][0x4000:0x4100]
        self.image=build(self.raw,APP,LOADER,key,spec)

    def session(self,gpio):
        self.prepare_image()
        h=boot(self.app,self.raw,chord=True,directory=self.directory,stall=1 if gpio else 10**9)
        t=Trace(h,self.syms)
        ready(h)
        until(h,lambda: (0,0) in t.frames,50000000)
        self.assertTrue(h.gpio.level(0x17))
        bad=Host(h.uarts[1],bytes(len(self.image)))
        until(h,lambda:(3,0) in t.frames)
        self.assertEqual(bad.session.result,0x86)
        self.assertFalse(h.int_flash.writes)
        wiring=h.int_flash.wiring
        h.int_flash.wiring=()
        missing=Host(h.uarts[1],self.image)
        until(h,lambda:(5,0) in t.frames,50000000)
        self.assertEqual(missing.session.result,0x8a)
        self.assertFalse(h.int_flash.writes)
        h.int_flash.wiring=wiring
        h.int_flash.data[0x94000:0x95000]=b"\xff"*4096
        h.int_flash.data[0xfdf00]=0
        refused=Host(h.uarts[1],self.image)
        until(h,lambda:(4,0) in t.frames,180000000,1000000)
        self.assertEqual(refused.session.result,0x83)
        self.assertFalse(h.int_flash.writes)
        h.int_flash.data[:]=self.raw
        host=Host(h.uarts[1],self.image)
        until(h,lambda:h.pc in (0x110000,0x2110000),180000000,1000000)
        self.assertIsNone(host.session.result)
        self.assertEqual(h.uarts[1].lost,0)
        self.assertEqual(bool(h.edges),gpio)
        self.assertFalse(h.ext_flash.writes)
        self.assertEqual(h.rf.writes,[(0,32768),(0,0)])
        self.assertTrue(h.int_flash.writes)
        for index,state in enumerate(STATES+("damaged","flash")):
            name=self.theme+"-"+state
            observed=t.frames[index, HALF if index==1 else 0]
            self.assertEqual(sha256(observed).hexdigest(),GOLD[name],name)
            self.assertEqual(observed,reference(self.theme,state))
            if not gpio:
                (BUILD/f"{name}.rgb565").write_bytes(observed)
        # Every complete progress frame must reflect an accepted block boundary.
        for progress in range(32):
            filled=progress*512*112//15880
            self.assertEqual(t.frames[1,filled],reference(self.theme,"receiving",filled))
        self.assertEqual(t.frames[1,112],reference(self.theme,"receiving",112))
        print(f"{self.theme} {'GPIO' if gpio else 'SPI1'} max {t.worst} steps "
              f"({t.worst/48000:.3f} ms)",flush=True)
        print(f"worst DMA idle to latch {t.latency} steps ({t.latency/48000:.3f} ms)",flush=True)
        self.assertGreater(t.latency,0)
        self.assertLess(t.latency,LIMIT)
        self.assertGreater(t.worst,1000)
        self.assertLess(t.worst,LIMIT)

    def test_art_budget(self):
        lines=(BUILD/f"screen-{self.theme}.map").read_text().splitlines()
        sections=[row.split() for row in lines if f"build/art-{self.theme}.o:(" in row
                  and "(.bss" not in row]
        size=sum(int(row[2],16) for row in sections)
        self.assertGreater(size,0)
        self.assertLess(size,4096)

    def test_spi(self):
        self.session(False)

    def test_gpio(self):
        self.session(True)


class Branded(Sessions,RadioTest):
    theme="mm9pdy"

    def test_damaged_stream_still_installs(self):
        self.prepare_image()
        h=boot(self.app,self.raw,chord=True,directory=self.directory)
        # A copy before the beginning of the atlas must retire only the artwork.
        h.core.poke(self.syms["packed"],b"\x01\xff\xff\xff")
        ready(h)
        host=Host(h.uarts[1],self.image)
        until(h,lambda:h.pc in (0x110000,0x2110000),175000000,1000000)
        self.assertEqual(h.lcd.pixels,0)
        self.assertTrue(h.int_flash.writes)
        self.assertEqual(h.peek(0x2ff88,112),h.int_flash.data[0xfdf00:0xfdf70])
        self.assertEqual(h.int_flash.data[:0xfa000],self.raw[:0xfa000])
        self.assertEqual(h.int_flash.data[0xfe000:],self.raw[0xfe000:])
        self.assertIsNone(host.session.result)
        self.assertFalse(h.ext_flash.writes)

    def test_stall_at_last_pixel(self):
        cable = cable_tool()
        # 75 setup bytes, 512 black windows and 29, then one art window.
        h=boot(self.app,chord=True,stall=75+512*75+1+75)
        t=Trace(h,self.syms)
        ready(h)
        # A host can arrive during the long reset delays, before any pixels.
        uart=h.uarts[1]
        uart.receive(cable.frame(6,b""),9600)
        until(h,lambda: bool(uart.tx),2000000,10000)
        self.assertEqual(uart.tx,cable.frame(1,b""))
        self.assertFalse(h.lcd.pixels)
        self.assertGreater(t.latency,0)
        self.assertLess(t.latency,LIMIT)
        until(h,lambda: (0,0) in t.frames,55000000)
        self.assertGreater(h.edges,0)
        self.assertEqual(t.frames[0,0],reference(self.theme,"waiting"))
        print(f"SPI1 stall + GPIO replay max {t.worst} steps ({t.worst/48000:.3f} ms)",flush=True)
        self.assertLess(t.worst,LIMIT)


class SlowPanel(RadioTest):
    def test_early_ping(self):
        from common import LOADER, fixture
        from layout import guard
        from pack import build
        raw,_,key,spec=fixture()
        directory=guard.layout(raw,key)["parsed"]["plain"][0x4000:0x4100]
        h=boot((BUILD/"screen-slow.bin").read_bytes(),raw,chord=True,directory=directory,stall=1)
        syms=symbols("slow")
        wire(h,slow_tx=True)
        t=Trace(h,syms)
        lights=[]
        def light(on):
            if on:
                lights.append((h.now,struct.pack("<16384H",*h.lcd.frame)))
        h.gpio.watch(0x17,light)
        ready(h)
        self.assertFalse(h.lcd.pixels)
        host=Host(h.uarts[1],build(raw,APP,LOADER,key,spec))
        rows=[]
        at_write=[]
        def writing(op,start,end):
            if not at_write:
                at_write.append(struct.pack("<16384H",*h.lcd.frame))
        h.int_flash.on_write=writing
        draw=h.lcd.xfer
        def timed(value):
            if not h.lcd.data and value==0x2c and h.lcd.pixels<16384:
                rows.append(h.now)
            return draw(value)
        h.lcd.xfer=timed
        until(h,lambda:len(host.session.reads_made())>=5,40000000)
        self.assertFalse(lights)  # Progress already arriving during initial paint.
        until(h,lambda:bool(lights) or len(host.session.reads_made())==35,100000000)
        self.assertTrue(lights)
        self.assertLess(len(host.session.reads_made()),35)
        until(h,lambda:h.pc==0x110000,240000000,1000000)
        self.assertIn(lights[0][1],[reference("mm9pdy",s,0) for s in ("waiting","receiving")])
        self.assertEqual(t.frames[1,112],reference("mm9pdy","receiving",112))
        self.assertEqual(t.frames[2,0],reference("mm9pdy","starting"))
        self.assertEqual(at_write,[t.frames[2,0]])
        self.assertEqual(struct.pack("<16384H",*h.lcd.frame),t.frames[2,0])
        self.assertTrue(h.gpio.level(0x17))
        self.assertIsNone(host.session.result)
        self.assertEqual((h.uarts[1].lost,h.uarts[1].truncated),(0,0))
        self.assertEqual(len(host.session.reads_made()),35)
        self.assertEqual(h.peek(0x2ff88,112),h.int_flash.data[0xfdf00:0xfdf70])
        row=rows[8]-rows[4]
        print(f"slow GPIO row {row} steps, first light {lights[0][0]}, "
              f"max piece {t.worst}, DMA latency {t.latency}",flush=True)
        self.assertGreater(row,3*30000)
        self.assertGreater(t.latency,0)
        self.assertLess(t.latency,LIMIT)
        self.assertLess(t.worst,LIMIT)


class Plain(Sessions,RadioTest):
    theme="plain"

    def test_anonymous_default(self):
        from convert import convert
        from subprocess import run
        output=BUILD/"default-art.h"
        run([sys.executable,"-B",ROOT/"art/convert.py",output],check=True)
        self.assertEqual(output.read_text(),convert("plain"))
        self.assertEqual(len(set(atlas("plain")[:128*20])),1)


if __name__=="__main__":
    unittest.main(verbosity=2)
