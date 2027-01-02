# SPDX-License-Identifier: MIT
"""Independently parse the finished bytes. Never call the builder."""
import argparse
from pathlib import Path
import struct
import sys
try:
    from layout import (END, START, NRF, PRIVATE, IMAGE_ERRORS, br23_ufw, credentials,
                        digest, enc, guard, read_secret, require, stock)
except ModuleNotFoundError as error:
    if __name__ == "__main__":
        raise SystemExit(error) from None
    raise


# Record a digest only after acceptance on the radio, never from a build.
PREFIX_SHA256 = {
    "plain": None,
    "mm9pdy": "6f7892073d57bc3ef51df1b4e2ee1ae77bd43ffebe3261b4acf94d831e1bbe9b",
}


def prefix_options(ap):
    ap.add_argument("--theme", choices=PREFIX_SHA256, help="expected recovery theme")
    ap.add_argument("--allow-prefix-change", action="store_true",
                    help="explicitly accept an unproven recovery prefix")


def check_prefix(app, theme=None, allow_prefix_change=False):
    require(len(app)>=0x3000, "incomplete 12 KiB recovery prefix")
    actual=digest(app[:0x3000])
    require(theme is None or theme in PREFIX_SHA256, "unknown recovery theme")
    for name,pin in PREFIX_SHA256.items():
        if pin==actual and theme in (None,name):
            return f"Radio-proven {name} recovery prefix SHA-256 {actual}"
    message=f"unproven {theme or 'recovery'} prefix SHA-256 {actual}"
    if any(PREFIX_SHA256.values()):
        require(allow_prefix_change, message+" does not match the recorded prefix. "
                "Use --allow-prefix-change to accept it explicitly.")
        message+=" (explicit override)"
    return message


def verify(source, app, image, secret, spec=NRF, *, theme=None, allow_prefix_change=False):
    result=verify_image(source,app,image,secret,spec)
    # pack.main calls this before opening the output. The offline stock
    # chain uses verify_image alone because stock has no base prefix.
    print(factory_prefix(app, theme, allow_prefix_change), file=sys.stderr)
    return result


def factory_prefix(app, theme=None, allow_prefix_change=False):
    prefix = app[:0x3000]
    # src/hash.c stores the eight SHA-256 words in native byte order.
    production = struct.pack("<8I", *struct.unpack(">8I", bytes.fromhex(NRF.loader_sha)))
    synthetic = struct.pack("<8I", 0x2287bf1d, 0x9c6a66fa, 0x9ca721fb, 0xe23f36d0,
                            0x3bece796, 0xe1f62dae, 0x54ad32c0, 0xc0ead4ef)
    require(synthetic not in prefix and production in prefix, "synthetic or missing production loader pin. "
            "Expected the production L2 SHA-256 words in the first 12 KiB. "
            "Run make clean, then rebuild with the pinned compiler and Makefile flags.")
    # With the pinned compiler, boot loads &_boot_chord at +0x60.
    # Require the factory address and an enabled chord. Trial links put
    # boot elsewhere, even if given the factory base explicitly.
    require(prefix[0x40:0x44] == struct.pack("<I", 1) and
            prefix[0x62:0x66] == struct.pack("<I", 0x1e00100 + 0x40),
            "trial or unrecognised factory entry. Expected the enabled boot chord (1) at app +0x40 "
            "and its address (0x1e00140) at +0x62. "
            "Run make clean, then rebuild with the pinned compiler and Makefile flags.")
    return check_prefix(app, theme, allow_prefix_change)


def verify_image(source, app, image, secret, spec=NRF):
    require(0 < len(app) <= spec.slot, "bad program length")
    reference, _ = stock(source, secret, spec)
    return verify_against(reference, app, image, secret, spec)


def verify_against(reference, app, image, secret, spec):
    """Check one finished file against the immutable reference returned by stock()."""
    require(len(image) == 0x7f200, "unexpected size")
    hdr = enc(image[:64])
    require(struct.unpack_from("<IHHH", hdr, 4) == (len(image), 2, 4, 512) and
            hdr[14:] == b"\0\0AC695N".ljust(50, b"\0") and
            image[224:512] == b"\xff"*288, "noncanonical header")
    files = br23_ufw.entries(image)
    require(list(files) == ["flash.bin", "ota.bin"], "wrong entries")
    for i, (name, kind, start, size, alloc) in enumerate((
            ("flash.bin", 0, 512, 0x7b000, 0x7b000),
            ("ota.bin", 100, 0x7b200, spec.loader_len+32, 0x4000))):
        entry = enc(image[64+80*i:144+80*i])
        require(struct.unpack_from("<HH", entry) == (kind, i) and entry[6:8] == bytes(2)
                and struct.unpack_from("<III", entry, 8) == (start, size, alloc)
                and entry[20:] == bytes(44)+name.encode().ljust(16, b"\0")
                and image[start+size:start+alloc] == b"\xff"*(alloc-size), "bad entry or padding")
    ota = files["ota.bin"]["data"]
    require(ota[4:].startswith(struct.pack("<III16s", 32, spec.loader_len, 0x41, b"uart_user.bin"))
            and digest(ota[32:]) == spec.loader_sha, "wrong loader")
    require(br23_ufw.ota_loaders(ota) == [("uart_user.bin", ota[32:])], "invalid loader directory")
    result = reference[:4096]+files["flash.bin"]["data"]+reference[END:]
    for a, b in ((0, 0x4000), (0x4004, 0x4020), (0x4024, START), (START+spec.slot, len(reference))):
        require(result[a:b] == reference[a:b], "change outside app and directory CRCs")
    lay = guard.layout(result, secret)
    require(lay["parsed"]["app"] == app.ljust(spec.slot, b"\xff"), "app or padding mismatch")
    if PRIVATE:  # Extra checks for the original private caller.
        br23_ufw.check(image, reference, secret)
        if spec == NRF:
            br23_ufw.check_loaded(image, reference, secret)
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    credentials(ap)
    prefix_options(ap)
    ap.add_argument("--image", type=Path, required=True)
    args = ap.parse_args()
    try:
        key = read_secret(args.key_fd)
        verify(args.stock.read_bytes(), args.app.read_bytes(), args.image.read_bytes(), key,
               theme=args.theme, allow_prefix_change=args.allow_prefix_change)
    except IMAGE_ERRORS as error:
        raise SystemExit(error) from None
    print("Verified NRF V0.27, L2 and all protected ranges.")
