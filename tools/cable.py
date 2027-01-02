# SPDX-License-Identifier: MIT
"""Make, check and send a UV-5R Mini NRF V0.27 update."""
import argparse
from pathlib import Path
import shlex
import sys

import check
import loader
import pack
import sender
from layout import END, IMAGE_ERRORS, NRF, ROOT, START, digest, read_secret, require, sfc_cipher, stock


def save(image, name, path=None):
    # Keep the precise bytes of each run for resume. Never overwrite a file.
    if path is None:
        path = ROOT / "build" / "cable" / f"{name}-{digest(image)[:12]}.ufw"
        path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        require(path.read_bytes() == image, f"{path} already contains another file")
    else:
        with path.open("xb") as f:
            f.write(image)
    return path


def run(args):
    key = read_secret()
    source = args.stock.read_bytes()
    raw, parsed = stock(source, key, NRF)
    image = args.image.read_bytes() if args.image else None
    if image is not None:
        require(len(image) == 0x7f200, "unexpected size")
        # Decode only the fixed slot. The independent check below covers the whole file.
        flash = raw[:4096] + image[512:512+END-4096]
        app = sfc_cipher(flash, 0x4000, key)[START:START+NRF.slot]
    else:
        app = parsed["app"] if args.command == "restore" else args.app.read_bytes()

    restore = app == parsed["app"]
    if restore:
        require(args.command in ("restore", "send"), "use restore to send stock")
    else:
        require(0 < len(app) <= NRF.slot, "empty or oversize program")
        require(any(check.PREFIX_SHA256.values()), "no recovery prefix has been tested on a radio")
        check.factory_prefix(app)
    packed = image[0x7b220:0x7b220+NRF.loader_len] if args.image else loader.build(args.sdk)
    if not restore:
        image = image or pack.build(source, app, packed, key, NRF)
        check.verify_against(raw, app, image, key, NRF)
    # Only an exact return can omit the prefix. Reuse the checked stock payload.
    back = image if restore and image else pack.container(raw[4096:END], packed)
    require(check.verify_against(raw, parsed["app"], back, key, NRF) == raw, "stock restore differs")
    if args.dry_run:
        print("Checked stock, program, L2 and protected bytes. No port opened.")
        return
    saved = save(back, "stock")
    if restore:
        return send(args, back, args.image or saved, True)
    print("Stock return:", saved)
    saved = args.image or save(image, "update", args.out)
    if args.command == "make":
        print("Program update:", saved)
        return
    return send(args, image, saved, False)


def choose_port(requested):
    if requested:
        return requested
    from serial.tools.list_ports import comports
    ports = sorted(p.device for p in comports())
    require(len(ports) == 1, "Serial ports found: " + (", ".join(ports) or "none") +
            ". Connect one cable or specify --port PORT.")
    return ports[0]


def send(args, image, saved, restore):
    try:
        import serial
        path = choose_port(args.port)
    except ImportError:
        raise ValueError("Install pyserial to send: python3 -m pip install pyserial") from None
    require(sys.stdin.isatty(), "confirmation needs a terminal")
    identity = f"{'Stock' if restore else 'Program'} {saved} (SHA-256 {digest(image)[:12]})"
    print("Use a charged battery. Keep power and cable connected through restart. Settings may be lost.")
    print("A cut on the last page may need a programmer and your backup.")
    print("Leave the radio unplugged until the port opens. A pulse can key the transmitter.")
    print("Check the original UV-5R Mini suffix NRF, hardware V1.7, firmware V0.27. The cable cannot identify it.")
    print(f"Port {path} at {sender.RECEIVER} then {sender.INSTALLER} baud.\n{identity}")
    if args.resume:
        print("Only resume a cut installer with the same file and digest. Radio OFF. UPDATE may be blank.")
    else:
        print("Hold PTT-A and = while switching on, then release. UPDATE must be showing.")
    require(input("Type yes to continue: ").strip() == "yes", "not confirmed")
    session = sender.Session(image, resume=args.resume)
    port = serial.Serial()
    port.port, port.baudrate = path, session.baud
    port.timeout, port.write_timeout = 0.1, 5
    port.xonxoff = port.rtscts = port.dsrdtr = False
    port.dtr = port.rts = False
    message = ""
    try:
        port.open()
        print("Port open. Connect the radio now." + (" Switch on without keys." if args.resume else ""),
              flush=True)
        ok, message = sender.transfer(port, session)
        status = 0 if ok else 2
    except (OSError, ValueError, KeyboardInterrupt) as exc:
        status = 1
        message = f"Transfer stopped ({str(exc) or 'interrupted'}). {session.stopped()}"
    finally:
        try:
            port.close()
        except (OSError, ValueError, KeyboardInterrupt) as exc:
            status = 1
            message += f" Port close failed ({str(exc) or 'interrupted'})."
    print(message)
    if session.phase == "ping":
        return status
    if session.result is None or (session.result in (0x86, 0x87, 0x88) and session.phase != "receiver"):
        print(f"If the installer restarts, resume only this file: {identity}")
        print(shlex.join(["python3", "tools/cable.py", "send", str(saved), "--stock", str(args.stock),
                          "--resume", "--port", path]))
    return status


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (("install", "make and send a program"), ("make", "save checked files only"),
                            ("send", "check and send a saved file"), ("restore", "return to stock")):
        sub = commands.add_parser(name, help=help_text)
        sub.add_argument("--stock", type=Path, required=True, help="original NRF V0.27 stock file")
        sub.add_argument("--dry-run", action="store_true", help="check files without opening a port or saving updates")
        if name in ("install", "make"):
            sub.add_argument("app", type=Path)
            sub.add_argument("--out", type=Path, help="save the update here (default under build/cable)")
        if name == "send":
            sub.add_argument("image", type=Path)
            sub.add_argument("--resume", action="store_true", help="listen for a restarted installer")
        else:
            sub.add_argument("--sdk", type=Path, help="local SDK ota_all.bin instead of a download")
        if name != "make":
            sub.add_argument("--port", help="serial port (automatic if only one)")
    parser.set_defaults(resume=False, image=None)
    try:
        return run(parser.parse_args(argv)) or 0
    except IMAGE_ERRORS + (OSError, EOFError, KeyboardInterrupt) as error:
        message = str(error)
        if message.startswith("unproven "):
            message = "Unproven recovery prefix. Rebuild with make THEME=mm9pdy using the pinned compiler."
        print("Stopped:", message or "cancelled", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
