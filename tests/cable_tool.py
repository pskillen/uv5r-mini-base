# SPDX-License-Identifier: MIT
"""Public cable tests. Only synthetic files, an in-memory port and the compiled receiver."""
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from io import BytesIO, StringIO
import os
import shlex
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

# Direct runs must use public checks even in a checkout with private support.
os.environ["OWNER_TOOLS"] = ""
from radio import APP, LOADER, ROOT, RadioTest, frame
import cable
import check
import chip
import loader
import pack
import sender
import ufw
from layout import END, NRF, START, crc, digest, enc, read_secret, sfc_cipher, stock
from model import boot, ready, until

KEY = 0x1234  # made up
ORIGINAL = bytes(range(256)) * (NRF.slot // 256) + bytes(NRF.slot % 256)
YES = "yes"
SPEED = struct.pack("<I", 9600)
FAST = struct.pack("<I", 19200)
LENGTH = struct.pack("<I", END - 0x4000)


def flip(data, at):
    return data[:at] + bytes([data[at] ^ 1]) + data[at+1:]


def checked(data):
    return struct.pack("<H", crc(data)) + data


def synthetic():
    # Enough of the owner's synthetic BR23 flash for the V0.27 directory.
    f = bytearray(b"\xff"*0x100000)
    f[4096:4128] = enc(checked(bytes(range(30))))
    for i, name in enumerate((b"uboot.boot", b"isd_config.ini", b"app_dir_head", b"key_mac")):
        row = struct.pack("<HII4x16s", 255, 0x3000 if i == 2 else 0, 256, name)
        at = 0x1020 + i*32
        f[at:at+32] = enc(checked(row))
    end = START + NRF.slot
    f[START:end] = ORIGINAL
    f[0x4020:0x4040] = checked(struct.pack("<HII4x16s", crc(ORIGINAL), 256, NRF.slot, b"app.bin"))
    for i, (dc, attr, res, idx, name) in enumerate((
            (0xff01, 0x12, 0x81, 0, b"VM\0"+b"\xff"*9+b"\0\0\1\0"),
            (0xffff, 0x92, 0x82, 0, b"PRCT\0"+b"\xff"*7+b"CODE"),
            (0xffff, 0x92, 0x81, 1, b"BTIF\0"+b"\xff"*7+b"AUTO"))):
        at = 0x4040 + 32*i
        _, start, size, _ = NRF.protected[i]
        f[at:at+32] = checked(struct.pack("<HIIBBH16s", dc, start, size, attr, res, idx, name))
    f[0x4000:0x4020] = checked(struct.pack("<HII4x16s", crc(f[0x4020:end]), 0x1e00100,
                                         end-0x4000, b"app_area_head"))
    f[end:end+32] = checked(struct.pack("<2xII4x16s", 32, 1024, b"tone"))
    f[0x94000:0x94004] = b"\x55\xaa\xaa\x55"
    return sfc_cipher(f[:END], 0x4000, KEY) + f[END:]


RAW = synthetic()
STOCK = ufw.pack(RAW, END)
SPEC = replace(NRF, stock_sha=digest(STOCK), app_sha=digest(ORIGINAL), loader_sha=digest(LOADER))
IMAGE = pack.build(STOCK, APP, LOADER, KEY, SPEC)
BACK = pack.build(STOCK, ORIGINAL, LOADER, KEY, SPEC)


def request(off, n):
    return struct.pack("<II", off, n)


class Port:
    """Pyserial stand-in. Each read returns one piece of the radio's script."""
    def __init__(self, incoming):
        self.incoming = iter(incoming)
        self.writes = []
        self.events = []
        self.opened = self.closed = False
        self.in_waiting = 1

    @property
    def baudrate(self):
        return self._baudrate

    @baudrate.setter
    def baudrate(self, rate):
        self.events.append(("baud", rate))
        self._baudrate = rate

    def open(self):
        assert not any((self.dtr, self.rts, self.xonxoff, self.dsrdtr, self.rtscts))
        self.opened = True

    def close(self):
        self.closed = True

    def read(self, n):
        return next(self.incoming)

    def write(self, data):
        assert self.opened and not self.closed
        self.writes.append((self.baudrate, data))
        self.events.append(("write", self.baudrate, data))
        return len(data)

    def flush(self):
        self.events.append(("flush", self.baudrate))

    def wait(self, seconds):
        self.events.append(("wait", seconds))


def installer():
    yield frame(1, b"")
    yield frame(1, FAST)
    yield frame(2, request(0, 64))
    yield frame(4, LENGTH)
    yield frame(2, request(0x3200, 512))
    yield frame(3, b"\0")


def normal():
    yield frame(1, b"")
    yield frame(2, request(0, 224))
    yield frame(2, request(0x7b200+31*512, 8))
    yield from installer()


class Cable(RadioTest):
    def setUp(self):
        super().setUp()
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT/"build")))
        self.stock, self.out = self.dir/"input.ufw", self.dir/"output.ufw"
        self.stock.write_bytes(STOCK)
        self.enterContext(patch.object(cable, "ROOT", self.dir))
        self.enterContext(patch.object(cable, "NRF", SPEC))
        self.enterContext(patch.object(chip, "CHIP_KEY", KEY))
        self.enterContext(patch.dict(check.PREFIX_SHA256, {"test": digest(APP[:12288])}))
        self.build = self.enterContext(patch.object(loader, "build", return_value=LOADER))
        self.port = Port(normal())
        self.serial = Mock(return_value=self.port)
        self.ports = Mock(return_value=[SimpleNamespace(device="mock0")])
        self.enterContext(patch.dict(sys.modules, {"serial": SimpleNamespace(Serial=self.serial),
                                                  "serial.tools.list_ports": SimpleNamespace(comports=self.ports)}))

    def cli(self, *args, answer=YES, expect=0, tty=True):
        log = StringIO()
        def respond(prompt):
            self.serial.assert_not_called()
            self.assertFalse(self.port.opened or self.port.writes)
            return answer
        with redirect_stdout(log), redirect_stderr(log), patch("builtins.input", respond), \
                patch.object(sys.stdin, "isatty", return_value=tty):
            status = cable.main([*map(str, args), "--stock", str(self.stock)])
        self.assertEqual(status, expect, log.getvalue())
        return log.getvalue()

    def test_install(self):
        output = self.cli("install", "build/app.bin")
        self.assertIn("mock0 at 9600 then 19200", output)
        self.assertIn("suffix NRF, hardware V1.7, firmware V0.27", output)
        self.assertIn("UPDATE must be showing", output)
        self.assertIn(digest(IMAGE)[:12], output)
        self.assertIn("success", output)
        self.assertTrue(self.port.closed)
        self.assertEqual(self.port.writes[0], (9600, frame(6, b"")))
        self.assertEqual(self.port.writes[-2:], [(19200, frame(2, request(0x3200, 512)+IMAGE[0x3200:0x3400])),
                                                (19200, frame(3, b"\0"))])
        self.assertEqual({p.read_bytes() for p in (self.dir/"build/cable").glob("*.ufw")}, {IMAGE, BACK})

    def test_make_send_restore_and_dry_run(self):
        self.cli("make", "build/app.bin", "--out", self.out)
        self.assertEqual(self.out.read_bytes(), IMAGE)
        for args in (("install", "build/app.bin"), ("make", "build/app.bin"), ("restore",), ("send", self.out)):
            self.cli(*args, "--dry-run")
        self.serial.assert_not_called()
        self.ports.assert_not_called()
        self.build.reset_mock()
        self.cli("send", self.out, "--port", "chosen")
        self.build.assert_not_called()
        self.assertEqual(self.port.port, "chosen")
        self.ports.assert_not_called()

    def test_dry_run_and_no_overwrite(self):
        self.cli("install", "build/app.bin", "--dry-run", "--out", self.out)
        self.assertFalse(self.out.exists() or (self.dir/"build").exists())
        self.out.write_bytes(b"keep")
        self.assertIn("already contains", self.cli("install", "build/app.bin", "--out", self.out, expect=1))
        self.assertEqual(self.out.read_bytes(), b"keep")
        self.out.write_bytes(flip(IMAGE, 512))
        self.assertIn("data CRC", self.cli("send", self.out, "--dry-run", expect=1))
        self.serial.assert_not_called()

    def test_restore(self):
        self.cli("restore")
        self.assertIn((19200, frame(2, request(0x3200, 512)+BACK[0x3200:0x3400])), self.port.writes)

    def test_no_answer(self):
        self.out.write_bytes(IMAGE)
        for start in ("open failed", "silent", "resume"):
            with self.subTest(start=start):
                self.serial.reset_mock()
                self.port = self.serial.return_value = Port([b""])
                if start == "open failed":
                    self.port.open = Mock(side_effect=OSError(start))
                args = ["send", self.out]
                if start == "resume":
                    args.append("--resume")
                with patch("sender.time.monotonic", side_effect=[0, 0, 61]):
                    log = self.cli(*args, expect=1)
                self.assertTrue(self.port.closed)
                self.assertEqual(self.port.writes, [(9600, frame(6, b""))] if start == "silent" else [])
                if start == "resume":
                    self.assertIn("--resume --port mock0", log)
                    self.assertIn("partly erased", log)
                else:
                    self.assertNotIn("--resume", log)
                    self.assertIn("Check the port and cable", log)
                    self.assertIn("retry from UPDATE", log)

    def test_cut_and_resume(self):
        def cut():
            yield from list(normal())[:-1]
            raise OSError("cable cut")
        self.port.incoming = cut()
        self.assertIn("--resume", self.cli("install", "build/app.bin", "--out", self.out, expect=1))
        self.assertTrue(self.port.closed)
        self.port = Port(installer())
        self.serial.reset_mock()
        self.serial.return_value = self.port
        self.cli("send", self.out, "--resume")
        self.assertEqual(self.port.writes[:2], [(9600, frame(1, FAST)), (19200, frame(1, FAST))])
        self.assertEqual(self.port.writes[-2][1], frame(2, request(0x3200, 512)+IMAGE[0x3200:0x3400]))
        self.assertTrue(self.port.closed)

    def test_close_and_ack_failures(self):
        def cut():
            yield from list(normal())[:-1]
            raise OSError("read failed")
        for fault in ("read", "echo", "flush", "close"):
            with self.subTest(fault=fault):
                self.port = port = Port(cut() if fault == "read" else normal())
                self.serial.reset_mock()
                self.serial.return_value = port
                port.close = Mock(side_effect=OSError("close failed"))
                def write(packet):
                    if fault == "echo" and packet[4] == 3:
                        raise OSError("echo failed")
                    return Port.write(port, packet)
                def flush():
                    if fault == "flush" and port.writes[-1][1][4] == 3:
                        raise OSError("flush failed")
                port.write, port.flush = write, flush
                log = self.cli("restore", expect=1)
                self.assertIn("close failed", log)
                self.assertIn(fault+" failed", log)
                if fault == "read":
                    self.assertIn("partly erased", log)
                else:
                    self.assertIn("0x00", log)
                    self.assertIn("check boot", log)
                    if fault != "close":
                        self.assertIn("acknowledgement", log)

    def test_resume_identity(self):
        def cut():
            yield from list(normal())[:-1]
            raise OSError("lost link")
        self.stock = self.stock.rename(self.dir/"my stock.ufw")
        self.out = self.dir/"saved file.ufw"
        for image in (BACK, IMAGE, pack.build(STOCK, flip(APP, 0x3000), LOADER, KEY, SPEC)):
            with self.subTest(digest=digest(image)[:12]):
                self.port = Port(cut())
                self.serial.reset_mock()
                self.serial.return_value = self.port
                self.out.write_bytes(image)
                log = self.cli("send", self.out, "--port", "my port", expect=1)
                cmd = ["python3", "tools/cable.py", "send", str(self.out), "--stock", str(self.stock),
                       "--resume", "--port", "my port"]
                self.assertIn(shlex.join(cmd), log)
                self.assertIn(digest(image)[:12], log)
                self.serial.reset_mock()
                self.port = Port(installer())
                self.serial.return_value = self.port
                log = self.cli("send", self.out, "--resume")
                self.assertIn(digest(image)[:12], log.split("Port open")[0])
                self.assertIn(str(self.out), log.split("Port open")[0])
                self.assertIn(("Stock " if image == BACK else "Program ") + str(self.out), log)

    def test_layout_refusal_never_resumes(self):
        self.port.incoming = iter([*list(normal())[:-1], frame(3, b"\x8f")])
        log = self.cli("restore", expect=2)
        self.assertIn("settings", log.lower())
        self.assertIn("written back", log)
        self.assertNotIn("--resume", log)

    def test_ports_and_consent(self):
        for names in ((), ("cable-A", "cable-B")):
            self.ports.return_value = [SimpleNamespace(device=n) for n in names]
            self.assertIn(", ".join(names) or "none", self.cli("restore", expect=1))
        for answer in ("", "no", "NRF V1.7 V0.27 yes", "NRFB V1.7 V0.27 yes", "NRF V1.8 V0.27 yes", "NRF V1.7 V0.04 yes",
                       "NRF V1.7 V0.27 no"):
            self.assertIn("not confirmed", self.cli("restore", "--port", "fake", answer=answer, expect=1))
        self.cli("restore", "--port", "fake", tty=False, expect=1)
        self.serial.assert_not_called()

    def test_no_override_and_no_pyserial(self):
        for option in ("--rate=115200", "--allow-prefix-change", "--key-fd", "--force"):
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                cable.main(["install", "build/app.bin", "--stock", str(self.stock), option])
        with patch.dict(sys.modules, {"serial": None}):
            self.cli("restore", "--dry-run")
            self.assertIn("pyserial", self.cli("restore", expect=1))
        self.serial.assert_not_called()

    def test_stock_and_key(self):
        with patch.object(chip, "CHIP_KEY", None):
            self.assertIn("unset", self.cli("restore", expect=1))
            with tempfile.TemporaryFile(dir=self.dir) as fd:
                fd.write(b"1234\n")
                fd.seek(0)
                self.assertEqual(read_secret(fd.fileno()), KEY)
        with patch.object(chip, "CHIP_KEY", KEY ^ 1):
            self.assertIn("not for this radio", self.cli("restore", expect=1))
        for bad in (flip(STOCK, 500), flip(RAW, START), IMAGE, STOCK[:-1]):
            self.stock.write_bytes(bad)
            self.cli("restore", expect=1)
        self.build.assert_not_called()
        self.serial.assert_not_called()

    def test_stock_layout(self):
        for bad in (replace(SPEC, slot=SPEC.slot+1), replace(SPEC, app_sha="wrong"), replace(SPEC, protected=())):
            with self.assertRaises(ValueError):
                stock(STOCK, KEY, bad)
        with self.assertRaisesRegex(ValueError, "wrong stock"):
            stock(STOCK, KEY)
        with patch.dict(check.PREFIX_SHA256, {"test": None}):
            if os.environ.get("THEME", "plain") == "plain":
                with self.assertRaisesRegex(ValueError, "unproven plain"):
                    check.verify(STOCK, APP, IMAGE, KEY, SPEC, theme="plain")
            else:
                self.assertIn("Radio-proven mm9pdy", check.check_prefix(APP))

    def test_build_refusals(self):
        for name, reason in (("synthetic", "loader pin"), ("trial-synthetic", "loader pin"), ("test-trial", "trial")):
            self.assertIn(reason, self.cli("install", f"build/{name}.bin", expect=1))
        for app, why in ((b"", "empty"), (bytes(NRF.slot+1), "oversize"), (flip(APP, 0x62), "trial"),
                         (flip(APP, 0x2fff), "Unproven")):
            path = self.dir/"bad.bin"
            path.write_bytes(app)
            self.assertIn(why, self.cli("install", path, expect=1))
        self.build.assert_not_called()
        with patch.object(check, "PREFIX_SHA256", {}):
            self.assertIn("no recovery prefix", self.cli("install", "build/app.bin", expect=1))
        self.build.return_value = flip(LOADER, 40)
        self.assertIn("expected packed L2", self.cli("install", "build/app.bin", expect=1))
        self.serial.assert_not_called()

    def test_independent_check(self):
        self.assertEqual(pack.build(RAW, APP, LOADER, KEY, SPEC), IMAGE)
        with patch.object(pack, "build", side_effect=AssertionError), redirect_stderr(StringIO()):
            result = check.verify(RAW, APP, IMAGE, KEY, SPEC)
        self.assertEqual(result[START+NRF.slot:], RAW[START+NRF.slot:])
        with self.assertRaisesRegex(ValueError, "app or padding"):
            check.verify(RAW, APP[:-1], IMAGE, KEY, SPEC)
        with patch.object(pack, "container", side_effect=[IMAGE, IMAGE]):
            self.assertIn("app or padding", self.cli("install", "build/app.bin", expect=1))
        self.serial.assert_not_called()

    def test_resealed_and_damaged_files(self):
        flash = IMAGE[512:0x7b200]
        bad = [flip(IMAGE, i) for i in (0, 2, 64, 150, 300, 512, 0x3200, 0x7b200, 0x7b230, len(IMAGE)-1)]
        bad += [IMAGE[:-1], IMAGE+b"x", pack.container(flash, flip(LOADER, 42)),
                pack.container(flash+b"x"*4096, LOADER), pack.container(flash[:-4096], LOADER)]
        for at in (0x1000, 0x1080, 0x4000, 0x4004, 0x4020, 0x4024, 0x4040, 0x4060, 0x4080, START,
                   START+NRF.slot, END-1):
            bad.append(pack.container(flip(flash, at-4096), LOADER))
        for app in (flip(APP, 200), (ROOT/"build/synthetic.bin").read_bytes(), (ROOT/"build/test-trial.bin").read_bytes()):
            bad.append(pack.build(STOCK, app, LOADER, KEY, SPEC))
        for index, image in enumerate(bad):
            with self.subTest(index=index):
                self.out.write_bytes(image)
                self.cli("send", self.out, expect=1)
        self.serial.assert_not_called()

    def test_receiver_to_rom(self):
        # Drive the real serial loop through the compiled receiver, then use a
        # scripted installer after the emulated CPU reaches the ROM boundary.
        directory = ufw.layout(RAW, KEY)["parsed"]["plain"][0x4000:0x4100]
        h = boot((ROOT/"build/synthetic.bin").read_bytes(), RAW, chord=True, directory=directory)
        ready(h)
        uart = h.uarts[1]
        incoming = []
        uart.on_send = lambda data, rate: incoming.append(data)
        def receive():
            while h.pc != 0x110000:
                until(h, lambda: incoming or h.pc == 0x110000, 200000000, 250000)
                if incoming:
                    yield incoming.pop(0)
            yield from installer()
        def transmit(data):
            if h.pc != 0x110000:
                uart.receive(data, self.port.baudrate)
            return Port.write(self.port, data)
        self.port.incoming = receive()
        self.port.write = transmit
        self.cli("install", "build/app.bin")
        self.assertEqual(h.pc, 0x110000)
        self.assertEqual(self.port.writes[:2], [(9600, frame(6, b"")), (9600, frame(1, SPEED))])
        self.assertEqual(self.port.writes[-6:-4], [(9600, frame(1, FAST)), (19200, frame(1, FAST))])
        self.assertEqual(h.int_flash.data[0xfa020:0xfa020+len(LOADER)], LOADER)
        self.assertEqual(h.peek(0x2ff88, 112), h.int_flash.data[0xfdf00:0xfdf70])
        self.assertFalse(h.ext_flash.writes)


class Protocol(unittest.TestCase):
    def test_owner_tools(self):
        # Give layout.py a disposable checkout root. Never probe the owner's folder.
        with tempfile.TemporaryDirectory(dir=ROOT/"build") as directory:
            root = Path(directory)
            tools = root/"tools"
            tools.mkdir()
            (tools/"layout.py").write_bytes((ROOT/"tools/layout.py").read_bytes())
            default = root/"tmp/inputs/mm9pdy/tools"

            def probe(value, expected):
                env = dict(os.environ, PYTHONPATH=str(ROOT/"tools"))
                env.pop("OWNER_TOOLS", None)
                if value is not None:
                    env["OWNER_TOOLS"] = str(value)
                with self.subTest(value=value, expected=expected):
                    run = subprocess.run([sys.executable, "-B", "-c", "import layout; print(layout.PRIVATE)"],
                                         env=env, cwd=tools, capture_output=True, text=True)
                    if expected is None:
                        self.assertNotEqual(run.returncode, 0)
                        self.assertIn("OWNER_TOOLS", run.stderr)
                        self.assertIn(str(value or default), run.stderr)
                    else:
                        self.assertEqual(run.returncode, 0, run.stderr)
                        self.assertEqual(run.stdout.strip(), str(expected))

            probe(None, False)
            default.mkdir(parents=True)
            (default/"br23_ufw.py").write_text("Fail = Refused = ValueError")
            probe(None, None)
            probe(default, None)
            probe("", False)
            for name in ("br23_crypt.py", "br23_flash.py", "br23_loader.py", "base_builds.json",
                         "layout_facts.py", "layouts.json", "patches/patchbase.py", "kplug_update.py",
                         "build.py", "version_name.py", "emu/spi.py", "br23_synth.py"):
                path = default/name
                path.parent.mkdir(exist_ok=True)
                path.touch()
            (default/"guard.py").write_text("GuardError = ValueError")
            probe(None, True)
            probe("", False)
            probe(default, True)
            probe(root/"missing", None)

    def test_truncated_prefix(self):
        for n in (7, 8, 9):
            for cmd, data in ((1, b""), (3, b"\x83")):
                with self.subTest(n=n, cmd=cmd):
                    buf = bytearray(b"\xaa\x55"+bytes([n, 0])+frame(cmd, data))
                    self.assertEqual(list(sender.frames(buf)), [(cmd, data)])
                    self.assertFalse(buf)

    def test_missed_or_duplicate_start(self):
        for announced, duplicate, code in ((True, False, 0x86), (False, False, 0x86), (False, True, 0x83)):
            with self.subTest(announced=announced, duplicate=duplicate):
                s = sender.Session(IMAGE)
                s.reply(1, b"")
                s.reply(2, request(0, 224))
                if duplicate:
                    s.reply(1, b"")
                    self.assertEqual(s.baud, 9600)
                else:
                    s.reply(2, request(0, 512))
                if announced:
                    self.assertEqual(s.reply(4, LENGTH), frame(4, LENGTH))
                    s.reply(2, request(0x3400, 512))
                echo = s.reply(3, bytes([code]))
                if announced:
                    self.assertEqual(echo, frame(3, bytes([code])))
                ok, message = s.outcome()
                self.assertFalse(ok)
                self.assertNotIn("before installer hand-off", message)
                self.assertIn("partly erased", message)
                if code == 0x83:
                    self.assertIn("SETTINGS DAMAGED", message)

        s = sender.Session(IMAGE)
        s.reply(1, b"")
        s.reply(2, request(0, 224))
        with self.assertRaisesRegex(ValueError, "write length"):
            s.reply(4, struct.pack("<I", 1))
        self.assertFalse(s.announced)
        for code in (0x83, 0x86):
            s = sender.Session(IMAGE)
            s.reply(1, b"")
            s.reply(2, request(0x7f000, 8))
            s.reply(3, bytes([code]))
            self.assertIn("partly erased", s.outcome()[1])

    def test_announcement_and_program_read(self):
        for off in (None, 4, 0x3200, 0x7b200):
            with self.subTest(off=off):
                s = sender.Session(IMAGE, resume=True)
                s.reply(1, b"")
                s.reply(2, request(0, 64))
                s.reply(4, LENGTH)
                if off is not None:
                    s.reply(2, request(off, 16))
                s.reply(3, b"\0")
                ok, message = s.outcome()
                self.assertFalse(ok)
                self.assertIn("0x00", message)
                self.assertIn("check boot", message)
        for code in (0x86, 0x87):
            s = sender.Session(IMAGE, resume=True)
            s.reply(1, b"")
            s.reply(2, request(0x3400, 512))
            s.reply(3, bytes([code]))
            self.assertIn("No write announcement received", s.outcome()[1])
            self.assertIn("partly erased", s.outcome()[1])

    def test_radio_trace(self):
        # Outbound command order and rates of the trimmed 314 s radio trace.
        receiver = [(0, 224), (512, 160), (0x3200, 256)] + [(i, 512) for i in range(0x7b200, 0x7c000, 512)]
        # Fill in the omitted middle so the receiver can finish its download.
        receiver += [(i, 512) for i in range(0x7c000, 0x7f000, 512)] + [(0x7f000, 8)]
        before = [(0, 512), (512, 512), (512, 512), (512, 32), (512, 512), (0x3200, 512)]
        after = [(4, 16)]*2 + [(i, 512) for i in range(0x7b000, 0x7a400, -512)]
        after += [(0x3600, 512), (0x3400, 512), (0x3200, 512)]
        def reads(ranges):
            return [frame(2, request(*r)) for r in ranges]
        def replies(rate, ranges):
            return [(rate, frame(2, request(o, n)+IMAGE[o:o+n])) for o, n in ranges]
        radio = [frame(1, b""), *reads(receiver), frame(1, b""), frame(1, FAST), *reads(before),
                 frame(4, LENGTH), *reads(after), frame(3, b"\0")]
        expected = [(9600, frame(6, b"")), (9600, frame(1, SPEED)), *replies(9600, receiver),
                    (9600, frame(1, FAST)), (19200, frame(1, FAST)), *replies(19200, before),
                    (19200, frame(4, LENGTH)), *replies(19200, after), (19200, frame(3, b"\0"))]
        for resume in (False, True):
            port = Port(radio[1+len(receiver):] if resume else radio)
            port.baudrate, port.opened = 9600, True
            with self.subTest(resume=resume), patch("sender.time.sleep", port.wait):
                self.assertTrue(sender.transfer(port, sender.Session(IMAGE, resume=resume))[0])
                self.assertEqual(port.writes, expected[2+len(receiver):] if resume else expected)
                reply = frame(1, FAST)
                start = port.events.index(("write", 9600, reply))
                self.assertEqual(port.events[start+1:start+5], [
                    ("flush", 9600), ("wait", len(reply)*10/9600 + 0.02),
                    ("baud", 19200), ("write", 19200, reply)])

    def test_bad_requests(self):
        session = sender.Session(IMAGE, resume=True)
        self.assertIsNone(session.reply(2, request(0, 10)))
        session.reply(1, b"")
        for data in (b"", bytes(7), bytes(9)):
            self.assertIsNone(session.reply(2, data))
        for off, n in ((0, 0), (0, 65527), (len(IMAGE), 1), (len(IMAGE)-1, 2), (0xffffffff, 2), (1, 0xffffffff)):
            with self.assertRaisesRegex(ValueError, "invalid file request"):
                session.reply(2, request(off, n))
        self.assertEqual(session.reads, 0)
        end = request(len(IMAGE)-1, 1)
        self.assertEqual(session.reply(2, end), frame(2, end + IMAGE[-1:]))
        for n in (0, 1, END):
            with self.assertRaisesRegex(ValueError, "write length"):
                session.reply(4, struct.pack("<I", n))

    def test_junk_split_and_crc(self):
        good = frame(2, request(7, 8))
        buf = bytearray(b"junk\xaa\x55\xff\xff\xaa\x55\0\0" + flip(good, 6) + good[:3])
        self.assertEqual(list(sender.frames(buf)), [])
        buf.extend(good[3:] + frame(3, b"\x86"))
        self.assertEqual(list(sender.frames(buf)), [(2, request(7, 8)), (3, b"\x86")])

    def test_results(self):
        for code, words in ((1, "not for this radio"), (11, "header"), (0x83, "SETTINGS DAMAGED"),
                            (0x86, "Download"), (0x8a, "NO FLASH"), (255, "Unknown"), (0, "Unknown")):
            s = sender.Session(IMAGE)
            s.reply(1, b"")
            self.assertIsNone(s.reply(3, bytes([code])))
            ok, message = s.outcome()
            self.assertFalse(ok)
            self.assertIn(words, message)
            if code == 0x83:
                self.assertIn("read-back", message)
        for code, words in ((0x86, "accept"), (0x87, "short"), (0x88, "Program"), (0x8f, "layout"),
                            (0x90, "extend"), (0xff, "Unconfirmed"), (0, "success")):
            for resume, announced in ((False, False), (True, False), (False, True), (True, True)):
                s = sender.Session(IMAGE, resume=resume)
                if not resume:
                    s.reply(1, b"")
                    s.reply(2, request(0, 1))
                s.reply(1, b"")
                s.reply(2, request(0, 64))
                if announced:
                    s.reply(4, LENGTH)
                    s.reply(2, request(0x3400, 512))
                self.assertEqual(s.reply(3, bytes([code])), frame(3, bytes([code])))
                ok, message = s.outcome()
                self.assertEqual(ok, code == 0 and announced)
                self.assertIn(words if code or announced else "Unconfirmed", message)
                if not ok and (announced or resume):
                    self.assertIn("partly erased", message)
                self.assertNotIn("nothing was erased", message)

    def test_success_without_installer_reads(self):
        s = sender.Session(IMAGE)
        s.reply(1, b"")
        s.reply(2, request(0, 224))
        s.reply(1, b"")
        s.reply(4, LENGTH)
        s.reply(3, b"\0")
        self.assertFalse(s.outcome()[0])

    def test_timeout_and_short_write(self):
        port = Port([b"garbage"])
        port.opened, port.baudrate = True, 9600
        with patch("sender.time.monotonic", side_effect=[0, 0, 61]), self.assertRaises(TimeoutError):
            sender.transfer(port, sender.Session(IMAGE, resume=True))
        self.assertFalse(port.writes)
        port.write = lambda packet: 1
        with self.assertRaisesRegex(OSError, "short serial"):
            sender.transfer(port, sender.Session(IMAGE))


class Loader(unittest.TestCase):
    def test_patch_sources(self):
        tools = Path(os.environ["PI32V2_LLVM"])
        for name, expected in (("d20b_layout_check", loader.D20B_CODE), ("d23_dir_last", loader.D23_CODE_D680)):
            src = ROOT/"tools/loader_patches"/name
            out = ROOT/"build"/name
            subprocess.run([tools/"clang", "--target=pi32v2", "-mcpu=r3", "-Oz", "-ffreestanding",
                            "-fno-pic", "-fno-jump-tables", "-c", src.with_suffix(".c"), "-o", out.with_suffix(".o")],
                           check=True)
            subprocess.run([tools/"ld.lld", "--threads=1", "-T", src.with_suffix(".ld"), out.with_suffix(".o"),
                            "-o", out.with_suffix(".elf")], check=True)
            subprocess.run([tools/"llvm-objcopy", "-O", "binary", "--only-section=.text",
                            out.with_suffix(".elf"), out.with_suffix(".bin")], check=True)
            self.assertEqual(out.with_suffix(".bin").read_bytes()+bytes(2), expected)

    def test_sdk_and_cache(self):
        log = self.enterContext(redirect_stdout(StringIO()))
        raw = (bytes(range(251))*71)[:17704]
        packed = loader._pack(raw, 0x9000, 0, 0, 0, "uart_user.bin")
        bundle = loader._jlfs_entry(crc(packed), 32, len(packed), 0x41, 0, 0, "uart_user.bin") + packed
        folder = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT/"build")))
        cache = folder/"sdk"/"bundle"
        local = folder/"sdk.bin"
        local.write_bytes(bundle)
        fetch = self.enterContext(patch.object(loader, "urlopen"))
        self.enterContext(patch.object(loader, "CACHE", cache))
        self.enterContext(patch.object(sys.stdin, "isatty", return_value=True))
        with patch("builtins.input", return_value="no"), self.assertRaisesRegex(ValueError, "cancelled"):
            loader.build()
        fetch.assert_not_called()
        self.assertIn(loader.URL, log.getvalue())
        with self.assertRaisesRegex(ValueError, "bundle SHA"):
            loader.build(local)
        self.enterContext(patch("builtins.input", return_value="yes"))
        fetch.return_value = BytesIO(flip(bundle, 100))
        with self.assertRaisesRegex(ValueError, "bundle SHA"):
            loader.build()
        self.assertFalse(cache.exists())
        self.enterContext(patch.object(loader, "BUNDLE_SHA", digest(bundle)))
        with self.assertRaisesRegex(ValueError, "UART loader"):
            loader.build(local)
        self.enterContext(patch.object(loader, "PACKED_SHA", digest(packed)))
        with self.assertRaisesRegex(ValueError, "loader code"):
            loader.build(local)
        self.enterContext(patch.object(loader, "RAW_SHA", digest(raw)))
        with self.assertRaisesRegex(ValueError, "packed L2"):
            loader.build(local)
        expected = loader.repack(loader.patch(raw), packed)
        # Independently checked against the original repacker for this synthetic input.
        self.assertEqual(digest(expected), "ae8d1ae0bbbd6ed3db8fdd8195c56dd93f8c4482f4875b0ceecc2c2cfc2b8a7e")
        self.assertEqual(len(loader.unpack(expected)["raw"]), 18112)
        self.enterContext(patch.object(loader, "NRF", replace(NRF, loader_sha=digest(expected), loader_len=len(expected))))
        fetch.reset_mock()
        fetch.return_value = BytesIO(bundle)
        self.assertEqual(loader.build(), expected)
        self.assertEqual(cache.read_bytes(), bundle)
        self.assertEqual(loader.build(), loader.build(local))
        cache.write_bytes(flip(bundle, 0))
        with self.assertRaisesRegex(ValueError, "bundle SHA"):
            loader.build()
        fetch.assert_called_once_with(loader.URL, timeout=30)


if __name__ == "__main__":
    unittest.main(verbosity=2)
