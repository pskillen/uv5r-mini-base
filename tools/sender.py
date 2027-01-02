# SPDX-License-Identifier: MIT
"""The radio requests each slice. Only a normal start sends a ping."""
import struct
import time

from layout import END, NRF, START, crc, require

BAUD, DATA, RESULT, LENGTH, PING = 1, 2, 3, 4, 6
RECEIVER, INSTALLER = 9600, 19200
AWAIT = 60  # The longest pause in 32 real updates was 1.8 s.
# File byte 512 maps to flash 0x1000. The OTA entry follows the flash payload.
APP = 512 + START - 0x1000
OTA = 512 + END - 0x1000


def frame(cmd, data=b""):
    body = struct.pack("<2sHB", b"\xaa\x55", len(data)+1, cmd) + data
    return body + struct.pack("<H", crc(body))


def frames(buf):
    """As in update.c, search past incomplete candidates before keeping a suffix."""
    i, keep = 0, len(buf)
    while (i := buf.find(b"\xaa", i)) >= 0:
        if buf[i:i+2] in (b"\xaa", b"\xaa\x55"):
            n = int.from_bytes(buf[i+2:i+4], "little")
            end = i+n+6
            if i+4 > len(buf) or (1 <= n <= 9 and end > len(buf)):
                keep = min(keep, i)
            elif 1 <= n <= 9 and crc(buf[i:end-2]) == int.from_bytes(buf[end-2:end], "little"):
                yield buf[i+4], bytes(buf[i+5:end-2])
                i, keep = end, len(buf)
                continue
        i += 1
    del buf[:keep]


SETTINGS = ("Settings may be damaged, or staging, protection or installer read-back failed. "
            "If SETTINGS DAMAGED appears, stop and preserve the backup. See docs/update.md. "
            "FAILED never means consent to reset.")
PARTIAL = ("Flash may be partly erased or written. Keep power on until activity stops. "
           "A torn directory can require a programmer and this radio's backup.")
ERRORS = {
    0x01: "File not for this radio. The chip key does not match. Stop and check the model.",
    0x0b: "Flash header rejected. Stop and check the stock file and radio version.",
    0x83: SETTINGS,
    0x86: "Download failed or file not accepted. Check the cable and file.",
    0x87: "Installer reads ran short. Check the connection.",
    0x88: "Program check failed. Check the version and file.",
    0x8a: "Flash header mismatch or NO FLASH. Check the version. Stop if the probe keeps failing.",
    0x8f: "Wrong flash layout. The settings copy may already have been written back. Stop. Never try another version.",
    0x90: "Write would extend past the program area. Stop and report this file.",
}


class Session:
    """Replies go out at the old rate. A restarted installer uses the receiver's recorded rate."""
    def __init__(self, image, resume=False):
        self.image = image
        self.phase = "resume" if resume else "ping"
        self.baud = RECEIVER
        self.reads = 0
        self.announced = self.program_read = False
        self.result = None

    def reply(self, cmd, data):
        if cmd == BAUD and len(data) in (0, 4):
            if self.phase == "ping" and not data:
                self.phase = "receiver"
            elif self.phase == "receiver" and self.reads and not data:
                self.phase = "handoff"  # Possible duplicate. Stay at 9600 for receiver errors.
                return
            elif self.phase in ("resume", "installer", "handoff") or self.reads:
                self.baud, self.phase = INSTALLER, "installer"
            else:
                return
            return frame(BAUD, struct.pack("<I", self.baud))
        if self.phase in ("ping", "resume"):
            return
        if cmd == DATA and len(data) == 8:
            off, n = struct.unpack("<II", data)
            require(0 < n <= 65535-9 and off+n <= len(self.image), "invalid file request")
            self.reads += 1
            # The receiver reads three headers and then the OTA blocks.
            if self.phase == "receiver" and (off, n) not in ((0, 224), (512, 160), (0x3200, 256)):
                if off < OTA or off+n >= OTA+32+NRF.loader_len:
                    self.phase = "handoff"
            if self.announced and off < APP+NRF.slot and off+n > APP:
                self.program_read = True
            return frame(DATA, data + self.image[off:off+n])
        if cmd == LENGTH and len(data) == 4 and (self.reads or self.phase == "installer"):
            self.phase = "installer"
            require(int.from_bytes(data, "little") == END-0x4000, "unexpected installer write length")
            self.announced = True
            return frame(LENGTH, data)
        if cmd == RESULT and len(data) == 1:
            self.result = data[0]
            if self.phase == "installer":
                return frame(RESULT, data)

    def stopped(self):
        if self.result is not None:
            return self.outcome()[1] + " Final acknowledgement uncertain."
        if self.phase == "ping":
            return "No transfer confirmed. Check the port and cable, then retry from UPDATE."
        return PARTIAL + (" Check the screen. " + SETTINGS if self.phase == "handoff" else "")

    def outcome(self):
        code = self.result
        label = f"{self.phase} 0x{code:02X}. "
        if code == 0 and self.program_read:
            return True, label + "Installer reports success. Keep power on through restart, then check boot and settings."
        if self.phase == "receiver" and code not in (0x87, 0x88, 0x8f, 0x90):
            return False, label + ERRORS.get(code, "Unknown receiver state. Leave power on and seek help.")
        reason = ERRORS.get(code, "Unconfirmed installer result. Stop and check boot and settings.")
        if not self.announced:
            reason += " No write announcement received."
        return False, label + reason + " " + PARTIAL


def transfer(port, session):
    """The serial port is already open and the user has confirmed."""
    buf = bytearray()
    last = ping_at = time.monotonic()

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
