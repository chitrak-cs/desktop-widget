#!/usr/bin/env python3
"""Generate an original layered "dunes" wallpaper in a day and a night variant.

    python3 make_wallpaper.py [OUTPUT_DIR] [--size 2560x1440]

Each layer is a smooth wave with a gradient fill, a soft shadow cast on the layer
behind it, and a faint highlight along its crest; that's what gives the glassy depth.
"""
import argparse
import math
import os
import random

import cairo
from PIL import Image, ImageChops, ImageFilter

PALETTES = {
    "day": {
        "sky": ["#FFE9D3", "#FFCBC3", "#F7A6CB"],
        "glow": (1.0, 0.98, 0.94, 0.85),
        "layers": [("#FFB37E", "#FF8FA3"), ("#FF7E9E", "#E86BC0"), ("#D45EC4", "#A05BE0"),
                   ("#8150DB", "#5560E6"), ("#4746C9", "#2F3FAE")],
        "shadow": 0.32,
    },
    "night": {
        "sky": ["#05071A", "#0F0D33", "#26134F"],
        "glow": (0.70, 0.38, 1.0, 0.55),
        "layers": [("#8A33B4", "#C23C93"), ("#6230BC", "#8A2EA6"), ("#3E30AE", "#4E2F96"),
                   ("#252884", "#2C2175"), ("#11144A", "#0C0F38")],
        "shadow": 0.5,
    },
}


def rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def a8_to_pil(surface):
    w, h = surface.get_width(), surface.get_height()
    return Image.frombuffer("L", (w, h), bytes(surface.get_data()), "raw", "L", surface.get_stride(), 1)


def wave_points(W, H, i, rng):
    base = H * (0.30 + 0.14 * i)
    amp = H * (0.085 - 0.008 * i)
    f1, f2 = rng.uniform(0.7, 1.1), rng.uniform(1.6, 2.4)
    p1, p2 = rng.uniform(0, math.tau), rng.uniform(0, math.tau)
    tilt = rng.uniform(-0.05, 0.05) * H
    return [(x, base + tilt * (x / W - 0.5)
             + amp * (0.7 * math.sin(math.tau * f1 * x / W + p1) + 0.3 * math.sin(math.tau * f2 * x / W + p2)))
            for x in range(0, W + 4, 4)]


def mask(W, H, pts, closed=True, line=0.0):
    s = cairo.ImageSurface(cairo.FORMAT_A8, W, H)
    cr = cairo.Context(s)
    cr.move_to(*pts[0])
    for p in pts[1:]:
        cr.line_to(*p)
    if closed:
        cr.line_to(W, H)
        cr.line_to(0, H)
        cr.close_path()
        cr.fill()
    else:
        cr.set_line_width(line)
        cr.stroke()
    s.flush()
    return a8_to_pil(s)


def gradient_fill(W, H, left, right, crest_y):
    """Horizontal gradient left->right, shaded from bright at the crest to darker below it."""
    (r0, g0, b0), (r1, g1, b1) = rgb(left), rgb(right)
    row = Image.new("RGB", (W, 1))
    row.putdata([(round(r0 + (r1 - r0) * x / W), round(g0 + (g1 - g0) * x / W), round(b0 + (b1 - b0) * x / W))
                 for x in range(W)])
    img = row.resize((W, H), Image.NEAREST)
    span = H * 0.3
    col = Image.new("L", (1, H))
    col.putdata([255 if y <= crest_y else int(255 * max(0.62, 1 - 0.38 * (y - crest_y) / span))
                 for y in range(H)])
    shade = col.resize((W, H), Image.NEAREST)
    return ImageChops.multiply(img, Image.merge("RGB", (shade, shade, shade)))


def sky(W, H, pal):
    s = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H)
    cr = cairo.Context(s)
    g = cairo.LinearGradient(0, 0, 0, H)
    for k, c in enumerate(pal["sky"]):
        g.add_color_stop_rgb(k / (len(pal["sky"]) - 1), *(v / 255 for v in rgb(c)))
    cr.set_source(g)
    cr.paint()
    glow = cairo.RadialGradient(W * 0.72, H * 0.18, 0, W * 0.72, H * 0.18, W * 0.45)
    glow.add_color_stop_rgba(0, *pal["glow"])
    glow.add_color_stop_rgba(1, *pal["glow"][:3], 0)
    cr.set_source(glow)
    cr.paint()
    s.flush()
    return Image.frombuffer("RGBA", (W, H), bytes(s.get_data()), "raw", "BGRA", s.get_stride(), 1).convert("RGB")


def render(name, W, H, seed=7):
    pal = PALETTES[name]
    rng = random.Random(seed)
    canvas = sky(W, H, pal)
    black = Image.new("RGB", (W, H), (0, 0, 0))
    white = Image.new("RGB", (W, H), (255, 255, 255))
    for i, (left, right) in enumerate(pal["layers"]):
        pts = wave_points(W, H, i, rng)
        m = mask(W, H, pts)
        shadow = m.filter(ImageFilter.GaussianBlur(H * 0.025)).transform(
            (W, H), Image.AFFINE, (1, 0, 0, 0, 1, H * 0.012)).point(lambda v: int(v * pal["shadow"]))
        canvas = Image.composite(black, canvas, shadow)
        canvas = Image.composite(gradient_fill(W, H, left, right, min(y for _, y in pts)), canvas, m)
        sheen = mask(W, H, pts, closed=False, line=H * 0.008).filter(ImageFilter.GaussianBlur(H * 0.005))
        canvas = Image.composite(white, canvas, ImageChops.multiply(sheen, m).point(lambda v: int(v * 0.22)))
        crest = mask(W, H, pts, closed=False, line=H * 0.0025).filter(ImageFilter.GaussianBlur(H * 0.001))
        canvas = Image.composite(white, canvas, crest.point(lambda v: int(v * 0.4)))
    grain = Image.effect_noise((W, H), 18).convert("RGB")
    return Image.blend(canvas, grain, 0.025)   # a little grain hides gradient banding


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out", nargs="?", default=os.path.expanduser("~/.local/share/backgrounds"))
    ap.add_argument("--size", default="2560x1440")
    args = ap.parse_args()
    W, H = (int(v) for v in args.size.split("x"))
    os.makedirs(args.out, exist_ok=True)
    for name in PALETTES:
        path = os.path.join(args.out, f"macwidgets-dunes-{name}.jpg")
        render(name, W, H).save(path, quality=93, subsampling=0)
        print(path)


if __name__ == "__main__":
    main()
