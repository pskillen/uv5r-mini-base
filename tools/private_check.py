# SPDX-License-Identifier: MIT
"""In-memory stock -> demo -> demo -> stock. No simulated success on missing ROM services."""
import argparse
from functools import partial
from pathlib import Path
import struct
import sys

from wiring import PA13, PD3, banked, flash_select
from model import OWNER, Host, board, boot, ready, until, timers
try:
    from layout import NRF, END, SIZE, crc, credentials, enc, guard, read_secret, require, stock
except ModuleNotFoundError as error:
    if __name__ == "__main__":
        raise SystemExit(error) from None
    raise
from pack import build
# This offline chain checks the image structure for both the demo and stock.
# The production pack/check commands gate the base-only recovery prefix.
from check import verify_image as verify
from uv5rmini_emu import demo_spi
from pi32v2_emu import Device
import br23_loader
sys.path.append(str(OWNER / "emu"))
from spi import PeriEnc

ARG_KEY = 0xC
STAGE, RECORD, RAM = 0xfa000, 0xfdf00, 0x2ff88
APP_WRITES = ((0x94000, 0x95000), (STAGE, 0xfe000))
L2_WRITES = ((0x4000, END), (RECORD, RECORD+2))


class Transform(PeriEnc, Device):
    pass


def audit(before, after, writes, allowed):
    require(len(before) == len(after) == SIZE, "bad flash size")
    for _, start, end in writes:
        require(any(a <= start < end <= b for a, b in allowed), "out-of-range NOR operation")
    pos = 0
    for start, end in allowed:
        require(before[pos:start] == after[pos:start], "protected flash changed")
        pos = end
    require(before[pos:] == after[pos:], "protected flash tail changed")


def record_ok(record, flash, packed, at=STAGE):
    require(len(record) == 112 and record == flash[RECORD:RECORD+112], "RAM and NOR records differ")
    require(struct.unpack_from("<4H", record) == (crc(record[2:80]), 0x5a04, 0x5a01, 0x5441)
            and struct.unpack_from("<3I",record,40) == (0x3d, 0x3e, 115200)
            and struct.unpack_from("<I",record,72)[0] == at and record[88:96] == b"ota.bin\0", "bad hand-off")
    header = flash[at:at+32]
    require(struct.unpack_from("<HHII",header) == (crc(header[2:]), 65535, at, len(packed)+32)
            and header[12:] == b"\x41\xff\xff\xffLOADER.BIN".ljust(20,b"\0")
            and flash[at+32:at+32+len(packed)] == packed,
            "bad staged L2")


def app_stage(current, key, image, is_stock, *, override=False, wiring=(PA13,)):
    p = guard.layout(current,key)["parsed"]
    if is_stock:
        h = board.boot_harness(p["app"], int_flash=current, ext_flash=demo_spi.build(), uart1_rx=True,
                               native=board.native_features()-{"p33"})
        h.timer2=h.add_device(board.TIMER0+0x200,16,board.models.JlTimer())
        timers(h)
        banked(h.p33)
        flash_select(h.gpio,h.int_flash,(PD3,))
        # Match AppUpdateRig's erased resource area (the real tones reach
        # an unmodelled DSP instruction). Mirror the actual VM and BTIF.
        h.core.poke(board.FLASH, p["plain"][0x4000:0x4100])
        h.gpio.write(0xc0,4,8)
        for _, a, b in p["plaintext"]:
            h.core.poke(board.FLASH+a-0x4000, current[a:b])
        h.poke(board.FAKE_ARGS+4, struct.pack("<I",0x4000))
        h.poke(board.FAKE_ARGS+ARG_KEY, struct.pack("<H",key))
        def mirror(op, a, b):
            if 0x94000 <= a < b <= 0xfe000:
                h.core.poke(board.FLASH+a-0x4000, bytes(h.int_flash.data[a:b]))
        h.int_flash.on_write = mirror
        def stock_check(machine):
            machine.pc = 0x1e59498
            return True
        h.add_breakpoint(0x1e59496, stock_check)
        h.keypad.down("SK1")
        h.gpio.inputs[4] = 0
        until(h,lambda: h.uarts[1].regs.get(0,0)&1 and abs(h.uarts[1].baud()-9600)<300,80000000)
        h.keypad.up()
        h.gpio.inputs.pop(4)
    else:
        h = boot(p["app"],current,chord=True, wiring=wiring, directory=p["plain"][0x4000:0x4100])
        ready(h)
    if override:
        require(not is_stock, "override only in base")
        refused = Host(h.uarts[1], image)
        until(h, lambda: refused.session.done, 240000000, 1000000)
        require(refused.session.result==0x83 and not h.int_flash.writes,
                "damaged sole copy must refuse without writing")
        until(h, lambda: h.uarts[1].baud()==9600)
        h.gpio.inputs[12] = 0
        h.keypad.down("MENU")
    peer = Host(h.uarts[1],image)
    until(h,lambda: h.pc in (0x110000,0x2110000) or peer.session.done,400000000,2000000)
    require(peer.session.result is None and peer.session.reads, "app refused update")
    require(not h.rf.tx_writes, "unexpected TX")
    require(not h.ext_flash.writes, "external flash write")
    if not is_stock:
        require(h.int_flash.probes==[wiring[0]]*(4 if override else 2), "wrong base select")
        require(h.pc==0x110000 and h.p33.reg(0x80)==12 and not h.debug.unlocked,
                "base exit watchdog or lock")
    return bytes(h.int_flash.data), h.peek(RAM,112), h.int_flash.writes


def first_stage(flash):
    entry = enc(flash[0x1020:0x1040])
    hc, dc, off, length = struct.unpack_from("<HHII",entry)
    require(hc == crc(entry[2:]) and entry[16:27] == b"uboot.boot\0" and
            (off,length) == (0xa0,0x1fe8), "unexpected first stage entry")
    blob = flash[4096+off:4096+off+length]
    data = enc(blob[:16]) + enc(blob[16:])
    require(crc(data)==dc and struct.unpack_from("<HHII",data)==(1,0x1fd8,0x4000,16),
            "unknown factory boot format")
    return data[16:]


ARG, CTX, READ_CB = 0x2fe00, 0x2fe40, 0x2118000
NOPS = (0x21127a0, 0x21127ec, 0x21127f0, 0x21127f4)


def boot_machine(flash, record, key):
    h = board.models.Harness()
    h.map_ram(0, board.RAM_SIZE, alias=(board.IRAM,))
    h.core.code_alias(0, board.RAM_SIZE, board.IRAM)
    h.map_ram(0xf8000, 0x8000)
    h.poke(0, bytes([0xa5])*board.RAM_SIZE)
    h.poke(ARG, struct.pack("<4I", CTX, 0x1000, 0, READ_CB))
    h.poke(CTX, bytes(32))
    require(len(record) == 112, "bad boot record length")
    h.poke(RAM, record)
    h.poke(0x4000, first_stage(flash))
    def reset(value):
        if value & 16:
            h.core.request_stop()
    def guard_write(op, a, b):
        if not any(lo <= a < b <= hi for lo,hi in L2_WRITES):
            h.core.request_stop()
    p33, gpio, nor, _, uart = board.loader_devices(
        h, bytearray(flash), efuse=struct.pack("<HH",key,0), reset=reset, guard=guard_write,
        transform=Transform(), latch_count_on_rdc=False)
    h.timer2=h._find(board.TIMER0+0x200,4)[2]
    timers(h)
    banked(p33)
    flash_select(gpio,nor,(PD3,))
    xfer = nor.xfer

    def lanes(b):                                             # 3B: cmd, 3 address, 2 received dummies, data
        c = nor.cmd
        if not nor.selected:
            return 0xFF
        if (c[0] if c else b) == 0x3B:
            c.append(b)
            n = len(c)
            return nor.data[(nor._addr() + n - 7) % len(nor.data)] if n > 6 else 0xFF
        return xfer(b)
    nor.xfer = lanes

    def fault(h):
        c = h.core
        rom = c.pc + board.IRAM if 0x110000 <= c.pc < 0x120000 else c.pc
        r0, r1, r2, r3 = (c.get_reg(f"r{i}") for i in range(4))
        if not board.ROM_LO <= rom < board.ROM_HI:
            return False
        ret = r0
        reg = (r0 & 255) | ((r0 >> 7) & 256)
        if rom == READ_CB:                                    # (ctx, buffer, flash address, length)
            require(r0 == CTX and r2 <= SIZE and r3 <= SIZE-r2 and
                    r1 <= board.RAM_SIZE and r3 <= board.RAM_SIZE-r1, "bad ROM callback span")
            flag = h.peek(CTX + 4, 1)[0]
            raw = bytes(nor.data[r2:r2 + r3])
            h.dma_write(r1, enc(raw) if flag else raw)
            ret = r3
        elif rom == 0x2112790:
            p33._set(reg, p33.regs[reg] & r1)
        elif rom == 0x2112794:
            p33._set(reg, p33.regs[reg] | r1)
        elif rom == 0x2112798:
            p33._set(reg, r1 & 0xFF)
        elif rom == 0x211279C:
            if reg == p33.EFUSE_DATA:
                i = p33.regs[p33.EFUSE_SEL] >> 2 & 31
                ret = p33.efuse[i] if i < len(p33.efuse) else 0
            else:
                ret = p33.regs[reg]
        elif rom == 0x21127B8:                                # strcmp, never past the first difference
            i = 0
            while True:
                a, b = h.dma_read(r0 + i, 1)[0], h.dma_read(r1 + i, 1)[0]
                ret = (a - b) & 0xFFFFFFFF
                if a != b or not a:
                    break
                i += 1
        elif rom not in NOPS:
            c.pc = rom
            return board.rom_call(c, rom, board.HarnessMem(h))
        c.set_reg("r0", ret)
        c.pc = c.get_reg("rets")
        return True
    h.on_fault = fault
    h.core.set_reg("sp", 0x2fd00)
    h.core.set_reg("r0", ARG)
    h.pc = board.IRAM + 0x4000
    return h, p33, nor, uart


def loaders(staged, record, key, image, packed):
    raw = br23_loader.unpack(packed)["raw"]
    h, p33, nor, uart = boot_machine(staged,record,key)
    # Require the real branch, real unpacked bytes and observed calling convention.
    # An unimplemented ROM callback must stop the check, never jump over uboot.
    _, why = h.run_until(board.IRAM+0x9000,100000000)
    require(why == "break" and h.pc == board.IRAM+0x9000,
            f"factory boot stopped ({why}) at {h.pc:#x}, ROM services may be missing")
    require(not nor.writes and h.peek(0x9000,len(raw)) == raw, "factory boot did not unpack L2")
    require(tuple(h.core.get_reg(r) for r in ("r0","r2","sp")) == (0x7928,0x9000,0x66ec),
            "first-stage register mismatch")
    peer = Host(uart,image,loader=True)
    until(h,lambda: p33.resets,2000000000,10000000)
    require(peer.session.result == 0, "L2 did not report success")
    result = h.peek(RAM,80)
    require(struct.unpack_from("<4H",result) == (crc(result[2:]),0,0x5a02,0x5a04),
            "L2 RAM result mismatch")
    return bytes(nor.data), nor.writes


def cycle(current, key, image, expected, packed, is_stock, app_runner, boot_runner, bank=None):
    staged, ram, writes = app_runner(current,key,image,is_stock)
    at, allowed = STAGE, APP_WRITES
    if bank is not None:
        at = 0xfe000 - ((len(bank)+len(packed)+0x120+4095) & ~4095)
        allowed = ((at,0xfe000),)  # both live banks are strictly read-only on these runs
        start = at+32+len(packed)
        require(staged[start:start+len(bank)] == bank, "wrong settings copy")
    audit(current,staged,writes,allowed)
    if not is_stock:
        require(all(op==2 or a>=at for op,a,b in writes), "base erased VM bank")
    record_ok(ram,staged,packed,at)
    final, writes = boot_runner(staged,ram,key,image,packed)
    audit(staged,final,writes,L2_WRITES)
    require(final[:END] == expected[:END], "wrong installed bytes")
    require(final[RECORD:RECORD+2] == bytes(2), "L2 did not clear the record")
    erased = bytearray(END-0x4000)
    for op,a,b in writes:
        if op in (0x20,0x52,0xd8,0x81) and a>=0x4000 and b<=END:
            erased[a-0x4000:b-0x4000] = b"\1"*(b-a)
    require(all(erased), "L2 skipped part of the rewrite")
    return final


def exercise(source, demo, packed, key, spec=NRF, app_runner=app_stage, boot_runner=loaders):
    require(len(source)==SIZE, "private run needs the complete stock dump")
    current, p = stock(source,key,spec)
    for number, target in enumerate((demo,demo,p["app"])):
        image = build(source,target,packed,key,spec)
        expected = verify(source,target,image,key,spec)
        current = cycle(current,key,image,expected,packed,number==0,app_runner,boot_runner)
    return current


def test_bank(large):
    bank = bytearray(b"\x55\xaa\xaa\x55")
    for index, n in enumerate([4092]*7+[4088] if large else [98]):
        data = bytes([index+1])*n
        bank += struct.pack("<BBH",crc(data)&255,index+1,n<<4)+data
    return bytes(bank)


def exercise_banks(source, demo, packed, key, spec=NRF, app_runner=app_stage, boot_runner=loaders):
    image = build(source,demo,packed,key,spec)
    expected = verify(source,demo,image,key,spec)
    for address, large in ((0x9c000,False),(0x94000,True)):
        current = bytearray(expected)
        current[0x94000:0xa4000] = b"\xff"*0x10000
        bank = test_bank(large)
        current[address:address+len(bank)] = bank
        cycle(bytes(current),key,image,expected,packed,False,app_runner,boot_runner,bank)


def exercise_recovery(source, demo, packed, key, spec=NRF, boot_runner=loaders, app_runner=app_stage):
    """Install stock after a torn append, blank VM or consent to lose a bad sole copy."""
    _, parsed = stock(source,key,spec)
    current = verify(source,demo,build(source,demo,packed,key,spec),key,spec)
    target = parsed["app"]
    image = build(source,target,packed,key,spec)
    expected = verify(source,target,image,key,spec)
    mark = test_bank(False)[:4]
    data = b"\x07"
    prefix = mark + struct.pack("<BBH",crc(data)&255,5,16) + data
    for case in ("torn","blank","consent"):
        f = bytearray(current)
        f[0x94000:0xfe000] = b"\xff"*0x6a000
        if case=="torn":
            f[0x94000:0x94000+len(prefix)+4] = prefix+b"\x01\x11\x00\x00"
        if case=="consent":
            # Materialise a correctly placed loader and consumed record, then
            # damage only the item checksum in the sole surviving copy.
            header = struct.pack("<HIII16s",65535,STAGE,len(packed)+32,0xffffff41,b"LOADER.BIN")
            f[STAGE:STAGE+32] = struct.pack("<H",crc(header))+header
            f[STAGE+32:STAGE+32+len(packed)] = packed
            pos = STAGE+32+len(packed)
            f[pos:pos+len(prefix)] = prefix
            f[pos+4] ^= 1
            struct.pack_into("<4H",f,RECORD,0,0x5a04,0x5a01,0x5441)
            struct.pack_into("<I",f,RECORD+72,STAGE)
        def run(*args):
            return app_runner(*args,override=case=="consent")
        bank = prefix if case=="torn" else mark
        final = cycle(bytes(f),key,image,expected,packed,False,run,boot_runner,bank)
        start = STAGE+32+len(packed)
        require(final[start:RECORD]==bank.ljust(RECORD-start,b"\xff"),
                "unexpected settings after install")
        require(final[0x94000:STAGE]==f[0x94000:STAGE], "installer touched VM banks")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    credentials(ap)
    ap.add_argument("--loader",type=Path,required=True)
    args = ap.parse_args()
    inputs = args.stock.read_bytes(),args.app.read_bytes(),args.loader.read_bytes(),read_secret(args.key_fd)
    # Only the base changes wiring. The stock app and the independent
    # factory boot/L2 machine retain their traced PD3 configuration.
    for pin,name in ((PA13,"PA13"),(PD3,"PD3")):
        runner=partial(app_stage,wiring=(pin,))
        exercise(*inputs,app_runner=runner)
        exercise_banks(*inputs,app_runner=runner)
        exercise_recovery(*inputs,app_runner=runner)
        print(f"PASS base {name}, stock -> demo -> demo -> stock, bank 1, full VM, torn, blank and override through L2.")
