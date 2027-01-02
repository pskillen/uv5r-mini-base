# SPDX-License-Identifier: MIT
"""Make, check and send a UV-5R Mini NRF V0.27 update."""
import argparse
from pathlib import Path
import sys

import check
import loader
import pack
import sender
from layout import END, IMAGE_ERRORS, NRF, ROOT, START, digest, read_secret, require, sfc_cipher, stock


def save(image, name, path=None):
    # Keep the precise bytes of each run for resume. Never overwrite a file.
    if path is None:
        folder = ROOT / "build" / "cable"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{name}-{digest(image)[:12]}.ufw"
    if path.exists():
        require(path.read_bytes() == image, f"{path} already contains another file")
    else:
        with path.open("xb") as f:
            f.write(image)
    return path


def prepare(args):
    key = read_secret()
    source = args.stock.read_bytes()
    raw, parsed = stock(source, key, NRF)
    if args.command == "send":
        image = args.image.read_bytes()
        require(len(image) == 0x7f200, "unexpected size")
        # Decode only the fixed slot. verify() below checks the whole file
        # including the directory, its CRCs and everything around the slot.
        flash = raw[:4096] + image[512:512+END-4096]
        app = sfc_cipher(flash, 0x4000, key)[START:START+NRF.slot]
        packed = image[0x7b220:0x7b220+NRF.loader_len]
    else:
        app = parsed["app"] if args.command == "restore" else args.app.read_bytes()
        if args.command != "restore":
            # Refuse an unusable build before asking to download anything.
            require(0 < len(app) <= NRF.slot, "empty or oversize program")
            check.factory_prefix(app)
        packed = loader.build(args.sdk)
        image = pack.build(source, app, packed, key, NRF)

    # Only the exact stock program may omit the base's recovery prefix.
    restore = app == parsed["app"]
    if restore:
        require(args.command in ("restore", "send"), "use restore to send stock")
        require(check.verify_image(source, app, image, key, NRF) == raw, "stock restore differs")
        back = image
    else:
        require(any(check.PREFIX_SHA256.values()), "no recovery prefix has been tested on a radio")
        check.verify(source, app, image, key, NRF)
        back = pack.build(source, parsed["app"], packed, key, NRF)
        require(check.verify_image(source, parsed["app"], back, key, NRF) == raw, "stock restore differs")
    print("Checked NRF V0.27 stock and chip key, pinned L2 and program. Only the program and its")
    print("checksums may change. The payload stops at 0x7C000, before settings and Bluetooth identity.")
    if not args.dry_run:
        print("Stock restore:", save(back, "stock"))
        if not restore:
            path = args.image if args.command == "send" else save(image, "update", args.out)
            print("Program update:", path)
    return image, restore


def choose_port(requested):
    if requested:
        return requested
    from serial.tools.list_ports import comports
    ports = sorted(p.device for p in comports())
    require(len(ports) == 1, "Serial ports found: " + (", ".join(ports) or "none") +
            ". Connect one cable or specify --port PORT.")
    return ports[0]


def confirm(resume):
    print("""Check the original suffix, Hardware and Firmware. Only NRF V1.7 V0.27 works.
The cable cannot identify the radio. Never try other versions. This tool is untried on hardware.
Keep the stock file, this radio's backup and a programmer. Crash recovery is unproven.
Even a reinstall erases the program. Settings may be lost. A cut on the last page
can require opening the radio. Use a charged battery and keep power and cable on through restart.
Leave the radio end UNPLUGGED while opening the port. A driver pulse can key the transmitter.""")
    if resume:
        print("Only after a cut in the installer. Use the SAME file and rate. Leave the radio off.\n"
              "There may be no UPDATE screen. The tool will listen without pinging.")
    else:
        print("From off hold PTT-A and =, switch on, then release. Stop unless UPDATE is showing.\n"
              "Sending to the normal program can have unknown effects.")
    require(sys.stdin.isatty(), "confirmation needs a terminal")
    answer = input("Enter suffix, Hardware, Firmware and yes to proceed: ")
    require(answer.split() == ["NRF", "V1.7", "V0.27", "yes"], "not confirmed for this radio")


def send(args, image, restore):
    try:
        import serial
        path = choose_port(args.port)
    except ImportError:
        raise ValueError("Install pyserial to send: python3 -m pip install pyserial") from None
    print(f"Using {path} at {args.rate} baud to {'restore stock' if restore else 'install your program'}.")
    confirm(args.resume)
    session = sender.Session(image, args.rate, args.resume)
    port = serial.Serial()
    port.port, port.baudrate = path, session.baud
    port.timeout, port.write_timeout = 0.1, 5
    port.xonxoff = port.rtscts = port.dsrdtr = False
    port.dtr = port.rts = False
    try:
        port.open()
        print("Port open. Connect the radio now." + (" Switch on without keys." if args.resume else ""),
              flush=True)
        ok, message = sender.transfer(port, session)
    except (OSError, ValueError, KeyboardInterrupt) as exc:
        raise ValueError(f"Transfer stopped ({exc or 'interrupted'}). {session.stopped()}") from None
    finally:
        port.close()
    print(message)
    return 0 if ok else 2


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
            sub.add_argument("--rate", type=int, choices=(9600, 115200), default=9600)
    parser.set_defaults(resume=False)
    args = parser.parse_args(argv)
    try:
        image, restore = prepare(args)
        if args.dry_run:
            print("Dry run complete. No port opened.")
            return 0
        if args.command == "make":
            return 0
        return send(args, image, restore)
    except IMAGE_ERRORS + (OSError, EOFError, KeyboardInterrupt) as error:
        message = str(error)
        if message.startswith("unproven "):
            message = "Unproven recovery prefix. Rebuild with make THEME=mm9pdy using the pinned compiler."
        print("Stopped:", message or "cancelled", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
