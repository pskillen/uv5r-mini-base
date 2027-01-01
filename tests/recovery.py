# SPDX-License-Identifier: MIT
"""Carry the three exceptional VM outcomes through the audited synthetic installer."""
import struct
import unittest
from common import RadioTest, APP, ROOT, BANK, LOADER, fixture, crc
from guards import SYMS, SYNTH, call, sole
from model import boot, ready, Host, until
from pack import build
from layout import guard
from private_check import record_ok, exercise_recovery, RECORD, STAGE
from images import fake_load


class Recovery(RadioTest):
    def test_installs(self):
        raw,_,key,spec=fixture()
        recovered=[]
        def install(staged,record,*args):
            result,writes=fake_load(staged,record,*args)
            # Model the stock post-install scan separately from L2. The
            # surviving tail record has zero CRC but a usable type and pointer.
            at=struct.unpack_from("<I",result,RECORD+72)[0]
            self.assertEqual(struct.unpack_from("<HH",result,RECORD),(0,0x5a04))
            start=at+struct.unpack_from("<I",result,at+8)[0]
            bank=result[start:min(0xfe000,start+32768)]
            self.assertEqual(bank[:4],BANK[:4])
            pos,items=4,{}
            while pos+4<=len(bank):
                check,id_lo,word=struct.unpack_from("<BBH",bank,pos)
                n=word>>4
                data=bank[pos+4:pos+4+n]
                if len(data)!=n or crc(data)&255!=check:
                    break
                items[id_lo+(word&15)*256]=data
                pos+=4+n
            recovered.append(items)
            return result,writes
        exercise_recovery(raw,SYNTH,LOADER,key,spec,boot_runner=install)
        self.assertEqual(recovered,[{5:b"\7"},{},{}])

    def test_torn_length_at_bank_end(self):
        from private_check import test_bank
        raw,_,_,_=fixture()
        f=bytearray(raw)
        large=test_bank(True)
        f[0x94000:0x9c000]=large
        f[0x9c000-4092+2:0x9c000-4092+4]=b"\xf0\xff"
        h=boot(SYNTH,bytes(f),chord=True)
        ready(h)
        self.assertEqual(call(h,"settings"),32768-4092)
        self.assertEqual(h.peek(0x6000,32768-4092),large[:-4092])
        self.assertFalse(h.int_flash.writes)

    def test_first_and_power_cycle(self):
        raw,_,key,spec=fixture()
        directory=guard.layout(raw,key)["parsed"]["plain"][0x4000:0x4100]
        image=build(raw,APP,LOADER,key,spec)
        bad=sole(raw)
        bad[STAGE+15880+4]^=1
        def attempt(f,buttons,expected):
            h=boot(SYNTH,bytes(f),chord=True,directory=directory)
            ready(h)
            if "B" in buttons: h.gpio.inputs[12]=0
            if "M" in buttons: h.keypad.down("MENU")
            peer=Host(h.uarts[1],image)
            until(h,lambda:h.pc==0x110000 or peer.session.done,320000000,1000000)
            self.assertEqual(len(peer.session.reads_made()),35)
            self.assertEqual(h.int_flash.data[:STAGE],f[:STAGE])
            if expected:
                self.assertIsNone(peer.session.result)
                record_ok(h.peek(0x2ff88,112),h.int_flash.data,LOADER)
                self.assertEqual(h.int_flash.data[STAGE+15880:RECORD],expected.ljust(248,b"\xff"))
            else:
                self.assertEqual(peer.session.result,0x83)
                self.assertFalse(h.int_flash.writes)
            return bytes(h.int_flash.data)
        attempt(bad,"BM",BANK[:4])
        # Carry only persistent NOR to a fresh machine after the refusal.
        refused=attempt(bad,"M",None)
        attempt(refused,"BM",BANK[:4])
        attempt(raw,"BM",BANK)

    def test_override_requires_continuous_hold(self):
        raw,_,_,_=fixture()
        f=sole(raw)
        f[STAGE+15880+4]^=1
        h=boot(SYNTH,bytes(f),chord=True)
        ready(h)
        h.gpio.inputs[12]=0
        h.keypad.down("MENU")
        # The real hold starts, then a key is released before the deadline.
        h.pc=SYMS["settings"]
        h.core.set_reg("rets",0x1e00100)
        h.run(25000000)
        self.assertNotEqual(h.pc,0x1e00100)
        h.keypad.up()
        self.assertEqual(h.run_until(0x1e00100,1000000)[1],"break")
        self.assertEqual(h.core.get_reg("r0"),0)
        self.assertEqual(call(h,"settings"),0)
        self.assertFalse(h.int_flash.writes)


if __name__=="__main__":
    unittest.main(verbosity=2)
