# SPDX-License-Identifier: MIT
"""Build a canonical, two-entry cable image in memory."""
import argparse
import struct
from pathlib import Path
try:
    from layout import (END, START, NRF, IMAGE_ERRORS, crc, credentials, digest, enc,
                        read_secret, require, sfc_cipher, stock)
except ModuleNotFoundError as error:
    if __name__ == "__main__":
        raise SystemExit(error) from None
    raise


def container(flash, loader):
    tail = struct.pack("<HIIBBH16s", crc(loader), 32, len(loader), 0x41, 0, 0, b"uart_user.bin")
    ota = struct.pack("<H", crc(tail)) + tail + loader
    table, body = bytearray(), bytearray()
    for i, (kind, name, data) in enumerate(((0, b"flash.bin", flash), (100, b"ota.bin", ota))):
        padded = (len(data)+511) & ~511
        table += enc(struct.pack("<HHHHIII44x16s", kind, i, crc(data), 0,
                                 512+len(body), len(data), padded, name))
        body += data.ljust(padded, b"\xff")
    header = struct.pack("<HIHHH2x48s", crc(table), 512+len(body), 2, 4, 512, b"AC695N")
    return (enc(struct.pack("<H", crc(header))+header) + table).ljust(512, b"\xff") + body


def build(source, app, loader, secret, spec=NRF):
    require(0 < len(app) <= spec.slot, "empty or oversize program")
    require(len(loader) == spec.loader_len and digest(loader) == spec.loader_sha, "expected packed L2")
    raw, parsed = stock(source, secret, spec)
    end = START + spec.slot
    plain = bytearray(parsed["plain"][:end])
    plain[START:] = app.ljust(spec.slot, b"\xff")
    for at, first in ((0x4020, START), (0x4000, 0x4020)):
        struct.pack_into("<H", plain, at+2, crc(plain[first:]))
        struct.pack_into("<H", plain, at, crc(plain[at+2:at+32]))
    new = sfc_cipher(plain, 0x4000, secret)
    return container(bytes(new[4096:]) + raw[end:END], loader)


def main():
    from check import prefix_options, verify
    ap = argparse.ArgumentParser(description=__doc__)
    credentials(ap)
    prefix_options(ap)
    ap.add_argument("--loader", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    key = read_secret(args.key_fd)
    source, app = args.stock.read_bytes(), args.app.read_bytes()
    image = build(source, app, args.loader.read_bytes(), key)
    verify(source, app, image, key, theme=args.theme, allow_prefix_change=args.allow_prefix_change)
    with args.out.open("xb") as f:
        f.write(image)


if __name__ == "__main__":
    try:
        main()
    except IMAGE_ERRORS as error:
        raise SystemExit(error) from None
