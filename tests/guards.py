# SPDX-License-Identifier: MIT
"""Small probes of the linked binary, also run against isolated mutants."""
import struct
import unittest
import linked
from linked import call, IMAGES, SYNTH, SYMS
from common import APP, BANK, LOADER, fixture, crc
from model import (board, boot, ready, until, cable_tool, wire, WireHost, Host,
                   power_model, busy_flash, elapse)
from wiring import PA13, PD3
from pack import build
from layout import guard, enc
from private_check import RECORD, STAGE, test_bank, record_ok

cable = cable_tool()

A = 0x94000


def sole(raw, bank=BANK, at=STAGE):
    f=bytearray(raw)
    f[A:A+32768]=bank.ljust(32768,b"\xff")
    f[A:A+4096]=b"\xff"*4096
    f[0xf2000:0xfe000]=b"\xff"*0xc000
    header=struct.pack("<HIII16s",65535,at,15880,0xffffff41,b"LOADER.BIN")
    f[at:at+32]=struct.pack("<H",crc(header))+header
    f[at+32:at+15880]=LOADER
    f[at+15880:at+15880+len(bank)]=bank
    struct.pack_into("<4H",f,RECORD,0,0x5a04,0x5a01,0x5441)
    struct.pack_into("<I",f,RECORD+72,at)
    return f


class Guards(linked.Guards):
    @classmethod
    def setUpClass(cls):
        cls.raw,_,key,spec=fixture()
        cls.directory=guard.layout(cls.raw,key)["parsed"]["plain"][0x4000:0x4100]
        cls.image=build(cls.raw,APP,LOADER,key,spec)

    def start(self, raw=None, **kw):
        h=boot(SYNTH,raw or self.raw,chord=True,directory=self.directory,**kw)
        ready(h)
        return h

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

    def test_rejected_progress(self):
        h=self.start()
        until(h,lambda:h.gpio.level(0x17),40000000)
        snapshots=[]
        class RejectFirst(Host):
            def reply(self,frames):
                for cmd,data in frames:
                    if cmd==2 and data[:4]==struct.pack("<I",0x7b200):
                        snapshots.append((h.peek(SYMS["target"],4),list(h.lcd.frame)))
                        if len(snapshots)==1:
                            frame=bytearray(cable.frame(cmd,data))
                            frame[-1]^=1
                            self.uart.receive(frame,self.session.reply_baud)
                            continue
                    super().reply([(cmd,data)])
        host=RejectFirst(h.uarts[1],self.image)
        until(h,lambda:len(snapshots)==2,90000000)
        self.assertEqual(snapshots[0][0],bytes(4))
        self.assertEqual(snapshots[0],snapshots[1])
        until(h,lambda:h.peek(SYMS["progress"],4)==struct.pack("<I",3),5000000)
        self.assertFalse(host.session.done)
        self.assertNotEqual(snapshots[0][1],list(h.lcd.frame))

    def test_stage_power(self):
        for mode in ("before","before_restore","erase","restore","failure"):
            with self.subTest(mode=mode):
                raw=bytes(sole(self.raw)) if mode.endswith("restore") else self.raw
                h=self.start(raw)
                held=[]
                def observe(op,a,b):
                    held.append(h.gpio.level(0x1a))
                    h.gpio.inputs[0x1b]=1
                    elapse(h,22500)  # 60 ms between operations
                    if mode=="failure" and op==2:
                        h.int_flash.data[a]^=1
                h.int_flash.on_write=observe
                if mode.startswith("before"):
                    def off(machine):
                        h.gpio.inputs[0x1b]=1
                        h.del_breakpoint(h.pc)
                        return True
                    h.add_breakpoint(SYMS["power_ready"],off)
                host=Host(h.uarts[1],self.image)
                until(h,lambda:not h.gpio.level(0x1a) or h.pc==0x110000,900000000,250000)
                self.assertFalse(h.gpio.level(0x1a))
                self.assertFalse(h.gpio.level(0x17))
                self.assertTrue(all(held))
                self.assertIsNone(host.session.result)
                writes=h.int_flash.writes
                if mode.startswith("before"):
                    self.assertFalse(writes)
                elif mode=="failure":
                    self.assertEqual([op for op,a,b in writes],[32]*4+[2])
                    self.assertEqual(h.peek(0x2ff88,112),bytes(112))
                else:
                    self.assertEqual(writes[0][1],A+4 if mode=="restore" else STAGE)
                    self.assertEqual(writes[-1],(2,RECORD,RECORD+112))
                    record_ok(h.peek(0x2ff88,112),h.int_flash.data,LOADER)
                self.assertFalse(h.ext_flash.writes)
                until(h,lambda:h.pc==0x110000,32000000,1000000)
                if mode in ("erase","restore"):
                    self.check_exit(h,False,0x20)
                else:
                    self.assertTrue(h.p33.reg(0x80)&16)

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

    def test_sole_guards(self):
        large=test_bank(True)
        suffix=sole(self.raw,large,0xf2000)
        suffix[A+5000]^=1
        conflict=sole(self.raw)
        conflict[A+len(BANK)+1]=0
        wrong=sole(self.raw,at=STAGE-4096)
        broken=sole(self.raw)
        broken[RECORD:RECORD+112]=b"\xff"*112
        size=sole(self.raw)
        struct.pack_into("<I",size,STAGE+8,15879)
        struct.pack_into("<H",size,STAGE,crc(size[STAGE+2:STAGE+32]))
        for f in (suffix,conflict,wrong,broken,size):
            h=self.start(bytes(f))
            self.assertFalse(call(h,"settings"))
            self.assertFalse(h.int_flash.writes)
            self.assertEqual(h.peek(SYMS["state"],1),b"\4")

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

    def test_p33_session(self):
        h=boot(SYNTH,self.raw,chord=True,directory=self.directory,native=board.native_features()-{"p33"})
        power_model(h,p33_steps=100000)
        ready(h)
        host=Host(h.uarts[1],self.image)
        until(h,lambda:host.session.done,240000000,2000000)
        self.assertEqual(host.session.result,0x83)
        self.assertFalse(h.int_flash.writes)
        self.assertEqual(h.peek(0x2ff88,112),bytes(112))
        self.assertEqual(len(host.session.reads_made()),35)
        h.p33.delay=0
        until(h,lambda:h.uarts[1].baud()==9600,2000000)
        host=Host(h.uarts[1],self.image)
        until(h,lambda:h.pc==0x110000,240000000,2000000)
        self.assertIsNone(host.session.result)
        self.assertEqual(len(host.session.reads_made()),35)
        self.assertFalse(h.uarts[1].lost or h.lcd.pixels)
        record_ok(h.peek(0x2ff88,112),h.int_flash.data,LOADER)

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

    def test_frozen_install(self):
        h=boot(SYNTH,self.raw,chord=True,directory=self.directory)
        read=h.timer2.read
        h.timer2.read=lambda off,size: 0 if off==4 else read(off,size)
        ready(h)
        host=Host(h.uarts[1],self.image)
        until(h,lambda:h.pc==0x110000,200000000,1000000)
        self.assertIsNone(host.session.result)
        self.assertTrue(h.gpio.level(0x17))
        self.assertEqual(h._find(0x1e0500,4)[2].con,0)
        self.assertEqual(h.timer2.con,0)
        record_ok(h.peek(0x2ff88,112),h.int_flash.data,LOADER)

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

    def test_accumulating(self):
        for policy in ("arm-total","arm-total-reset"):
            h=self.start()
            wire(h,pointer=policy)
            u=h.uarts[1]
            host=WireHost(u,self.image,split=True)
            until(h,lambda:len(host.session.reads_made())>=6 or host.session.done,50000000)
            self.assertEqual(host.session.reads_made()[-1],(0x7b600,512))
            self.assertGreaterEqual(u.arms,6)
            self.assertGreater(u.latches,30)

    def test_total_install(self):
        h=self.start()
        wire(h,pointer="arm-total",slow_tx=True)
        u=h.uarts[1]
        host=WireHost(u,self.image,split=True)
        until(h,lambda:h.pc==0x110000,220000000,1000000)
        self.assertIsNone(host.session.result)
        self.assertEqual((len(host.session.reads_made()),u.lost,u.truncated),(35,0,0))
        record_ok(h.peek(0x2ff88,112),h.int_flash.data,LOADER)

    def test_latch_barrier(self):
        # The model sees stores immediately. Inspect the actual PI32v2
        # instruction between the latch write and the volatile count load.
        from pi32v2_emu.encoding import enc
        h=self.start()
        at=SYMS["uart_latch"]
        code=h.core.peek(at,16)
        self.assertEqual(code[10:12],enc("csync"))
        self.assertEqual(code[12:14],enc("ld.w",n=10))

    def test_idle_9600(self):
        h=self.start()
        u=h.uarts[1]
        changes=[]
        write=u.write
        def monitor(off,size,value):
            if off==8 or off==0 and not value&1:
                changes.append((off,value))
            write(off,size,value)
        u.write=monitor
        elapse(h,375001)
        h.run(400000)
        self.assertEqual(changes,[])
        u.receive(cable.frame(6,b""),9600)
        until(h,lambda:bool(u.tx),1500000)
        self.assertEqual(u.tx,cable.frame(1,b""))

        bad=Host(u,bytes(len(self.image)),speed=9600)
        until(h,lambda:bad.session.done,30000000)
        h.run(200000)
        self.assertEqual(bad.session.result,0x86)
        self.assertFalse(any(off==8 for off,value in changes))

    def test_consent(self):
        f=sole(self.raw)
        f[STAGE+15880+4]^=1
        h=self.start(bytes(f))
        h.gpio.inputs[12]=0
        self.assertEqual(call(h,"settings"),0)
        h.keypad.down("MENU")
        h.gpio.inputs[4]=0
        self.assertEqual(call(h,"settings"),0)
        del h.gpio.inputs[4]
        start=h.now
        self.assertEqual(call(h,"settings",limit=105000000),4)
        self.assertGreaterEqual(h.now-start,96000000)
        self.assertEqual(h.peek(0x6000,4),BANK[:4])
        self.assertFalse(h.int_flash.writes)
        h=self.start()
        h.gpio.inputs[12]=0
        h.keypad.down("MENU")
        self.assertEqual(call(h,"settings"),len(BANK))
        self.assertEqual(h.peek(0x6000,len(BANK)),BANK)
        self.assertFalse(h.int_flash.writes)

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

    def test_rearm(self):
        for policy in ("arm-ring","arm-endpoint"):
            h=self.start()
            u=h.uarts[1]
            wire(h,pointer=policy)
            host=WireHost(u,self.image,split=True)
            until(h,lambda:len(host.session.reads_made())>=2,30000000)
            self.assertEqual(host.session.reads_made(),[(0,224),(512,160)])

    def test_echo(self):
        h=self.start(native=board.native_features()-{"p33"})
        power_model(h,watchdog_steps=2400000)
        u=h.uarts[1]
        wire(h)
        peer=WireHost(u,self.image,late_ms=280)
        until(h,lambda:peer.session.reads,20000000,100000)
        self.assertFalse(peer.early)
        self.assertIn(peer.echo-peer.request,range(14400000,14600000))
        self.assertEqual(peer.barrier,3)
        self.assertGreater(h.lcd.pixels,0)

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

    def test_lock(self):
        for stuck in (0,1):
            h=self.start(wiring=(PD3,))
            h.debug.stuck=stuck
            host=Host(h.uarts[1],self.image)
            until(h,lambda:host.session.done or h.pc==0x110000,180000000,1000000)
            self.assertEqual(host.session.result,0x83)
            self.assertEqual(len(host.session.reads_made()),35)
            self.assertFalse(h.int_flash.writes)
            self.assertEqual(h.peek(0x2ff88,112),bytes(112))
            self.assertTrue(h.p33.reg(0x80)&16)
            self.assertEqual(h.core.get_reg("ipmask"),0)
            h.debug.stuck=None
            until(h,lambda:h.uarts[1].baud()==9600)
            Host(h.uarts[1],self.image)
            until(h,lambda:h.pc==0x110000,180000000,1000000)
            record_ok(h.peek(0x2ff88,112),h.int_flash.data,LOADER)
            self.assertFalse(h.debug.unlocked)

    def test_disable_fault(self):
        h=self.start()
        p=h.p33
        read=p.read
        # Timeout on the last byte of the final watchdog write. Even if
        # the register latched, the firmware cannot assume success.
        def fail(off,size):
            value=read(off,size)
            if off==8 and p.frame==[0,0x80,12] and h.int_flash.writes:
                value|=2
            return value
        p.read=fail
        host=Host(h.uarts[1],self.image)
        until(h,lambda:host.session.done,185000000,1000000)
        self.assertEqual(host.session.result,0x83)
        self.assertEqual(h.int_flash.writes[-1],(2,RECORD,RECORD+112))
        self.assertEqual(h.peek(0x2ff88,112),bytes(112))
        self.assertTrue(p.reg(0x80)&16)
        p.read=read
        until(h,lambda:h.uarts[1].baud()==9600)
        Host(h.uarts[1],self.image)
        until(h,lambda:h.pc==0x110000,180000000,1000000)
        record_ok(h.peek(0x2ff88,112),h.int_flash.data,LOADER)

    def check_exit(self,h,bit,status):
        self.assertEqual(h.pc,0x110000)
        self.assertEqual(h.core.get_reg("ipmask"),6)
        self.assertEqual(h.p33.reg(0x80),12)
        self.assertEqual(h.p33.reg(0x32),8 if bit else 4)
        self.assertFalse(h.debug.unlocked)
        expected=[]
        for group in ([(0x101000,status&0x80ffffff),(0x101040,0),(0x10f0d0,3)],
                      [(0x101074,0),(0x101070,0x1ffffff)],
                      [(0x10107c,0),(0x101078,0x1ffffff)],
                      [(0x10f0e0,0x1ffffff),(0x10f0e4,0)],
                      [(0x10f0d8,0x1ffffff),(0x10f0dc,0)]):
            expected.extend([("lock",1),*group,("lock",0)])
            for address,value in group:
                off,_,dev=h._find(address,4)
                self.assertEqual(dev.read(off,4),value,hex(address))
        self.assertEqual(h.debug.changes,expected)

    def test_exit(self):
        h=self.start(wiring=(PD3,))
        status=0xfedcbaef
        h.debug.write(4,4,0xe7)
        h._find(0x101000,4)[2].write(0,4,status)
        h.debug.write(4,4,0xe7)
        h.debug.changes.clear()
        h._fallback.write(0x1e511c,4,h._fallback.read(0x1e511c,4)|32)
        host=Host(h.uarts[1],self.image)
        until(h,lambda:h.pc==0x110000,180000000,2000000)
        self.check_exit(h,True,status)
        self.assertEqual((h.timer2.con,h.spi1.con,h.uarts[1].regs[0]&1),(0,0,0))
        self.assertIsNone(host.session.result)
        record_ok(h.peek(0x2ff88,112),h.int_flash.data,LOADER)

    def test_inner_crc(self):
        for field in (0,2):
            # Intact pinned bytes, damaged inner checksum, repaired outer checksums.
            bad=bytearray(self.image)
            at=0x7b200
            bad[at+field]^=1
            if field:
                struct.pack_into("<H",bad,at,crc(bad[at+2:at+32]))
            entry=bytearray(enc(bad[144:224]))
            struct.pack_into("<H",entry,4,crc(bad[at:at+15880]))
            bad[144:224]=enc(entry)
            header=bytearray(enc(bad[:64]))
            struct.pack_into("<H",header,2,crc(bad[64:224]))
            struct.pack_into("<H",header,0,crc(header[2:]))
            bad[:64]=enc(header)
            h=self.start()
            host=Host(h.uarts[1],bytes(bad))
            until(h,lambda:host.session.done or h.pc==0x110000,180000000,2000000)
            self.assertEqual(host.session.result,0x86)
            self.assertEqual(len(host.session.reads_made()),35)
            self.assertFalse(h.int_flash.writes)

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

    def test_wire(self):
        for policy in ("reset","ring","endpoint"):
            h=self.start()
            wire(h,pointer=policy,slow_tx=True)
            u=h.uarts[1]
            host=WireHost(u,self.image,split=True)
            until(h,lambda:h.pc==0x110000,220000000,2000000)
            self.assertIsNone(host.session.result)
            self.assertEqual((host.early,u.truncated,u.lost),(0,0,0))
            self.assertEqual(len(host.session.reads_made()),35)
            if policy!="reset":
                self.assertGreater(u.wraps,25)
            record_ok(h.peek(0x2ff88,112),h.int_flash.data,LOADER)


if __name__=="__main__":
    unittest.main(verbosity=2)
