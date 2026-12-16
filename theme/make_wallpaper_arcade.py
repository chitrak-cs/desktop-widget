#!/usr/bin/env python3
"""Dark retro / brutalist "coder x gamer" wallpaper, drawn pixel-exact.

    python3 make_wallpaper_arcade.py [OUT.png] [--size 1920x1080] [--center 1100]

--center is the x position of the artwork: put it in the empty space between your
widgets and desktop icons. Draw at your screen's exact size so the pixel art stays crisp.
"""
import argparse
import os

from PIL import Image, ImageChops, ImageDraw, ImageFilter

BG, GRID, GRID_MAJOR = (11, 11, 13), (21, 21, 25), (30, 30, 36)
BONE, INK, ORANGE = (237, 232, 220), (14, 14, 16), (255, 79, 31)
YELLOW, CYAN, GREY, DIM, RED = (255, 214, 10), (64, 224, 208), (120, 120, 128), (64, 64, 72), (255, 59, 59)

FONT = {  # 5x7 pixel glyphs
    "A": "01110 10001 10001 11111 10001 10001 10001", "B": "11110 10001 10001 11110 10001 10001 11110",
    "C": "01110 10001 10000 10000 10000 10001 01110", "D": "11100 10010 10001 10001 10001 10010 11100",
    "E": "11111 10000 10000 11110 10000 10000 11111", "F": "11111 10000 10000 11110 10000 10000 10000",
    "G": "01110 10001 10000 10111 10001 10001 01111", "H": "10001 10001 10001 11111 10001 10001 10001",
    "I": "01110 00100 00100 00100 00100 00100 01110", "J": "00111 00010 00010 00010 00010 10010 01100",
    "K": "10001 10010 10100 11000 10100 10010 10001", "L": "10000 10000 10000 10000 10000 10000 11111",
    "M": "10001 11011 10101 10101 10001 10001 10001", "N": "10001 10001 11001 10101 10011 10001 10001",
    "O": "01110 10001 10001 10001 10001 10001 01110", "P": "11110 10001 10001 11110 10000 10000 10000",
    "Q": "01110 10001 10001 10001 10101 10010 01101", "R": "11110 10001 10001 11110 10100 10010 10001",
    "S": "01111 10000 10000 01110 00001 00001 11110", "T": "11111 00100 00100 00100 00100 00100 00100",
    "U": "10001 10001 10001 10001 10001 10001 01110", "V": "10001 10001 10001 10001 10001 01010 00100",
    "W": "10001 10001 10001 10101 10101 10101 01010", "X": "10001 10001 01010 00100 01010 10001 10001",
    "Y": "10001 10001 10001 01010 00100 00100 00100", "Z": "11111 00001 00010 00100 01000 10000 11111",
    "0": "01110 10001 10011 10101 11001 10001 01110", "1": "00100 01100 00100 00100 00100 00100 01110",
    "2": "01110 10001 00001 00010 00100 01000 11111", "3": "11111 00010 00100 00010 00001 10001 01110",
    "4": "00010 00110 01010 10010 11111 00010 00010", "5": "11111 10000 11110 00001 00001 10001 01110",
    "6": "00110 01000 10000 11110 10001 10001 01110", "7": "11111 00001 00010 00100 01000 01000 01000",
    "8": "01110 10001 10001 01110 10001 10001 01110", "9": "01110 10001 10001 01111 00001 00010 01100",
    " ": "00000 00000 00000 00000 00000 00000 00000", ".": "00000 00000 00000 00000 00000 01100 01100",
    ",": "00000 00000 00000 00000 01100 00100 01000", '"': "01010 01010 01010 00000 00000 00000 00000",
    "/": "00000 00001 00010 00100 01000 10000 00000", ":": "00000 01100 01100 00000 01100 01100 00000",
    "-": "00000 00000 00000 11111 00000 00000 00000", "_": "00000 00000 00000 00000 00000 00000 11111",
    ">": "01000 00100 00010 00001 00010 00100 01000", "<": "00010 00100 01000 10000 01000 00100 00010",
    "(": "00010 00100 01000 01000 01000 00100 00010", ")": "01000 00100 00010 00010 00010 00100 01000",
    "!": "00100 00100 00100 00100 00100 00000 00100", "=": "00000 00000 11111 00000 11111 00000 00000",
    "#": "01010 01010 11111 01010 11111 01010 01010", "+": "00000 00100 00100 11111 00100 00100 00000",
    "[": "01110 01000 01000 01000 01000 01000 01110", "]": "01110 00010 00010 00010 00010 00010 01110",
    "*": "00000 00100 10101 01110 10101 00100 00000",
    "{": "00110 01000 01000 10000 01000 01000 00110", "}": "01100 00010 00010 00001 00010 00010 01100",
    ";": "00000 01100 01100 00000 01100 00100 01000", "?": "01110 10001 00001 00010 00100 00000 00100",
}
GAMEPAD = [  # 26 x 12; D = d-pad hole, s = start/select hole, letters = button colours
    "....XXXXXXXXXXXXXXXXXX....",
    "..XXXXXXXXXXXXXXXXXXXXXX..",
    ".XXXXXXXXXXXXXXXXXXXXXXXX.",
    "XXXXXDXXXXXXXXXXXXXXyXXXXX",
    "XXXXXDXXXXXXXXXXXXXXXXXXXX",
    "XXXDDDDDXXssXXssXXcXXXrXXX",
    "XXXXXDXXXXXXXXXXXXXXXXXXXX",
    "XXXXXDXXXXXXXXXXXXXXoXXXXX",
    "XXXXXXXXX........XXXXXXXXX",
    "XXXXXXXX..........XXXXXXXX",
    ".XXXXXX............XXXXXX.",
    "..XXXX..............XXXX..",
]
LBRACE = ["....XX", "...XX.", "..XX..", "..XX..", "..XX..", ".XX...", "XX....",
          "XX....", ".XX...", "..XX..", "..XX..", "..XX..", "...XX.", "....XX"]
RBRACE = [row[::-1] for row in LBRACE]
HEART = ["0110110", "1111111", "1111111", "0111110", "0011100", "0001000"]


def pixel_text(d, x, y, segments, scale):
    """Draw [(text, colour), ...] in the 5x7 font; returns the x after the last glyph."""
    if isinstance(segments, str):
        segments = [(segments, BONE)]
    for s, color in segments:
        for ch in s.upper():
            rows = FONT.get(ch, FONT["?"]).split()
            for r, row in enumerate(rows):
                for c, bit in enumerate(row):
                    if bit == "1":
                        d.rectangle((x + c * scale, y + r * scale, x + (c + 1) * scale - 1, y + (r + 1) * scale - 1),
                                    fill=color)
            x += 6 * scale
    return x


def text_width(s, scale):
    return len(s) * 6 * scale - scale


def sprite(d, x, y, rows, scale, color):
    for r, row in enumerate(rows):
        for c, bit in enumerate(row):
            if bit == "1":
                d.rectangle((x + c * scale, y + r * scale, x + (c + 1) * scale - 1, y + (r + 1) * scale - 1), fill=color)


def render(W, H, cx):
    base = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(base)

    # brutalist exposed grid
    for x in range(0, W, 48):
        d.rectangle((x, 0, x, H), fill=GRID_MAJOR if x % 240 == 0 else GRID)
    for y in range(0, H, 48):
        d.rectangle((0, y, W, y), fill=GRID_MAJOR if y % 240 == 0 else GRID)

    # flat colour blocks low on the left: the widgets' frosted glass picks up a warm/cool tint
    d.rectangle((0, int(H * 0.70), int(W * 0.16), H), fill=(64, 24, 10))
    d.rectangle((int(W * 0.16), int(H * 0.82), int(W * 0.30), H), fill=(10, 46, 48))
    d.rectangle((int(W * 0.21), 0, int(W * 0.31), int(H * 0.14)), fill=(28, 22, 66))

    # everything that glows goes on its own layer
    art = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    a = ImageDraw.Draw(art)
    S = 3                                   # pixel size of the small font in screen pixels

    # hero: { gamepad } in chunky pixels, gamepad with a hard offset shadow
    C = 12
    cols = len(LBRACE[0]) + 3 + len(GAMEPAD[0]) + 3 + len(RBRACE[0])
    hx0 = cx - cols * C // 2
    hy0 = int(H * 0.45) - len(LBRACE) * C // 2
    hy1 = hy0 + len(LBRACE) * C
    gx = hx0 + (len(LBRACE[0]) + 3) * C
    gy = hy0 + (len(LBRACE) - len(GAMEPAD)) // 2 * C
    pad_colors = {"X": BONE, "D": INK, "s": INK, "y": YELLOW, "c": CYAN, "r": RED, "o": ORANGE}

    def cells(rows, x, y, palette):
        for r, row in enumerate(rows):
            for c, ch in enumerate(row):
                if ch in palette:
                    a.rectangle((x + c * C, y + r * C, x + (c + 1) * C - 1, y + (r + 1) * C - 1), fill=palette[ch])

    cells(GAMEPAD, gx + C, gy + C, dict.fromkeys(pad_colors, (44, 44, 52)))       # shadow
    cells(GAMEPAD, gx, gy, pad_colors)
    cells(LBRACE, hx0, hy0, {"X": ORANGE})
    cells(RBRACE, hx0 + (cols - len(RBRACE[0])) * C, hy0, {"X": ORANGE})

    # one line of code under it
    tag = [("WHILE", ORANGE), ("(", GREY), ("ALIVE", BONE), (") { ", GREY),
           ("CODE", CYAN), ("(); ", GREY), ("PLAY", YELLOW), ("(); }", GREY)]
    tag_w = text_width("".join(t for t, _ in tag), S)
    pixel_text(a, cx - tag_w // 2, hy1 + 64, tag, S)

    # HUD above: hearts, level, XP bar (drawn once off-screen to measure, then centred)
    def hud(dr, hx, hy):
        hx = pixel_text(dr, hx, hy + 3, [("HP ", GREY)], S)
        for i in range(4):
            sprite(dr, hx, hy, HEART, S + 1, RED if i < 3 else DIM)
            hx += 8 * (S + 1)
        hx = pixel_text(dr, hx + 18, hy + 3, [("LV.", GREY), ("21", BONE)], S)
        hx = pixel_text(dr, hx + 30, hy + 3, [("XP ", GREY)], S)
        for i in range(10):
            dr.rectangle((hx + i * 14, hy, hx + i * 14 + 10, hy + 7 * S), fill=ORANGE if i < 7 else DIM)
        return hx + 9 * 14 + 10
    hud_w = hud(ImageDraw.Draw(Image.new("RGB", (1, 1))), 0, 0)
    hud(a, cx - hud_w // 2, hy0 - 96)

    # CRT bloom: blurred copy of the art underneath it
    glow = art.filter(ImageFilter.GaussianBlur(6))
    glow.putalpha(glow.getchannel("A").point(lambda v: int(v * 0.40)))
    base = base.convert("RGBA")
    base.alpha_composite(glow)
    base.alpha_composite(art)
    base = base.convert("RGB")

    # scanlines + vignette
    scan = Image.new("L", (1, H))
    scan.putdata([228 if y % 3 == 2 else 255 for y in range(H)])
    base = ImageChops.multiply(base, Image.merge("RGB", [scan.resize((W, H))] * 3))
    vig = Image.radial_gradient("L").resize((W, H)).point(lambda v: 255 - int(max(0, v - 90) * 0.9))
    return ImageChops.multiply(base, Image.merge("RGB", [vig] * 3))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out", nargs="?", default=os.path.expanduser("~/.local/share/backgrounds/macwidgets-arcade.png"))
    ap.add_argument("--size", default="1920x1080")
    ap.add_argument("--center", type=int, default=1100, help="x of the artwork (screen pixels)")
    args = ap.parse_args()
    W, H = (int(v) for v in args.size.split("x"))
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    render(W, H, args.center).save(args.out, optimize=True)
    print(args.out)


if __name__ == "__main__":
    main()
