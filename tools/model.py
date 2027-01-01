# SPDX-License-Identifier: MIT
"""Use the two matching owner checkouts in place. Never open a port."""
from collections import deque
from contextvars import ContextVar
from wiring import banked, flash_select, protection, PA13, PD3
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
BUILD.mkdir(exist_ok=True)
os.environ.setdefault("PI32V2_EMU_BUILD", str(BUILD / "emu"))
os.environ["TMPDIR"] = str(BUILD)
OWNER = Path(os.environ.get("OWNER_TOOLS", ROOT / "tmp/inputs/mm9pdy/tools"))
sys.path[:0] = [os.environ.get("CPU_EMU", str(Path.home() / "git/pi32v2-emu")),
                os.environ.get("MINI_EMU", str(Path.home() / "git/uv5rmini-emu")), str(OWNER)]
try:
    from uv5rmini_emu import board, spi_clock
except ModuleNotFoundError as error:
    raise SystemExit(f"Missing {error.name}. Check CPU_EMU and MINI_EMU.") from None


def cable_tool():
    """Only tests that exchange protocol frames need the private host."""
    try:
        import kplug_update
    except ModuleNotFoundError as error:
        raise SystemExit(f"Missing {error.name}. Check OWNER_TOOLS.") from None
    return kplug_update


# A test case binds its own reproducible phase. Standalone tools boot
# at reset unless the caller asks for another phase.
timer_phase=ContextVar("timer_phase",default=(0,0))


def timers(h, *, width=16, phase=None, offset=None, inclusive=False):
    """Use natural fine wraps. Smaller PRDs can include the terminal count."""
    assert width in (16,32)
    default_phase,default_offset=timer_phase.get()
    if phase is None:
        phase=default_phase
    if offset is None:
        offset=default_offset
    assert 0<=offset<128
    h.timer1=h._find(board.TIMER1,4)[2]
    h.timer0=h._find(board.TIMER0,4)[2]
    for timer in (h.timer0,h.timer1,h.timer2):
        write=timer.write
        def control(off,size,value,t=timer,write=write):
            if off==8:
                value=min(value+int(inclusive),1<<width,0xffffffff)
            if off==4:
                value&=(1<<width)-1
            write(off,size,value)
            # Vary the fine word and independently vary the companion's
            # divider phase in CPU steps. Preserve explicit fallback reloads.
            if off==0 and value in (0x71,0x31) and t is h.timer2:
                t.cnt=(t.cnt+phase)%t.prd
            if off==0 and value in (0x71,0x31,0x39) and t is h.timer0:
                t.t0-=offset
        timer.write=control


def fail_timer(h, fault):
    """Model a free-running 16-bit CNT, stopped oscillator or bad divider."""
    t=h.timer0
    t.read(4,4)
    if fault=="ignore":
        write=t.write
        t.write=lambda off,size,v: write(off,size,65536 if off==8 else v)
        t.prd=65536
    elif fault=="stuck":
        t.spc=1<<40
    elif fault=="slow":
        t.spc=2
    elif fault=="fast":
        # Inject after startup on a /128 bus clock, retaining the CNT.
        assert t.con&0x7f==0x71
        t.write(0,4,0x31)
    else:
        raise ValueError(fault)


def elapse(h,ticks):
    """Advance machine time between observations, including all peripherals.
    Only for intervals with no intervening CPU or scheduled input required.
    """
    h.skipped+=ticks*128
    h.event_changed()


def boot(app, flash=None, chord=False, stall=None, broken_screen=False, directory=None,
         address=board.APP, native=None, wiring=(PA13,), width=16, phase=None, offset=None, inclusive=False):
    native=(board.native_features() if native is None else native)-{'p33'}
    h = board.boot_harness(app if address == board.APP else bytes(4), int_flash=flash,
                           uart1_rx=True, native=native)
    banked(h.p33)
    flash_select(h.gpio,h.int_flash,wiring)
    protection(h)
    if address != board.APP:
        h.core.poke(address, app)
        h.pc = address
    for register, value in ((8,0), (12,0x1c0), (16,0), (20,0x20),
                          (64,0x3440002b), (68,0x1fa030ee)):
        if "plain" in h.native:
            h.core.poke(0x1e0000+register, value.to_bytes(4,"little"))
        else:
            h._fallback.write(0x1e0000+register,4,value)
    h._fallback.write(0x1f0200,4,0x280281)
    h.gpio.write(0xc0,4,8)
    if directory is not None:
        if len(directory) != 256:
            raise ValueError("expected full XIP directory page")
        h.core.poke(board.FLASH, directory)
    h.timer2 = h.add_device(board.TIMER0 + 0x200, 16, board.models.JlTimer())
    timers(h,width=width,phase=phase,offset=offset,inclusive=inclusive)
    h.gpio.port_edges = True
    h.gpio.events = deque(maxlen=256)
    h.edges = 0
    shift = bits = 0

    def select(level):
        nonlocal shift, bits
        shift = bits = 0

    def clock(level):
        nonlocal shift, bits
        if level and h.lcd.selected:
            shift = (shift << 1 | h.gpio.level(0x11)) & 255
            h.edges += 1
            bits += 1
            if bits % 8 == 0 and not broken_screen:
                h.lcd.xfer(shift)

    h.gpio.watch(0x15, select)
    h.gpio.watch(0x10, clock)
    if stall or broken_screen:
        spi_clock.enable_spi1(h, ticks_hz=48_000_000, source_hz=48_000_000,
                              stall_at=1 if broken_screen else stall)
    uart = h.uarts[1]
    original = uart.read
    h.polling = False

    def read(off, size):
        if off == 0:
            h.polling = True
        return original(off, size)

    uart.read = read
    if chord:
        h.keypad.down("SK1")
        h.gpio.inputs[4] = 0
    return h


def until(h, done, limit=25_000_000, step=250_000):
    start = h.now
    while not done():
        n, why = h.run(step)
        if done():
            break
        if not n or why not in ("steps", "time") or h.now - start >= limit:
            raise RuntimeError(f"{why} at {h.pc:#x} after {h.now-start} steps, {h.error}")


def ready(h):
    until(h, lambda: h.polling and h.uarts[1].regs.get(0, 0) & 1, 50000000)
    # Scalar probes may take over the CPU at this boundary. Finish any
    # P33 frame instead of abandoning a byte in flight.
    if h.p33.bank is not None:
        until(h,lambda:h.p33.bank is None,200000,1)
    h.keypad.up()
    h.gpio.inputs.pop(4, None)


class Host:
    def __init__(self, uart, image, speed=115200, loader=False):
        self.uart = uart
        self.cable = cable_tool()
        self.session = self.cable.Session(image, "loader" if loader else "ping",
                                     speed if loader else 9600, app_baud=speed, loader_baud=1000000)
        self.parser = self.cable.FrameParser()
        uart.peer = self
        if not loader:
            self.reply(self.session.start())

    def hear(self, data, baud):
        if abs(baud - self.session.baud) > self.session.baud * 0.03:
            raise ValueError("unexpected UART rate")
        for event in self.parser.feed(data):
            if event[0] == "bad-crc":
                raise ValueError("bad radio CRC")
            self.reply(self.session.on_frame(*event[1:]))

    def reply(self, frames):
        for cmd, payload in frames:
            self.uart.receive(self.cable.frame(cmd, payload), self.session.reply_baud)


def wire(h, *, pointer="reset", slow_tx=False):
    """Optional DMA variations. Count and write position are independent."""
    u = h.uarts[1]
    total = pointer in ("arm-total","arm-total-reset")
    restart = pointer.startswith("arm-")
    pointer = pointer.removeprefix("arm-")
    if pointer not in ("reset","ring","endpoint","total","total-reset"):
        raise ValueError("unknown DMA policy")
    write, tick, send, event = u.write, u.tick, u._send, u.next_event
    u.tx_due = None
    u.wraps = u.truncated = u.latches = 0
    u.burst = u.total = u.arms = 0

    def transfer(data):
        if not slow_tx:
            return send(data)
        if u.tx_due is not None:
            raise AssertionError("overlapping transmit")
        u.outgoing = data
        u.tx_due = h.now + len(data)*u.char_time(u.baud())
        h.event_changed()

    def next_event():
        rx = event()
        return rx if u.tx_due is None else u.tx_due if rx is None else min(rx, u.tx_due)

    def advance():
        if u.tx_due is not None and h.now >= u.tx_due:
            u.tx_due = None
            u.regs[0] |= u.TXP
            send(u.outgoing)
        if pointer == "reset":
            return tick()
        while u.incoming and u.incoming[0][0] <= h.now:
            _, data, rate = u.incoming.popleft()
            u._queued -= len(data)
            if not u.regs[0]&1 or abs(rate-u.baud()) > rate*.03:
                u.lost += len(data)
                continue
            size = u.regs[0x24]
            first = min(size-u.wp, len(data))
            if u.burst+len(data)>size:
                raise AssertionError("DMA overrun")
            h.dma_write(u.regs[0x1c]+u.wp, data[:first])
            if first<len(data):
                h.dma_write(u.regs[0x1c], data[first:])
            u.wraps += u.wp+len(data)>=size
            u.wp = (u.wp+len(data))%size
            u.burst += len(data)
            u.total += len(data)
            u.regs[0] |= u.RXP if u.burst==size else u.OTP
            u._line()

    def control(off, size, value):
        old = u.wp
        if off==0 and not value&1 and u.tx_due is not None:
            u.truncated += 1
            u.tx_due = None
        write(off, size, value)
        if off==0x18 and slow_tx:
            u.regs[0] &= ~u.TXP
        if off==0x1c:
            u.total=0
            u.arms+=1
        if off==0 and value&128:
            u.latches += 1
            if pointer!="reset":
                u.regs[0x28] = u.total if total else u.burst if pointer=="ring" else old
                u.burst = 0
                if pointer=="total-reset": old=0
        if pointer!="reset":
            u.wp = 0 if restart and off==0x1c else old

    u._send, u.write, u.tick, u.next_event = transfer, control, advance, next_event


class WireHost(Host):
    """Owner Session behind a delayed rate switch and optional idle gaps."""
    def __init__(self, uart, image, speed=115200, *, late_ms=32, split=False):
        self.late_ms, self.split = late_ms, split
        self.switch = self.early = self.echo = self.barrier = 0
        super().__init__(uart, image, speed)

    def hear(self, data, baud):
        if self.uart.h.now < self.switch:
            self.early += len(data)
            return
        if self.switch and not self.echo:
            self.echo = self.uart.h.now
            self.barrier = self.uart.latches
        super().hear(data, baud)

    def reply(self, frames):
        u = self.uart
        rate = self.session.reply_baud
        for cmd, payload in frames:
            data = self.cable.frame(cmd, payload)
            if self.split:
                # A plausible, incomplete outer frame, rubbish and split sync,
                # length, offset, body and trailing CRC.
                data = b"\xaa\x55\x09\0\x01\xff\xaa"+data
                parts = [data[:8],data[8:10],data[10:min(len(data)-2,13)],data[13:min(len(data)-2,15)],
                         data[15:-2],data[-2:-1],data[-1:]]
            else:
                parts = [data]
            delay = 0
            for part in filter(bool, parts):
                u.receive(part, rate, delay)
                delay = u.incoming[-1][0]-u.h.now+48000
            if cmd==1 and rate!=self.session.baud:
                self.request = u.incoming[-1][0]
                self.switch = self.request+self.late_ms*48000
                # Even a checksum-valid, stale command must be discarded.
                u.receive(self.cable.frame(6,b""), self.session.baud, self.switch-u.h.now)


def power_model(h, *, p33_steps=0, watchdog_steps=0):
    """Require the Python P33 model. Delay completion and actually expire."""
    p = h.p33
    assert not p.native
    write, read, emit = p.write, p.read, p._set
    p.delay = p33_steps
    p.busy_until = p.feed_count = 0
    p.expiry = None

    def start(off, size, value):
        if off==8 and value&0x11==0x11:
            p.busy_until = h.now+p.delay
        write(off, size, value)

    def status(off, size):
        return read(off, size) | (2 if off==8 and h.now<p.busy_until else 0)

    def feed(reg, value):
        if reg==0x80 and not value&0x10:
            p.expiry=None
            h.event_changed()
        if reg==0x80 and value&0x10 and watchdog_steps:
            if value&0x40:
                p.feed_count += 1
            p.expiry = h.now+watchdog_steps
            h.event_changed()
        emit(reg, value)

    def expire():
        raise AssertionError("watchdog expired")

    p.write, p.read, p._set = start, status, feed
    p.next_event, p.tick = lambda: p.expiry, expire


def busy_flash(h, steps):
    nor = h.int_flash
    transfer = nor.xfer
    nor.busy_until = nor.busy_polls = 0

    def busy(op, a, b):
        nor.busy_until = h.now+steps

    def xfer(value):
        status = transfer(value)
        if h.now<nor.busy_until:
            if nor.cmd[0]!=5:
                raise AssertionError("command before NOR ready")
            if len(nor.cmd)>1:
                nor.busy_polls += 1
                return status|1
        return status

    nor.on_write, nor.xfer = busy, xfer
