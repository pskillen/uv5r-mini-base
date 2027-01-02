# SPDX-License-Identifier: MIT
"""Run the public preview command in an isolated checkout under build/."""
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import tempfile

from PIL import Image

ROOT = Path.cwd()
env = dict(os.environ, MAKEFLAGS="", MAKELEVEL="0", OWNER_TOOLS="")


def run(*args, error=None):
    result = subprocess.run(["make", "-s", "preview", *args], cwd=work, env=env,
                            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if error:
        assert result.returncode and error in result.stdout, (args, result.stdout)
        assert not list(out.glob("*.png")), (args, list(out.iterdir()))
    else:
        assert result.returncode == 0, (args, result.stdout)
    return result.stdout


def picture(name):
    with Image.open(out / f"{name}.png") as small, Image.open(out / f"{name}-4x.png") as big:
        assert small.format == big.format == "PNG" and small.size == (128, 128)
        assert big.size == (512, 512)
        assert big.tobytes() == small.resize(big.size, Image.Resampling.NEAREST).tobytes()
        return small.copy()


def word(image, x, y):
    r, g, b = image.getpixel((x, y))
    return (r >> 3) << 11 | (g >> 2) << 5 | (b >> 3)


with tempfile.TemporaryDirectory(dir="build") as directory:
    work = Path(directory)
    for item in ("Makefile", "include", "src", "demo", "tools", "tests", "art"):
        (work / item).symlink_to(ROOT / item)
    (work / "mk").mkdir()
    (work / "mk/program.mk").symlink_to(ROOT / "mk/program.mk")
    (work / "mk/modules.mk").symlink_to(ROOT / "tests/modules/modules.mk")
    app = work / "build/app.bin"
    out = work / "build/preview"
    keys = work / "keys.txt"
    assert "build/preview/screen.png" in run()
    assert app.read_bytes() == (ROOT / "build/app.bin").read_bytes()
    # RGB bytes from the timed emulator frame 4,800,000 steps after PB7 rose.
    assert sha256(picture("screen").tobytes()).hexdigest() == (
        "03967c1b7e69a37dd4a891515dc7ac58ec6a9593ad77af6f7b38dc71cefb8711")

    run("PROGRAM=missing.c", error="Missing program source")
    assert not app.exists()
    # No image to boot. Every bad line must be diagnosed before reading it.
    header = "# preflight\n1 picture a\n1 press UP\n"
    for bad, reason in (
        ("1 press BAD", "unknown key"), ("1 push UP", "unknown action"),
        ("0 picture early", "backwards"), ("1 release DOWN", "not down"),
        ("1 press UP", "already down"), ("1 picture a", "repeated picture"),
        ("1 picture a-4x", "repeated picture"), ("1 picture ../a", "invalid picture"),
        ("1 picture é", "invalid picture"), ("-1 press UP", "milliseconds"),
        ("1 picture", "expected"), ("1 press UP extra", "expected"),
    ):
        keys.write_text(header + bad + "\n")
        result = subprocess.run(["python3", "tools/preview.py", "keys.txt"], cwd=work,
                                env=env, text=True, capture_output=True)
        assert result.returncode and "line 4:" in result.stderr and reason in result.stderr, (
            bad, result.stderr)
    keys.write_text("1 press UP\n")
    run("KEYS=keys.txt", error="line 2: end of file without a picture")

    keys.write_text("""# Two matrix keys, both PTT inputs and a literal hash
0 picture start

0 press UP  # hold through the next picture
4 picture one
4 press DOWN
8 picture both
8 release UP
8 press PTT-A
8 press PTT-B
8 press #
12 picture mixed
12 release PTT-A
12 release DOWN
12 release #
16 picture PTT_B
16 release PTT-B
20 picture end-1
""")
    program = ("PROGRAM=tests/preview_keys.c", "MODULES=left right", "KEYS=keys.txt")
    run(*program)
    for name, mask in (("start", 0), ("one", 64), ("both", 96), ("mixed", 0x300120),
                       ("PTT_B", 0x200000), ("end-1", 0)):
        image = picture(name)
        assert (word(image, 0, 0), word(image, 1, 0)) == (0x352c, 0x352b)
        # The panel reset and clear take 315 ms with timed SPI1, 287 ms without.
        assert word(image, 2, 0) >= 300
        assert word(image, 0, 1) | word(image, 1, 1) << 16 == mask, name
    files = {p.name: p.read_bytes() for p in out.glob("*.png")}
    assert len(files) == 12
    assert files["start.png"] == files["end-1.png"]
    run(*program)
    assert files == {p.name: p.read_bytes() for p in out.glob("*.png")}

    keys.write_text("0 picture first\n20 picture last\n")
    for fixture, reason in (("crash", "crashed"), ("call", "entered recovery"),
                            ("preview_off", "switched off"), ("preview_dark", "within 2 s")):
        (out / "stale.png").touch()
        run(f"PROGRAM=tests/{fixture}.c", "KEYS=keys.txt", error=reason)

print("PASS preview demo, timed keys, PNG pairs, repeatability, input errors and failed runs")
