#!/usr/bin/env python3
"""Draw the widgets' mirror finish as stretchable images for the GNOME Shell overview.

GNOME Shell's CSS has no diagonal gradients, so the finish the widgets paint with cairo
(top gloss, two "/" reflection streaks, a darker foot, a chrome edge lit at the top-left)
is rendered here into small PNGs. The stylesheet uses them as 9-slice `border-image`s:
the corners stay sharp and the middle stretches to any size, like the widget cards.

    python3 theme/make_glass_assets.py        # writes theme/topbar-extension/glass/*.png
"""
import math
import os

import cairo

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "topbar-extension", "glass")

# name: (width, height, corner radius, tint rgba, gloss strength, edge strength)
SURFACES = {
    "card":         (240, 140, 30, (1, 1, 1, 0.04), 0.13, 0.55),   # workspace in the overview
    "search":       (240, 40, 18, (1, 1, 1, 0.10), 0.18, 0.75),    # search bar
    "search-focus": (240, 40, 18, (1, 1, 1, 0.16), 0.22, 0.95),
    "caption":      (120, 30, 10, (0.09, 0.09, 0.11, 0.66), 0.15, 0.60),   # window titles
    "section":      (160, 100, 16, (1, 1, 1, 0.07), 0.13, 0.50),   # search result groups
    "tile":         (120, 120, 20, (1, 1, 1, 0.12), 0.15, 0.55),   # app grid hover, folders
    "dialog":       (240, 200, 28, (0.11, 0.11, 0.13, 0.80), 0.13, 0.55),   # open app folder
    "menu":         (240, 240, 24, (0.10, 0.10, 0.12, 0.90), 0.13, 0.60),   # Quick Settings panel
}

# Overlays with only the gloss, streaks and foot: no tint, no edge. Laid over a
# surface's own color (background-size: cover), so an "on" tile turns glossy blue.
SHEENS = {
    "sheen":  (240, 60, 0.20),    # Quick Settings tiles (pills)
    "sheen-round": (60, 60, 0.22),   # round icon buttons
}


def rounded(cr, x, y, w, h, r):
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def layers(cr, w, h, gloss_alpha):
    """The widgets' mirror layers: top gloss, two "/" streaks, darker foot."""
    gloss = cairo.LinearGradient(0, 0, 0, h * 0.55)
    gloss.add_color_stop_rgba(0, 1, 1, 1, gloss_alpha)
    gloss.add_color_stop_rgba(1, 1, 1, 1, 0)
    cr.set_source(gloss)
    cr.paint()
    streak = cairo.LinearGradient(0, 0, w, h)
    for offset, alpha in ((0.16, 0), (0.25, 0.09), (0.33, 0), (0.39, 0), (0.43, 0.05), (0.47, 0)):
        streak.add_color_stop_rgba(offset, 1, 1, 1, alpha)
    cr.set_source(streak)
    cr.paint()
    foot = cairo.LinearGradient(0, h * 0.6, 0, h)
    foot.add_color_stop_rgba(0, 0, 0, 0, 0)
    foot.add_color_stop_rgba(1, 0, 0, 0, 0.18)
    cr.set_source(foot)
    cr.paint()


def sheen(w, h, gloss_alpha):
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    layers(cairo.Context(surface), w, h, gloss_alpha)
    return surface


def draw(w, h, r, tint, gloss_alpha, edge_alpha):
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    cr = cairo.Context(surface)
    rounded(cr, 0, 0, w, h, r)
    cr.save()
    cr.clip()
    cr.set_source_rgba(*tint)
    cr.paint()
    layers(cr, w, h, gloss_alpha)   # same as GlassWidget._draw_mirror in mw/base.py
    cr.restore()
    # chrome edge: lit at the top-left, a second glint bottom-right (mw/base.py render)
    edge = cairo.LinearGradient(0, 0, w, h)
    edge.add_color_stop_rgba(0.0, 1, 1, 1, edge_alpha)
    edge.add_color_stop_rgba(0.35, 1, 1, 1, 0.10)
    edge.add_color_stop_rgba(0.75, 1, 1, 1, 0.05)
    edge.add_color_stop_rgba(1.0, 1, 1, 1, edge_alpha * 0.57)
    rounded(cr, 0.5, 0.5, w - 1, h - 1, r - 0.5)
    cr.set_source(edge)
    cr.set_line_width(1)
    cr.stroke()
    return surface


def main():
    os.makedirs(OUT, exist_ok=True)
    for name, (w, h, r, tint, gloss, edge) in SURFACES.items():
        path = os.path.join(OUT, f"{name}.png")
        draw(w, h, r, tint, gloss, edge).write_to_png(path)
        print(f"{path}  {w}x{h}  slice {r}")
    for name, (w, h, gloss) in SHEENS.items():
        path = os.path.join(OUT, f"{name}.png")
        sheen(w, h, gloss).write_to_png(path)
        print(f"{path}  {w}x{h}  overlay")


if __name__ == "__main__":
    main()
