# SPDX-License-Identifier: MIT
"""Exercise src/update.c with just the ranges it requests. No stock image."""
from binascii import crc_hqx
import struct
import unittest
from radio import APP_SLOT, LOADER, RadioTest, frame
from linked import A, RECORD, STAGE, SYNTH, call
from model import boot, ready, until

OTA = 0x7b200
LIVE = struct.pack("<I", 0x55aaaa55)


def crc(data):
    return crc_hqx(data, 0)


def checked(data):
    return struct.pack("<H", crc(data)) + data


def directory():
    # matching_radio checks five XIP entries. Fill unused bytes with
    # synthetic values, choosing two bytes to meet each required CRC.
    page = bytearray(256)
    for index, (address, size, required) in enumerate((
            (0x1e00100, APP_SLOT+256, None), (256, APP_SLOT, None),
            (A, 0x6a000, 0x2074), (0, 0, 0x48f9), (0, 0, 0xf13a))):
        body = struct.pack("<2xII18x", address, size)
        start = crc(body)
        for suffix in range(65536):
            tail = struct.pack("<H", suffix)
            if required is None or crc_hqx(tail, start) == required:
                page[index*32:index*32+32] = checked(body + tail)
                break
    return bytes(page)


def scramble(data):
    # Inverse of decode() in src/update.c, restarted for each entry.
    mask = 0xffff
    result = bytearray()
    for value in data:
        result.append(value ^ (mask & 255))
        mask = ((mask << 1) & 0xffff) ^ (0x1021 if mask & 0x8000 else 0)
    return bytes(result)


def replies(raw, loader, oversize):
    # Only the OTA and metadata CRCs are read. No flash payload is built.
    ota = checked(struct.pack("<HIII16s", crc(loader), 32, len(loader), 0x41, b"uart_user.bin")) + loader
    table = scramble(struct.pack("<HH4xIII44x16s", 0, 0, 512, 0x7b000, 0x7b000, b"flash.bin"))
    # Keep the real bytes and all checksums intact even for a false length.
    declared = len(ota) + 1 if oversize else len(ota)
    table += scramble(struct.pack("<HHH2xIII44x16s", 100, 1, crc(ota), OTA, declared, 0x4000, b"ota.bin"))
    header = checked(struct.pack("<HIHHH2x48s", crc(table), OTA+0x4000, 2, 4, 512, b"AC695N"))
    blocks = {0: scramble(header)+table, 512: raw[0x1000:0x10a0], 0x3200: raw[0x4000:0x4100]}
    blocks.update({OTA+i: ota[i:i+512] for i in range(0,len(ota),512)})
    return blocks


class Receiver(RadioTest):
    def transfer(self, loader=LOADER, mismatch=False, oversize=False):
        raw = bytearray(b"\xff"*0x100000)
        raw[A:A+4] = LIVE
        raw[0x4000:0x4100] = bytes(range(256))
        blocks = replies(raw, loader, oversize)
        if mismatch:
            raw[0x4004] ^= 1  # Immutable directory byte, outside the CRC pairs.
        h = boot(SYNTH, bytes(raw), chord=True, directory=directory())
        ready(h)
        uart = h.uarts[1]
        speed = struct.pack("<I", 115200)
        reads, errors = [], []

        def answer(data, rate):
            command, payload = data[4], data[5:-2]
            self.assertEqual(data, frame(command, payload))
            if command == 1:
                self.assertEqual(payload, speed)
                uart.receive(data, 115200)  # Confirm the new baud to start the read.
            elif command == 3:
                errors.append(payload)
            else:
                self.assertEqual(command, 2)
                offset, count = struct.unpack("<II", payload)
                reads.append(offset)
                self.assertEqual(count, len(blocks[offset]))
                uart.receive(frame(2, payload + blocks[offset]), 115200)

        uart.on_send = answer
        uart.receive(frame(1, speed), 9600)
        until(h, lambda: errors or h.pc == 0x110000, 200000000, 1000000)
        self.assertFalse(h.ext_flash.writes)
        if oversize or mismatch or loader != LOADER:
            self.assertEqual(errors, [b"\x86"])
            if oversize:
                self.assertEqual(reads, [0])  # Refuse before fetching any flash bytes.
            else:
                self.assertEqual(reads, list(blocks)[:3] if mismatch else list(blocks))
            self.assertFalse(h.int_flash.writes)
            self.assertEqual(h.peek(0x2ff88,112), bytes(112))
        else:
            self.assertEqual(errors, [])
            self.assertEqual(reads, list(blocks))
            self.assertEqual(h.pc, 0x110000)
            erases = [(32, a, a+4096) for a in range(STAGE, 0xfe000, 4096)]
            writes = h.int_flash.writes
            self.assertEqual(writes[:4], erases)
            self.assertTrue(all(op == 2 and STAGE <= a < b <= RECORD+112 for op,a,b in writes[4:]))
            self.assertEqual(writes[-1], (2, RECORD, RECORD+112))
            data = h.int_flash.data
            self.assertEqual(data[STAGE+32:STAGE+32+len(loader)+4], loader+LIVE)
            record = h.peek(0x2ff88,112)
            self.assertEqual(record, data[RECORD:RECORD+112])
            self.assertEqual(struct.unpack_from("<H", record)[0], crc(record[2:80]))
            self.assertEqual(struct.unpack_from("<3H", record, 2), (0x5a04, 0x5a01, 0x5441))
            self.assertEqual(struct.unpack_from("<3I", record, 0x28), (0x3d, 0x3e, 115200))
            self.assertEqual(record[0x58:0x60], b"ota.bin\0")
            self.assertEqual(struct.unpack_from("<I",record,0x48)[0], STAGE)

    def test_stage(self):
        self.transfer()

    def test_loader_pin(self):
        # Reseal every CRC over a different loader.
        self.transfer(loader=LOADER[:-1] + bytes([LOADER[-1]^1]))

    def test_radio_match(self):
        self.transfer(mismatch=True)

    def test_oversize_entry(self):
        self.transfer(oversize=True)

    def test_readback(self):
        h = boot(SYNTH, b"\xff"*0x100000, chord=True)
        ready(h)
        page = bytes(range(256))
        h.poke(0x6000, page)

        def damage(op, start, end):
            h.int_flash.data[end-1] ^= 1

        h.int_flash.on_write = damage
        self.assertFalse(call(h, "flash_program", STAGE, 0x6000, len(page)))
        self.assertEqual(h.int_flash.writes, [(2, STAGE, STAGE+256)])
        self.assertEqual(h.int_flash.data[STAGE:STAGE+256], page[:-1] + b"\xfe")

    def test_attempts(self):
        h = boot(SYNTH, chord=True)
        ready(h)
        # Leave all requests unanswered and count complete frames on the wire.
        request = frame(2, struct.pack("<II", OTA, 512))
        self.assertFalse(call(h, "fetch", OTA, 512, 0x6000, limit=210000000))
        self.assertEqual(h.uarts[1].tx, request*4)

    def test_frame_crc(self):
        h = boot(SYNTH, chord=True)
        ready(h)
        uart = h.uarts[1]
        ping = frame(6, b"")
        uart.receive(ping[:-1] + bytes([ping[-1]^1]), 9600)
        h.run(1500000)
        self.assertFalse(uart.tx)
        uart.receive(ping, 9600)
        until(h, lambda: bool(uart.tx), 2000000)
        self.assertEqual(uart.tx, frame(1, b""))


if __name__ == "__main__":
    unittest.main(verbosity=2)
