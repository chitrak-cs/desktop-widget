"""Cairo/Pango drawing helpers shared by every widget: shapes, text, icons."""
import math

import cairo
import gi

gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Pango, PangoCairo  # noqa: E402

FONT = "Ubuntu Sans"
TAU = math.tau


def hex_rgb(h, a=1.0):
    h = h.lstrip("#")
    return (int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255, a)


def rounded_rect(cr, x, y, w, h, r):
    r = min(r, w / 2, h / 2)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
    cr.close_path()


def _layout(cr, s, size, weight, family, max_width):
    layout = PangoCairo.create_layout(cr)
    desc = Pango.FontDescription()
    desc.set_family(family)
    desc.set_absolute_size(size * Pango.SCALE)
    desc.set_weight(Pango.Weight(weight))
    layout.set_font_description(desc)
    layout.set_text(s, -1)
    if max_width:
        layout.set_width(int(max_width * Pango.SCALE))
        layout.set_ellipsize(Pango.EllipsizeMode.END)
    return layout


def measure(cr, s, size, weight=400, family=FONT):
    _, logical = _layout(cr, s, size, weight, family, None).get_pixel_extents()
    return logical.width, logical.height


def text(cr, s, x, y, size, color, weight=400, align="left", anchor="top",
         max_width=None, family=FONT):
    """Draw text. anchor: 'top' (y is top edge), 'middle', or 'baseline'."""
    layout = _layout(cr, s, size, weight, family, max_width)
    _, logical = layout.get_pixel_extents()
    tw, th = logical.width, logical.height
    if align == "center":
        x -= tw / 2
    elif align == "right":
        x -= tw
    if anchor == "middle":
        y -= th / 2
    elif anchor == "baseline":
        y -= layout.get_baseline() / Pango.SCALE
    cr.set_source_rgba(*color)
    cr.move_to(x, y)
    PangoCairo.show_layout(cr, layout)
    cr.new_path()   # drop the current point, or the next cr.arc() draws a line from here
    return tw, th


def ring(cr, cx, cy, r, width, fraction, color, track):
    cr.new_path()
    cr.set_line_width(width)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_source_rgba(*track)
    cr.arc(cx, cy, r, 0, TAU)
    cr.stroke()
    fraction = max(0.0, min(1.0, fraction))
    if fraction > 0.005:
        cr.set_source_rgba(*color)
        cr.new_path()
        cr.arc(cx, cy, r, -math.pi / 2, -math.pi / 2 + TAU * fraction)
        cr.stroke()


# ---------------------------------------------------------------- weather icons

def _cloud(cr, cx, cy, s, color):
    cr.set_source_rgba(*color)
    rounded_rect(cr, cx - 0.42 * s, cy - 0.02 * s, 0.84 * s, 0.27 * s, 0.135 * s)
    cr.fill()
    for (dx, dy, r) in ((-0.2, 0.03, 0.2), (0.05, -0.08, 0.27), (0.25, 0.06, 0.17)):
        cr.arc(cx + dx * s, cy + dy * s, r * s, 0, TAU)
        cr.fill()


def _sun(cr, cx, cy, r):
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_line_width(max(1.2, r * 0.22))
    cr.set_source_rgba(1.0, 0.80, 0.18, 1)
    for i in range(8):
        a = i * TAU / 8
        cr.move_to(cx + math.cos(a) * r * 1.4, cy + math.sin(a) * r * 1.4)
        cr.line_to(cx + math.cos(a) * r * 1.8, cy + math.sin(a) * r * 1.8)
    cr.stroke()
    grad = cairo.RadialGradient(cx - r * 0.3, cy - r * 0.3, r * 0.1, cx, cy, r)
    grad.add_color_stop_rgb(0, 1.0, 0.90, 0.35)
    grad.add_color_stop_rgb(1, 1.0, 0.72, 0.10)
    cr.set_source(grad)
    cr.arc(cx, cy, r, 0, TAU)
    cr.fill()


def _moon(cr, cx, cy, r):
    cr.push_group()
    cr.set_source_rgba(0.95, 0.95, 1.0, 1)
    cr.arc(cx, cy, r, 0, TAU)
    cr.fill()
    cr.set_operator(cairo.OPERATOR_CLEAR)
    cr.arc(cx + r * 0.55, cy - r * 0.35, r * 0.85, 0, TAU)
    cr.fill()
    cr.pop_group_to_source()
    cr.paint()


def weather_icon(cr, kind, cx, cy, s, is_day=True):
    """Vector weather glyph centred on (cx, cy) inside an s x s box."""
    white = (1, 1, 1, 1)
    grey = (0.86, 0.88, 0.92, 1)
    cr.save()
    if kind == "clear":
        (_sun if is_day else _moon)(cr, cx, cy, s * (0.26 if is_day else 0.34))
    elif kind == "partly":
        if is_day:
            _sun(cr, cx - 0.16 * s, cy - 0.14 * s, s * 0.19)
        else:
            _moon(cr, cx - 0.14 * s, cy - 0.16 * s, s * 0.24)
        _cloud(cr, cx + 0.08 * s, cy + 0.1 * s, s * 0.78, white)
    elif kind == "cloudy":
        _cloud(cr, cx + 0.12 * s, cy - 0.12 * s, s * 0.62, (0.75, 0.78, 0.84, 1))
        _cloud(cr, cx - 0.02 * s, cy + 0.06 * s, s * 0.85, white)
    elif kind == "fog":
        cr.set_source_rgba(*grey)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_width(s * 0.09)
        for i, (x0, x1) in enumerate(((-0.38, 0.3), (-0.3, 0.38), (-0.38, 0.22))):
            y = cy + (i - 1) * 0.22 * s
            cr.move_to(cx + x0 * s, y)
            cr.line_to(cx + x1 * s, y)
        cr.stroke()
    elif kind in ("rain", "drizzle", "snow", "thunder"):
        base = (0.62, 0.66, 0.74, 1) if kind == "thunder" else white
        _cloud(cr, cx, cy - 0.12 * s, s * 0.9, base)
        if kind == "thunder":
            cr.set_source_rgba(1.0, 0.82, 0.2, 1)
            pts = ((0.04, 0.08), (-0.12, 0.32), (0.0, 0.32), (-0.08, 0.5),
                   (0.14, 0.22), (0.02, 0.22), (0.1, 0.08))
            cr.move_to(cx + pts[0][0] * s, cy + pts[0][1] * s)
            for px, py in pts[1:]:
                cr.line_to(cx + px * s, cy + py * s)
            cr.close_path()
            cr.fill()
        elif kind == "snow":
            cr.set_source_rgba(*white)
            for dx, dy in ((-0.22, 0.28), (0.0, 0.4), (0.22, 0.28)):
                cr.arc(cx + dx * s, cy + dy * s, s * 0.055, 0, TAU)
                cr.fill()
        else:
            cr.set_source_rgba(0.45, 0.75, 1.0, 1)
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            cr.set_line_width(s * 0.07)
            drops = (-0.2, 0.0, 0.2) if kind == "rain" else (-0.12, 0.12)
            length = 0.2 if kind == "rain" else 0.1
            for dx in drops:
                cr.move_to(cx + dx * s, cy + 0.24 * s)
                cr.line_to(cx + (dx - 0.06) * s, cy + (0.24 + length) * s)
            cr.stroke()
    cr.restore()


# ---------------------------------------------------------------- media glyphs

def media_glyph(cr, kind, cx, cy, s, color):
    cr.save()
    cr.set_source_rgba(*color)
    if kind == "play":
        cr.move_to(cx - 0.3 * s, cy - 0.4 * s)
        cr.line_to(cx + 0.42 * s, cy)
        cr.line_to(cx - 0.3 * s, cy + 0.4 * s)
        cr.close_path()
        cr.fill()
    elif kind == "pause":
        for dx in (-0.22, 0.22):
            rounded_rect(cr, cx + dx * s - 0.1 * s, cy - 0.38 * s, 0.2 * s, 0.76 * s, 0.05 * s)
            cr.fill()
    elif kind in ("next", "prev"):
        d = 1 if kind == "next" else -1
        for off in (-0.26, 0.14):
            x0 = cx + d * off * s
            cr.move_to(x0 - d * 0.2 * s, cy - 0.3 * s)
            cr.line_to(x0 + d * 0.22 * s, cy)
            cr.line_to(x0 - d * 0.2 * s, cy + 0.3 * s)
            cr.close_path()
            cr.fill()
    elif kind == "note":
        cr.set_line_width(s * 0.08)
        cr.move_to(cx - 0.12 * s, cy + 0.25 * s)
        cr.line_to(cx - 0.12 * s, cy - 0.35 * s)
        cr.line_to(cx + 0.3 * s, cy - 0.45 * s)
        cr.line_to(cx + 0.3 * s, cy + 0.15 * s)
        cr.stroke()
        for x, y in ((cx - 0.22 * s, cy + 0.28 * s), (cx + 0.2 * s, cy + 0.18 * s)):
            cr.save()
            cr.translate(x, y)
            cr.scale(1.25, 1)
            cr.arc(0, 0, 0.11 * s, 0, TAU)
            cr.restore()
            cr.fill()
    cr.restore()
