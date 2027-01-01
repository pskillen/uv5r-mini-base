# SPDX-License-Identifier: MIT
"""Linked image probes that need no stock fixture or cable host."""
import os
from pathlib import Path
import struct
import unittest
import radio as cable
from radio import RadioTest, ROOT
from model import board, boot, power_model, ready, until, busy_flash, elapse, wire
from wiring import PA13, PD3

A, STAGE, RECORD = 0x94000, 0xfa000, 0xfdf00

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
    # A non-erased word for the select/read/program probe. No stock data.
    raw = bytes(A) + b"test" + b"\xff"*(0x100000-A-4)

    def start(self, **kw):
        h=boot(SYNTH,self.raw,chord=True,**kw)
        ready(h)
        return h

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

    def test_decoder_bounds(self):
        # Enter the real decoder with one token remaining. Check the first
        # rejection, before a later bad token can mask the missing guard.
        length,= [int(r[2],16) for r in map(str.split,(IMAGES/"synthetic.map").read_text().splitlines())
                  if r and r[-1]=="packed"]
        size=128*(128-36)
        for token,output in ((b"",1),(b"\x30",1),(b"\xf0\x01",1),(b"\x08",1),
                             (b"\x30\0",1),(b"\x30\x02",1),(b"\x30\x01",size-2)):
            with self.subTest(token=token,output=output):
                h=self.start()
                before=b"\xa5"*(size+8192)
                h.poke(0xd000,before)
                at=length-len(token)
                if token:
                    h.core.poke(SYMS["packed"]+at,token)
                for name,n in (("input",at),("output",output)):
                    h.poke(SYMS[name],struct.pack("<I",n))
                call(h,"art_step")
                self.assertEqual(h.peek(SYMS["input"],4),struct.pack("<I",length))
                self.assertEqual(h.peek(SYMS["output"],4),struct.pack("<I",output))
                self.assertEqual(h.peek(SYMS["panel"],4),b"\xff"*4)
                self.assertFalse(h.peek(SYMS["art_pending"],1)[0])
                self.assertTrue(h.peek(0xd000,len(before))==before)

    def test_stamp_bounds(self):
        total=128*(128+5*36)
        for kind in ("truncated","stamp","column","destination","runaway"):
            with self.subTest(kind=kind):
                h=self.start()
                h.poke(SYMS["output"],struct.pack("<I",total))
                layout=SYMS["layout"]
                if kind=="truncated":
                    length,=[int(r[2],16) for r in map(str.split,(IMAGES/"synthetic.map").read_text().splitlines())
                             if r and r[-1]=="layout"]
                    h.poke(SYMS["cursor"],struct.pack("<I",length-1))
                    h.core.poke(layout+length-1,b"\xff")
                else:
                    h.core.poke(layout,bytes([239 if kind=="stamp" else 0]))
                    if kind=="column":
                        h.core.poke(SYMS["stamps"],b"\xff")
                    if kind=="destination":
                        h.poke(SYMS["pos"],struct.pack("<I",total-1))
                    if kind=="runaway":
                        h.core.poke(SYMS["stamps"],bytes(12)+b"\x80")
                h.poke(0xe000+total,b"\xa5"*1536)
                call(h,"art_step",limit=96000)
                self.assertEqual(h.peek(SYMS["panel"],4),b"\xff"*4)
                self.assertFalse(h.peek(SYMS["art_pending"],1)[0])
                self.assertEqual(h.peek(0xe000+total,1536),b"\xa5"*1536)

    def test_redraw(self):
        h=self.start()
        def value(name):
            return int.from_bytes(h.peek(SYMS[name],4),"little")
        until(h,lambda:value("next")>=300,40000000,10000)
        # Take over between slices. A step boundary can be in the middle
        # of a P33 D/C transaction, depending on theme and clock phase.
        _,why=h.run_until(SYMS["art_step"],100000)
        self.assertEqual(why,"break")
        # This pass must still reach the bottom. Queue a new strip and
        # several blocks, including one while part of the track is painted.
        for n in (0,512,1024,1536):
            pos=value("next")
            call(h,"art_status",1,n)
            call(h,"art_step")
            self.assertEqual((value("next"),value("end"),value("progress")),(pos+1,512,0))
        call(h,"art_finish")
        self.assertTrue(h.gpio.level(0x17))
        self.assertEqual(value("progress"),10)
        call(h,"art_status",1,8192)
        count=h.lcd.pixels
        call(h,"art_step")
        self.assertEqual(h.lcd.pixels-count,32)
        self.assertEqual(value("progress"),14)
        call(h,"art_finish")
        self.assertEqual(value("progress"),57)
        self.assertFalse(value("art_pending")&255)
        # Locate the real bar from its colour, independently of theme.
        hot=struct.unpack("<H",h.core.peek(SYMS["palette"]+8,2))[0]
        rows=[h.lcd.frame[i:i+128] for i in range(0,16384,128)]
        self.assertEqual(sum(list(r[8:65])==[hot]*57 and r[65]!=hot for r in rows),8)

    def test_panel_failure(self):
        for lit in (False,True):
            h=self.start(native=board.native_features()-{"p33"})
            if lit:
                until(h,lambda:h.gpio.level(0x17),40000000)
                call(h,"art_status",3,0)
            else:
                # Jump the reset deadlines up to the first D/C transaction.
                until(h,lambda:h.gpio.level(0x14),2000000,5000)
                for _ in range(2):
                    elapse(h,50000)
                    call(h,"art_step")
                self.assertEqual(h.peek(SYMS["phase"],4),struct.pack("<I",3))
                elapse(h,50000)
            power_model(h,p33_steps=100000)
            call(h,"art_step")
            self.assertFalse(h.gpio.level(0x17))
            self.assertEqual(h.peek(SYMS["panel"],4),b"\xff"*4)
            self.assertEqual(h.peek(SYMS["art_pending"],1),b"\0")
            call(h,"art_status",1,512)
            self.assertEqual(h.peek(SYMS["art_pending"],1),b"\0")

    def test_boundaries(self):
        h=self.start()
        for y,count,fill in ((0,0,1),(128,1,1),(127,2,1),(0,0xffffffff,1),(0,1,0)):
            self.assertFalse(call(h,"mini_rows",y,count,fill,0))
        for a in (A,0xf1000,0xf2001,0xfe000,0xff000):
            self.assertFalse(call(h,"flash_erase",a))
        for a,n in ((A-1,2),(A+4095,2),(A+4096,1),(0x9c000,1),(0xf1fff,2),
                    (RECORD+111,2),(0xfe000,1),(0xfffff,1),(STAGE,0xffffffff)):
            self.assertFalse(call(h,"flash_program",a,0x6000,n))
        for mode in (6,7):
            h._fallback.write(0x1f0200,4,mode<<8)
            self.assertFalse(call(h,"flash_erase",STAGE))
            self.assertFalse(call(h,"flash_read",STAGE,0x6000,1))
        self.assertFalse(h.int_flash.writes)

    def test_busy_and_flash_brackets(self):
        h=self.start(wiring=(PD3,))
        h.gpio.write(0xc8,4,8)
        busy_flash(h,96000)
        feeds=[]
        emit=h.p33._set
        def feed(reg,value):
            if reg==0x80 and value&64:
                feeds.append(h.now)
            emit(reg,value)
        h.p33._set=feed
        rom=h.on_fault
        calls=[]
        def inspect(machine):
            if h.pc in (0x21127d4,0x21127d8):
                self.assertEqual(h.core.get_reg("ipmask"),6)
                calls.append((h.pc,len(feeds),h.now))
                if h.pc==0x21127d8:
                    self.assertFalse(h.int_flash.selected)
                    self.assertFalse(h.gpio.regs[3][2]&8)
                    self.assertGreaterEqual(h.now,h.int_flash.busy_until)
            return rom(machine)
        h.on_fault=inspect
        self.assertTrue(call(h,"flash_erase",STAGE))
        self.assertEqual([(pc,n) for pc,n,t in calls],[(0x21127d4,1),(0x21127d8,1)])
        self.assertEqual(h.core.get_reg("ipmask"),0)
        self.assertEqual(len(feeds),2)
        self.assertGreater(h.int_flash.busy_polls,1)
        self.assertEqual(h.int_flash.writes,[(32,STAGE,STAGE+4096)])

    def test_stuck_nor(self):
        h=self.start()
        busy_flash(h,100000000)
        transfer=h.int_flash.xfer
        def jump(value):
            result=transfer(value)
            if h.int_flash.busy_polls==1 and len(h.int_flash.cmd)==2:
                # Advance to just before one second without spinning through
                # a second of Python status callbacks. Require further polls.
                # Leave room for the 256-tick companion recheck.
                elapse(h,374500)
            return result
        h.int_flash.xfer=jump
        calls=[]
        rom=h.on_fault
        def inspect(machine):
            if h.pc in (0x21127d4,0x21127d8):
                calls.append((h.pc,h.core.get_reg("r0")))
                h.core.poke(board.APP,b"\xff"*len(SYNTH))
            return rom(machine)
        h.on_fault=inspect
        h.pc=SYMS["flash_erase"]
        h.core.set_reg("r0",STAGE)
        until(h,lambda:h.pc==0x110000,48100000,10000)
        self.assertGreater(h.int_flash.busy_polls,1)
        self.assertEqual(calls,[(0x21127d4,1),(0x21127d4,0)])
        self.assertTrue(h.p33.reg(0x80)&16)
        self.assertEqual(h.peek(0x2ff88,112),bytes(112))

    def test_spi_timeout(self):
        h=self.start()
        self.assertTrue(call(h,"flash_read",A,0x6000,1))
        read=h.spi0.read
        h.spi0.read=lambda off,size: read(off,size)&~0x8000 if off==0 else read(off,size)
        start=h.now
        self.assertFalse(call(h,"flash_read",A,0x6000,4,limit=100000))
        self.assertIn(h.now-start,range(47800,52000))
        self.assertFalse(h.int_flash.selected)

    def test_tx(self):
        h=self.start()
        wire(h,slow_tx=True)
        start=h.now
        self.assertTrue(call(h,"send",2,8))
        self.assertIn(h.now-start,range(750000,755000))
        self.assertEqual(len(h.uarts[1].tx),15)
        h.uarts[1].char_time=lambda baud: 1_000_000
        start=h.now
        self.assertFalse(call(h,"send",2,8))
        self.assertIn(h.now-start,range(4799800,4810000))

    def test_feed_fault(self):
        h=self.start(native=board.native_features()-{"p33"})
        p=h.p33
        emit,read=p._set,p.read
        feeds=[]
        def log(reg,value):
            if reg==0x80 and value&64:
                feeds.append(h.now)
            emit(reg,value)
        p._set=log
        p.read=lambda off,size: read(off,size) | (2 if off==8 else 0)
        start=h.now
        call(h,"mini_watchdog",limit=100000)
        self.assertIn(h.now-start,range(47800,52000))
        self.assertEqual(h.peek(SYMS["peripheral_fault"],1),b"\1")
        p.read=read
        call(h,"mini_watchdog")
        self.assertEqual(len(feeds),1)
        self.assertFalse(h.int_flash.writes)

    def test_p33_stuck(self):
        for path in ("normal","chord","call"):
            h=boot(SYNTH,chord=path=="chord",native=board.native_features()-{"p33"})
            power_model(h,p33_steps=500000)
            if path=="call":
                h.pc=SYMS["mini_update"]
            until(h,lambda:h.polling,2000000,10000)
            self.assertEqual(h.peek(SYMS["peripheral_fault"],1),b"\1")
            self.assertGreater(h.now,95000)
            u=h.uarts[1]
            u.receive(cable.frame(6,b""),9600)
            until(h,lambda:bool(u.tx),1500000,10000)
            self.assertEqual(u.tx,cable.frame(1,b""))
            self.assertFalse(h.int_flash.writes or h.lcd.pixels)

    def test_frozen(self):
        h=boot(SYNTH,native=board.native_features()-{"p33"})
        power_model(h,watchdog_steps=2400000)
        read=h.timer2.read
        h.timer2.read=lambda off,size: 0 if off==4 else read(off,size)
        until(h,lambda:h.polling,1000000,10000)
        self.assertEqual(h.rf.writes,[(0,32768),(0,0)])
        self.assertEqual(h.peek(SYMS["timer_base"],4),struct.pack("<I",0x1e0500))
        u=h.uarts[1]
        u.receive(cable.frame(6,b""),9600)
        until(h,lambda:bool(u.tx),1500000)
        self.assertEqual(u.tx,cable.frame(1,b""))
        u.receive(cable.frame(1,struct.pack("<I",115200)),9600)
        before=u.incoming[0][0]
        until(h,lambda:len(u.tx)==18,18000000,10000)
        self.assertIn(h.now-before,range(14400000,14600000))

    def test_late_freeze(self):
        h=self.start(native=board.native_features()-{"p33"})
        power_model(h,watchdog_steps=8000000)
        read=h.timer2.read
        stopped=read(4,4)
        h.timer2.read=lambda off,size: stopped if off==4 else read(off,size)
        call(h,"mini_delay",2,limit=8000000)
        self.assertGreater(h.p33.feed_count,15)
        self.assertEqual(h.peek(SYMS["timer_base"],4),struct.pack("<I",0x1e0500))
        self.assertTrue(h.peek(SYMS["peripheral_fault"],1)[0])

    def test_latch_barrier(self):
        # The model sees stores immediately. Inspect the actual PI32v2
        # instruction between the latch write and the volatile count load.
        from pi32v2_emu.encoding import enc
        h=self.start()
        at=SYMS["uart_latch"]
        code=h.core.peek(at,16)
        self.assertEqual(code[10:12],enc("csync"))
        self.assertEqual(code[12:14],enc("ld.w",n=10))

    def test_offset(self):
        h=self.start()
        u=h.uarts[1]
        def send(data,rate):
            offset=1235 if u.sent==15 else 1234
            u.receive(cable.frame(2,struct.pack("<II",offset,4)+b"test"),9600)
        u.on_send=send
        self.assertTrue(call(h,"fetch",1234,4,0x6000,limit=60000000))
        self.assertEqual(u.sent,30)
        self.assertEqual(h.peek(0x6000,4),b"test")

    def test_silence(self):
        h=self.start()
        u=h.uarts[1]
        u.receive(cable.frame(1,struct.pack("<I",115200)),9600)
        until(h,lambda:len(u.tx)==11,18000000)
        for _ in range(3):
            u.receive(b"\xaa\x55\x01\0\x06\0\0",115200)
            h.run(20000000)
            self.assertGreater(u.baud(),110000)
            self.assertEqual(len(u.tx),11)
        h.run(30000000)
        self.assertEqual(u.baud(),9600)

    def test_inherited_cursor(self):
        h=self.start()
        u=h.uarts[1]
        wire(h,pointer="ring")
        u.wp=543
        ping=cable.frame(6,b"")
        u.receive(ping[:2],9600)
        until(h,lambda:u.latches,1000000)
        u.receive(ping[2:],9600)
        until(h,lambda:bool(u.tx),1000000)
        self.assertEqual(u.tx,cable.frame(1,b""))
        self.assertEqual(u.wraps,1)

    def test_ring(self):
        for policy in ("reset","ring","endpoint"):
            h=self.start()
            wire(h,pointer=policy)
            u=h.uarts[1]
            u.receive(b"x"*543,9600)
            until(h,lambda:u.latches==1,30000000)
            for value in cable.frame(6,b""):
                n=u.latches
                u.receive(bytes([value]),9600)
                until(h,lambda:u.latches>n,1000000,10000)
            until(h,lambda:bool(u.tx),1000000)
            self.assertEqual(u.tx,cable.frame(1,b""))
            self.assertEqual(u.wraps,int(policy!="reset"))

    def test_select(self):
        for wiring in ((PA13,), (PD3,), (), (PA13,PD3)):
            with self.subTest(wiring=wiring):
                h=self.start(wiring=wiring)
                attempts=[]
                before={}
                for pin in (PA13,PD3):
                    port,bit=pin>>4,1<<(pin&15)
                    r=h.gpio.regs[port]
                    h.gpio.write(64*port+8,4,r[2]|bit)
                    h.gpio.write(64*port,4,r[0]&~bit)
                    before[pin]=list(r)
                    h.gpio.watch(pin,lambda level,pin=pin:None if level else attempts.append(pin))
                self.assertEqual(bool(call(h,"flash_read",A,0x6000,4)),bool(wiring))
                self.assertEqual(attempts,([PA13]*3 if PA13 in wiring else
                                           [PA13]+[PD3]*(3 if PD3 in wiring else 1)))
                self.assertEqual(h.int_flash.probes,list(wiring[:1])*2)
                for pin,saved in before.items():
                    if pin not in wiring[:1]:
                        self.assertEqual(h.gpio.regs[pin>>4],saved)
                if wiring:
                    self.assertEqual(h.peek(0x6000,4),self.raw[A:A+4])
                    self.assertTrue(call(h,"flash_erase",STAGE))
                    self.assertTrue(call(h,"flash_program",STAGE,0x6000,4))
                    self.assertEqual(h.int_flash.data[STAGE:STAGE+4],self.raw[A:A+4])
                else:
                    self.assertFalse(call(h,"flash_erase",STAGE))
                    self.assertFalse(call(h,"flash_program",STAGE,0x6000,4))
                    self.assertFalse(h.int_flash.writes or h.int_flash.wel)
                self.assertFalse(h.int_flash.selected or h.ext_flash.writes)

        for bad in (0,0xffffff,0x856013,0xff6014,0x850014,0x856114):
            h=self.start()
            nor=h.int_flash
            old=nor.xfer
            def change(value):
                if bad!=0x856114 or nor.probes:
                    nor.jedec=bad  # last case changes only the second answer
                return old(value)
            nor.xfer=change
            self.assertFalse(call(h,"flash_erase",STAGE))
            self.assertFalse(nor.wel or nor.writes)
            self.assertEqual(nor.probes,[PA13]*(2 if bad==0x856114 else 1))

    def test_coalesced(self):
        h=self.start()
        u=h.uarts[1]
        ping=cable.frame(6,b"")
        u.receive(b"x"+ping+b"junk"+ping+ping[:4],9600)
        until(h,lambda:len(u.tx)==14,3000000)
        u.receive(ping[4:],9600)
        until(h,lambda:len(u.tx)==21,1000000)
        self.assertEqual(u.tx,cable.frame(1,b"")*3)

    def test_count_cap(self):
        h=self.start()
        u=h.uarts[1]
        read=u.read
        u.read=lambda off,size: 545 if off==40 else read(off,size)
        u.receive(cable.frame(6,b""),9600)
        h.run(1000000)
        self.assertFalse(u.tx)
        u.read=read
        u.receive(cable.frame(6,b""),9600)
        until(h,lambda:bool(u.tx),2000000)
        self.assertEqual(u.tx,cable.frame(1,b""))

        # With a count since arm, a single overflow would otherwise
        # poison every subsequent ping at the unchanged listening rate.
        h=self.start()
        wire(h,pointer="arm-total")
        u=h.uarts[1]
        u.total=544
        u.receive(cable.frame(6,b""),9600)
        until(h,lambda:u.arms,1500000,10000)
        self.assertFalse(u.tx)
        u.receive(cable.frame(6,b""),9600)
        until(h,lambda:bool(u.tx),1500000)
        self.assertEqual(u.tx,cable.frame(1,b""))


if __name__=="__main__":
    unittest.main(verbosity=2)
