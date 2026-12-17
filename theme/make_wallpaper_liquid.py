#!/usr/bin/env python3
""""Liquid Glass" wallpaper, made to sit behind the mirror-finish widgets.

Frosted glass only reads as glass when there is colour behind it to blur, so this puts
soft glowing colour fields where the widgets live (left), glossy ribbons with the same
specular highlight + darker underside as the widgets' mirror finish, and keeps the right
side darker so desktop icon labels stay readable.

    python3 theme/make_wallpaper_liquid.py [OUT.png] [--size 1920x1080] [--mood midnight]

Default OUT: ~/.local/share/backgrounds/macwidgets-liquid[-midnight].png
"""
import argparse
import math
import os
import random

import cairo
from PIL import Image, ImageChops, ImageDraw, ImageFilter

DEFAULT_OUT = os.path.expanduser("~/.local/share/backgrounds/macwidgets-liquid{suffix}.png")

# Moods: how bright the colour glow, the ribbons and the background are, and how
# dark the vignette gets at the edges (0 = black, 255 = none).
MOODS = {
    "vivid":    dict(glow=1.00, ribbon=1.00, base=1.00, vignette=150),
    "midnight": dict(glow=0.42, ribbon=0.60, base=0.55, vignette=90),
}
MOOD = MOODS["vivid"]

# Glowing colour fields: (x, y as fractions of the screen, radius as a fraction of
# the height, rgb, strength). Brightest on the left, under the widgets.
GLOWS = [
    (0.16, 0.30, 0.34, (40, 92, 255), 0.50),
    (0.04, 0.90, 0.30, (214, 38, 150), 0.48),
    (0.42, 0.68, 0.26, (118, 58, 255), 0.40),
    (0.30, 0.02, 0.18, (0, 168, 214), 0.26),
    (0.74, 0.14, 0.22, (0, 150, 190), 0.18),
    (0.97, 0.98, 0.26, (255, 104, 40), 0.16),
]

# Ribbons: top edge y(x) = base + sum(amp * sin(freq * x + phase)), all in screen
# fractions; thickness swells along the way; colour runs from c0 (left) to c1 (right).
RIBBONS = [
    dict(base=0.80, waves=[(0.16, 5.2, 0.4), (0.05, 11.0, 2.1)], tilt=-0.42,
         thick=0.150, swell=(0.45, 3.4, 1.0), c0=(48, 96, 255), c1=(150, 70, 255), alpha=0.92),
    dict(base=0.60, waves=[(0.13, 4.6, 2.6), (0.04, 9.0, 0.7)], tilt=-0.40,
         thick=0.075, swell=(0.40, 4.1, 2.2), c0=(236, 50, 150), c1=(255, 128, 48), alpha=0.88),
    dict(base=0.97, waves=[(0.12, 5.8, 1.6), (0.03, 13.0, 0.2)], tilt=-0.36,
         thick=0.040, swell=(0.35, 5.0, 0.3), c0=(0, 200, 220), c1=(60, 110, 255), alpha=0.85),
]


def lerp(a, b, t):
    return a + (b - a) * t


def mix(c0, c1, t):
    return tuple(lerp(a, b, t) for a, b in zip(c0, c1))


def scale(c, k):
    return tuple(min(255, v * k) for v in c)


def towards_white(c, t):
    return tuple(lerp(v, 255, t) for v in c)


def base_layer(w, h):
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    for y in range(h):
        t = y / (h - 1)
        k = MOOD["base"]
        d.line((0, y, w, y), fill=(int(lerp(6, 11, t) * k), int(lerp(7, 8, t) * k), int(lerp(14, 22, t) * k)))
    return img


def glow_layer(w, h):
    # drawn small and scaled up: a huge blur at full size would be slow
    k = 8
    sw, sh = w // k, h // k
    acc = Image.new("RGB", (sw, sh))
    for fx, fy, fr, rgb, strength in GLOWS:
        blob = Image.new("RGB", (sw, sh))
        r = fr * sh
        ImageDraw.Draw(blob).ellipse((fx * sw - r, fy * sh - r, fx * sw + r, fy * sh + r),
                                     fill=tuple(int(v * strength * MOOD["glow"]) for v in rgb))
        acc = ImageChops.add(acc, blob.filter(ImageFilter.GaussianBlur(r * 0.75)))
    return acc.resize((w, h), Image.BICUBIC).filter(ImageFilter.GaussianBlur(4))


def ribbon_top(rb, x, w, h):
    fx = x / w
    y = rb["base"] + rb["tilt"] * fx
    for amp, freq, phase in rb["waves"]:
        y += amp * math.sin(freq * fx + phase)
    return y * h


def ribbon_thickness(rb, x, w, h):
    amount, freq, phase = rb["swell"]
    return rb["thick"] * h * (1 - amount + amount * (0.5 + 0.5 * math.sin(freq * x / w + phase)))


def ribbon_layer(rb, w, h):
    """One glossy ribbon on a transparent surface, as an RGBA PIL image."""
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    cr = cairo.Context(surf)
    step = 3
    # Thin vertical slices, each with its own top-to-bottom shading, so the gloss
    # follows the curve. Opaque and 1px overlapping, so no seams; the ribbon's
    # translucency is applied once, when the layer is composited.
    for x in range(-step, w + step, step):
        top = ribbon_top(rb, x + step / 2, w, h)
        t = ribbon_thickness(rb, x + step / 2, w, h)
        # dimmer ribbons keep their white specular band, so they read as glossier
        col = scale(mix(rb["c0"], rb["c1"], min(1, max(0, x / w))), MOOD["ribbon"])
        g = cairo.LinearGradient(0, top, 0, top + t)
        for stop, c in ((0.00, scale(col, 0.70)),
                        (0.10, towards_white(col, 0.55)),   # specular band, as on the widgets
                        (0.24, scale(col, 1.05)),
                        (0.60, scale(col, 0.78)),
                        (1.00, scale(col, 0.30))):          # darker underside ("foot")
            g.add_color_stop_rgb(stop, *(v / 255 for v in c))
        cr.set_source(g)
        cr.rectangle(x, top, step + 1, t)
        cr.fill()
    # mask the slices to a smooth band so the edges are anti-aliased curves
    mask = cairo.ImageSurface(cairo.FORMAT_A8, w, h)
    mc = cairo.Context(mask)
    xs = range(-10, w + 11, 6)
    mc.move_to(-10, ribbon_top(rb, -10, w, h))
    for x in xs:
        mc.line_to(x, ribbon_top(rb, x, w, h))
    for x in reversed(xs):
        mc.line_to(x, ribbon_top(rb, x, w, h) + ribbon_thickness(rb, x, w, h))
    mc.close_path()
    mc.fill()
    out = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    oc = cairo.Context(out)
    oc.set_source_surface(surf)
    oc.mask_surface(mask)
    # chrome edge: a fine bright line along the top, like the widgets' edge
    oc.move_to(-10, ribbon_top(rb, -10, w, h) + 0.8)
    for x in xs:
        oc.line_to(x, ribbon_top(rb, x, w, h) + 0.8)
    oc.set_source_rgba(1, 1, 1, 0.55)
    oc.set_line_width(1.2)
    oc.stroke()
    img = Image.frombuffer("RGBA", (w, h), bytes(out.get_data()), "raw", "BGRa", out.get_stride())
    a = img.getchannel("A").point(lambda v: int(v * rb["alpha"]))
    img.putalpha(a)
    return img


def dot_grid(w, h, gap):
    """Faint coder's dot grid, fading out towards the right."""
    layer = Image.new("RGBA", (w, h))
    d = ImageDraw.Draw(layer)
    for y in range(gap // 2, h, gap):
        for x in range(gap // 2, w, gap):
            alpha = int(16 * (1 - 0.6 * x / w))
            d.point((x, y), fill=(255, 255, 255, alpha))
    return layer


def finish(img, w, h):
    # keep the right side (desktop icons) darker
    shade = Image.new("L", (w, 1))
    for x in range(w):
        t = max(0.0, (x / w - 0.62) / 0.38)
        shade.putpixel((x, 0), int(255 * (1 - 0.38 * t * t)))
    img = ImageChops.multiply(img, Image.merge("RGB", [shade.resize((w, h))] * 3))
    # vignette
    vig = Image.new("L", (w, h), 0)
    ImageDraw.Draw(vig).ellipse((-0.25 * w, -0.35 * h, 1.25 * w, 1.35 * h), fill=255)
    vig = vig.filter(ImageFilter.GaussianBlur(h * 0.18)).point(lambda v: int(MOOD["vignette"] + v * (255 - MOOD["vignette"]) / 255))
    img = ImageChops.multiply(img, Image.merge("RGB", [vig] * 3))
    # fine grain, so the smooth gradients don't band
    random.seed(7)
    noise = Image.effect_noise((w, h), 10).convert("RGB")
    return Image.blend(img, ImageChops.add(img, noise, scale=1.0, offset=-128), 0.06)


def render(w, h):
    img = base_layer(w, h)
    img = ImageChops.add(img, glow_layer(w, h))
    img = img.convert("RGBA")
    img.alpha_composite(dot_grid(w, h, max(16, round(28 * h / 1080))))
    for rb in RIBBONS:
        layer = ribbon_layer(rb, w, h)
        bloom = layer.filter(ImageFilter.GaussianBlur(h * 0.028))
        bloom.putalpha(bloom.getchannel("A").point(lambda v: int(v * 0.55)))
        img.alpha_composite(bloom)       # soft glow around each ribbon
        img.alpha_composite(layer)
    return finish(img.convert("RGB"), w, h)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?")
    ap.add_argument("--size", default="1920x1080", help="WIDTHxHEIGHT, e.g. 2560x1440")
    ap.add_argument("--mood", choices=MOODS, default="vivid", help="vivid (default) or midnight (darker)")
    args = ap.parse_args()
    w, h = (int(v) for v in args.size.lower().split("x"))
    global MOOD
    MOOD = MOODS[args.mood]
    args.out = args.out or DEFAULT_OUT.format(suffix="" if args.mood == "vivid" else f"-{args.mood}")
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    render(w, h).save(args.out, optimize=True)
    print(args.out)


if __name__ == "__main__":
    main()
