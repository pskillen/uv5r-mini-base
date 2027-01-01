# SPDX-License-Identifier: MIT
"""Render the design comparison at display precision and nearest-neighbour 4x."""
from pathlib import Path
import struct
from PIL import Image, ImageDraw, ImageFont
from screens import paint, STATES, COLORS
from convert import rgb565, WIDTH

ROOT = Path(__file__).resolve().parents[1]
HALF = 8192*WIDTH//15880  # 16 accepted 512-byte blocks


def reference(theme, state, progress=HALF):
    pixels = paint(theme,state,progress).tobytes()
    words = [struct.pack("<H",rgb565(c)) for c in COLORS]
    return b"".join(words[v] for v in pixels)


def rgb(frame):
    def expand(v):
        r,g,b = v>>11,(v>>5)&63,v&31
        return (r<<3|r>>2, g<<2|g>>4, b<<3|b>>2)
    im = Image.new("RGB",(128,128))
    im.putdata([expand(v) for v, in struct.iter_unpack("<H",frame)])
    return im


def gallery():
    out=ROOT/"tmp/reports/art"
    out.mkdir(parents=True,exist_ok=True)
    sheet=Image.new("RGB",(2484,1852),"#192638")
    d=ImageDraw.Draw(sheet)
    font=ImageFont.load_default(size=24)
    for j,(theme,description) in enumerate((
        ("mm9pdy","01   Riverside    /    Selected     ·     Emulator"),
        ("crossing","02   Crossing"),
        ("banner","03   Banner"),
        ("plain","Default   /   Anonymous     ·     Emulator"))):
        d.text((25,12+460*j),description,font=font,fill="#5fdef4" if not j else "#cad6e7")
        states=STATES+("damaged","flash") if theme in ("mm9pdy","plain") else STATES
        for i,state in enumerate(states):
            name=f"{theme}-{state}"
            raw=reference(theme,state)
            if theme in ("mm9pdy","plain"):
                actual=(ROOT/f"build/{name}.rgb565").read_bytes()
                if actual!=raw:
                    raise ValueError("emulator capture differs from source")
                raw=actual
            im=rgb(raw)
            im.save(out/f"{name}.png")
            im.resize((512,512),Image.Resampling.NEAREST).save(out/f"{name}-4x.png")
            sheet.paste(im.resize((384,384),Image.Resampling.NEAREST),(25+410*i,52+460*j))
    sheet.save(out/"contact-sheet.png")


if __name__=="__main__":
    gallery()
