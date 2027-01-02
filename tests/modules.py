# SPDX-License-Identifier: MIT
"""Exercise the public build in its own tree, even under make -j test-public."""
import os
from pathlib import Path
import re
import subprocess
import tempfile

from display import ping
from model import boot, until
from radio import APP, ROOT

pair = "PROGRAM=tests/modules/main.c tests/modules/view/main.c"
both = "MODULES=left right"


def run(*args, error=None, status=0):
    result = subprocess.run(["make", "-s", *args], cwd=work, env=env, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if error:
        assert result.returncode and error in result.stdout, (args, result.stdout)
        assert not image.exists(), args
    else:
        assert result.returncode == status, (args, result.stdout)
    return result.stdout


def exercise(app):
    # Dirty both initialised and zero-filled storage before entering the program.
    for key in ("UP", "MENU"):
        h = boot(app)
        h.poke(0x6000, b"\xa5" * 258)
        until(h, lambda: h.gpio.level(0x17))
        assert tuple(h.lcd.frame[:2]) == (0x352c, 0x352b)
        h.keypad.down(key)
        ping(h)  # return from program, or call mini_update
    h = boot(app, chord=True)
    h.poke(0x6000, b"\xa5" * 258)
    ping(h)
    assert h.peek(0x6000, 258) == b"\xa5" * 258


with tempfile.TemporaryDirectory(dir=ROOT / "build") as directory:
    work = Path(directory) / "has space#and[brackets]"
    work.mkdir()
    image = work / "build/app.bin"
    env = dict(os.environ, MAKEFLAGS="", MAKELEVEL="0")
    for path in ("Makefile", "include", "src", "demo", "tools", "tests", "art"):
        (work / path).symlink_to(ROOT / path)
    (work / "mk").mkdir()
    (work / "mk/program.mk").symlink_to(ROOT / "mk/program.mk")
    (work / "mk/modules.mk").symlink_to(ROOT / "tests/modules/modules.mk")
    run()
    assert image.read_bytes() == APP
    os.utime(image, (1, 1))
    mtime = image.stat().st_mtime_ns
    for flag in ("-q", "--question", "-kt", "--touch", "-n"):
        run(flag, "all", status=int(flag in ("-q", "--question")))
        assert "Use build/app.bin" in run(flag, "build//app.bin", status=2)
        assert image.read_bytes() == APP, flag
        assert image.stat().st_mtime_ns == mtime, flag
    for target in ("build/synthetic.o", "build/board.o", "build/test-trial.bin"):
        run(target)
        assert image.read_bytes() == APP, target
    other = "mm9pdy" if env["THEME"] == "plain" else "plain"
    run("test-faults", "PI32V2_LLVM=/bad", error="Missing /bad/clang")
    run("-t", "all")
    assert not image.exists()
    for goals in (("build//app.bin",), ("all", "build/./app.bin"), (str(image),),
                  ("build//app.elf",), (str(image.with_suffix(".elf")),)):
        image.write_bytes(APP)
        run(*goals, "PROGRAM=tests/call.c", error=f"Use build/app{Path(goals[-1]).suffix}")
    run()
    run("test-prefix", f"THEME={other}", "COPY=false", error="build/app.bin")
    run()
    run("MODULES=absent", error="Unknown module: absent")
    assert "left (requires: colour) - Initialised pixel" in run("modules")

    run("PROGRAM=tests/call.c")
    call = image.read_bytes()
    assert call != APP
    run("./build/app.bin", "PROGRAM=tests/call.c")
    assert image.read_bytes() == call
    run("-i", "PROGRAM=tests/call.c tests/crash.c", error="Cannot build the app with -i")
    run("-i", "checks=", "test-public-cable", "PI32V2_LLVM=/bad", error="Cannot build the app with -i")
    run("LIB=tests", "PROGRAM=$(LIB)/call.c")
    assert image.read_bytes() == call

    (work / "a1.c").write_text("void program(void) {}")
    run("PROGRAM=a1.c", both)
    for name in ("a[1].c", "./-demo.c", "a(b).c", "a#b.c", "a:b.c"):
        (work / name).write_text("void program(void) {} int different = 1;")
        error = f"Unsupported source path: {name}"
        run(f"PROGRAM={name}", error=error)
        run("MODULES=left", f"left_sources={name}", error=error)

    external = work.parent / "main.c"
    header = work.parent / "value.h"
    external.write_text('#include "value.h"\nint value = VALUE; void program(void) {}\n')
    header.write_text("#define VALUE 1\n")
    # Keep testing an absolute source when the checkout has a supported spelling.
    single = f"PROGRAM={external}"
    if not re.fullmatch(r"[a-zA-Z0-9._+/-]+", str(external)):
        single = "PROGRAM=../main.c"
    run(single)
    minimal = image.read_bytes()
    run(single, both)
    assert len(image.read_bytes()) > len(minimal)
    run(single)
    assert image.read_bytes() == minimal
    assert "build/1.program.o" not in (work / "build/app.map").read_text()
    header.write_text("#define VALUE 2\n")
    run(single)
    assert image.read_bytes() != minimal

    output = run("sizes", pair, both)
    app = image.read_bytes()
    assert app[:0x3000] == APP[:0x3000]
    rows = {name: (int(f), int(r)) for name, f, r in
            map(str.split, output.split("RAM\n")[-1].splitlines())}
    assert rows["colour"] == (2, 0)
    assert rows["left"][1] == 2 and rows["right"][1] == 256
    assert rows["program"][0] > 0 and rows["program"][1] == 0
    assert rows["used"] == (len(app) - 0x3000, 258)
    assert rows["free"] == (0x77ac8 - len(app), 0x29d00 - 0x6000 - 258)
    parts = ("program", "colour", "left", "right", "helpers", "padding")
    for column in (0, 1):
        assert sum(rows[n][column] for n in parts) == rows["used"][column]
    run(pair, "MODULES=right left right", "LIB=tests/modules", "left_sources=$(LIB)/left.c")
    assert image.read_bytes() == app
    exercise(app)

    # Feed objcopy's output path a bad byte in the padded part of the prefix.
    (work / "bad.bin").write_bytes(app[:0x2fff] + bytes([app[0x2fff] ^ 1]) + app[0x3000:])
    (work / "copy.py").write_text('import shutil, sys\nshutil.copyfile("bad.bin", sys.argv[-1])\n')
    run(pair, both, "COPY=python3 copy.py", error="recovery prefix changed")
    run("-i", pair, both, "COPY=python3 copy.py", error="Cannot build the app with -i")
    run("PROGRAM=tests/full.c", error="reserved test section: .fill")
    for section in (".launch", ".program_text", ".program_names"):
        external.write_text(f'__attribute__((section("{section}"))) void program(void) {{}}\n')
        run(single, error="reserved recovery section")
    run("PROGRAM=tests/modules/colour.c", error="undefined symbol: program")
    run("PROGRAM=tests/call.c tests/crash.c", error="duplicate symbol: program")
    run("PROGRAM=missing.c", error="Missing program source: missing.c")
    run(pair, "MODULES=left", error="undefined symbol: right")
    run(both, "left_requires=missing", error="Unknown module: left missing")
    run(both, "colour_requires=left", error="Module cycle: left colour left")
    run(both, "right_sources=tests/modules/./left.c", error="belongs to both left and right")
    (work / "alias.c").symlink_to("tests/modules/left.c")
    run(both, "right_sources=alias.c", error="belongs to both left and right")
    run("test-prefix", pair, error="Tests require PROGRAM=demo/main.c")
    run("test-public", both, error="empty MODULES")
print("PASS multi-file programs, module selection, sizes, recovery and failed builds")
