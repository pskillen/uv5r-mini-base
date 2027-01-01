# SPDX-License-Identifier: MIT
"""Trace register writes that the byte-oriented peripheral models do not require."""
import os
from pathlib import Path
import re
import struct
import unittest
from radio import RadioTest, APP, ROOT
from model import power_model, fail_timer, board, boot, until, ready, Host, cable_tool, wire, WireHost, elapse
from wiring import PA13, PD3


def dirty(app, **kw):
    h = boot(app, native=board.native_features()-{"p33"}, **kw)
    for i in range(16):
        h.core.set_reg(f"r{i}",0x100+i)
    h.core.set_reg("sp",0x400)
    h.core.poke(0x1e0008,struct.pack("<4I",0,0x1c0,0xc0c,0xa0))
    for a in (0x1e1800,0x1e1804,0x1e5100,0x1e511c,0x1e5124):
        h._fallback.write(a,4,0x50)
    h.p33.regs[0x80]=0xb7
    for r in (0x99,0x9a,0x9b,0xa5):
        h.p33.regs[r]=0x59
        h.p33.regs[r+256]=0xff
    h.feeds=[]
    emit=h.p33._set
    def log(reg,value):
        if reg==0x80:
            h.feeds.append(value)
        emit(reg,value)
    h.p33._set=log
    # Each checked bit starts opposite to its required state, including PB11 PU.
    for port,out,inputs,analog in ((0,0x400,0x1010,2),(64,0x3d3,0x804,8),(128,1,0x3c,0)):
        for reg,value in ((0,out),(8,~(inputs|analog)),(12,analog),(16,analog),(20,0xffff)):
            h.gpio.write(port+reg,4,value & 0xffff)
    h.edges=0  # count clock edges from the entry point only
    h.spi0.con,h.spi0.baud=0xa1,7
    h.spi1.con=0x1c03
    h.uarts[1].regs[0]=0x4801
    return h


def clocks(h):
    return struct.unpack("<4I",h.core.peek(0x1e0008,16))


class Hardware(RadioTest):
    def test_levels_watchdog_and_off(self):
        h=dirty(APP)
        # The RF model records a word on its last rising edge. Check idle
        # levels only after PC1 has ended that frame.
        until(h,lambda: len(h.rf.writes)==2 and h.gpio.level(0x21)
              and h.timer2.con==0x71,500000,1000)
        self.assertEqual(h.feeds[:5],[0xa7,0,12,28,92])
        self.assertEqual([h.p33.reg(r) for r in (0x99,0x9a,0x9b,0xa5)],[0x59]*4)
        self.assertEqual([h.p33.reg(r) for r in (0x199,0x19a,0x19b,0x1a5)],[0xfc,0xfc,3,0])
        self.assertGreater(h.p33.polls,25)
        self.assertEqual(h.p33.mem[8],0)
        for port,high,low,inputs,pull,analog in (
                (0,0x3c8,0x400,0x1010,0x1010,2),
                (1,0x420,0x3d3,0x804,0x800,8),
                (2,0x82,1,0x3c,0x3d,0)):
            out,_,direction,die,pu,pd=h.gpio.regs[port][:6]
            digital=high|low|inputs
            mask=digital|analog
            self.assertEqual((out&(high|low),direction&mask,die&mask,pu&mask,pd&mask),
                             (high,inputs|analog,digital,pull,0))
        self.assertEqual(h.rf.writes,[(0,32768),(0,0)])
        h.gpio.inputs[0x1b]=1
        h.run(7000000)
        self.assertTrue(h.gpio.level(0x1a))
        until(h,lambda: not h.gpio.level(0x1a),2000000,20000)
        h.run(23000000)
        self.assertFalse(h.p33.resets)
        until(h,lambda: h.p33.resets,3000000)
        until(h,lambda:h.pc==0x110000,2000000)
        self.assertTrue(h.p33.reg(0x80)&16)
        self.assertFalse(h.debug.changes)
        self.assertEqual(h.rf.writes,[(0,32768),(0,0)])

    def test_uart_setup_latch_while_panel_dead(self):
        cable = cable_tool()
        h=dirty(APP,chord=True,broken_screen=True)
        uart=h.uarts[1]
        writes=[]
        read,write=uart.read,uart.write
        def trace(off,size,value):
            if not off:
                writes.append(value)
            write(off,size,value)
        counts=[]
        idle=[]
        def latch(off,size):
            if off==40:
                counts.append((len(writes)-idle[-1],writes[-1]&0x1480))
            value=read(off,size)
            if off==0 and value&0x4800:
                idle.append(len(writes))
            return value
        uart.read,uart.write=latch,trace
        until(h,lambda: 0x6d in writes,1000000,10000)
        self.assertEqual(writes[-2:],[0x3400,0x6d])
        self.assertEqual(clocks(h),(0,0x1c0,0,0x60))
        self.assertEqual([h._fallback.read(a,4) for a in (0x1e1800,0x1e1804,0x1e5100)],
                         [0,0,0xf88])
        self.assertEqual(h._fallback.read(0x1e511c,4)&12,12)
        self.assertEqual(h._fallback.read(0x1e5124,4)&192,128)
        self.assertEqual([uart.regs[o] for o in (4,8,16,36)],[0,1249,150000,544])
        uart.receive(cable.frame(6,b""),9600)
        until(h,lambda: bool(uart.tx),50000000)
        self.assertEqual(uart.tx,cable.frame(1,b""))
        self.assertEqual(counts,[(1,0x1480)])
        self.assertFalse(h.lcd.pixels)

    def test_panel_reset_mux_mode_and_bytes(self):
        h=dirty(APP)
        trace,pulse,lights=[],[],[]
        h.gpio.watch(0x14,lambda v:pulse.append((v,h.now)))
        h.gpio.watch(0x17,lambda v:lights.append((v,h.lcd.pixels)))
        xfer=h.lcd.xfer
        def observe(value):
            if (not lights or not lights[-1][0]) and (not h.lcd.pixels or not h.lcd.data):
                trace.append((h.lcd.data,value,h.now,h.spi1.con))
            return xfer(value)
        h.lcd.xfer=observe
        until(h,lambda: lights and lights[-1][0]==1)
        self.assertEqual([v for v,t in pulse[-3:]],[1,0,1])
        a,b,c=[t for v,t in pulse[-3:]]
        self.assertGreaterEqual(min(b-a,c-b),96000)
        self.assertGreaterEqual(min(trace[0][2]-c,trace[1][2]-trace[0][2]),5760000)
        self.assertEqual(h._fallback.read(0x1e511c,4)&16,0)
        self.assertEqual(h.spi1.baud,5)
        self.assertEqual({con for _,_,_,con in trace},{0xb9})
        self.assertGreaterEqual(lights[-1][1],32768)
        expected = ("11 B1053A3A B2053A3A B3053A3A053A3A B403 C0620204 C1C0 C20D00 C38D6A "
                    "C48DEE C512 E0031B12113F3A32342F2B303A00010205 E1031B1211322F2A2F2E2C353F00000105 "
                    "FC8C 36A8 3A05 2A0020009F 2B0000007F 2C").split()
        prefix=[(int(i>0),b) for part in expected for i,b in enumerate(bytes.fromhex(part))]
        self.assertEqual([(d,b) for d,b,_,_ in trace[:len(prefix)]],prefix)
        commands=[b for d,b,_,_ in trace if not d]
        self.assertEqual(commands[len(expected):],[0x29,0x2a,0x2b,0x2c])
        self.assertEqual(h.p33.reg(0x199)&0xfc,0xfc)
        self.assertEqual(h.p33.reg(0x99),0x59)

    def test_ram_flash_ownership_and_exit(self):
        from common import LOADER, fixture
        from layout import guard
        from pack import build
        raw,_,key,spec=fixture()
        directory=guard.layout(raw,key)["parsed"]["plain"][0x4000:0x4100]
        synth=(ROOT/"build/synthetic.bin").read_bytes()
        h=dirty(synth,flash=raw,chord=True,directory=directory)
        h.mmu_regs.write(0,4,1)
        ready(h)
        calls,ops,errors=[],[],[]
        emit=h.spi0.write
        transitions=[]
        def spi(off,size,v):
            if off==0:
                transitions.append(v)
            if off==8:
                if h.spi0.bytes and (len(transitions)!=3 or not transitions[0]&0x4000 or transitions[1]&8):
                    errors.append("missing pending clear or idle transition")
                transitions.clear()
                if not calls or calls[-1][:2]!=(0x21127d4,1):
                    errors.append("no ownership")
                if h.spi0.con&~0x1000!=0xa9 or h.int_flash.pin!=PA13:
                    errors.append("CON or select")
                c=h.int_flash.cmd
                rx=bool(c and ((c[0]==3 and len(c)>=4) or c[0] in (5,0x9f)))
                if rx!=bool(h.spi0.con&4096):
                    errors.append("direction")
                if not c:
                    ops.append(v)
            if off==4 or (off==0 and v&0xa1!=0xa1):
                errors.append("lost inherited settings")
            emit(off,size,v)
        h.spi0.write=spi
        original=h.on_fault
        def rom(machine):
            c=h.core
            if h.pc in (0x21127d4,0x21127d8):
                calls.append((h.pc,c.get_reg("r0"),len(h.feeds),tuple(ops),
                              c.get_reg("rets"),clocks(h),h.mmu_regs.read(0,4)))
                ops.clear()
                # Take XIP code away while the controller belongs to the ROM.
                h.core.poke(board.APP,b"\xff"*len(synth) if h.pc==0x21127d4 else synth)
            return original(machine)
        h.on_fault=rom
        Host(h.uarts[1],build(raw,APP,LOADER,key,spec))
        until(h,lambda: h.pc in (0x110000,0x2110000),180000000,2000000)
        self.assertFalse(errors[:4])
        self.assertGreater(len(calls),250)
        self.assertEqual(len(calls)%2,1)
        self.assertTrue(all(0x2000100<=c[4]<0x2001000 for c in calls))
        for i in range(0,len(calls)-1,2):
            start,finish=calls[i:i+2]
            self.assertEqual((start[:2],finish[:2]),((0x21127d4,1),(0x21127d8,1)))
            self.assertEqual(start[2],finish[2])
            self.assertGreater(calls[i+2][2],finish[2])
            self.assertEqual(start[3],())
            self.assertIn(finish[3],[(0x9f,0x9f,3),(3,),(6,2,5),(6,32,5)])
        self.assertEqual(calls[1][3],(0x9f,0x9f,3))
        self.assertEqual(h.feeds[-3:],[0x5c,0,12])
        self.assertEqual(calls[-1][:2],(0x21127d4,0))
        self.assertEqual(calls[-1][5:],((0x300,0x1c0,0,0x60),0))
        self.assertEqual(clocks(h)[:2],(0,3))
        self.assertEqual(h.core.peek(0x1e0040,4),struct.pack("<I",0x3440002a))
        self.assertEqual([h.core.get_reg(r) for r in ("sp","ssp","usp")],[0x10c20,0x10c20,0x11020])
        for r in [f"r{i}" for i in range(16)]+["psr","rets","rete","retx"]:
            self.assertEqual(h.core.get_reg(r),0,r)
        self.assertEqual(h.rf.writes,[(0,32768),(0,0)])
        self.assertFalse(h.ext_flash.writes)


def screen(h):
    """Decode the actual pixels and reject a wrong, blank or truncated field."""
    font=(ROOT/"demo/font.h").read_text()
    chars=dict(zip([int(n,8) for n in re.findall(r"0[0-7]{5}",font)],
                   "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ=*#/- "))
    chars[0]=" "
    rows=[]
    for y in range(12):
        row=""
        for x in range(16):
            bits=0
            for i in range(5):
                for j in range(3):
                    bits=2*bits+(h.lcd.frame[(10*y+2*i)*128+8*x+2*j]==0xffff)
            row+=chars.get(bits,"?")
        rows.append(row.strip())
    return rows


def trial_image():
    return (Path(os.environ.get("MUTANT_DIR",ROOT/"build"))/"test-trial.bin").read_bytes()


def skip_quiet(h):
    """Advance just the idle interval after the marker, outside the timer probe."""
    until(h,lambda:h.polling and h.gpio.level(0x17),60000000)
    elapse(h,562500)


class Evidence(RadioTest):
    def test_probe_select(self):
        for wiring,name in (((PD3,),"PD 856014"),((),"NO FLASH "),((PA13,PD3),"PA 856014")):
            with self.subTest(wiring=wiring):
                h=dirty(trial_image(),address=0x1e40100,wiring=wiring)
                skip_quiet(h)
                until(h,lambda:len(h.uarts[1].tx)>=816,20000000)
                self.assertEqual(bytes(h.uarts[1].tx[408:]).decode().splitlines()[20],"PB11 0 "+name)
                self.assertEqual(h.int_flash.probes,list(wiring[:1])*2)
                self.assertFalse(h.int_flash.writes or h.ext_flash.writes)

    def test_protection_and_dma(self):
        h=dirty(trial_image(),address=0x1e40100)
        regs=(0x101070,0x101074,0x101050,0x101054,0x101058,0x10105c,0x10f0d8,0x10f0dc)
        values=[0x12340000+i for i in range(8)]
        h.debug.write(4,4,0xe7)
        for a,v in zip(regs,values):
            off,_,dev=h._find(a,4)
            dev.write(off,4,v)
        h.debug.write(4,4,0xe7)
        wire(h,pointer="arm-total")
        u=h.uarts[1]
        skip_quiet(h)
        until(h,lambda:len(u.tx)>=816,15000000)
        h.debug.write(4,4,0xe7)
        for a,v in zip(regs,values):
            off,_,dev=h._find(a,4)
            self.assertEqual(dev.read(off,4),v)
            dev.write(off,4,0)  # only the entry snapshot should survive
        h.debug.write(4,4,0xe7)
        h.keypad.down("A/B")
        u.receive(b"ABC",9600)
        until(h,lambda:screen(h)[10]=="RX28    00000003",24000000)
        self.assertEqual([int(line[-8:],16) for line in screen(h)[:8]],values)
        self.assertEqual(screen(h)[8],"PB11 0 PA 856014")
        self.assertEqual(screen(h)[9],f"RX1C    {u.regs[0x1c]:08X}")
        # If silicon exposes a moving address, display that raw value too.
        read=u.read
        u.read=lambda off,size: read(off,size)+(u.wp if off==0x1c else 0)
        u.receive(b"DE",9600)
        until(h,lambda:screen(h)[11]=="RX FIRST00000003",20000000)
        self.assertEqual(screen(h)[9],f"RX1C    {u.regs[0x1c]+5:08X}")
        self.assertEqual(screen(h)[10],"RX28    00000005")
        self.assertEqual((u.arms,u.latches),(1,2))
        self.assertEqual(len(u.tx),816)
        h.gpio.inputs[0x1b]=1
        until(h,lambda:screen(h)[8]=="PB11 1 PA 856014",10000000,10000)

    def test_text_and_key(self):
        cable = cable_tool()
        h=dirty(trial_image(),address=0x1e40100)
        wire(h,slow_tx=True)
        u=h.uarts[1]
        until(h,lambda:u.arms,1000000,10000)
        armed=h.now
        until(h,lambda:bool(u.tx),80000000,100000)
        self.assertIn(h.now-armed,range(72000000,72400000))
        until(h,lambda:len(u.tx)>=816,60000000,100000)
        self.assertEqual(u.baud(),9600)
        entry=bytes(u.tx[:408]).decode("ascii").splitlines()
        self.assertEqual(entry[11].strip(),"SPI0 ROM PROBE")
        self.assertEqual(entry[7:9],["SUS CON --------","SUS DIV --------"])
        report=bytes(u.tx[408:]).decode("ascii").splitlines()
        self.assertEqual(entry[:7],report[:7])
        self.assertEqual(entry[12:20]+entry[21:],report[12:20]+report[21:])
        self.assertEqual(entry[20],"PB11 0 ---------")
        self.assertEqual(report[20],"PB11 0 PA 856014")
        self.assertEqual([x.strip() for x in report[:12]],screen(h))
        self.assertEqual(len(report),24)
        self.assertEqual(report[21],f"RX1C    {u.regs[0x1c]:08X}")
        self.assertEqual(list(cable.FrameParser().feed(bytes(u.tx))),[])
        h.keypad.down("A/B")
        until(h,lambda:len(u.tx)>=1224,50000000)
        self.assertEqual([x.strip() for x in report[12:]],screen(h))
        self.assertIn(b"A/B     MENU=UPD",u.tx[816:])
        self.assertEqual(u.truncated,0)
        h.run(2000000)
        self.assertEqual(len(u.tx),1224)


class Quiet(RadioTest):
    def test_host_mutes_text(self):
        cable = cable_tool()
        image=trial_image()
        h=dirty(image,address=0x1e40100)
        wire(h,slow_tx=True)
        u=h.uarts[1]
        until(h,lambda:u.arms,1000000,10000)
        ping=cable.frame(6,b"")
        u.receive(ping,9600)
        until(h,lambda:u.latches,35000000)
        h.keypad.down("UP")
        # A new key queues a report. Allow a full 1.1 s after the first
        # latch, even when the panel delayed handling the first ping.
        u.receive(ping,9600,52800000)
        until(h,lambda:u.latches==2,60000000)
        self.assertFalse(u.tx)
        # Silence after the last ping must never revive that pending report.
        h.run(5000000)
        elapse(h,600000)
        h.run(2000000)
        self.assertFalse(u.tx)
        h.keypad.up()
        h.keypad.down("MENU")
        until(h,lambda:len(h.rf.writes)==4,20000000)
        h.polling=False
        ready(h)
        u.receive(ping,9600)
        until(h,lambda:bool(u.tx),2000000)
        self.assertEqual(u.tx,cable.frame(1,b""))

    def test_timer_fails_during_panel_init(self):
        h=dirty(trial_image(),address=0x1e40100)
        wire(h)
        until(h,lambda:h.uarts[1].arms,1000000,10000)
        read=h.timer2.read
        stopped=read(4,4)
        h.timer2.read=lambda off,size: stopped if off==4 else read(off,size)
        until(h,lambda:h.polling and h.gpio.level(0x17),35000000)
        elapse(h,562500)
        until(h,lambda:screen(h)[11]=="-       MENU=UPD",15000000)
        self.assertEqual(screen(h)[9],"2MS T0Y FFFFFFFF")
        self.assertEqual(h.timer1.con,0x8039)  # still running with wrap pending

    def test_blank_serial_and_rx_abort(self):
        h=dirty(trial_image(),address=0x1e40100)
        h.lcd.xfer=lambda b:255
        wire(h,slow_tx=True)
        u=h.uarts[1]
        before=h.on_fault
        calls=[]
        def probe(machine):
            if h.pc in (0x21127d4,0x21127d8):
                calls.append(h.pc)
                self.assertEqual(len(u.tx),408)
                self.assertIsNone(u.tx_due)
                self.assertIn(b"SPI0 ROM PROBE",u.tx)
                self.assertIn(b"CLK10   00000C0C",u.tx)
                self.assertIn(b"SSP HI",u.tx)
            return before(machine)
        h.on_fault=probe
        skip_quiet(h)
        until(h,lambda:len(u.tx)>=816,60000000,100000)
        self.assertEqual(calls,[0x21127d4,0x21127d8])
        self.assertFalse(h.lcd.pixels)
        self.assertIn(b"SPI1   P33   0B7",u.tx)
        self.assertIn(b"SSP HI",u.tx)
        h.keypad.down("UP")
        until(h,lambda:len(u.tx)>820,20000000,5000)
        # Start of an incoming ping in RAM, before the idle flag.
        h.poke(u.regs[0x1c],b"\xaa")
        sent=len(u.tx)
        h.run(2000000)
        self.assertLessEqual(len(u.tx),sent+1)

    def test_p33_menu(self):
        cable = cable_tool()
        from model import power_model
        h=dirty(trial_image(),address=0x1e40100)
        power_model(h,p33_steps=100000)
        h.keypad.down("MENU")
        ready(h)
        u=h.uarts[1]
        u.receive(cable.frame(6,b""),9600)
        until(h,lambda:bool(u.tx),2000000)
        self.assertEqual(u.tx,cable.frame(1,b""))
        self.assertFalse(h.lcd.pixels)


class Faults(RadioTest):
    def start(self, p33=False, frozen=False, chord=False):
        from model import power_model
        image=(ROOT/"build/trial-synthetic.bin").read_bytes() if chord else trial_image()
        h=dirty(image,address=0x1e40100,chord=chord)
        # Recovery runs without initialising the program's globals.
        h.poke(0x6000,b"\xa5"*1024)
        wire(h,slow_tx=True)
        if p33:
            power_model(h,p33_steps=100000)
        if frozen:
            read=h.timer2.read
            h.timer2.read=lambda off,size: 0 if off==4 else read(off,size)
        ready(h)
        self.assertEqual(h.uarts[1].baud(),9600)
        self.assertFalse(h.uarts[1].tx)
        return h

    def check_line(self,h,reason,value):
        cable = cable_tool()
        u=h.uarts[1]
        expected=f"FAULT {reason} P33={value} CLK=00000000 000001C0 00000C0C 000000A0\n".encode()
        until(h,lambda:b"\n" in u.tx,12000000,50000)
        self.assertEqual(u.tx,expected)
        self.assertFalse(list(cable.FrameParser().feed(bytes(u.tx))))
        u.receive(cable.frame(6,b""),9600)
        reply=cable.frame(1,b"")
        until(h,lambda:len(u.tx)>=len(expected)+len(reply),2500000)
        self.assertEqual(u.tx,expected+reply)
        self.assertEqual((u.arms,u.truncated,u.lost),(1,0,0))
        self.assertFalse(h.int_flash.writes or h.ext_flash.writes)

    def test_startup_faults(self):
        for p33,frozen,reason in ((True,False,"P33"),(False,True,"T2"),(True,True,"P33+T2")):
            with self.subTest(reason=reason):
                h=self.start(p33,frozen,chord=frozen)
                elapse(h,562500)
                self.check_line(h,reason,"100" if p33 else "0B7")

    def test_p33_fault_after_read(self):
        h=dirty(trial_image(),address=0x1e40100)
        wire(h,slow_tx=True)
        # Fail just the first configuration byte, after the three read bytes.
        write,read=h.p33.write,h.p33.read
        attempts=0
        def start(off,size,value):
            nonlocal attempts
            if off==8 and value==0x11: attempts+=1
            write(off,size,value)
        h.p33.write=start
        h.p33.read=lambda off,size: read(off,size) | (2 if off==8 and attempts==4 else 0)
        ready(h)
        elapse(h,562500)
        self.check_line(h,"P33","0B7")

    def test_ping_during_fault_line(self):
        cable = cable_tool()
        h=self.start(frozen=True)
        u=h.uarts[1]
        elapse(h,562500)
        until(h,lambda:len(u.tx)>=5,2000000,10000)
        u.receive(cable.frame(6,b""),9600)
        until(h,lambda:u.tx.endswith(cable.frame(1,b"")),2500000)
        self.assertTrue(u.tx.startswith(b"FAULT"))
        self.assertNotIn(b"\n",u.tx)
        self.assertEqual((u.arms,u.truncated,u.lost),(1,0,0))


class Trial(RadioTest):
    def test_before_probe(self):
        cable = cable_tool()
        image=trial_image()
        h=dirty(image,address=0x1e40100)
        h.keypad.down("MENU")
        ready(h)
        self.assertFalse(h.lcd.pixels)
        h.uarts[1].receive(cable.frame(6,b""),9600)
        until(h,lambda:bool(h.uarts[1].tx),2000000)
        self.assertEqual(h.uarts[1].tx,cable.frame(1,b""))

    def test_stock_clock_trial(self):
        # Keep the model's 48M steps/s, halve its bus relative to that.
        from private_check import cycle
        from images import fake_load
        from check import verify
        from common import LOADER, fixture, prefix_flags
        from layout import guard
        from pack import build
        raw,_,key,spec=fixture()
        target=build(raw,APP,LOADER,key,spec)
        expected=verify(raw,APP,target,key,spec,**prefix_flags())
        image=(ROOT/"build/trial-synthetic.bin").read_bytes()
        directory=guard.layout(raw,key)["parsed"]["plain"][0x4000:0x4100]
        h=dirty(image,address=0x1e40100,chord=True,flash=raw,directory=directory)
        h.core.poke(0x1e0008,struct.pack("<4I",0x101,0x1c0,0,0x50))
        h.timer0.spc=h.timer2.spc=2
        ready(h)
        self.assertFalse(h.lcd.pixels)
        self.assertEqual(h.timer2.con,0x31)
        u=h.uarts[1]
        self.assertEqual(u.regs[16],75000)
        wire(h,pointer="ring",slow_tx=True)
        def trial(*args):
            host=WireHost(u,target,late_ms=275,split=True)
            until(h,lambda:h.pc==0x110000,210000000,2000000)
            self.assertIn(host.echo-host.request,range(14400000,14600000))
            self.assertEqual(u.regs[16],6250)
            self.assertFalse(u.lost or u.truncated or h.ext_flash.writes or h.rf.tx_writes)
            return bytes(h.int_flash.data),h.peek(0x2ff88,112),h.int_flash.writes
        cycle(raw,key,target,expected,LOADER,False,trial,fake_load)

    def test_silent_spi_manual_retry(self):
        image=trial_image()
        h=dirty(image,address=0x1e40100)
        xfer=h.lcd.xfer
        h.lcd.xfer=lambda b: 255  # controller completes, display sees no bytes
        skip_quiet(h)
        self.assertFalse(h.lcd.pixels)
        h.lcd.xfer=xfer
        h.keypad.down("SK2")
        until(h,lambda: screen(h)[11]=="CENTRE  MENU=UPD" and h.gpio.level(0x17),60000000)
        self.assertEqual(screen(h)[0],"GPIO   P33   0B7")
        self.assertEqual(screen(h)[11],"CENTRE  MENU=UPD")
        self.assertFalse(h.int_flash.writes or h.ext_flash.writes)

    def test_diagnostics_and_menu(self):
        cable = cable_tool()
        image=trial_image()
        for stall in (None,1):
            h=dirty(image,address=0x1e40100,stall=stall,chord=True)
            before=h.on_fault
            def probe(machine):
                if h.pc in (0x21127d4,0x21127d8):
                    self.assertTrue(h.gpio.level(0x17))
                    self.assertEqual(screen(h)[11],"SPI0 ROM PROBE")
                    self.assertEqual(h.core.get_reg("r0"),1)
                    h.spi0.con,h.spi0.baud=(0x95,3) if h.pc==0x21127d4 else (0xa1,7)
                return before(machine)
            h.on_fault=probe
            skip_quiet(h)
            until(h,lambda: len(h.uarts[1].tx)>=816,60000000)
            self.assertEqual(len(h.uarts[1].tx),816)
            h.uarts[1].tx.clear()
            rows=screen(h)
            self.assertEqual(rows[0],("GPIO" if stall else "SPI1")+"   P33   0B7")
            self.assertEqual([line[-8:] for line in rows[1:9]],
                             [f"{v:08X}" for v in (0,0x1c0,0xc0c,0xa0,0xa1,7,0x95,3)])
            self.assertIn(int(rows[9][-8:],16),range(749,753))
            self.assertEqual(rows[11],"=       MENU=UPD")
            self.assertEqual(bool(h.edges),bool(stall))
            h.keypad.up()
            h.gpio.inputs.pop(4)
            h.keypad.down("UP")
            h.uarts[1].receive(b"hello",9600)
            until(h,lambda: screen(h)[10]=="UART 0800 N 0005" and screen(h)[11]=="UP      MENU=UPD",40000000)
            self.assertFalse(h.uarts[1].tx or h.int_flash.writes or h.ext_flash.writes)
            h.keypad.up()
            h.keypad.down("MENU")
            until(h,lambda: len(h.rf.writes)==4,15000000)
            self.assertEqual(h.rf.writes,[(0,32768),(0,0)]*2)
            h.polling=False
            ready(h)
            h.uarts[1].receive(cable.frame(6,b""),9600)
            until(h,lambda: bool(h.uarts[1].tx),2000000)
            self.assertEqual(h.uarts[1].tx,cable.frame(1,b""))


class ClockTrial(RadioTest):
    def trial(self,phase):
        h=dirty(trial_image(),address=0x1e40100,phase=phase)
        h.core.poke(0x1e0008,struct.pack("<4I",0,0x1c3,0x80000000,0xce0))
        h.p33.regs[0x80]=0x1c
        wire(h,slow_tx=True)
        return h

    def test_cable_screen(self):
        from artwork import reference
        for early in (False,True):
            with self.subTest(early=early):
                h=self.trial(65532 if early else 45678)
                if not early:
                    until(h,lambda:h.gpio.level(0x17),35000000)
                h.keypad.down("MENU")
                until(h,lambda:len(h.rf.writes)==(2 if early else 4) and h.uarts[1].arms==(1 if early else 2),20000000,5000)
                h.keypad.up()
                self.assertFalse(h.gpio.level(0x17))
                until(h,lambda:h.gpio.level(0x17),50000000)
                frame=struct.pack('<16384H',*h.lcd.frame)
                self.assertTrue(any(frame==reference(theme,'waiting') for theme in ('mm9pdy','plain')))
                self.assertEqual(h.edges,0)
                self.assertFalse(h.int_flash.writes)

    def test_report(self):
        h=self.trial(0)
        u=h.uarts[1]
        until(h,lambda:len(u.tx)>=816,145000000,100000)
        for offset in (0,408):
            report=bytes(u.tx[offset:offset+408]).decode().splitlines()
            self.assertEqual(len(report),24)
            self.assertTrue(all(len(row)==16 for row in report))
            self.assertEqual(report[0],"SPI1   P33   01C")
            self.assertEqual([r[-8:] for r in report[1:5]],["00000000","000001C3","80000000","00000CE0"])
            self.assertIn(int(report[9][-8:],16),range(749,755))
        self.assertEqual(report[20],"PB11 0 PA 856014")
        self.assertEqual(screen(h),[x.strip() for x in report[:12]])
        for y in range(9,120,10):
            self.assertNotIn(0xffff,h.lcd.frame[y*128:(y+1)*128])
        self.assertEqual(h.edges,0)
        self.assertFalse(u.truncated or u.lost)

    def test_stopwatch(self):
        h=self.trial(64491)
        u=h.uarts[1]
        until(h,lambda:len(u.tx)>=816,145000000)
        h.keypad.down("#")
        until(h,lambda:b"CLOCK START\n" in u.tx,40000000,20000)
        first=h.now
        h.keypad.up()
        until(h,lambda:b"CLOCK +2S " in u.tx and u.tx.endswith(b"\n"),105000000,20000)
        self.assertIn(h.now-first,range(96000000,98000000))
        _,_,elapsed,_,aux=bytes(u.tx).splitlines()[-1].split()
        self.assertIn(int(elapsed,16),range(750000,756000))
        self.assertAlmostEqual(int(aux,16),int(elapsed,16)%64512,delta=2)
        self.assertIn(0xffff,h.lcd.frame[121*128:])
        self.assertEqual(h.edges,0)
        self.assertFalse(u.lost or u.truncated)



class Companion(RadioTest):
    def run_trial(self, fault=None, gap=False):
        h=dirty(trial_image(),address=0x1e40100,inclusive=fault is None)
        wire(h,slow_tx=True)
        u=h.uarts[1]
        if fault=="late":
            until(h,lambda:h.gpio.level(0x17),35000000)
            self.assertTrue(screen(h)[9].startswith("2MS T0Y "))
            fail_timer(h,"ignore")
        elif fault:
            fail_timer(h,fault)
        until(h,lambda:len(u.tx)>=816,148000000,100000)
        expected="N" if fault else "Y"
        reports=bytes(u.tx[:816]).decode().splitlines()
        self.assertEqual(len(reports),48)
        for index in (9,33):
            self.assertTrue(reports[index].startswith("2MS T0"+expected+" "),reports[index])
            self.assertIn(int(reports[index][-8:],16),range(749,756))
        self.assertEqual(screen(h)[9],reports[33])
        self.assertFalse(u.truncated or u.lost)
        if not gap:
            return
        power_model(h,p33_steps=128,watchdog_steps=2400000)
        u.tx.clear()
        h.keypad.down("*")
        until(h,lambda:len(u.tx)>=408,40000000,10000)
        h.keypad.up()
        start,feeds=h.now,h.p33.feed_count
        until(h,lambda:b"GAP " in u.tx and u.tx.endswith(b"\n"),55000000,10000)
        self.assertIn(h.now-start,range(48000000,50000000))
        self.assertGreater(h.p33.feed_count-feeds,20)
        row=bytes(u.tx).splitlines()[-1].decode().split()
        self.assertEqual(row[:2]+row[3:],["GAP","1S","T0",expected])
        target=375000%65536 if fault else 375000
        self.assertIn(int(row[2],16),range(target,target+40))
        self.assertFalse(h.timer1.con or u.lost or u.truncated)

    def test_gap(self):
        self.run_trial(gap=True)

    def test_ignored(self):
        self.run_trial("ignore",gap=True)

    def test_stuck(self):
        self.run_trial("stuck")

    def test_slow(self):
        self.run_trial("slow")

    def test_late(self):
        self.run_trial("late")


if __name__=="__main__":
    unittest.main(verbosity=2)
