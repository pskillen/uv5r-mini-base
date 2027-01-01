# SPDX-License-Identifier: MIT
"""Original pixel lettering and 128-square recovery layouts. No font files needed."""
from PIL import Image, ImageDraw

COLORS = ("09121f", "f1f5fc", "5fdef4", "a3e6f4", "f5a670", "a286ff", "9aadc6", "2a506b")
BG, INK, CYAN, CITY, HOT, VIOLET, MUTED, LINE = range(8)
STATES = ("waiting", "receiving", "starting", "failed")
# Five-bit rows. I, apostrophe and space use narrower advances.
TYPE = {
    "+": (0,4,4,31,4,4,0), "-": (0,0,0,31,0,0,0),
    "A": (14,17,17,31,17,17,17), "B": (30,17,17,30,17,17,30),
    "C": (15,16,16,16,16,16,15), "D": (30,17,17,17,17,17,30),
    "E": (31,16,16,30,16,16,31), "F": (31,16,16,30,16,16,16),
    "G": (15,16,16,23,17,17,15), "H": (17,17,17,31,17,17,17),
    "I": (1,1,1,1,1,1,1), "L": (16,16,16,16,16,16,31),
    "M": (17,27,21,21,17,17,17), "N": (17,25,25,21,19,19,17),
    "O": (14,17,17,17,17,17,14), "P": (30,17,17,30,16,16,16),
    "R": (30,17,17,30,20,18,17), "S": (15,16,16,14,1,1,30),
    "T": (31,4,4,4,4,4,4), "U": (17,17,17,17,17,17,14),
    "V": (17,17,17,17,17,10,4), "W": (17,17,17,21,21,27,17),
    "Y": (17,17,10,4,4,4,4), "9": (14,17,17,15,1,1,14),
    " ": (0,)*7, "'": (1,1,0,0,0,0,0)
}


def label(d, word, y, color, scale=2, gap=2, x=None, bold=0):
    sizes = [1 if c in "I'" else 2 if c==" " else 5 for c in word]
    width = sum(sizes)*scale+(len(word)-1)*gap+bold
    if x is None:
        x = (129-width)//2
    assert 0 <= x <= 128-width, (word, width)
    for c,w in zip(word,sizes):
        if c=="W":
            # Leave two distinct valleys, even in the small switch-off warning.
            strokes = ((0x303,)*6+(0x333,)*3+(0x3ff,0x3cf,0x3cf,0x186,0x186)
                       if scale==2 else (0x33,0x33,0x33,0x33,0x2d,0x2d,0x12))
            for row,bits in enumerate(strokes):
                for j in range(w*scale+bold):
                    if bits & (1 << j):
                        d.point((x+j,y+row),color)
            x += w*scale+gap
            continue
        for row,bits in enumerate(TYPE[c]):
            for j in range(w):
                if bits & (1 << (w-1-j)):
                    a,b = x+j*scale,y+row*scale
                    d.rectangle((a,b,a+scale-1+bold,b+scale-1),color)
        if scale==2:
            # Join diagonal strokes across the original two-pixel steps.
            for row in range(6):
                for j in range(w-1):
                    a,b=(v>>(w-2-j)&3 for v in TYPE[c][row:row+2])
                    if (a,b) in ((1,2),(2,1)):
                        d.rectangle((x+j*2+1,y+row*2+1,x+j*2+2,y+row*2+2),color)
        x += w*scale+gap


def title(d,y,color=INK):
    # Precisely stepped shoulders and bowls, four-pixel strokes.
    for i in range(20):
        def span(x,w):
            d.line((x,y+i,x+w-1,y+i),color)
        edge = (4,2,1,1)[19-i] if i>=16 else 0
        if i<16:
            span(7,4); span(19,4)
        else:
            span(7+edge,16-2*edge)
        span(27,4)
        if i<12:
            inset=(4,2,1,0,0,0)[min(i,11-i)]
            if i<4 or i>=8: span(31,12-inset)
            else: span(39,4)
        e=(5,3,2,1,1,0,0,0,0,0)[min(i,19-i)]
        span(46,4)
        if i<4 or i>=16: span(50,13-e)
        else: span(59-e,4)
        slope=(19-i)//3
        span(65+slope,4); span(80-slope,4)
        if i<3 or 12<=i<16: span(68+slope,13-2*slope)
        if i<4: span(84,18)
        else: span(91,4)
        span(105,4)
        if i<4 or i>=16: span(109,12)
        if 8<=i<12: span(109,10)


def brand(d,y):
    x=19
    pts=[(0,7),(3,7),(6,0),(10,10),(13,0),(17,10),(20,4),(22,7),(25,7)]
    for shift in (0,1):
        d.line([(x+a+shift,y+b) for a,b in pts],CYAN)
    d.line((x,y+13,x+26,y+13),CYAN)
    # Wider nine-pixel callsign. Keep the counters open at native size.
    glyphs = {
        "M": (0xc3,0xe7,0xe7,0xff,0xdb,0xdb,0xc3,0xc3,0xc3),
        "9": (0x7e,0xff,0xc3,0xc3,0xff,0x7f,0x03,0xc3,0x7e),
        "P": (0xfe,0xff,0xc3,0xc3,0xff,0xfe,0xc0,0xc0,0xc0),
        "D": (0xfc,0xfe,0xc7,0xc3,0xc3,0xc3,0xc7,0xfe,0xfc),
        "Y": (0xc3,0xc3,0x66,0x66,0x3c,0x18,0x18,0x18,0x18)
    }
    for i,c in enumerate("MM9PDY"):
        for j,row in enumerate(glyphs[c]):
            for k in range(8):
                if row & (128>>k): d.point((x+33+10*i+k,y+2+j),INK)


def skyline(d,y):
    """Clyde Arc, Finnieston Crane, Armadillo. Coordinates in a 128 by 38 strip."""
    def line(points,c=CITY):
        d.line([(x,y+t) for x,t in points],c)
    def box(x,a,r,b,c=BG):
        d.rectangle((x,y+a,r,y+b),c)
    # The spectrum stays behind the silhouettes.
    peaks=[(0,27),(4,24),(6,27),(9,19),(11,26),(13,24),(17,27),(22,20),
           (25,22),(28,4),(30,23),(33,18),(35,26),(40,24),(42,14),(45,26),
           (49,21),(52,28),(55,24),(58,26),(62,15),(64,24),(67,20),(70,26),
           (78,25),(81,12),(83,26),(86,22),(89,24),(91,11),(94,22),(97,2),
           (99,18),(101,14),(105,24),(110,19),(113,27),(117,12),(119,26),
           (123,20),(125,25),(127,23)]
    for a,b in zip(peaks,peaks[1:]):
        line([a,b],VIOLET if a[0]>=78 else LINE)
    for x in (28,42,62):
        t=dict(peaks)[x]
        line([(x-1,t+6),(x,t),(x+1,t+6)],CYAN)
    box(96,0,98,1,HOT)
    # Arch and suspenders, over a slightly cambered deck.
    for x in range(6,56):
        t=13+round(18*((x-30.5)/24.5)**2)
        box(x,t,x,31)
        if x%5==0 and t<28: box(x,t,x,28,MUTED)
        box(x,t,x,t+1,CITY)
    line([(4,29),(19,28),(43,28),(57,29)])
    line([(5,31),(56,31)],MUTED)
    # Crane gantry, cable stays, cross-bracing, hoist and counterweight.
    box(68,10,75,31)
    line([(68,31),(69,11),(74,11),(75,31)])
    for t in (13,19,25):
        line([(69,t),(74,t+5),(69,t+5),(74,t)],MUTED)
    line([(49,8),(71,2),(81,8),(49,8),(49,10),(81,10)])
    line([(69,8),(71,2),(74,8)])
    for x in range(50,79,4): line([(x,8),(x+2,10),(x+4,8)])
    box(78,8,81,12,CYAN)
    box(67,11,75,12,CYAN)
    line([(54,11),(54,18),(53,19)])
    # Ribs of the concert hall.
    for x,t,r in ((100,18,117),(95,17,111),(90,19,104),(86,21,98),(82,23,92)):
        points=[(x,t),(x+5,t),(r-5,t+3),(r-2,26),(r,31)]
        d.polygon([(a,y+b) for a,b in points+[(x,31)]],BG)
        line(points)
    line([(82,23),(86,26),(88,31)])
    line([(0,32),(127,32)],CYAN)
    for x,t,w in ((3,35,14),(12,37,10),(25,35,10),(41,36,8),(57,35,17),
                  (66,37,13),(83,35,7),(95,36,21),(118,35,6)):
        line([(x,t),(x+w,t)],MUTED if t==35 else LINE)


def status(d,state,y,progress):
    if state=="waiting":
        label(d,"WAITING",y+1,CYAN)
        label(d,"FOR CABLE",y+20,INK)
    elif state=="receiving":
        label(d,"RECEIVING",y+2,CYAN)
        d.rectangle((8,y+23,119,y+30),LINE)
        if progress: d.rectangle((8,y+23,7+progress,y+30),HOT)
    elif state=="starting":
        label(d,"STARTING",y,CYAN,1,3,bold=1)
        label(d,"INSTALLER",y+10,INK)
        label(d,"DON'T SWITCH OFF",y+29,HOT,1,3,bold=1)
    elif state=="flash":
        label(d,"NO FLASH",y+1,HOT)
        label(d,"TRY AGAIN",y+20,INK)
    elif state=="damaged":
        label(d,"SETTINGS DAMAGED",y,HOT,1,2,bold=1)
        label(d,"TO RESET ON RETRY",y+13,INK,1,2,bold=1)
        label(d,"HOLD PTT-B+MENU",y+26,CYAN,1,2,bold=1)
    else:
        label(d,"FAILED",y+1,HOT)
        label(d,"TRY AGAIN",y+20,INK)


def paint(theme,state,progress=56):
    im=Image.new("P",(128,128),BG)
    im.putpalette(bytes.fromhex("".join(COLORS)))
    d=ImageDraw.Draw(im)
    if theme=="mm9pdy":
        brand(d,4)
        title(d,25)
        status(d,state,50,progress)
        skyline(d,90)
    elif theme=="plain":
        title(d,20)
        d.line((7,50,120,50),LINE)
        status(d,state,63,progress)
    elif theme=="crossing":
        skyline(d,2)
        title(d,48)
        status(d,state,74,progress)
        brand(d,113)
    elif theme=="banner":
        title(d,5)
        skyline(d,31)
        d.rectangle((0,73,127,91),HOT if state=="failed" else CYAN)
        top,bottom={"waiting":("WAITING","FOR CABLE"),"receiving":("RECEIVING",""),
                    "starting":("STARTING","INSTALLER"),"failed":("FAILED","TRY AGAIN")}[state]
        label(d,top,76,BG)
        if state=="starting": label(d,"DON'T SWITCH OFF",105,HOT,1,3,bold=1)
        if bottom: label(d,bottom,95,INK,1,3,bold=1)
        else:
            d.rectangle((8,97,119,103),LINE)
            if progress: d.rectangle((8,97,7+progress,103),HOT)
        brand(d,113)
    else:
        raise ValueError(theme)
    return im
