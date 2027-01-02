# SPDX-License-Identifier: MIT
"""Read the fixed Mini flash layout and its two-file cable container."""
import struct

from chip import enc, jl_crc16 as crc, sfc_cipher


def require(ok, why):
    if not ok:
        raise ValueError(why)


def entry(data, at):
    require(len(data) == 32, "short directory entry")
    hc, dc, off, size, attr, _, idx, name = struct.unpack("<HHIIBBH16s", data)
    require(hc == crc(data[2:]), "directory header CRC")
    return dict(name=name.split(b"\0")[0].decode("ascii"), at=at, hcrc=hc,
                dcrc=dc, off=off, size=size, attr=attr, idx=idx)


def layout(raw, secret):
    """Validate both directories and both data CRCs before using any program."""
    require(len(raw) == 0x100000, "bad flash size")
    hdr = enc(raw[4096:4128])
    require(crc(hdr[2:]) == int.from_bytes(hdr[:2], "little"), "flash header CRC")
    files = [entry(enc(raw[i:i+32]), i) for i in range(0x1020, 0x10a0, 32)]
    require([f["name"] for f in files[:3]] == ["uboot.boot", "isd_config.ini", "app_dir_head"]
            and files[2]["off"] == 0x3000, "wrong file table")
    pos = files[2]["dcrc"]
    require(((pos * 16 + (pos >> 8) + 17) & 255) == 1, "wrong flash header position")
    plain = sfc_cipher(raw, 0x4000, secret)
    apps = [entry(plain[i:i+32], i) for i in range(0x4000, 0x40a0, 32)]
    head, app, vm, prct, bt = apps
    require([a["name"] for a in apps] == ["app_area_head", "app.bin", "VM", "PRCT", "BTIF"],
            "wrong program directory")
    start = 0x4000 + app["off"]
    end = start + app["size"]
    require(0x4000 < start < end <= len(raw) and end == 0x4000 + head["size"], "bad app bounds")
    require(crc(plain[start:end]) == app["dcrc"] and crc(plain[0x4020:end]) == head["dcrc"],
            "program or directory CRC")
    tone = entry(plain[end:end+32], end)
    require(tone["name"] == "tone" and end + tone["off"] + tone["size"] <= vm["off"] - 32
            and prct["off"] == 4096 and prct["off"] + prct["size"] == vm["off"]
            and vm["off"] + vm["size"] <= bt["off"] and bt["off"] + bt["size"] <= len(raw),
            "bad protected ranges")
    plaintext = []
    for item in (vm, bt):
        a, b = item["off"], item["off"] + item["size"]
        plain = plain[:a] + raw[a:b] + plain[b:]
        plaintext.append((item["name"], a, b))
    parsed = dict(files=files, apps=apps, app_at=start, app=plain[start:end], plain=plain,
                  plaintext=plaintext)
    return dict(parsed=parsed, head=head, app=app, app_at=start, app_end=end, rt_base=head["off"], vm=vm)


def pack(raw, end):
    """Recreate the inert stock container for comparison with its known hash."""
    flash, empty = bytes(raw[4096:end]), b"\xff"*512
    table = bytearray()
    for kind, index, off, data, name in ((0, 0, 512, flash, b"flash.bin"),
                                         (100, 1, 512+len(flash), empty, b"ota.bin")):
        table += enc(struct.pack("<HHH2xIII44x16s", kind, index, crc(data), off, len(data), len(data), name))
    header = struct.pack("<HIHHH2x48s", crc(table), 1024+len(flash), 2, 4, 512, b"AC695N")
    return (enc(struct.pack("<H", crc(header))+header)+table).ljust(512, b"\xff") + flash + empty


def entries(image):
    require(len(image) >= 512, "short UFW header")
    header = enc(image[:64])
    hc, tc, size, count = struct.unpack_from("<HHIH", header)
    require(size == len(image) and count == 2 and hc == crc(header[2:]), "UFW header CRC or size")
    require(tc == crc(image[64:224]), "UFW entry-list CRC")
    files = {}
    for at in (64, 144):
        row = enc(image[at:at+80])
        kind, _, dc, _, off, size = struct.unpack_from("<HHHHII", row)
        name = row[64:].split(b"\0")[0].decode("ascii")
        require(name not in files and off+size <= len(image), "duplicate or oversized entry")
        data = image[off:off+size]
        require(crc(data) == dc, f"{name} data CRC")
        files[name] = dict(type=kind, off=off, size=size, dcrc=dc, data=data)
    return files


def ota_loaders(ota):
    loader = entry(ota[:32], 0)
    require(loader["off"] == 32 and loader["size"] == len(ota)-32
            and loader["dcrc"] == crc(ota[32:]), "invalid loader directory")
    return [(loader["name"], ota[32:])]
