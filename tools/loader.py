# SPDX-License-Identifier: MIT
"""Recreate the one pinned L2 from the AC695N 3.1.0 SDK. No vendor code here."""
import struct
import sys
from urllib.request import urlopen

from layout import END, NRF, ROOT, crc, digest, require

URL = ("https://raw.githubusercontent.com/USMI-Tech/ac695n_soundbox_sdk-sdk_3.1.0/"
       "8309c23c065247bf5d6a39710e6dd7f5abf89781/cpu/br23/tools/ota_all.bin")
CACHE = ROOT / "build" / "sdk" / "ota_all.bin"
BUNDLE_SHA = "ea3a77db4702cfa74210d7f31f5a19ab39c2adbc6987540e0821d7bf348ae712"
PACKED_SHA = "85fc6e40f30b846a12bf3553f4c4ce3b5747fc6b4b15aa7d62c7db618e3cb8e0"
RAW_SHA = "639bfed4b36273334bd3b9662429d94455447d2ed73d6d29b7d985cc75552b5d"
CHUNK = 4096

# Only the owner's two stubs, padded to four bytes. Rebuild from
# loader_patches/ with make test-public-cable to check them.
D20B_CODE = bytes.fromhex(
    "7c04e287091648e04000c6ff8cd40000caff04c00100c4ff70d600004f88ccff64b501008d8450edc000d0eca0106260911c8820"
    "811852164b20bfeaddde5016bfea71eb804f7860d8e9041081e81c0088f8088040600b2280e81ab04061012380e816107f8208e1"
    "208098f8dc416060d0eca813111c403f4a6722ac02ec61109016bfea1df2249d403e88f85a800b220923bfea7bec2054b91804e1"
    "000109e84f40d3eca89400e94b90ad84501691164a20bfea8afc5016bfea35eba041002b0918b4e0428930e1fc8f08fffc0f3800"
    "ad84501691164224bfea77fcc0ff55aaaa55012980e82c1040200a16b4e0001b50165220bfea69fc403051161205f2f81ffe00ea"
    "fbff00e140a009ffbfafedff09e8164044205620ad848716b4e0901435e470a65016a216bfea4ffcb4e0b0145016a216bfea6efd"
    "f720d42088e9ee41403e02995c04" "0000")


D23_CODE_D680 = bytes.fromhex(
    "750414160516c0ff04c001000060c1ff8cd400001160a2f90d02101c80e80a4000e1005101e1004132e1002fbfea46fd42e00001"
    "501641163504ffea3ffd" "0000")


def lz4_decode(src, ulen, dst):
    """Decode one LZ4 block, appending to dst (which holds the earlier chunks' output for linked matches)."""
    start, i, n = len(dst), 0, len(src)
    while i < n:
        tok = src[i]
        i += 1
        ll = tok >> 4
        if ll == 15:
            while True:
                b = src[i]
                i += 1
                ll += b
                if b != 255:
                    break
        dst += src[i:i + ll]
        i += ll
        if i >= n:
            break
        off = src[i] | src[i + 1] << 8
        i += 2
        ml = tok & 15
        if ml == 15:
            while True:
                b = src[i]
                i += 1
                ml += b
                if b != 255:
                    break
        ml += 4
        if off == 0 or off > len(dst):
            raise ValueError("LZ4: match offset %d out of range" % off)
        for _ in range(ml):
            dst.append(dst[-off])
    if len(dst) - start != ulen:
        raise ValueError("LZ4: block gives %d bytes, header says %d" % (len(dst) - start, ulen))
    return dst


def _lenbytes(n):
    out = bytearray()
    while n >= 255:
        out.append(255)
        n -= 255
    out.append(n)
    return out


def _mlen(buf, q, p, m, limit):
    """Longest m' in [m, limit] with buf[q:q+m'] == buf[p:p+m'], given the first m bytes already match."""
    step = 16
    while m < limit:
        n = min(step, limit - m)
        if buf[q + m:q + m + n] == buf[p + m:p + m + n]:
            m += n
            step = min(step * 2, 4096)
            continue
        while buf[q + m] == buf[p + m]:              # the difference is within these n bytes
            m += 1
        break
    return m


def lz4_encode(hist, block):
    """Greedy LZ4 block for `block`, with matches allowed into `hist` (the earlier output, at most 64 KiB back).
    Keeps the format's end rules: the last 5 bytes are literals and no match starts in the last 12.
    The search takes the nearest of the longest matches."""
    buf = bytes(hist[-0xFFFF:]) + bytes(block)
    base = len(buf) - len(block)
    end = len(buf)
    table = {}
    for p in range(max(0, base - 0xFFFF), base - 3):
        table.setdefault(buf[p:p + 4], []).append(p)
    out = bytearray()
    lit = base
    p = base
    mflimit = end - 12
    while p < mflimit:
        key = buf[p:p + 4]
        best, boff = 0, 0
        limit = end - 5 - p                           # the longest match the end rules allow from p
        for q in reversed(table.get(key, ())):
            if p - q > 0xFFFF:
                break
            if best >= 4 and buf[q + best] != buf[p + best]:
                continue                              # cannot be longer than best
            m = _mlen(buf, q, p, 4, limit)
            if m > best:
                best, boff = m, p - q
                if best >= limit:
                    break                             # nothing can be longer
        table.setdefault(key, []).append(p)
        if best < 4:
            p += 1
            continue
        ll, ml = p - lit, best - 4
        out.append((min(ll, 15) << 4) | min(ml, 15))
        if ll >= 15:
            out += _lenbytes(ll - 15)
        out += buf[lit:p]
        out += struct.pack("<H", boff)
        if ml >= 15:
            out += _lenbytes(ml - 15)
        for k in range(p + 1, min(p + best, end - 3)):
            table.setdefault(buf[k:k + 4], []).append(k)
        p += best
        lit = p
    ll = end - lit
    out.append(min(ll, 15) << 4)
    if ll >= 15:
        out += _lenbytes(ll - 15)
    out += buf[lit:end]
    return bytes(out)


# ---- JLFS bundle (ota_all.bin / ota.bin) ----

def bundle_entries(bundle):
    """The directory of a loader bundle: [dict(at, name, off, size, attr, res, idx, dcrc, data)]. Stops at the
    first entry whose header CRC fails or whose data CRC fails (the vendor bundles end with one such slot)."""
    out = []
    for at in range(0, min(len(bundle), 0x20 * 16), 0x20):
        e = bundle[at:at + 0x20]
        if len(e) < 0x20:
            break
        hcrc, dcrc, off, size, attr, res, idx = struct.unpack_from("<HHIIBBH", e)
        if crc(e[2:]) != hcrc:
            break
        data = bundle[off:off + size]
        if len(data) != size or crc(data) != dcrc:
            break
        out.append(dict(at=at, name=e[0x10:].split(b"\0")[0].decode("ascii", "replace"), off=off, size=size,
                        attr=attr, res=res, idx=idx, dcrc=dcrc, data=data))
    return out


def _jlfs_entry(dcrc, a, b, attr, res, idx, name):
    tail = struct.pack("<HIIBBH", dcrc, a, b, attr, res, idx) + name.encode().ljust(16, b"\0")
    return struct.pack("<H", crc(tail)) + tail


def unpack(packed):
    """Parse and check a packed loader. Returns dict(name, load, raw, chunks=[(clen, ulen, cdata)], attr, res, idx).
    Raises ValueError unless the inner header CRC, the chunk layout and the raw CRC all check."""
    packed = bytes(packed)
    if len(packed) < 0x28:
        raise ValueError("too short for a packed loader")
    h = packed[:0x20]
    hcrc, dcrc, raw_size, load, attr, res, idx = struct.unpack_from("<HHIIBBH", h)
    if crc(h[2:]) != hcrc:
        raise ValueError("inner header CRC fails")
    p, raw, chunks = 0x20, bytearray(), []
    while p < len(packed):
        if p + 8 > len(packed):
            raise ValueError("chunk header runs past the end at %#x" % p)
        clen, ulen = struct.unpack_from("<II", packed, p)
        if not 0 < clen <= len(packed) - p - 8 or not 0 < ulen <= CHUNK:
            raise ValueError("bad chunk at %#x (clen %#x, ulen %#x)" % (p, clen, ulen))
        cdata = packed[p + 8:p + 8 + clen]
        lz4_decode(cdata, ulen, raw)
        chunks.append((clen, ulen, cdata))
        p += 8 + clen
    if len(raw) != raw_size:
        raise ValueError("unpacks to %d bytes, header says %d" % (len(raw), raw_size))
    if any(u != CHUNK for _, u, _ in chunks[:-1]):
        raise ValueError("a chunk other than the last is not %#x bytes" % CHUNK)
    if crc(bytes(raw)) != dcrc:
        raise ValueError("raw CRC fails")
    return dict(name=h[0x10:].split(b"\0")[0].decode("ascii", "replace"), load=load, raw=bytes(raw), chunks=chunks,
                attr=attr, res=res, idx=idx)


def _pack(raw, load, attr, res, idx, name, keep=()):
    """Header + chunks for `raw`; the first len(keep) chunks reuse the given compressed bytes."""
    out = bytearray(_jlfs_entry(crc(raw), len(raw), load, attr, res, idx, name))
    for n, o in enumerate(range(0, len(raw), CHUNK)):
        cdata = keep[n] if n < len(keep) else lz4_encode(raw[:o], raw[o:o + CHUNK])
        out += struct.pack("<II", len(cdata), len(raw[o:o + CHUNK])) + cdata
    out = bytes(out)
    if unpack(out)["raw"] != raw:
        raise ValueError("packed loader does not unpack to the raw bytes")
    return out


def repack(raw, like):
    """Pack `raw` as the loader `like` (a packed loader) is packed: same header fields and chunk layout. Chunks before
    the first changed one keep their compressed bytes; the rest are compressed afresh. `raw` may be longer than the
    original (code appended after its end): the inner header's size and CRCs follow it. It may not be shorter."""
    raw = bytes(raw)
    old = unpack(like)
    if len(raw) < len(old["raw"]):
        raise ValueError("raw size %d is smaller than the original's %d: loaders only grow" %
                          (len(raw), len(old["raw"])))
    first = next((i for i in range(0, len(raw), CHUNK) if raw[i:i + CHUNK] != old["raw"][i:i + CHUNK]), len(raw))
    keep = [c for n, (_, _, c) in enumerate(old["chunks"]) if n * CHUNK < first]
    return _pack(raw, old["load"], old["attr"], old["res"], old["idx"], old["name"], keep)


def branch(at, target, opcode):
    # PI32v2 long call or jump, in halfwords from the next instruction.
    delta = ((target - at - 4) // 2) & 0x3fffff
    return struct.pack("<HH", opcode | (delta >> 16), delta & 0xffff)


def patch(raw):
    require(len(raw) == 0xd528-0x9000 and digest(raw) == RAW_SHA, "wrong SDK loader code")
    out = bytearray(raw)
    for address, replacement in (
        (0xcb74, bytes(4)),                         # suppress the Bluetooth identity write
        (0xa074, struct.pack("<I", 0xd6c0)),        # extend the execution window
        (0xa4be, branch(0xa4be, 0xd528, 0xea80)),  # check layout before erasing
        (0xc43c, branch(0xc43c, 0xd680, 0xea80)),  # directory last
        (0xbb52, branch(0xbb52, 0xbc58, 0xeac0)),  # rewrite even with a matching directory
    ):
        off = address - 0x9000
        out[off:off+4] = replacement
    vm, prct, bt = NRF.protected
    record = struct.pack("<IIHHHH", vm[1], vm[2], vm[3], prct[3], bt[3], END >> 12)
    return bytes(out) + D20B_CODE + record + D23_CODE_D680


def bundle(sdk):
    path = sdk or CACHE
    download = sdk is None and not path.exists()
    if download:
        print("JieLi AC695N SDK 3.1.0 loader bundle (217882 bytes). Third-party copy, no licence stated.")
        print(URL)
        require(sys.stdin.isatty() and input("Download and cache it? Type yes to agree: ").strip() == "yes",
                "download cancelled. Use --sdk FILE for a local copy.")
        with urlopen(URL, timeout=30) as response:
            data = response.read(217883)
    else:
        data = path.read_bytes()
    require(digest(data) == BUNDLE_SHA, f"wrong SDK bundle SHA-256. Check {path} or use --sdk FILE.")
    if download:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as f:
            f.write(data)
    return data


def build(sdk=None):
    packed = next((e["data"] for e in bundle_entries(bundle(sdk)) if e["name"] == "uart_user.bin"), None)
    require(packed is not None and digest(packed) == PACKED_SHA, "wrong SDK UART loader")
    original = unpack(packed)
    require(original["load"] == 0x9000, "wrong SDK load address")
    result = repack(patch(original["raw"]), packed)
    require(len(result) == NRF.loader_len and digest(result) == NRF.loader_sha, "expected packed L2")
    return result
