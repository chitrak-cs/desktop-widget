"""Shared app context, theme palette and the GlassWidget window every widget derives from."""
import json
import os
import traceback

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402
from PIL import Image, ImageDraw, ImageFilter  # noqa: E402

from .draw import hex_rgb, rounded_rect  # noqa: E402
from .glass import Backdrop, pil_to_surface  # noqa: E402

SHADOW = 24   # transparent margin around the card that holds the drop shadow
RADIUS = 22   # macOS widget corner radius

DEFAULT_CONFIG = {
    # Order = default layout: two-column blocks filled top to bottom, smalls side by side.
    "widgets": ["clock", "calendar", "nowplaying", "pairplay", "system", "weather", "claude",
                "netspeed", "devports", "visualizer", "todo", "screentime", "github"],
    "appearance": "auto",          # auto (follow GNOME dark style) | light | dark
    "finish": "mirror",            # mirror (glossy, chrome edge) | glass (plain frosted)
    "unit": 170,                   # size of a small widget, in px
    "gap": 18,
    "anchor": "left",              # left | right: which screen edge the default layout hugs
    "margin": [24, 24],            # [from that edge, from the top] of the work area, in px
    "snap_to_grid": True,          # dropped widgets settle into the nearest free grid cell
    "week_starts_on": "sunday",
    "clock_24h": False,
    "todo_file": "todo.md",        # relative to this folder, or an absolute / ~ path
    "weather": {"city": "", "latitude": None, "longitude": None, "units": "celsius"},
}
STATE_PATH = os.path.join(GLib.get_user_config_dir(), "macwidgets", "state.json")


def _load_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    os.replace(tmp, path)


class Theme:
    def __init__(self, dark):
        self.dark = dark
        if dark:
            self.tint = (0.10, 0.10, 0.12, 0.50)
            self.fg, self.fg2, self.fg3 = (1, 1, 1, 0.95), (1, 1, 1, 0.58), (1, 1, 1, 0.34)
            self.track, self.border = (1, 1, 1, 0.13), (1, 1, 1, 0.13)
            self.face = (0.08, 0.08, 0.09, 0.90)
            names = ("#FF453A", "#FF9F0A", "#FFD60A", "#30D158", "#0A84FF", "#BF5AF2")
        else:
            self.tint = (1, 1, 1, 0.52)
            self.fg, self.fg2, self.fg3 = (0, 0, 0, 0.86), (0, 0, 0, 0.52), (0, 0, 0, 0.32)
            self.track, self.border = (0, 0, 0, 0.08), (1, 1, 1, 0.50)
            self.face = (1, 1, 1, 0.94)
            names = ("#FF3B30", "#FF9500", "#FFCC00", "#34C759", "#007AFF", "#AF52DE")
        self.red, self.orange, self.yellow, self.green, self.blue, self.purple = map(hex_rgb, names)


class Context:
    """Everything the widgets share: config, saved state, wallpaper backdrop, theme."""

    def __init__(self, app, app_dir):
        self.app = app
        self.config_path = os.path.join(app_dir, "config.json")
        user = _load_json(self.config_path, {})
        self.config = {**DEFAULT_CONFIG, **user}
        self.config["weather"] = {**DEFAULT_CONFIG["weather"], **user.get("weather", {})}
        if not os.path.exists(self.config_path):
            self.save_config()
        self.state = _load_json(STATE_PATH, {})
        self.state.setdefault("positions", {})
        self.unit, self.gap = int(self.config["unit"]), int(self.config["gap"])
        self.backdrop = Backdrop()
        self.iface = Gio.Settings.new("org.gnome.desktop.interface")
        self.iface.connect("changed::color-scheme", lambda *_: self.update_theme())
        self.theme = Theme(self._is_dark())
        self.widgets = []
        self._save_id = 0

    def _is_dark(self):
        mode = self.config.get("appearance", "auto")
        if mode in ("light", "dark"):
            return mode == "dark"
        return self.iface.get_string("color-scheme") == "prefer-dark"

    def update_theme(self):
        self.theme = Theme(self._is_dark())
        for w in self.widgets:
            w.queue_draw()

    def save_config(self):
        _write_json(self.config_path, self.config)

    def save_state_soon(self):
        if self._save_id:
            GLib.source_remove(self._save_id)
        self._save_id = GLib.timeout_add(800, self._save_state)

    def _save_state(self):
        self._save_id = 0
        _write_json(STATE_PATH, self.state)
        return False


class GlassWidget(Gtk.Window):
    key = "widget"
    title = "Widget"
    cols, rows = 1, 1
    interval_ms = 1000

    def __init__(self, app, ctx):
        super().__init__(application=app)
        self.ctx = ctx
        self.cw = ctx.unit * self.cols + ctx.gap * (self.cols - 1)
        self.ch = ctx.unit * self.rows + ctx.gap * (self.rows - 1)
        self.hotspots = []
        self._bg = None
        self._shadow = None
        self._last_pos = None
        self._glass_pending = False
        self._settle_timer = None
        self._dragging = False

        W, H = self.cw + 2 * SHADOW, self.ch + 2 * SHADOW
        self.set_title(f"{self.title} widget")
        self.set_decorated(False)
        self.set_app_paintable(True)
        self.set_resizable(False)
        self.set_default_size(W, H)
        self.set_size_request(W, H)
        # Desktop-widget behaviour: below every app window, on all workspaces,
        # hidden from the dock, Alt+Tab and the overview, never steals focus.
        self.set_keep_below(True)
        self.stick()
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_accept_focus(False)
        screen = self.get_screen()
        if screen.get_rgba_visual() is not None and screen.is_composited():
            self.set_visual(screen.get_rgba_visual())

        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.connect("draw", lambda _w, cr: self.render(cr) or True)
        self.connect("button-press-event", self._on_press)
        self.connect("configure-event", self._on_configure)
        self.connect("realize", self._on_realize)
        ctx.backdrop.on_change(self.refresh_glass)

        self.setup()
        self._safe_tick()
        if self.interval_ms:
            GLib.timeout_add(self.interval_ms, self._on_timer)

    # ------------------------------------------------------------ subclass API
    def setup(self):
        pass

    def tick(self):
        """Refresh data. Called every interval_ms before the widget is redrawn."""

    def draw_content(self, cr, w, h):
        raise NotImplementedError

    def draw_background(self, cr, w, h):
        self.draw_glass(cr, w, h)

    def menu_items(self):
        return []

    def shutdown(self):
        """Called once when the app quits: stop helpers, flush data."""

    def add_hotspot(self, x, y, w, h, callback):
        self.hotspots.append((x, y, w, h, callback))

    # ------------------------------------------------------------ placement
    def place(self, x, y):
        """Move so the card's top-left (not the shadow margin) lands on screen point (x, y)."""
        self.move(int(x) - SHADOW, int(y) - SHADOW)

    def _card_origin(self):
        gw = self.get_window()
        if gw is None:
            return None
        origin = gw.get_origin()          # (ok, x, y) in PyGObject
        return origin[-2] + SHADOW, origin[-1] + SHADOW

    def _on_realize(self, *_):
        try:  # clicks on the transparent shadow margin fall through to the desktop
            self.input_shape_combine_region(
                cairo.Region(cairo.RectangleInt(SHADOW, SHADOW, self.cw, self.ch)))
        except Exception:
            pass

    def _on_configure(self, *_):
        if not self._glass_pending:
            self._glass_pending = True
            GLib.idle_add(self._update_glass)
        if self._settle_timer:                    # moves keep coming while a drag is under way
            GLib.source_remove(self._settle_timer)
        self._settle_timer = GLib.timeout_add(350, self._settle)
        return False

    def _settle(self):
        """Runs once moves stop. The app owns positions: a drag by the user snaps to the nearest
        free grid cell and is saved; any other move (a GNOME Shell restart re-managing windows,
        a monitor change) is undone by going back to the saved cell."""
        pointer = self.get_display().get_default_seat().get_pointer()
        mask = self.get_screen().get_root_window().get_device_position(pointer)[3]
        if mask & Gdk.ModifierType.BUTTON1_MASK:
            return True                           # button still held: check again shortly
        self._settle_timer = None
        pos = self._card_origin()
        if pos is None:
            return False
        saved = self.ctx.state["positions"].get(self.key)
        if self._dragging:
            self._dragging = False
            target = list(self.ctx.app.snap_position(self, pos))
            self.ctx.state["positions"][self.key] = target
            self.ctx.save_state_soon()
        elif saved:
            target = saved
        else:
            return False
        if tuple(target) != tuple(pos):
            self.place(*target)
        return False

    def _update_glass(self):
        self._glass_pending = False
        pos = self._card_origin()
        if pos is None or (pos == self._last_pos and self._bg is not None):
            return False
        self._last_pos = pos
        mon = self.get_display().get_monitor_at_point(pos[0] + self.cw // 2, pos[1] + self.ch // 2)
        self._bg = self.ctx.backdrop.patch(mon.get_geometry(), pos[0], pos[1], self.cw, self.ch)
        self.queue_draw()
        return False

    def refresh_glass(self):
        self._bg = None
        self._on_configure()
        self.queue_draw()

    # ------------------------------------------------------------ painting
    def _make_shadow(self):
        W, H = self.cw + 2 * SHADOW, self.ch + 2 * SHADOW
        mask = Image.new("L", (W, H), 0)
        ImageDraw.Draw(mask).rounded_rectangle(
            (SHADOW, SHADOW + 6, SHADOW + self.cw, SHADOW + self.ch + 6), RADIUS, fill=105)
        shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        shadow.putalpha(mask.filter(ImageFilter.GaussianBlur(11)))
        return pil_to_surface(shadow)

    def draw_glass(self, cr, w, h):
        if self._bg is not None:
            cr.set_source_surface(self._bg, 0, 0)
            cr.paint()
        else:
            cr.set_source_rgba(0.35, 0.35, 0.4, 1)
            cr.paint()
        cr.set_source_rgba(*self.ctx.theme.tint)
        cr.paint()

    def render(self, cr, clear=True):
        if clear:   # windows start with garbage; the preview canvas must keep what's under us
            cr.set_operator(cairo.OPERATOR_SOURCE)
            cr.set_source_rgba(0, 0, 0, 0)
            cr.paint()
            cr.set_operator(cairo.OPERATOR_OVER)
        if self._shadow is None:
            self._shadow = self._make_shadow()
        cr.set_source_surface(self._shadow, 0, 0)
        cr.paint()

        cr.save()
        cr.translate(SHADOW, SHADOW)
        rounded_rect(cr, 0, 0, self.cw, self.ch, RADIUS)
        cr.clip()
        self.hotspots = []
        mirror = self.ctx.config.get("finish", "mirror") == "mirror"
        try:
            self.draw_background(cr, self.cw, self.ch)
            self.draw_content(cr, self.cw, self.ch)
            if mirror:
                self._draw_mirror(cr, self.cw, self.ch)
        except Exception:
            traceback.print_exc()
        cr.restore()

        cr.save()
        cr.translate(SHADOW, SHADOW)
        rounded_rect(cr, 0.5, 0.5, self.cw - 1, self.ch - 1, RADIUS - 0.5)
        if mirror:   # chrome edge: lit at the top-left, a second glint bottom-right
            dark = self.ctx.theme.dark
            edge = cairo.LinearGradient(0, 0, self.cw, self.ch)
            edge.add_color_stop_rgba(0.0, 1, 1, 1, 0.70 if dark else 0.95)
            edge.add_color_stop_rgba(0.35, 1, 1, 1, 0.10)
            edge.add_color_stop_rgba(0.75, 1, 1, 1, 0.05)
            edge.add_color_stop_rgba(1.0, 1, 1, 1, 0.40)
            cr.set_source(edge)
            cr.set_line_width(1.3)
        else:
            cr.set_source_rgba(*self.ctx.theme.border)
            cr.set_line_width(1)
        cr.stroke()
        cr.restore()

    def _draw_mirror(self, cr, w, h):
        """The mirror finish never changes for a card, so it's painted once and reused:
        clock and visualizer redraw 20-30 times a second."""
        key = (w, h, self.ctx.theme.dark)
        if getattr(self, "_mirror_key", None) != key:
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
            self._paint_mirror(cairo.Context(surf), w, h)
            self._mirror, self._mirror_key = surf, key
        cr.set_source_surface(self._mirror, 0, 0)
        cr.paint()

    def _paint_mirror(self, cr, w, h):
        """Polished-glass finish painted over the card: top gloss, reflection streaks, darker foot."""
        dark = self.ctx.theme.dark
        gloss = cairo.LinearGradient(0, 0, 0, h * 0.55)
        gloss.add_color_stop_rgba(0, 1, 1, 1, 0.15 if dark else 0.30)
        gloss.add_color_stop_rgba(1, 1, 1, 1, 0)
        cr.set_source(gloss)
        cr.paint()
        streak = cairo.LinearGradient(0, 0, w, h)   # iso-lines run "/" across the card
        for offset, alpha in ((0.16, 0), (0.25, 0.09), (0.33, 0), (0.39, 0), (0.43, 0.05), (0.47, 0)):
            streak.add_color_stop_rgba(offset, 1, 1, 1, alpha if dark else alpha * 1.6)
        cr.set_source(streak)
        cr.paint()
        foot = cairo.LinearGradient(0, h * 0.6, 0, h)
        foot.add_color_stop_rgba(0, 0, 0, 0, 0)
        foot.add_color_stop_rgba(1, 0, 0, 0, 0.18 if dark else 0.06)
        cr.set_source(foot)
        cr.paint()

    # ------------------------------------------------------------ input
    def _safe_tick(self):
        try:
            return self.tick()
        except Exception:
            traceback.print_exc()

    def _on_timer(self):
        if self._safe_tick() is not False:   # tick() returns False when nothing changed
            self.queue_draw()
        return True

    def _on_press(self, _w, ev):
        if ev.type != Gdk.EventType.BUTTON_PRESS:   # ignore the extra double-click events
            return True
        if ev.button == 3:
            self._popup_menu(ev)
            return True
        if ev.button == 1:
            x, y = ev.x - SHADOW, ev.y - SHADOW
            for (hx, hy, hw, hh, callback) in self.hotspots:
                if hx <= x <= hx + hw and hy <= y <= hy + hh:
                    callback()
                    return True
            if not self.ctx.state.get("locked"):
                self._dragging = True             # only moves the user makes get snapped and saved
                self.begin_move_drag(ev.button, int(ev.x_root), int(ev.y_root), ev.time)
        return True

    def _popup_menu(self, ev):
        menu = Gtk.Menu()

        def add(label, callback):
            item = Gtk.MenuItem(label=label)
            item.connect("activate", lambda *_: callback())
            menu.append(item)

        own = self.menu_items()
        for label, callback in own:
            add(label, callback)
        if own:
            menu.append(Gtk.SeparatorMenuItem())

        lock = Gtk.CheckMenuItem(label="Lock Widget Positions")
        lock.set_active(bool(self.ctx.state.get("locked")))
        lock.connect("toggled", lambda item: self._set_locked(item.get_active()))
        menu.append(lock)
        add("Reset Layout", self.ctx.app.reset_layout)

        appearance = Gtk.MenuItem(label="Appearance")
        sub, group = Gtk.Menu(), None
        for mode in ("auto", "light", "dark"):
            radio = Gtk.RadioMenuItem.new_with_label_from_widget(group, mode.capitalize())
            group = group or radio
            radio.set_active(self.ctx.config.get("appearance") == mode)
            radio.connect("toggled", lambda item, m=mode: item.get_active() and self._set_appearance(m))
            sub.append(radio)
        appearance.set_submenu(sub)
        menu.append(appearance)

        menu.append(Gtk.SeparatorMenuItem())
        add("Edit config.json…", lambda: Gio.AppInfo.launch_default_for_uri(
            GLib.filename_to_uri(self.ctx.config_path), None))
        add("Quit Widgets", self.ctx.app.quit)
        menu.show_all()
        menu.attach_to_widget(self, None)
        menu.popup_at_pointer(ev)
        self._menu = menu  # keep a reference while it is open

    def _set_locked(self, locked):
        self.ctx.state["locked"] = locked
        self.ctx.save_state_soon()

    def _set_appearance(self, mode):
        self.ctx.config["appearance"] = mode
        self.ctx.save_config()
        self.ctx.update_theme()
