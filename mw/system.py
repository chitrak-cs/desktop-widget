"""CPU / memory / disk / battery rings, in the style of the macOS Batteries widget."""
import cairo
import psutil

from .base import GlassWidget
from .draw import ring, rounded_rect, text


def _glyph(cr, kind, cx, cy, s, color, level=1.0, charging=False):
    cr.save()
    cr.push_group()   # isolate, so OPERATOR_CLEAR below can't punch through the card
    cr.set_source_rgba(*color)
    cr.set_line_width(max(1.2, s * 0.09))
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    if kind == "cpu":
        rounded_rect(cr, cx - s * 0.3, cy - s * 0.3, s * 0.6, s * 0.6, s * 0.1)
        cr.stroke()
        rounded_rect(cr, cx - s * 0.12, cy - s * 0.12, s * 0.24, s * 0.24, s * 0.04)
        cr.fill()
        for k in (-0.15, 0.0, 0.15):
            for (x0, y0, x1, y1) in ((k, -0.3, k, -0.45), (k, 0.3, k, 0.45),
                                     (-0.3, k, -0.45, k), (0.3, k, 0.45, k)):
                cr.move_to(cx + x0 * s, cy + y0 * s)
                cr.line_to(cx + x1 * s, cy + y1 * s)
        cr.stroke()
    elif kind == "memory":
        rounded_rect(cr, cx - s * 0.45, cy - s * 0.22, s * 0.9, s * 0.4, s * 0.06)
        cr.stroke()
        for k in (-0.25, -0.08, 0.09, 0.26):
            cr.rectangle(cx + (k - 0.05) * s, cy - s * 0.1, s * 0.1, s * 0.16)
        cr.fill()
        for k in (-0.3, -0.1, 0.1, 0.3):
            cr.move_to(cx + k * s, cy + s * 0.18)
            cr.line_to(cx + k * s, cy + s * 0.3)
        cr.stroke()
    elif kind == "disk":
        rounded_rect(cr, cx - s * 0.42, cy - s * 0.26, s * 0.84, s * 0.52, s * 0.1)
        cr.stroke()
        cr.move_to(cx - s * 0.42, cy + s * 0.04)
        cr.line_to(cx + s * 0.42, cy + s * 0.04)
        cr.stroke()
        cr.arc(cx + s * 0.24, cy + s * 0.15, s * 0.045, 0, 6.3)
        cr.fill()
    elif kind == "battery":
        rounded_rect(cr, cx - s * 0.4, cy - s * 0.2, s * 0.74, s * 0.4, s * 0.09)
        cr.stroke()
        rounded_rect(cr, cx + s * 0.38, cy - s * 0.08, s * 0.07, s * 0.16, s * 0.03)
        cr.fill()
        inner = s * 0.62 * max(0.05, min(1.0, level))
        rounded_rect(cr, cx - s * 0.34, cy - s * 0.14, inner, s * 0.28, s * 0.05)
        cr.fill()
        if charging:
            cr.set_operator(cairo.OPERATOR_CLEAR)
            cr.set_line_width(s * 0.12)
            bolt = ((0.04, -0.3), (-0.12, 0.04), (0.0, 0.04), (-0.06, 0.3), (0.14, -0.06), (0.02, -0.06))
            cr.move_to(cx + bolt[0][0] * s, cy + bolt[0][1] * s)
            for bx, by in bolt[1:]:
                cr.line_to(cx + bx * s, cy + by * s)
            cr.close_path()
            cr.stroke_preserve()
            cr.set_operator(cairo.OPERATOR_OVER)
            cr.set_source_rgba(*color)
            cr.fill()
    cr.pop_group_to_source()
    cr.paint()
    cr.restore()


class SystemWidget(GlassWidget):
    key = "system"
    title = "System"
    cols = 2
    interval_ms = 2000

    def setup(self):
        psutil.cpu_percent(None)   # first call only primes the counter
        self.cpu = self.mem = self.disk = 0.0
        self.battery = None

    def tick(self):
        self.cpu = psutil.cpu_percent(None)
        self.mem = psutil.virtual_memory().percent
        self.disk = psutil.disk_usage("/").percent
        b = psutil.sensors_battery()
        self.battery = (b.percent, bool(b.power_plugged)) if b else None

    def draw_content(self, cr, w, h):
        t = self.ctx.theme
        if self.battery:
            pct, plugged = self.battery
            batt = ("Battery", pct, t.green if plugged or pct >= 20 else t.red, "battery", plugged)
        else:
            batt = ("AC Power", None, t.green, "battery", True)
        items = (("CPU", self.cpu, t.blue, "cpu", False),
                 ("Memory", self.mem, t.purple, "memory", False),
                 ("Disk", self.disk, t.orange, "disk", False),
                 batt)
        pad = 10
        colw = (w - 2 * pad) / len(items)
        for i, (label, value, color, kind, charging) in enumerate(items):
            cx, cy = pad + colw * (i + 0.5), 64
            ring(cr, cx, cy, 27, 6, (value if value is not None else 100) / 100, color, t.track)
            level = (value or 100) / 100
            _glyph(cr, kind, cx, cy, 24, t.fg, level=level, charging=charging)
            shown = f"{round(value)}%" if value is not None else "—"
            text(cr, shown, cx, 104, 16, t.fg, weight=600, align="center")
            text(cr, label, cx, 127, 10.5, t.fg2, weight=600, align="center")
