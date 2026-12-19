"""Screen Time: how long you've used each app today, macOS-style.

Every 5 s it notes the focused app, unless you've been idle for 2+ minutes (GNOME's
idle monitor), and adds 5 s to that app and the current hour. Data stays on this
machine: ~/.local/share/macwidgets/screentime/YYYY-MM-DD.json, one small file per day.
"""
import json
import os
import time

from gi.repository import Gdk, Gio, GLib, Gtk, Wnck

from .base import GlassWidget
from .draw import hex_rgb, rounded_rect, text

SAMPLE_S = 5
IDLE_LIMIT_MS = 120_000
DATA_DIR = os.path.join(GLib.get_user_data_dir(), "macwidgets", "screentime")
APP_COLORS = [hex_rgb(c) for c in ("#0A84FF", "#5AC8FA", "#FF9F0A")]


def _fmt(seconds):
    m = int(seconds // 60)
    if 0 < seconds < 60:
        return "<1m"
    return f"{m // 60}h {m % 60:02d}m" if m >= 60 else f"{m}m"


class ScreenTimeWidget(GlassWidget):
    key = "screentime"
    title = "Screen Time"
    cols = 2
    interval_ms = SAMPLE_S * 1000

    def setup(self):
        os.makedirs(DATA_DIR, exist_ok=True)
        self.screen = Wnck.Screen.get_default()
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self._apps_by_wmclass = None
        self._app_cache = {}            # (WM instance, WM class) -> (key, name, icon)
        self._icons = {}
        self._day = None
        self._dirty_since = 0.0
        self._load_today()

    # ------------------------------------------------------------ storage
    def _path(self, day):
        return os.path.join(DATA_DIR, f"{day}.json")

    def _load_today(self):
        self._day = time.strftime("%Y-%m-%d")
        try:
            with open(self._path(self._day)) as f:
                self.data = json.load(f)
        except (OSError, ValueError):
            self.data = {}
        self.data.setdefault("apps", {})
        self.data.setdefault("hours", {})
        self.data.setdefault("names", {})

    def _save(self):
        tmp = self._path(self._day) + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.data, f)
        os.replace(tmp, self._path(self._day))
        self._dirty_since = 0.0

    def shutdown(self):
        if self._dirty_since:
            self._save()

    # ------------------------------------------------------------ sampling
    def _idle_ms(self):
        try:
            return self.bus.call_sync("org.gnome.Mutter.IdleMonitor", "/org/gnome/Mutter/IdleMonitor/Core",
                                      "org.gnome.Mutter.IdleMonitor", "GetIdletime", None,
                                      GLib.VariantType("(t)"), Gio.DBusCallFlags.NONE, 300, None).unpack()[0]
        except GLib.Error:
            return 0

    def _app_for(self, win):
        """WM_CLASS -> (stable key, display name, icon string) via the app's .desktop entry."""
        group = win.get_class_group_name() or ""
        instance = win.get_class_instance_name() or ""
        if self._apps_by_wmclass is None:
            self._apps_by_wmclass = {}
            for info in Gio.AppInfo.get_all():
                wm = info.get_startup_wm_class() if isinstance(info, Gio.DesktopAppInfo) else None
                if wm:
                    self._apps_by_wmclass[wm.lower()] = info
        cache_key = (instance, group)
        hit = self._app_cache.get(cache_key)
        if hit:
            return hit
        info = None
        for candidate in (instance, group):
            if not candidate:
                continue
            info = self._apps_by_wmclass.get(candidate.lower())
            for name in (candidate, candidate.lower()):
                if not info:
                    try:   # PyGObject raises (not None) when there's no such .desktop file
                        info = Gio.DesktopAppInfo.new(f"{name}.desktop")
                    except TypeError:
                        info = None
            if info:
                break
        key = (info.get_id() if info else None) or group or instance or "Unknown"
        name = info.get_display_name() if info else (group or instance or "Unknown")
        icon = info.get_icon().to_string() if info and info.get_icon() else ""
        self._app_cache[cache_key] = (key, name, icon)   # one lookup per app, not one every sample
        return key, name, icon

    def tick(self):
        if time.strftime("%Y-%m-%d") != self._day:   # midnight: close out yesterday
            self._save()
            self._load_today()
        if self._idle_ms() > IDLE_LIMIT_MS:
            return False
        self.screen.force_update()
        win = self.screen.get_active_window()
        if win is None or win.is_skip_tasklist() or win.get_window_type() != Wnck.WindowType.NORMAL:
            return False                              # desktop, widgets, panels: not app time
        key, name, icon = self._app_for(win)
        hour = str(time.localtime().tm_hour)
        self.data["apps"][key] = self.data["apps"].get(key, 0) + SAMPLE_S
        per_hour = self.data["hours"].setdefault(hour, {})
        per_hour[key] = per_hour.get(key, 0) + SAMPLE_S
        self.data["names"][key] = [name, icon]
        now = time.monotonic()
        if not self._dirty_since:
            self._dirty_since = now
        elif now - self._dirty_since > 60:            # write at most once a minute
            self._save()
        return True

    # ------------------------------------------------------------ drawing
    def _icon_pixbuf(self, icon, size):
        if icon not in self._icons:
            pixbuf = None
            try:
                info = Gtk.IconTheme.get_default().lookup_by_gicon(
                    Gio.Icon.new_for_string(icon), size, Gtk.IconLookupFlags.FORCE_SIZE)
                pixbuf = info.load_icon() if info else None
            except (GLib.Error, TypeError):
                pass
            self._icons[icon] = pixbuf
        return self._icons[icon]

    def draw_content(self, cr, w, h):
        t = self.ctx.theme
        apps = sorted(self.data["apps"].items(), key=lambda kv: -kv[1])
        top = [k for k, _ in apps[:3]]
        total = sum(self.data["apps"].values())

        text(cr, "SCREEN TIME", 16, 14, 10, t.fg2, weight=700)
        text(cr, _fmt(total) if total else "0m", 15, 28, 26, t.fg, weight=600)

        for r, key in enumerate(top):                 # top three apps
            y = 72 + r * 26
            name, icon = self.data["names"].get(key, [key, ""])
            pixbuf = self._icon_pixbuf(icon, 18) if icon else None
            if pixbuf:
                Gdk.cairo_set_source_pixbuf(cr, pixbuf, 16, y)
                cr.paint()
            else:
                rounded_rect(cr, 16, y, 18, 18, 5)
                cr.set_source_rgba(*APP_COLORS[r])
                cr.fill()
            text(cr, name, 41, y + 9, 11.5, t.fg, weight=600, anchor="middle", max_width=88)
            text(cr, _fmt(self.data["apps"][key]), 172, y + 9, 11, t.fg2, weight=500,
                 align="right", anchor="middle")
            cr.set_source_rgba(*APP_COLORS[r])
            cr.arc(37, y + 16, 3, 0, 6.2832)          # colour key for the chart
            cr.fill()
        if not top:
            text(cr, "Tracking starts now —\nuse your apps as usual", 16, 76, 11, t.fg2, weight=500)

        # hourly chart, stacked by the top three apps (rest in grey)
        cx0, cx1, base, top_y = 190, w - 14, h - 32, 20
        slot = (cx1 - cx0) / 24
        bw = slot * 0.62
        cr.set_source_rgba(*t.fg[:3], 0.08)
        for frac in (0.5, 1.0):
            cr.rectangle(cx0, base - (base - top_y) * frac, cx1 - cx0, 1)
        cr.fill()
        now_hour = time.localtime().tm_hour
        for hr in range(24):
            seg = self.data["hours"].get(str(hr), {})
            x = cx0 + hr * slot + (slot - bw) / 2
            y = base
            parts = [(seg.get(k, 0), APP_COLORS[i]) for i, k in enumerate(top)]
            parts.append((sum(v for k, v in seg.items() if k not in top), (*t.fg[:3], 0.35)))
            for secs, color in parts:
                if secs <= 0:
                    continue
                bh = (base - top_y) * min(secs, 3600) / 3600
                cr.set_source_rgba(*color)
                cr.rectangle(x, y - bh, bw, bh)
                cr.fill()
                y -= bh
            if hr == now_hour and not seg:
                cr.set_source_rgba(*t.fg[:3], 0.25)
                rounded_rect(cr, x, base - 2, bw, 2, 1)
                cr.fill()
        for hr, label in ((0, "12a"), (6, "6a"), (12, "12p"), (18, "6p")):
            text(cr, label, cx0 + hr * slot, base + 6, 9, t.fg3, weight=600)
        text(cr, "60m", cx1, top_y - 13, 8.5, t.fg3, weight=600, align="right")
