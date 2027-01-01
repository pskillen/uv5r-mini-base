# SPDX-License-Identifier: MIT
"""Exercise real cable reception, bank selection, NOR writes, cuts and retry."""
import unittest
import struct
from common import RadioTest, APP, LOADER, BANK, ROOT, crc, fixture
from layout import guard
from pack import build
from model import boot, ready, Host, until
from private_check import test_bank, record_ok, audit, RECORD

A,B,END=0x94000,0x9c000,0xfe000
LIVE,DONE,MOVING=0x55aaaa55,0xddeeaa55,0xddeebb77
SYNTH=(ROOT/"build/synthetic.bin").read_bytes()


class VM(RadioTest):
    @classmethod
    def setUpClass(cls):
        raw,_,key,spec=fixture()
        cls.raw=raw
        cls.directory=guard.layout(raw,key)["parsed"]["plain"][0x4000:0x4100]
        cls.image=build(raw,APP,LOADER,key,spec)

    def start(self,flash):
        h=boot(SYNTH,bytes(flash),chord=True,directory=self.directory)
        ready(h)
        return h

    def send(self,h,fail=False):
        peer=Host(h.uarts[1],self.image)
        until(h,lambda: h.pc in (0x110000,0x2110000) or peer.session.done,240000000,2000000)
        self.assertEqual(peer.session.result,0x83 if fail else None)
        self.assertFalse(h.ext_flash.writes or h.rf.tx_writes)
        self.assertEqual(h.rf.writes,[(0,32768),(0,0)])
        if fail:
            self.assertEqual(h.peek(0x2ff88,112),bytes(112))
        return bytes(h.int_flash.data)

    def check_stage(self,h,flash,bank,start):
        staged=self.send(h)
        audit(flash,staged,h.int_flash.writes,((start,END),))
        record_ok(h.peek(0x2ff88,112),staged,LOADER,start)
        self.assertEqual(staged[start+0x3e08:RECORD],bank.ljust(RECORD-start-0x3e08,b"\xff"))
        self.assertEqual(h.int_flash.writes[-1],(2,RECORD,RECORD+112))
        return staged

    def test_bank_selection_and_page_threshold(self):
        data=b"k"*241
        bank=BANK[:4]+struct.pack("<BBH",crc(data)&255,3,len(data)<<4)+data
        self.assertEqual(len(bank),249)
        for a,b,source in ((LIVE,DONE,B),(MOVING,LIVE,B),(DONE,LIVE,A),(0,LIVE,B)):
            with self.subTest(a=a,b=b):
                f=bytearray(self.raw)
                f[source:source+4096]=bank.ljust(4096,b"\xff")
                struct.pack_into("<I",f,A,a)
                struct.pack_into("<I",f,B,b)
                self.check_stage(self.start(f),f,bank,0xf9000)

    def test_full_bank_and_interrupted_restore(self):
        bank=test_bank(True)
        self.assertEqual(len(bank),32768)
        f=bytearray(self.raw)
        f[A:B]=bank
        staged=bytearray(self.check_stage(self.start(f),f,bank,0xf2000))
        staged[RECORD:RECORD+2]=bytes(2)
        staged[A:A+4096]=b"\xff"*4096
        # A power cut during the first page leaves the stage as the sole copy.
        h=self.start(staged)
        cuts=[]
        def save_cut(op,a,b):
            if a==A+4 or a==0xf2000 and op==32:
                cuts.append(bytes(h.int_flash.data))
        h.int_flash.on_write=save_cut
        restored=self.send(h)
        self.assertEqual(len(cuts),2)
        self.assertEqual(cuts[0][A:A+4],b"\xff"*4)
        self.assertEqual(cuts[0][0xf2000:],staged[0xf2000:])
        self.assertEqual(cuts[1][A:B],bank)
        self.assertEqual(cuts[1][RECORD+72:RECORD+76],bytes(4))
        self.assertEqual(restored[A:B],bank)
        self.assertEqual(restored[0xf5e08:0xfde08],bank)
        self.assertFalse(any(op!=2 and a<0xf2000 for op,a,b in h.int_flash.writes))
        self.assertEqual(self.send(self.start(cuts[0])),restored)

    def test_invalid_or_unverified_copy_is_never_erased(self):
        f=bytearray(self.raw)
        f[A+4]^=1
        h=self.start(f)
        self.check_stage(h,f,BANK[:4],0xfa000)
        self.assertEqual(h.int_flash.data[A:B],f[A:B])
        f=bytearray(self.send(self.start(self.raw)))
        f[A:A+4096]=b"\xff"*4096
        for address in (RECORD+72,0xfa000,0xfde08+4):
            broken=f.copy()
            broken[address]^=1
            h=self.start(broken)
            self.assertEqual(self.send(h,True),bytes(broken))
            self.assertFalse(h.int_flash.writes)
        hidden=f.copy()
        hidden[0xfde0c:0xfde10]=b"\xff"*4
        h=self.start(hidden)
        self.assertEqual(self.send(h,True),bytes(hidden))
        self.assertFalse(h.int_flash.writes)
        h=self.start(f)
        def damage(op,a,b):
            if a==A+4:
                h.int_flash.data[a]^=1
        h.int_flash.on_write=damage
        after=self.send(h,True)
        self.assertEqual(after[0xfa000:],f[0xfa000:])
        self.assertEqual(h.int_flash.writes,[(2,A+4,A+len(BANK))])


if __name__=="__main__":
    unittest.main(verbosity=2)
