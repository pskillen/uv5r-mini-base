# SPDX-License-Identifier: MIT
"""Build a checked, fixed-geometry palette atlas. The reusable default is anonymous."""
import argparse
from pathlib import Path
from screens import COLORS, STATES, paint

THEMES = {"plain": 63, "mm9pdy": 50}
HEIGHT = 36
WIDTH = 112


def rgb565(color):
    r,g,b = bytes.fromhex(color)
    return (r>>3)<<11 | (g>>2)<<5 | (b>>3)


def atlas(theme):
    y = THEMES[theme]
    first = paint(theme,"waiting").tobytes()
    data = bytearray(first)
    for state in STATES[1:]+("damaged","flash"):
        frame = paint(theme,state,0)
        raw = frame.tobytes()
        if raw[:128*y]!=first[:128*y] or raw[128*(y+HEIGHT):]!=first[128*(y+HEIGHT):]:
            raise ValueError("state changed pixels outside status strip")
        data.extend(frame.crop((0,y,128,y+HEIGHT)).tobytes())
    if len(data)!=128*(128+5*HEIGHT) or max(data)>=len(COLORS) or len(COLORS)>8:
        raise ValueError("invalid size or palette")
    return bytes(data)


def compress(src):
    """Choose the cheapest complete encoding from each pixel to the end.

    0..7 literal, 16..31 repeat left, 32..47 repeat above, 48..255
    length and high distance nibble, followed by low byte and optional
    extended length. Overlapping copies allow long runs.
    """
    size = len(src)
    cost = [0]*(size+1)
    tokens = [None]*size
    for i in reversed(range(size)):
        price, length, token = 1+cost[i+1], 1, bytes([src[i]])
        for distance,code in ((1,16),(128,32)):
            if i<distance:
                continue
            for n in range(1,min(16,size-i)+1):
                if src[i+n-1]!=src[i+n-1-distance]:
                    break
                if 1+cost[i+n]<price:
                    price, length, token = 1+cost[i+n], n, bytes([code+n-1])
        # Search monotonically for the longest available match. Any
        # prefix of that match has the same distance and is usable.
        low, high = 2, min(270,size-i)+1
        while high>low+1:
            n = (low+high)//2
            pos = src.rfind(src[i:i+n],max(0,i-4095),i+n-1)
            if pos<0:
                high=n
            else:
                low, distance = n, i-pos
        for first,last,extra in ((3,min(low,14),2),(15,low,3)):
            if last<first:
                continue
            suffix = min(cost[i+first:i+last+1])
            if extra+suffix<price:
                price = extra+suffix
                length = cost.index(suffix,i+first,i+last+1)-i
                token = bytes([(min(length,15)<<4) | distance>>8, distance&255])
                if extra==3:
                    token += bytes([length-15])
        cost[i], tokens[i] = price, (length, token)
    dst = bytearray()
    i = 0
    while i<size:
        n, token = tokens[i]
        dst.extend(token)
        i += n
    return dst


def lettering(theme):
    """Factor each monochrome text band into repeated column runs and stamps."""
    from itertools import groupby
    data=bytearray(atlas(theme))
    columns,stamps,layout=[],[],[]
    shared={}
    # Pack the static rows together and put all six text strips after
    # them. There is no need to compress a blank strip in the background.
    start=128*THEMES[theme]
    data=data[:start]+data[start+128*HEIGHT:16384]+data[start:start+128*HEIGHT]+data[16384:]
    for y in range(128-HEIGHT,len(data)//128,HEIGHT):
        def ink(row):
            return max(data[128*row:128*row+128])
        for color,band in groupby(range(y,y+HEIGHT),key=ink):
            rows=list(band)
            if not color:
                continue
            assert len(rows)<=14
            masks=[]
            for x in range(128):
                mask=0
                for i,row in enumerate(rows):
                    at=row*128+x
                    assert data[at] in (0,color)
                    mask|=bool(data[at])<<i
                    data[at]=0
                masks.append(mask)
            left=next(i for i,v in enumerate(masks) if v)
            pos=rows[0]*128+left
            # Encode the usual gap once per line. Additional space gets
            # a short skip. High colour bits are ignored by the palette.
            spans=[list(span) for _,span in groupby(masks[left:],key=bool)]
            spaces=[len(span) for span in spans[:-1] if not span[0]]
            gap=min(2,min(spaces)) if spaces else 0
            layout.extend((255,pos&255,pos>>8,color+8*gap))
            for i,pixels in enumerate(spans):
                if not pixels[0]:
                    if i+1<len(spans):
                        assert gap<=len(pixels)<16
                        if len(pixels)>gap:
                            layout.append(255-len(pixels)+gap)
                else:
                    # Split the solid progress track into identical tiles.
                    repeats=4 if len(pixels)==WIDTH and len(set(pixels))==1 else 1
                    pixels=pixels[:len(pixels)//repeats]
                    key=tuple(pixels)
                    if key not in shared:
                        shared[key]=len(stamps)
                        for mask,run in groupby(pixels):
                            count=len(list(run))
                            while count:
                                n=min(count,4)
                                word=mask|((n-1)<<14)
                                if word not in columns:
                                    columns.append(word)
                                stamps.append(columns.index(word))
                                count-=n
                        assert len(stamps)-shared[key]<=12
                        stamps[-1]|=128
                    layout.extend([shared[key]]*repeats)
    assert len(stamps)<240 and len(columns)<=128
    return data,columns,stamps,layout


def convert(theme):
    data,columns,stamps,layout=lettering(theme)
    packed = compress(data[:128*(128-HEIGHT)])
    colors = ",".join(hex(rgb565(c)) for c in COLORS)
    lines = ["/* SPDX-License-Identifier: MIT */",
             f"enum {{ TOP={THEMES[theme]}, HEIGHT={HEIGHT}, BAR_WIDTH={WIDTH} }};",
             "static const uint16_t palette[8]={"+colors+"};",
             "static const byte packed[]={"]
    lines += [",".join(map(str,packed[i:i+24]))+"," for i in range(0,len(packed),24)]
    lines.append("};")
    for name,values in (("columns",columns),("stamps",stamps),("layout",layout)):
        kind="uint16_t" if name=="columns" else "byte"
        lines.append("static const "+kind+" "+name+"[]={")
        lines.extend(",".join(map(str,values[i:i+20]))+"," for i in range(0,len(values),20))
        lines.append("};")
    return "\n".join(lines+[""])


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--theme", choices=THEMES, default="plain")
    args = parser.parse_args()
    args.output.write_text(convert(args.theme))
