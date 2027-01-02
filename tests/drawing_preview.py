# SPDX-License-Identifier: MIT
"""Run the program guide as an external program and check the timed panel."""
from hashlib import sha256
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
    guide = (root / "docs/program.md").read_text().split("## Drawing in steps\n")[1]
    (work.parent / "tokens.c").write_text(guide.split("```c\n")[1].split("```")[0])
    modules = make("modules")
    deps = {"draw": "none", "text": "draw", "font": "text", "sprites": "draw"}
    for name, dep in deps.items():
        assert f"{name} (requires: {dep})" in modules
        sizes = make("sizes", f"MODULES={name}").split("RAM\n")[-1]
        rows = {n: (int(f), int(r)) for n, f, r in map(str.split, sizes.splitlines())}
        selected = {name, dep, "draw"}
        for lib in deps:
            assert (lib in rows) == (lib in selected), sizes
            if lib in rows:
                assert rows[lib][0] > 0 and rows[lib][1] == 0, sizes

    (work / "keys.txt").write_text("""\
0 picture zero
10 press UP
40 picture one
40 release UP
65 press DOWN
95 picture back
95 release DOWN
120 press DOWN
150 picture wrap
""")
    make("preview", "PROGRAM=../tokens.c", "MODULES=input font sprites", "KEYS=keys.txt")
    # Hash RGB pixels, independent of PNG encoding. Check both directions and wrap.
    zero = "66f94b8a5109b8245c39a205a342d876f865495845d86652cdf8442ace75457f"
    for name, digest in {
        "zero": zero, "back": zero,
        "one": "ec04b52893f795b5a848a40956e9c559297f70447ee24a54e35743de543ed953",
        "wrap": "2c5cf79a3cbab7e38dc07502297a0ccb69abae12765112e8d5b61f542b6ca524",
    }.items():
        with Image.open(work / f"build/preview/{name}.png") as image:
            assert sha256(image.tobytes()).hexdigest() == digest, name

    make()
    assert (work / "build/app.bin").read_bytes() == (root / "build/app.bin").read_bytes()

print("PASS drawing catalogue, dependencies, sizes, guide counter 00/01/00/99 and default demo")
