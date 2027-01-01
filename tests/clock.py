# SPDX-License-Identifier: MIT
"""Time the linked images against machine steps, independent of guest counters."""
import struct
import unittest
from radio import RadioTest, APP
from linked import call, SYNTH, SYMS
from model import fail_timer, spi_clock, boot, ready, until, wire, Host, WireHost, elapse, busy_flash, power_model


def aligned(h, fine):
    # No guest execution during the gap. The next access advances all
    # free-running devices, including pending flags, from machine time.
    elapse(h,(fine-h.timer2.read(4,4))%65536)


def sample(h, ticks):
    before=h.now
    value=call(h,"mini_ticks")
    expected=(before-ticks[0])//128
    actual=(value-ticks[1])&0xffffffff
    assert expected<=actual<=expected+1, (expected,actual)
    return before,value


class Clock(RadioTest):
    def start(self, **kw):
        h=boot(SYNTH,chord=True,**kw)
        ready(h)
        return h

    def test_gaps(self):
        for width,phase,offset,inclusive in ((16,65534,0,False),(16,173,127,False),
                                             (16,32768,91,True),(32,35765,63,False)):
            with self.subTest(width=width,phase=phase,offset=offset,inclusive=inclusive):
                h=self.start(width=width,phase=phase,offset=offset,inclusive=inclusive)
                t=h.now,call(h,"mini_ticks")
                for gap in (1,64511,65535,65536,65537,3*65536+101,375000,1500000,3750000):
                    elapse(h,gap)
                    t=sample(h,t)
                self.assertEqual(h.timer0.prd,64512+inclusive)
                self.assertEqual(h.timer2.prd,min(1<<width,0xffffffff))
                self.assertEqual(h.timer2.read(4,4)>65535,width==32)
                # Show where the extension becomes ambiguous. These extra
                # 63 wraps are invisible to both fine and companion phases.
                t=sample(h,t)  # account for the preceding crossing check
                elapse(h,63*65536)
                self.assertLess((call(h,"mini_ticks")-t[1])&0xffffffff,10)
        self.assertTrue(0x2000100<=SYMS["mini_ticks"]<0x2001000)

    def test_rollover(self):
        h=self.start(phase=65000)
        start=h.now,call(h,"mini_ticks")
        t=start
        # Cross 2^32 in legal gaps. Never write CNT or the firmware's state.
        for _ in range(1146):
            elapse(h,3750000)
            t=sample(h,t)
        self.assertGreater(h.now-start[0],128*(1<<32))
        self.assertLess(t[1],10000000)
        self.assertAlmostEqual((t[1]-start[1])&0xffffffff,
                               ((t[0]-start[0])//128)&0xffffffff,delta=1)

    def test_identical_lows(self):
        h=self.start()
        lows=[]
        for _ in range(20):
            start=h.now
            lows.append(h.timer2.read(4,4))
            call(h,"mini_watchdog")
            h.skipped+=65536*128-(h.now-start)
            h.event_changed()
        self.assertEqual(len(set(lows)),1)
        self.assertFalse(h.peek(SYMS["peripheral_fault"],1)[0])
        self.assertFalse(h.timer1.con&3)

    def test_fallback_origin(self):
        h=self.start()
        elapse(h,13*65536+40123)
        call(h,"mini_ticks")
        prior=call(h,"mini_ticks")
        frozen=h.timer2.read(4,4)
        original=h.timer2.read
        h.timer2.read=lambda off,size: frozen if off==4 else original(off,size)
        for _ in range(20):
            call(h,"mini_watchdog")
        self.assertTrue(h.timer1.con&3)
        t=h.now,call(h,"mini_ticks")
        # Timer 1 runs during its own qualification. The new epoch must
        # include those ticks without losing or inventing a fine wrap.
        self.assertIn(t[1]-prior,range(256,300))
        elapse(h,2*375000)
        sample(h,t)
        h.timer2.read=original
        call(h,"restart_board")
        self.assertEqual(h.timer1.con,0)
        self.assertTrue(h.timer0.con&3 and h.timer2.con&3)
        self.assertLess(call(h,"mini_ticks"),70000)
        self.assertEqual(h.peek(SYMS["peripheral_fault"],1),b"\0")

    def test_short(self):
        h=self.start()
        power_model(h,p33_steps=12000)
        aligned(h,65530)
        start=h.now
        self.assertTrue(call(h,"p33",0x20,0x80,0x40))
        self.assertIn(h.now-start,range(36000,38000))
        # First byte spans a wrap, with a real one-millisecond deadline.
        h.p33.delay=0
        self.assertTrue(call(h,"flash_read",0x94000,0x6000,1))
        read=h.spi0.read
        h.spi0.read=lambda off,size: read(off,size)&~0x8000 if off==0 else read(off,size)
        aligned(h,65520)
        start=h.now
        self.assertFalse(call(h,"flash_read",0x94000,0x6000,1))
        self.assertIn(h.now-start,range(47800,52000))
        wire(h,slow_tx=True)
        aligned(h,65532)
        self.assertTrue(call(h,"send",2,8))
        self.assertEqual(len(h.uarts[1].tx),15)

    def test_healthy_spi(self):
        h=self.start()
        # Three ticks on the wire, well within the 24-tick deadline. Sweep
        # the read phase on successive wraps with no simulated stall.
        spi_clock.enable_spi1(h,ticks_hz=48000000,source_hz=6000000)
        h.spi1.baud=5
        start=h.now
        for i in range(64):
            aligned(h,65534)
            self.assertTrue(call(h,"send_byte",i))
        self.assertGreater(h.now-start,60*65536*128)
        self.assertEqual(h.spi1.completed,64)
        self.assertFalse(h.spi1.error or h.edges or call(h,"lcd_gpio"))

    def test_session(self):
        from common import LOADER, fixture
        from layout import guard
        from pack import build
        from private_check import RECORD
        raw,_,key,spec=fixture()
        directory=guard.layout(raw,key)["parsed"]["plain"][0x4000:0x4100]
        h=self.start(flash=raw,directory=directory,phase=65111)
        wire(h,slow_tx=True)
        power_model(h,p33_steps=180,watchdog_steps=48000000)
        busy_flash(h,20000)
        # The first busy status is followed by a long erase pause. Resume
        # just after a fine wrap, still busy, before the one-second ceiling.
        transfer=h.int_flash.xfer
        def pause(value):
            status=transfer(value)
            if h.int_flash.busy_polls==1 and len(h.int_flash.cmd)==2:
                ticks=3*65536-h.timer2.read(4,4)
                h.int_flash.busy_until+=128*ticks
                elapse(h,ticks)
            return status
        h.int_flash.xfer=pause
        host=WireHost(h.uarts[1],build(raw,APP,LOADER,key,spec),split=True)
        until(h,lambda:h.pc==0x110000 or host.session.done,230000000,1000000)
        self.assertEqual(h.pc,0x110000)
        self.assertEqual(len(host.session.reads_made()),35)
        self.assertEqual(h.int_flash.writes[-1],(2,RECORD,RECORD+112))
        self.assertFalse(h.uarts[1].lost or h.uarts[1].truncated or h.p33.expiry)
        self.assertGreater(h.p33.feed_count,100)
        self.assertGreater(h.int_flash.busy_polls,100)
        self.assertEqual((h.timer0.con,h.timer1.con,h.timer2.con),(0,0,0))



def trusted(h):
    # The pre-check image always accepted Timer 0, with no trust flag.
    if "companion_trusted" not in SYMS:
        return True
    return bool(h.peek(SYMS["companion_trusted"],1)[0])


class Faults:
    def machine(self, **kw):
        h=boot(SYNTH,chord=True,**kw)
        if self.fault!="late":
            fail_timer(h,self.fault)
        ready(h)
        if self.fault=="late":
            self.assertTrue(trusted(h))
            fail_timer(h,"ignore")
        return h

    def test_cable(self):
        from common import LOADER, fixture
        from layout import guard
        from pack import build
        from private_check import RECORD
        raw,_,key,spec=fixture()
        directory=guard.layout(raw,key)["parsed"]["plain"][0x4000:0x4100]
        h=self.machine(flash=raw,directory=directory)
        wire(h,slow_tx=True)
        u=h.uarts[1]
        host=Host(u,build(raw,APP,LOADER,key,spec),9600)
        until(h,lambda:h.pc==0x110000 or host.session.done,1100000000,2000000)
        self.assertEqual(h.pc,0x110000)
        self.assertEqual(len(host.session.reads_made()),35)
        self.assertEqual(h.int_flash.writes[-1],(2,RECORD,RECORD+112))
        self.assertFalse(u.lost or u.truncated or trusted(h))

    def test_consent(self):
        from common import fixture
        from guards import STAGE, sole
        f=sole(fixture()[0])
        f[STAGE+15880+4]^=1
        h=self.machine(flash=bytes(f))
        h.gpio.inputs[12]=0
        h.keypad.down("MENU")
        start=h.now
        self.assertEqual(call(h,"settings",limit=105000000),4)
        self.assertIn(h.now-start,range(96000000,100000000))
        self.assertFalse(h.int_flash.writes or trusted(h))

    def test_glitch(self):
        h=self.machine()
        # Put the late PRD fault just before the expected companion wrap.
        if self.fault=="late":
            elapse(h,(64512-300-h.timer0.read(4,4))%64512)
        h.gpio.inputs[0x1b]=1
        call(h,"mini_poll")
        elapse(h,750)
        call(h,"mini_poll",limit=1000000)
        h.gpio.inputs[0x1b]=0
        call(h,"mini_poll")
        self.assertTrue(h.gpio.level(0x1a))
        self.assertFalse(h.p33.resets or trusted(h))
        t=h.now,call(h,"mini_ticks")
        elapse(h,2000)
        sample(h,t)


class Ignored(Faults,RadioTest):
    fault="ignore"


class Stuck(Faults,RadioTest):
    fault="stuck"


class Slow(Faults,RadioTest):
    fault="slow"


class Late(Faults,RadioTest):
    fault="late"


class Trust(RadioTest):
    def test_startup(self):
        for fault in (None,"ignore","stuck","slow"):
            with self.subTest(fault=fault):
                h=boot(SYNTH,chord=True)
                if fault:
                    fail_timer(h,fault)
                _,why=h.run_until(SYMS["settle"],250000)
                self.assertEqual(why,"break")
                self.assertEqual(trusted(h),fault is None)

    def test_drift(self):
        for fault in ("fast","slow","stuck"):
            with self.subTest(fault=fault):
                h=boot(SYNTH,chord=True)
                ready(h)
                self.assertTrue(trusted(h))
                fail_timer(h,fault)
                t=h.now,call(h,"mini_ticks")
                for _ in range(350):
                    elapse(h,1)
                    t=sample(h,t)
                self.assertFalse(trusted(h))

    def test_frozen(self):
        for gap in (600,2000,8000,1024,65536):
            with self.subTest(gap=gap):
                h=boot(SYNTH,chord=True)
                ready(h)
                prior=call(h,"mini_ticks")
                read=h.timer2.read
                frozen=read(4,4)
                h.timer2.read=lambda off,size: frozen if off==4 else read(off,size)
                for _ in range(20):
                    elapse(h,gap)
                    call(h,"mini_watchdog")
                self.assertTrue(h.timer1.con&3)
                self.assertTrue(h.peek(SYMS["peripheral_fault"],1)[0])
                self.assertLess(call(h,"mini_ticks")-prior,6*gap+200)

    def test_late(self):
        for fault in ("ignore","fast","slow","stuck"):
            with self.subTest(fault=fault):
                h=boot(SYNTH,chord=True)
                ready(h)
                self.assertTrue(trusted(h))
                t=h.now,call(h,"mini_ticks")
                fail_timer(h,fault)
                # Aliases to a plausible number of wraps with no residual.
                gap=2048 if fault=="slow" else 1024
                if fault=="ignore":
                    gap=65536-h.timer0.read(4,4)+10
                elapse(h,gap)
                sample(h,t)
                self.assertFalse(trusted(h))


if __name__=="__main__":
    unittest.main(verbosity=2)
