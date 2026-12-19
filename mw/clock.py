"""Analog clock, in the style of the macOS Clock widget."""
import math
import time
from datetime import datetime

import cairo

from .base import GlassWidget
from .draw import TAU, text


def hand_angles(now):
    """Return (hour, minute, second) hand angles in radians, measured clockwise from 12.

    `now` is a datetime. 0 points straight up, math.pi/2 points at 3, math.pi at 6.
    """
    # Each hand carries the fraction of the smaller unit, so all three glide:
    # the second hand sweeps (Apple-style) and the hour hand creeps toward the next number.
    seconds = now.second + now.microsecond / 1_000_000
    minutes = now.minute + seconds / 60
    hours = now.hour % 12 + minutes / 60
    return hours / 12 * math.tau, minutes / 60 * math.tau, seconds / 60 * math.tau


class ClockWidget(GlassWidget):
    key = "clock"
    title = "Clock"
    interval_ms = 50   # 20 fps, smooth enough for a sweeping second hand

    def _hand(self, cr, cx, cy, angle, r0, r1, width, color):
        dx, dy = math.sin(angle), -math.cos(angle)
        cr.set_source_rgba(*color)
        cr.set_line_width(width)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.move_to(cx + dx * r0, cy + dy * r0)
        cr.line_to(cx + dx * r1, cy + dy * r1)
        cr.stroke()

    def draw_background(self, cr, w, h):
        """Glass plus the dial (face, ticks, numerals), painted once into a surface and reused.
        Only the hands change every frame, so 20 fps no longer re-lays-out 13 strings each time."""
        key = (self._bg, self.ctx.theme, self.ctx.theme.dark, time.strftime("%Z"))
        if getattr(self, "_dial_key", None) != key:
            dial = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
            c = cairo.Context(dial)
            self.draw_glass(c, w, h)
            self._draw_dial(c, w, h)
            self._dial, self._dial_key = dial, key
        cr.set_source_surface(self._dial, 0, 0)
        cr.paint()

    def _draw_dial(self, cr, w, h):
        t = self.ctx.theme
        cx, cy = w / 2, h / 2
        R = min(w, h) / 2 - 11

        cr.set_source_rgba(*t.face)
        cr.arc(cx, cy, R, 0, TAU)
        cr.fill()

        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_width(1.1)
        cr.set_source_rgba(*t.fg3)
        for i in range(60):
            if i % 5:
                a = i * TAU / 60
                cr.move_to(cx + math.sin(a) * R * 0.92, cy - math.cos(a) * R * 0.92)
                cr.line_to(cx + math.sin(a) * R * 0.96, cy - math.cos(a) * R * 0.96)
        cr.stroke()

        for n in range(1, 13):
            a = n * TAU / 12
            text(cr, str(n), cx + math.sin(a) * R * 0.76, cy - math.cos(a) * R * 0.76,
                 R * 0.2, t.fg, weight=500, align="center", anchor="middle")
        text(cr, time.strftime("%Z"), cx, cy - R * 0.36, R * 0.12, t.fg2,
             weight=700, align="center", anchor="middle")

    def draw_content(self, cr, w, h):
        t = self.ctx.theme
        cx, cy = w / 2, h / 2
        R = min(w, h) / 2 - 11

        hour, minute, second = hand_angles(datetime.now())
        ink = t.fg
        # Apple-style hands: a thin neck from the centre, then a thick blade.
        for angle, length in ((hour, 0.5), (minute, 0.8)):
            self._hand(cr, cx, cy, angle, 0, R * 0.16, R * 0.035, ink)
            self._hand(cr, cx, cy, angle, R * 0.16, R * length, R * 0.08, ink)
        cr.set_source_rgba(*ink)
        cr.arc(cx, cy, R * 0.055, 0, TAU)
        cr.fill()
        self._hand(cr, cx, cy, second, -R * 0.18, R * 0.88, R * 0.022, t.orange)
        cr.set_source_rgba(*t.orange)
        cr.arc(cx, cy, R * 0.045, 0, TAU)
        cr.fill()
        cr.set_source_rgba(*t.face[:3], 1)
        cr.arc(cx, cy, R * 0.018, 0, TAU)
        cr.fill()
