# SPDX-License-Identifier: MIT
"""The Mini requests every slice. Only a normal start sends a ping."""
import struct
import time

from layout import END, crc, require

BAUD, DATA, RESULT, LENGTH, PING = 1, 2, 3, 4, 6
AWAIT = 60  # seconds, including the installer's erase and the user's connection time


def frame(cmd, data=b""):
    body = struct.pack("<2sHB", b"\xaa\x55", len(data)+1, cmd) + data
    return body + struct.pack("<H", crc(body))


def frames(buf):
    """Consume complete requests, keeping a partial frame for the next read."""
    while len(buf) >= 4:
        i = buf.find(b"\xaa\x55")
        if i < 0:
            del buf[:-1]
            return
        del buf[:i]
        if len(buf) < 4:
            return
        n = int.from_bytes(buf[2:4], "little")
        if not 1 <= n <= 9:  # the longest request is command + two u32s
            del buf[:2]
            continue
        if len(buf) < n+6:
            return
        if crc(buf[:n+4]) != int.from_bytes(buf[n+4:n+6], "little"):
            del buf[:2]
            continue
        cmd, data = buf[4], bytes(buf[5:n+4])
        del buf[:n+6]
        yield cmd, data


APP_ERRORS = {
    0x01: "File not for this radio. The chip key does not match. Stop and check the model.",
    0x0b: "Flash header rejected. Stop and check the stock file and radio version.",
    0x83: ("Settings may be damaged, or staging, protection or installer read-back failed. "
           "Settings or flash may have changed. If SETTINGS DAMAGED appears, stop and preserve "
           "the backup. See docs/update.md before retrying. FAILED never means consent to reset."),
    0x86: "Download or file checks failed. Check the cable and file before retrying from UPDATE.",
    0x8a: "Flash header mismatch or NO FLASH. Check the version. Stop if the probe keeps failing.",
}
LOADER_ERRORS = {
    0x86: "Installer could not read or accept the file. Check the cable and file.",
    0x87: "Installer reads ran short. Check the connection.",
    0x88: "Program check failed. Check the version and file.",
    0x8f: "Wrong flash layout. Stop. Never try another version to see if it works.",
    0x90: "Write would extend past the program area. Stop and report this file.",
}
PARTIAL = ("Flash may be partly erased or written. Keep power on until activity stops. "
           "For a cut transfer use send --resume with the same file and rate if the installer "
           "restarts. A torn directory can require an external programmer and your own backup.")


class Session:
    """Consume validated frames. A reply goes out at the rate before any change."""
    def __init__(self, image, rate=9600, resume=False):
        self.image = image
        self.rate = rate
        self.baud = rate if resume else 9600
        self.phase = "resume" if resume else "ping"
        self.resumed = resume
        self.reads = 0
        self.installer_reads = 0
        self.write_size = None
        self.result = None

    def reply(self, cmd, data):
        if cmd == BAUD:
            if self.phase == "ping" and not data:
                self.baud = self.rate
                self.phase = "app" if self.rate == 9600 else "baud"
            elif self.phase == "baud" and data == struct.pack("<I", self.rate):
                self.phase = "app"
            elif (self.phase in ("resume", "loader") or (self.phase == "app" and self.reads)) and len(data) in (0, 4):
                self.phase = "loader"
            else:
                return
            return frame(BAUD, struct.pack("<I", self.rate))
        if self.phase not in ("app", "loader"):
            return
        if cmd == DATA and len(data) == 8:
            off, n = struct.unpack("<II", data)
            require(0 < n <= 65535-9 and off+n <= len(self.image), "invalid file request")
            self.reads += 1
            if self.phase == "loader":
                self.installer_reads += 1
            return frame(DATA, data + self.image[off:off+n])
        if cmd == LENGTH and self.phase == "loader" and len(data) == 4:
            self.write_size = int.from_bytes(data, "little")
            require(self.write_size == END-0x4000, "unexpected installer write length")
            return frame(LENGTH, data)
        if cmd == RESULT and len(data) == 1:
            self.result = data[0]
            if self.phase == "loader":
                return frame(RESULT, data)

    def stopped(self):
        if self.phase in ("ping", "baud"):
            return "No transfer confirmed. Check the port, cable and UPDATE screen before retrying."
        if self.phase == "app":
            return ("Installer start unknown. Settings or staging may have changed. "
                    "Keep power on and check the display. Retry from UPDATE if still waiting. " + PARTIAL)
        return PARTIAL

    def outcome(self):
        code = self.result
        label = f"{self.phase} 0x{code:02X}. "
        if self.phase == "loader":
            if code == 0 and self.write_size and self.installer_reads:
                return True, label + "Installer reports success. Keep power on through restart, then check boot and settings."
            reason = LOADER_ERRORS.get(code, "Unconfirmed installer result. Stop and check boot and settings.")
            if self.resumed or self.write_size is not None or code not in LOADER_ERRORS or code == 0x88:
                return False, label + reason + " " + PARTIAL
            return False, label + reason + " No write announced. Check boot and settings before any retry."
        if code in APP_ERRORS:
            return False, label + "Receiver stopped before installer hand-off. " + APP_ERRORS[code]
        return False, label + "Unknown receiver state. Leave power on and seek help."


def transfer(port, session):
    """The serial port is already open and the user has confirmed."""
    buf = bytearray()
    last = time.monotonic()
    ping_at = last

    def send(packet):
        if port.write(packet) != len(packet):
            raise OSError("short serial write")

    while session.result is None:
        now = time.monotonic()
        if now - last > AWAIT:
            raise TimeoutError("no valid reply for 60 seconds")
        if session.phase == "ping" and now >= ping_at:
            send(frame(PING))
            ping_at = now + 1
        buf += port.read(max(1, min(port.in_waiting, 4096)))
        for cmd, data in frames(buf):
            old = session.baud
            reply = session.reply(cmd, data)
            if reply:
                send(reply)
                last = time.monotonic()
                if old != session.baud:
                    port.flush()
                    # USB adapters can still have the frame in their FIFO after flush.
                    time.sleep(len(reply)*10/old + 0.02)
                    port.baudrate = session.baud
            if session.result is not None:
                port.flush()
                return session.outcome()
            if cmd == LENGTH and reply:
                print("Installer is rewriting the program. Leave power and cable connected.", flush=True)
