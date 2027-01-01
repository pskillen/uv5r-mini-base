# SPDX-License-Identifier: MIT
"""Small probes of the linked binary, also run against isolated mutants."""
import struct
import unittest
import linked
from linked import call, SYNTH, SYMS, A
from common import APP, BANK, LOADER, fixture, crc
from model import (board, boot, ready, until, cable_tool, wire, WireHost, Host,
                   power_model, elapse)
from wiring import PD3
from pack import build
from layout import guard, enc
from private_check import RECORD, STAGE, test_bank, record_ok

cable = cable_tool()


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
