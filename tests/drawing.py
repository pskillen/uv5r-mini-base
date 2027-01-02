# SPDX-License-Identifier: MIT
"""Send guarded canvases to the host binary and check against Python pixels."""
from array import array
from ast import literal_eval
from functools import cache
from hashlib import sha256
from pathlib import Path
import os
import random
import struct
import subprocess
import tempfile

rng = random.Random(707)
low, high = -2**31, 2**31 - 1
screen = (0, 0, 128, 128)
art = {}
for line in Path("lib/font/font.c").read_text().splitlines():
    if line.startswith("    GLYPH("):
        ch, *rows = literal_eval(line.strip()[5:-1])
        assert len(rows) == 7 and all(len(row) == len(rows[0]) and set(row) <= set(".#") for row in rows)
        art[ch] = rows
assert set(art) == {chr(i).upper() for i in range(32, 127)}
assert sha256(repr(sorted(art.items())).encode()).hexdigest() == "ad8729df617c74c423c04133c02eb3eb7c54282e7c0a23e48e9f2f3a609492c4"
for pair in ("0O", "1I", "5S", "8B", "2Z"):
    assert art[pair[0]] != art[pair[1]], pair


@cache
def ink(rows, scale):
    points = {(x, y) for y, row in enumerate(rows) for x, bit in enumerate(row) if bit == "#"}
    if scale == 1:
        return points
    out = set()
    for y in range(len(rows)):
        for x in range(len(rows[0])):
            p = (x, y) in points
            a, b = (x, y-1) in points, (x+1, y) in points
            c, d = (x-1, y) in points, (x, y+1) in points
            q = [a if c == a and c != d and a != b else p,
                 b if a == b and a != c and b != d else p,
                 c if d == c and d != b and c != a else p,
                 d if b == d and b != a and d != c else p]
            for k, value in enumerate(q):
                i, j = k % 2, k // 2
                if value and (p or (x+2*i-1, y+2*j-1) not in points):
                    out.add((2*x+i, 2*y+j))
    return out


def text(x, y, s, scale):
    glyphs = [art.get(chr(ch).upper() if ch < 128 else "?", art["?"]) for ch in s]
    width = max(0, sum(len(g[0])+1 for g in glyphs)-1) * scale if scale in (1, 2) else 0
    return 5, (x, y, width, 7*scale), scale, s


def reference(bounds, ops):
    x, y, w, h = bounds
    left, top, right, bottom = x, y, x+w, y+h
    pixels = array("H", [0xa55a]) * (w*h)
    for op, (u, v, a, b), arg, data in ops:
        l, t, r, end = max(left, u), max(top, v), min(right, u+a), min(bottom, v+b)
        if op == 0:
            left, top, right, bottom = l, t, r, end
            continue
        if r <= l or end <= t:
            continue
        if op in (5, 6):
            if op == 6:
                letters = [[f"{n:032b}".replace("0", ".").replace("1", "#")
                            for n, in struct.iter_unpack(">I", data[1:])]]
            else:
                letters = [art.get(chr(ch).upper() if ch < 128 else "?", art["?"]) for ch in data]
            for rows in letters:
                for i, j in ink(tuple(rows), arg):
                    if l <= u+i < r and t <= v+j < end:
                        pixels[(v+j-y)*w + u+i-x] = 0x4444
                u += (len(rows[0])+1)*arg
            continue
        if op in (3, 4):
            bits = 1 if op == 3 else 4
            stride = (a*bits+7)//8
            if len(data) < stride*b:
                continue
        for py in range(t, end):
            for px in range(l, r):
                i, j = px-u, py-v
                at = (py-y)*w + px-x
                if op == 1:
                    pixels[at] = arg
                elif op == 2:
                    if min(i, j, a-1-i, b-1-j) < arg:
                        pixels[at] = 0x1111
                else:
                    offset = i*bits
                    val = data[j*stride + offset//8] >> (8-bits-offset%8) & ((1 << bits)-1)
                    if val:
                        pixels[at] = 0x2222 if op == 3 else 0x3000+val
    return pixels


def operation(op, rect, arg=0, data=b""):
    return op, rect, arg, data


cases = []


def case(bounds, ops, expected=None):
    if expected is None:
        expected = reference(bounds, ops)
    cases.append((bounds, ops, expected))


def scenes():
    for scale in (1, 2):
        for code in range(1, 256):
            case((42, 52, 16, 14), [text(42, 52, bytes([code]), scale)])
        for value in (b"", b"I  MIX W ", b"?\xff", b"aZ42, ()+=%_", b" "):
            case((0, 0, 128, 16), [text(0, 0, value, scale)])
        case(screen, [(6, (33, 39, 32*scale, 11*scale), scale, bytes([32])+rng.randbytes(44))])
    for scale in (0, 3):
        case(screen, [text(1, 1, b"ABC", scale)])
    for x in (low, -8, -1, 0, 1, 119, 127, 128, high):
        for y in (low, -6, -1, 0, 1, 121, 127, 128, high):
            r = (x, y, 9, 7)
            for op in [(1, r, 1, b""), (2, r, 2, b""), (3, r, 0, rng.randbytes(14)),
                       (4, r, 0, rng.randbytes(35)), text(x, y, b"Q", 1), text(x, y, b"M", 2)]:
                case(screen, [op])
    full = operation(1, screen, 42)
    for r in [(1, 2, high, high), (low+10, -5, high, high), (-5, -8, high, high),
              (high, high, high, high), (0, 0, low, low), (7, 7, 0, 1), (4, 1, 1, -1),
              (1, 2, 9, 7), (low, low, high, high)]:
        for op, value in [(1, 7), (2, high), (2, 1), (2, low), (3, 0), (4, 0)]:
            case(screen, [operation(op, r, value, bytes([255])*13)])
        case(screen, [operation(0, r), full])
        case(r, [full], array("H", [0xa55a])*8)
    case(screen, [operation(0, (2, 2, 2, 2)), operation(0, (4, 4, 5, 5)), full])
    for _ in range(60):
        ops = []
        for n in range(40):
            x, y = rng.randint(-30, 132), rng.randint(-25, 132)
            w, h = rng.randint(1, 70), rng.randint(1, 53)
            op = rng.randint(1, 5)
            if op == 5:
                ops.append(text(x, y, bytes(rng.choices(range(1, 256), k=8)), rng.randint(1, 2)))
            else:
                pitch = {3: (w+7)//8, 4: (w+1)//2}.get(op, 0)
                ops.append(operation(op, (x, y, w, h), rng.randrange(1, 10), rng.randbytes(h*pitch)))
            if n in (16, 30):
                ops.append(operation(0, (x//2, y//2, 80, 90)))
        whole = reference(screen, ops)
        case(screen, ops, whole)
        for y in range(0, 128, 8):
            case((0, y, 128, 8), ops, whole[y*128:(y+8)*128])
        case((43, 55, 37, 19), ops)


def check(binary):
    stream = bytearray(struct.pack("=i", len(cases)))
    for bounds, ops, expected in cases:
        stream.extend(struct.pack("=6i", *bounds, len(expected), len(ops)))
        for op, r, arg, data in ops:
            stream.extend(struct.pack("=7i", op, *r, arg, len(data)))
            stream.extend(data)
    env = dict(os.environ, ASAN_OPTIONS=os.getenv("ASAN_OPTIONS", "") + ":detect_leaks=0")
    output = subprocess.run([binary], input=stream, stdout=subprocess.PIPE, env=env, check=True).stdout
    at = 0
    for bounds, ops, expected in cases:
        end = at + 2*len(expected)
        if output[at:end] != expected.tobytes():
            actual = array("H", output[at:end])
            bad = next(i for i, v in enumerate(expected) if actual[i] != v)
            raise AssertionError((bounds, bad, actual[bad], expected[bad], str(ops)[:100]))
        at = end
    assert at == len(output)


with tempfile.TemporaryDirectory(dir="build") as directory:
    binary = Path(directory) / "draw"
    flags = ["cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-Iinclude"]
    checks = ["-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-no-pie"]
    probe = subprocess.run(flags + checks + ["-x", "c", "-", "-o", binary],
                           input=b"int main(void) { return 0; }", capture_output=True)
    if probe.returncode:
        checks = []
    sources = [f"lib/{name}/{name}.c" for name in ("draw", "font", "text", "sprites")]
    subprocess.run(flags + checks + sources + ["tests/drawing.c", "-o", binary], check=True)
    scenes()
    check(binary)
    print(f"PASS drawing {len(cases)} guarded canvases, Poster, wide glyph, 100 redraw traces",
          checks[0] if checks else "(no sanitizers)")
