# SPDX-License-Identifier: MIT
"""BR23 flash and header encoding. The same operations decode stored bytes."""
import binascii
import functools

# The one copy of the chip key. Every known UV-5R Mini uses this value. If yours
# differs, the tools say "not for this radio": change it here and nowhere else.
CHIP_KEY = 0xb50f

ENC_HEADER_KEY = 0xFFFF
SFC_BLOCK = 32
_CACHED = 0x100                         # keystreams up to this long are memoised (headers, entries, SFC blocks)


def jl_crc16(data, crc=0x0000):
    return binascii.crc_hqx(bytes(data), crc)       # the same CRC (CCITT, poly 0x1021, caller's init), in C


def _stream(key, size):
    """(the `size`-byte ENC keystream from `key` as a little-endian int, the key after it)."""
    out = bytearray(size)
    for i in range(size):
        out[i] = key & 0xFF
        key = ((key << 1) ^ (0x1021 if key & 0x8000 else 0)) & 0xFFFF
    return int.from_bytes(out, "little"), key


_short_stream = functools.lru_cache(maxsize=1 << 17)(_stream)     # 65536 SFC block seeds and the few header sizes


def jl_enc_cipher(buf, off, size, key=ENC_HEADER_KEY):
    """Apply ENC in place to buf[off:off+size] (a bytearray). Returns the final key."""
    if size <= 0:
        return key
    ks, key = (_short_stream if size <= _CACHED else _stream)(key, size)
    buf[off:off + size] = (int.from_bytes(buf[off:off + size], "little") ^ ks).to_bytes(size, "little")
    return key


def enc(data, key=ENC_HEADER_KEY):
    """ENC over a bytes object; returns new bytes."""
    out = bytearray(data)
    jl_enc_cipher(out, 0, len(out), key)
    return bytes(out)


def sfc_cipher(flash, base, chipkey, start=None):
    """Return a copy of `flash` with everything from `start` (default `base`) SFC-(de)scrambled. Xor-symmetric."""
    out = bytearray(flash)
    o = base if start is None else start
    while o < len(out):
        n = min(SFC_BLOCK, len(out) - o)
        jl_enc_cipher(out, o, n, (chipkey ^ (((o - base) >> 2) & 0xFFFF)) & 0xFFFF)
        o += n
    return bytes(out)
