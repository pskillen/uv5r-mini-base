# SPDX-License-Identifier: MIT
import struct
import unittest
from common import RadioTest, APP, BANK, LOADER, ROOT, fixture, crc
from model import boot, ready, Host, until, cable_tool, wire
from pack import build
from layout import guard, enc

cable = cable_tool()

STAGE, RECORD = 0xfa000, 0xfdf00
SYNTH = (ROOT/"build/synthetic.bin").read_bytes()


class Noisy(Host):
    errors = 0

    def reply(self, frames):
        for cmd, data in frames:
            if cmd != 2 or self.errors >= 4:
                super().reply([(cmd,data)])
                continue
            if self.errors == 3 and data[:4] == bytes(4):
                self.previous = data
                super().reply([(cmd,data)])
                continue
            self.errors += 1
            if self.errors == 1:
                return  # silence
            if self.errors == 2:
                bad = bytearray(cable.frame(2, data))
                bad[-1] ^= 1
                self.uart.receive(bytes(bad), self.session.reply_baud)
            elif self.errors == 3:
                self.uart.receive(cable.frame(2, data+b"x"*600), self.session.reply_baud)
            else:
                super().reply([(2, self.previous)])
            self.previous = data


class Update(RadioTest):
    @classmethod
    def setUpClass(cls):
        cls.raw, _, secret, spec = fixture()
        cls.directory = guard.layout(cls.raw,secret)["parsed"]["plain"][0x4000:0x4100]
        cls.image = build(cls.raw, APP, LOADER, secret, spec)

    def start(self, flash=None, app=SYNTH):
        h = boot(app, flash or self.raw, chord=True, directory=self.directory)
        ready(h)
        until(h,lambda: h.gpio.level(0x17),50000000)
        self.assertGreater(h.lcd.pixels, 0)
        return h

    def success(self, h, noisy=False, speed=115200):
        peer = (Noisy if noisy else Host)(h.uarts[1],self.image,speed)
        until(h, lambda: h.pc in (0x110000,0x2110000), 1100000000 if speed==9600 else (330000000 if noisy else 195000000), 2000000)
        if noisy:
            self.assertEqual(peer.errors, 4)
            self.assertEqual(peer.session.reads_made()[:6], [(0,224)]*4+[(512,160)]*2)
        self.assertIsNone(peer.session.result)
        ram = h.peek(0x2ff88,112)
        f = h.int_flash.data
        self.assertEqual(f[RECORD:RECORD+112], ram)
        self.assertEqual(struct.unpack_from("<4H",ram), (crc(ram[2:80]),0x5a04,0x5a01,0x5441))
        self.assertEqual(struct.unpack_from("<3I",ram,40), (0x3d,0x3e,speed))
        self.assertEqual(int.from_bytes(ram[72:76],"little"), STAGE)
        head = f[STAGE:STAGE+32]
        self.assertEqual(struct.unpack_from("<HHII",head), (crc(head[2:]),65535,STAGE,32+len(LOADER)))
        self.assertEqual(head[16:27],b"LOADER.BIN\0")
        self.assertEqual(f[STAGE+32:STAGE+32+len(LOADER)], LOADER)
        self.assertEqual(f[RECORD-248:RECORD], BANK.ljust(248,b"\xff"))
        self.assertEqual(f[:STAGE],self.raw[:STAGE])
        self.assertEqual(f[0xfe000:],self.raw[0xfe000:])
        self.assertEqual(h.rf.writes, [(0,0x8000),(0,0)])
        self.assertFalse(h.ext_flash.writes or h.rf.tx_writes)
        return bytearray(f)

    def test_resealed_bad_lengths_and_wrong_layout(self):
        h = self.start()
        for field,value in ((8,0xfffffff0),(12,0xffffffff),(16,0x4200)):
            bad = bytearray(self.image)
            entry = bytearray(enc(bad[144:224]))
            struct.pack_into("<I",entry,field,value)
            bad[144:224] = enc(entry)
            header = bytearray(enc(bad[:64]))
            struct.pack_into("<H",header,2,crc(bad[64:224]))
            struct.pack_into("<H",header,0,crc(header[2:]))
            bad[:64] = enc(header)
            peer = Host(h.uarts[1],bytes(bad))
            until(h,lambda: peer.session.result is not None)
            self.assertEqual(peer.session.result,0x86)
            self.assertEqual(peer.session.reads_made(),[(0,224)])
            until(h,lambda: h.uarts[1].baud()==9600)
        h.core.poke(0x1e00040,bytes(32))
        peer = Host(h.uarts[1],self.image)
        until(h,lambda: peer.session.result is not None)
        self.assertEqual(peer.session.result,0x86)
        self.assertFalse(h.int_flash.writes)

    def test_errors_and_stock_backup(self):
        h = self.start()
        f = self.success(h, True)
        self.assertTrue(all(STAGE<=lo<hi<=0xfe000 for _,lo,hi in h.int_flash.writes))
        f[RECORD:RECORD+2] = bytes(2)
        f[0x94000:0x95000] = b"\xff"*4096
        h = self.start(f)
        self.success(h)
        self.assertEqual(h.int_flash.writes[:3], [(2,0x94004,0x94000+len(BANK)),
                                                (2,0x94000,0x94004),(2,RECORD+72,RECORD+76)])

    def test_refusal_and_retry(self):
        h = self.start()
        uart = h.uarts[1]
        uart.receive(cable.frame(6,b""),9600)
        until(h,lambda: bool(uart.tx))
        uart.receive(cable.frame(1,struct.pack("<I",115200)),9600)
        until(h,lambda: uart.baud()>100000)
        until(h,lambda: len(uart.tx)==18,16000000)  # delayed echo
        h.run(50000000)  # host went silent after echo
        self.assertEqual(uart.baud(),9600)
        for offset in (0,0x7b200+100,0x3200+70,0x200+100):
            damaged = bytearray(self.image)
            damaged[offset] ^= 1
            host = Host(uart,bytes(damaged),9600 if offset==0 else 115200)
            until(h,lambda: host.session.result is not None,100000000,1000000)
            self.assertEqual(host.session.result,0x86)
            self.assertFalse(h.int_flash.writes)
            until(h,lambda: uart.baud()==9600 and uart.regs[0]&1)
        self.success(h)

    def test_wrong_digest_and_failed_readback(self):
        h = self.start(app=APP)
        host = Host(h.uarts[1],self.image)
        until(h,lambda: host.session.result is not None,100000000,1000000)
        self.assertEqual(host.session.result,0x86)
        self.assertFalse(h.int_flash.writes)
        h = self.start()
        def damage(op, a, b):
            if op==2 and a==STAGE:
                h.int_flash.data[a+42] ^= 1
        h.int_flash.on_write = damage
        host = Host(h.uarts[1],self.image)
        until(h,lambda: host.session.result is not None,100000000,1000000)
        self.assertEqual(host.session.result,0x83)
        self.assertEqual(h.peek(0x2ff88,112),bytes(112))
        self.assertEqual(h.int_flash.data[RECORD:RECORD+112],b"\xff"*112)
        self.assertEqual(h.int_flash.data[:STAGE],self.raw[:STAGE])


class Slow(Update):
    # Only the separate slow run instantiates this class.
    def at_stock_rate(self):
        h = boot(SYNTH,self.raw,chord=True,directory=self.directory,broken_screen=True)
        ready(h)
        wire(h,slow_tx=True)
        self.success(h,speed=9600)
        self.assertEqual(h.uarts[1].truncated,0)
        self.assertEqual(h.lcd.pixels,0)


if __name__ == "__main__":
    unittest.main(verbosity=2,defaultTest="Update")
