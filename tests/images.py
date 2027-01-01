# SPDX-License-Identifier: MIT
import struct
import unittest
from common import RadioTest, APP, BANK, LOADER, NRF, END, fixture, br23_ufw, crc, replace, digest
from pack import build, container
from check import verify
from layout import enc, guard, START
import private_check as private


def flipped(data, at):
    return data[:at]+bytes([data[at]^1])+data[at+1:]


def refuse(case, fn, *args):
    with case.assertRaises((ValueError, guard.GuardError, br23_ufw.Fail, br23_ufw.Refused)):
        fn(*args)


def fake_stage(current,key,image,is_stock):
    stage = bytearray(current)
    start = private.STAGE
    h = struct.pack("<HIII16s",65535,start,len(LOADER)+32,0xffffff41,b"LOADER.BIN")
    stage[start:start+32] = struct.pack("<H",crc(h))+h
    stage[start+32:start+32+len(LOADER)] = LOADER
    stage[private.RECORD-248:private.RECORD] = BANK.ljust(248,b"\xff")
    record = bytearray(112)
    struct.pack_into("<3H",record,2,0x5a04,0x5a01,0x5441)
    struct.pack_into("<3I",record,40,0x3d,0x3e,115200)
    struct.pack_into("<I",record,72,start)
    record[88:96] = b"ota.bin\0"
    struct.pack_into("<H",record,0,crc(record[2:80]))
    stage[private.RECORD:private.RECORD+112] = record
    return bytes(stage), bytes(record), [(2,start,private.RECORD+112)]


def fake_load(staged,record,key,image,packed):
    result = bytearray(staged)
    result[0x4000:END] = br23_ufw.entries(image)["flash.bin"]["data"][0x3000:]
    result[private.RECORD:private.RECORD+2] = bytes(2)
    return bytes(result), [(0x20,at,at+4096) for at in range(0x4000,END,4096)]


class Images(RadioTest):
    @classmethod
    def setUpClass(cls):
        cls.raw, cls.inert, cls.secret, cls.spec = fixture()
        cls.image = build(cls.raw,APP,LOADER,cls.secret,cls.spec)

    def test_prefix(self):
        from check import check_prefix, prefix_options, PREFIX_SHA256
        from unittest.mock import patch
        import argparse
        parser=argparse.ArgumentParser()
        prefix_options(parser)
        flags=vars(parser.parse_args(["--theme","plain","--allow-prefix-change"]))
        pin=digest(APP[:0x3000])
        with patch.dict(PREFIX_SHA256,{"plain":None,"mm9pdy":None}):
            self.assertIn("unproven",check_prefix(APP))
            self.assertIn(pin,check_prefix(APP,"mm9pdy"))
            PREFIX_SHA256["plain"]=pin
            self.assertIn("Radio-proven plain",check_prefix(flipped(APP,0x3000)))
            refuse(self,check_prefix,APP,"mm9pdy")
            refuse(self,check_prefix,APP[:0x2fff],"plain",True)
            changed=flipped(APP,0x2fff)
            image=build(self.raw,changed,LOADER,self.secret,self.spec)
            refuse(self,verify,self.raw,changed,image,self.secret,self.spec)
            self.assertIn("unproven",check_prefix(changed,**flags))
            verify(self.raw,changed,image,self.secret,self.spec,**flags)
            with self.assertRaises(ValueError):
                verify(self.raw,changed,self.image,self.secret,self.spec,**flags)
            PREFIX_SHA256["mm9pdy"]=digest(changed[:0x3000])
            self.assertIn("Radio-proven mm9pdy",check_prefix(changed,"mm9pdy"))
            refuse(self,check_prefix,changed,"plain")

    def test_refuse_test_builds_even_with_prefix_override(self):
        from common import ROOT
        for name, reason in (("synthetic", "loader pin"), ("test-trial", "trial"),
                             ("trial-synthetic", "loader pin")):
            with self.subTest(name=name):
                app = (ROOT/f"build/{name}.bin").read_bytes()
                image = build(self.raw,app,LOADER,self.secret,self.spec)
                with self.assertRaisesRegex(ValueError,reason):
                    verify(self.raw,app,image,self.secret,self.spec,allow_prefix_change=True)

    def test_unrecognised_factory_entry_explains_rebuild(self):
        app = flipped(APP,0x62)
        image = build(self.raw,app,LOADER,self.secret,self.spec)
        with self.assertRaisesRegex(ValueError, r"0x40.*0x1e00140.*0x62.*pinned compiler.*flags"):
            verify(self.raw,app,image,self.secret,self.spec,allow_prefix_change=True)

    def test_round_trip_and_boundaries(self):
        self.assertEqual(self.image,build(self.inert,APP,LOADER,self.secret,self.spec))
        from common import prefix_flags
        flags=prefix_flags()
        if flags["theme"]=="plain":
            with self.assertRaisesRegex(ValueError,"unproven plain prefix"):
                verify(self.raw,APP,self.image,self.secret,self.spec,theme="plain")
        for app in (APP, APP.ljust(NRF.slot,b"x")):
            image = build(self.raw,app,LOADER,self.secret,self.spec)
            new = verify(self.raw,app,image,self.secret,self.spec,**flags)
            verify(self.inert,app,image,self.secret,self.spec,**flags)
            self.assertEqual(new[:0x4000],self.raw[:0x4000])
            self.assertEqual(new[START+NRF.slot:], self.raw[START+NRF.slot:])
            self.assertEqual(len(new),len(self.raw))

    def test_refuse_bad_sources_or_program(self):
        for source, app, loader in ((self.raw,b"",LOADER), (self.raw,bytes(NRF.slot+1),LOADER),
                                   (self.raw,APP,LOADER[:-1]), (self.raw,APP,flipped(LOADER,0)),
                                   (flipped(self.inert,400),APP,LOADER), (self.raw[:-1],APP,LOADER),
                                   (flipped(self.raw,0x4100),APP,LOADER)):
            refuse(self,build,source,app,loader,self.secret,self.spec)
        for source in (self.inert,self.raw):
            refuse(self,build,source,APP,LOADER,self.secret)
            refuse(self,verify,source,APP,self.image,self.secret)
        for bad in (replace(self.spec,app_sha="bad"), replace(self.spec,slot=0x77d1c),
                    replace(self.spec,protected=())):
            refuse(self,build,self.raw,APP,LOADER,self.secret,bad)
            refuse(self,verify,self.raw,APP,self.image,self.secret,bad)
        for app in (b"", bytes(NRF.slot+1), APP[:-1]):
            refuse(self,verify,self.raw,app,self.image,self.secret,self.spec)

    def test_corruption_and_resealed_changes(self):
        def reject(data):
            refuse(self,verify,self.raw,APP,data,self.secret,self.spec)
        for at in (0,2,4,40,64,90,144,220,225,510,512,0x3210,0x3300,0x7b200,0x7b231,len(self.image)-1):
            reject(flipped(self.image,at))
        reject(self.image[:-1])
        reject(self.image+b"x")
        fb = br23_ufw.entries(self.image)["flash.bin"]["data"]
        for at in (0x1000,0x1080,0x10a0,0x4004,0x4024,0x4040,0x4060,0x4080,0x4100,0x7bbc8):
            reject(container(flipped(fb,at-4096),LOADER))
        for end in (0x7b000,0x7d000,0x94000,0xfe000,0xff000):
            reject(container(fb[:end-4096].ljust(end-4096,b"x"),LOADER))
        reject(container(fb,flipped(LOADER,9000)))
        reject(container(fb,LOADER+b"x"))

    def test_private_chain_and_audits(self):
        calls = []
        def stage(current,key,image,is_stock):
            calls.append(is_stock)
            return fake_stage(current,key,image,is_stock)
        result = private.exercise(self.raw,APP,LOADER,self.secret,self.spec,stage,fake_load)
        self.assertEqual(calls,[True,False,False])
        self.assertEqual(result[:0x94000],self.raw[:0x94000])
        for at in (0,0x1080,0x4000,0x93fe0,0x95000,0xfe000,0xfffff):
            refuse(self,private.audit,self.raw,flipped(self.raw,at),[],private.APP_WRITES)
            refuse(self,private.audit,self.raw,self.raw,[(2,at,at+1)],private.APP_WRITES)
        staged, record, _ = fake_stage(self.raw,None,None,False)
        for at in (private.STAGE+4,private.STAGE+40,private.RECORD+1):
            refuse(self,private.record_ok,record,flipped(staged,at),LOADER)
        def skip(*args):
            return fake_load(*args)[0],[]
        refuse(self,private.exercise,self.raw,APP,LOADER,self.secret,self.spec,stage,skip)

    def test_private_chain_with_compiled_demo(self):
        from common import ROOT
        demo = (ROOT/"build/synthetic.bin").read_bytes()
        pins=iter((private.PA13,private.PD3))
        def run(current,key,image,is_stock):
            if is_stock:
                return fake_stage(current,key,image,is_stock)
            return private.app_stage(current,key,image,False,wiring=(next(pins),))
        result = private.exercise(self.raw,demo,LOADER,self.secret,self.spec,run,fake_load)
        self.assertEqual(result[:0x94000],self.raw[:0x94000])

    def test_other_banks_with_compiled_demo(self):
        from common import ROOT
        demo = (ROOT/"build/synthetic.bin").read_bytes()
        private.exercise_banks(self.raw,demo,LOADER,self.secret,self.spec,boot_runner=fake_load)

    def test_factory_machine_starts_at_real_entry(self):
        # Execute four PI32v2 NOPs through the real RAM code alias.
        from pi32v2_emu.encoding import enc as instruction
        data = struct.pack("<HHII4x",1,0x1fd8,0x4000,16) + instruction("nop")*0xfec
        body = struct.pack("<HII4x16s",crc(data),0xa0,len(data),b"uboot.boot")
        f = bytearray(self.raw)
        f[0x1020:0x1040] = enc(struct.pack("<H",crc(body))+body)
        f[0x10a0:0x3088] = enc(data[:16])+enc(data[16:])
        refuse(self,private.first_stage,f[:0x10a0]+enc(data)+f[0x3088:])
        h, _, nor, _ = private.boot_machine(bytes(f),bytes(112),self.secret)
        self.assertEqual(h.core.get_reg("sp"),0x2fd00)
        self.assertEqual(h.peek(0xf8000,4),bytes(4))
        ctx,base,zero,callback = struct.unpack("<4I",h.peek(h.core.get_reg("r0"),16))
        self.assertEqual((base,zero),(4096,0))
        h.poke(ctx+4,bytes([1]))
        for reg,value in enumerate((ctx,0x7800,0x1020,32)):
            h.core.set_reg(f"r{reg}",value)
        h.core.set_reg("rets",0x2004000)
        h.pc = callback
        self.assertTrue(h.on_fault(h))
        self.assertEqual(h.peek(0x7800,32),enc(f[0x1020:0x1040]))
        nor.cs(0)
        wire = bytes(nor.xfer(v) for v in [0x3b,0,0x10,0x20,0,0,0,0])
        nor.cs(1)
        self.assertEqual(wire, b"\xff"*6 + f[0x1020:0x1022])
        self.assertEqual(h.run_until(0x2004008,20)[1],"break")
        self.assertEqual(h.pc,0x2004008)
        self.assertFalse(nor.writes)
        refuse(self,private.first_stage,flipped(f,0x1100))


if __name__ == "__main__":
    unittest.main(verbosity=2)
