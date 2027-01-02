# SPDX-License-Identifier: MIT
"""Build the guide's program outside the checkout and observe actual scans."""
import os
from pathlib import Path
import subprocess
import tempfile

from PIL import Image

root = Path.cwd()
env = dict(os.environ, MAKEFLAGS="", MAKELEVEL="0", OWNER_TOOLS="")


def make(*args):
    result = subprocess.run(["make", "-s", *args], cwd=work, env=env, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    assert result.returncode == 0, result.stdout
    return result.stdout


with tempfile.TemporaryDirectory(dir="build") as directory:
    work = Path(directory) / "base"
    work.mkdir()
    for path in ("Makefile", "mk", "include", "src", "lib", "tools", "tests", "art", "demo"):
        (work / path).symlink_to(root / path)
    guide = (root / "docs/program.md").read_text().split("## Key events\n")[1]
    (work.parent / "dots.c").write_text(guide.split("```c\n")[1].split("```")[0])
    assert "input (requires: none)" in make("modules")
    options = ("PROGRAM=../dots.c", "MODULES=input")
    sizes = make("sizes", *options)
    flash, ram = next(line.split()[1:] for line in sizes.splitlines() if line.startswith("input "))
    assert int(flash) > 0 and int(ram) == 0, sizes

    (work / "keys.txt").write_text("""\
10 press UP
35 picture first
35 press SK2
60 release SK2
85 picture uncovered
85 release UP
110 press UP
135 picture fresh
""")
    make("preview", *options, "KEYS=keys.txt")
    for name, dots in (("first", 1), ("uncovered", 1), ("fresh", 2)):
        with Image.open(work / f"build/preview/{name}.png") as image:
            row = image.crop((0, 64, 128, 65)).tobytes()
            assert row == b"\xff" * (3 * dots) + bytes(3 * (128 - dots)), (name, row[:12])

    assert "input " not in make("sizes").split("RAM\n")[-1]
    assert (work / "build/app.bin").read_bytes() == (root / "build/app.bin").read_bytes()

print("PASS input catalogue, sizes, external guide program, UP under CENTRE and default demo")
