"""Application entry: builds the widgets, lays them out, persists positions."""
import argparse
import signal
import sys

import cairo
from gi.repository import Gdk, Gio, GLib, Gtk

from .base import SHADOW, Context
from .calendar_widget import CalendarWidget
from .claude_widget import ClaudeWidget
from .devports import DevPortsWidget
from .clock import ClockWidget
from .github import GitHubWidget
from .glass import pil_to_surface
from .netspeed import NetSpeedWidget
from .nowplaying import NowPlayingWidget
from .pairplay import PairPlayWidget
from .screentime import ScreenTimeWidget
from .system import SystemWidget
from .todo import TodoWidget
from .visualizer import VisualizerWidget
from .weather import WeatherWidget

REGISTRY = {cls.key: cls for cls in (ClockWidget, CalendarWidget, WeatherWidget, NowPlayingWidget, SystemWidget, ClaudeWidget,
                                       GitHubWidget, VisualizerWidget, TodoWidget, ScreenTimeWidget,
                                       NetSpeedWidget, DevPortsWidget, PairPlayWidget)}


class WidgetsApp(Gtk.Application):
    def __init__(self, app_dir, preview=None):
        super().__init__(application_id="io.github.macwidgets.Desktop",
                         flags=Gio.ApplicationFlags.FLAGS_NONE)
        self.app_dir = app_dir
        self.preview = preview
        self.ctx = None

    def do_activate(self):
        if self.ctx:                       # second launch: we're already running
            return
        self.hold()
        self.ctx = Context(self, self.app_dir)
        for key in self.ctx.config["widgets"]:
            if key in REGISTRY:
                self.ctx.widgets.append(REGISTRY[key](self, self.ctx))
            else:
                print(f"macwidgets: unknown widget {key!r} in config.json", file=sys.stderr)
        self.layout(reset=False)
        if self.preview:
            GLib.timeout_add(2500, self._render_preview)
            return
        for w in self.ctx.widgets:
            w.show_all()

    # ------------------------------------------------------------ layout
    # ------------------------------------------------------------ grid
    # Every widget sits on one grid: cells are `unit` px with `gap` px between them, starting
    # `margin` px in from the anchor edge and the top of the work area. Startup, Reset Layout
    # and dragging all go through it, so the layout stays uniform.
    def _workarea(self):
        display = Gdk.Display.get_default()
        return (display.get_primary_monitor() or display.get_monitor(0)).get_workarea()

    def _grid(self, area):
        """Screen x of every grid column (ascending) and y of every row."""
        mx, my = self.ctx.config["margin"]
        unit, gap = self.ctx.unit, self.ctx.gap
        pitch = unit + gap
        ncols = max(1, (area.width - 2 * mx + gap) // pitch)
        nrows = max(1, (area.height - 2 * my + gap) // pitch)
        if self.ctx.config.get("anchor") == "right":
            xs = [area.x + area.width - mx - unit - c * pitch for c in range(ncols)][::-1]
        else:
            xs = [area.x + mx + c * pitch for c in range(ncols)]
        return xs, [area.y + my + r * pitch for r in range(nrows)]

    def _free(self, x, y, w, taken):
        g = self.ctx.gap - 1   # rects exactly one gap apart don't count as overlapping
        return not any(x < tx + tw + g and tx < x + w.cw + g and y < ty + th + g and ty < y + w.ch + g
                       for (tx, ty, tw, th) in taken)

    def _find_slot(self, w, taken, area):
        """First free cell, filling two-column blocks top to bottom, from the anchor edge inwards."""
        xs, ys = self._grid(area)
        n, right = len(xs), self.ctx.config.get("anchor") == "right"
        for block in range(n // 2):
            first = n - 2 - 2 * block if right else 2 * block
            for y in ys[:len(ys) - w.rows + 1]:
                for c in ((first,) if w.cols >= 2 else (first, first + 1)):
                    if self._free(xs[c], y, w, taken):
                        return xs[c], y
        return xs[0], ys[0]   # no room left: stack at the corner, the user can drag it

    def _nearest_cell(self, w, x, y, taken, area):
        xs, ys = self._grid(area)
        cells = [(cx, cy) for cx in xs[:len(xs) - w.cols + 1] for cy in ys[:len(ys) - w.rows + 1]]
        cells.sort(key=lambda c: (c[0] - x) ** 2 + (c[1] - y) ** 2)
        return next(((cx, cy) for cx, cy in cells if self._free(cx, cy, w, taken)), (x, y))

    def snap_position(self, w, pos):
        """Where a widget dropped at card position `pos` should settle: the nearest free cell."""
        if not self.ctx.config.get("snap_to_grid", True):
            return pos
        positions = self.ctx.state["positions"]
        taken = [(*positions[o.key], o.cw, o.ch) for o in self.ctx.widgets
                 if o is not w and o.key in positions]
        return self._nearest_cell(w, pos[0], pos[1], taken, self._workarea())

    def _on_screen(self, x, y, w):
        display = Gdk.Display.get_default()
        for i in range(display.get_n_monitors()):
            g = display.get_monitor(i).get_geometry()
            if g.x <= x and g.y <= y and x + w.cw <= g.x + g.width and y + w.ch <= g.y + g.height:
                return True
        return False

    def layout(self, reset):
        """Saved positions win (snapped to the grid); widgets without one go to the first free cell."""
        area = self._workarea()
        snap = self.ctx.config.get("snap_to_grid", True)
        saved = {} if reset else self.ctx.state["positions"]
        taken, pending = [], []
        for w in self.ctx.widgets:
            pos = saved.get(w.key)
            if pos and self._on_screen(pos[0], pos[1], w):
                self._put(w, self._nearest_cell(w, pos[0], pos[1], taken, area) if snap else pos, taken)
            else:
                pending.append(w)
        for w in pending:
            self._put(w, self._find_slot(w, taken, area), taken)

    def _put(self, w, pos, taken):
        w.place(*pos)
        w.preview_pos = tuple(pos)
        self.ctx.state["positions"][w.key] = list(pos)
        self.ctx.save_state_soon()
        taken.append((pos[0], pos[1], w.cw, w.ch))

    def do_shutdown(self):
        for w in (self.ctx.widgets if self.ctx else []):
            try:
                w.shutdown()
            except Exception:
                pass
        Gtk.Application.do_shutdown(self)

    def reset_layout(self):
        self.ctx.state["positions"] = {}
        self.layout(reset=True)

    # ------------------------------------------------------------ preview
    def _render_preview(self):
        """Paint every widget over the wallpaper into a PNG, without opening windows."""
        display = Gdk.Display.get_default()
        geo = (display.get_primary_monitor() or display.get_monitor(0)).get_geometry()
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, geo.width, geo.height)
        cr = cairo.Context(surface)
        wall = self.ctx.backdrop
        cr.set_source_surface(pil_to_surface(wall.fitted(geo.width, geo.height)), 0, 0)
        cr.paint()
        for w in self.ctx.widgets:
            x, y = w.preview_pos
            w._bg = wall.patch(geo, x, y, w.cw, w.ch)
            cr.save()
            cr.translate(x - geo.x - SHADOW, y - geo.y - SHADOW)
            w.render(cr, clear=False)
            cr.restore()
        surface.write_to_png(self.preview)
        print(f"preview written to {self.preview}")
        self.quit()
        return False


def main(app_dir):
    parser = argparse.ArgumentParser(description="macOS-style desktop widgets for GNOME")
    parser.add_argument("--preview", metavar="PNG", help="render the widgets over the wallpaper to a PNG and exit")
    args = parser.parse_args()
    app = WidgetsApp(app_dir, preview=args.preview)
    if args.preview:   # a preview must not hand off to an already-running instance
        app.set_flags(Gio.ApplicationFlags.NON_UNIQUE)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, lambda: app.quit() or False)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda: app.quit() or False)
    return app.run([sys.argv[0]])
