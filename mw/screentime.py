"""Screen Time: how long you've used each app today, macOS-style.

Every 5 s it adds the time since the last sample to the focused app and the current hour.
It doesn't count while the screen is locked, or once you've been idle for 2+ minutes,
unless an app is keeping the screen awake (a video playing). When you go idle, the
minutes you were already away are taken back off. Data stays on this machine:
~/.local/share/macwidgets/screentime/YYYY-MM-DD.json, one small file per day.
"""
import collections
import json
import os
import shlex
import time

from gi.repository import Gdk, Gio, GLib, Gtk, Wnck

from .base import GlassWidget
from .draw import hex_rgb, rounded_rect, text

SAMPLE_S = 5
IDLE_LIMIT_MS = 120_000
INHIBIT_IDLE = 8          # GNOME SessionManager flag: "don't go idle" (video players set it)
# Trailing words that only make a name long: "Brave Web Browser" -> "Brave".
NAME_TAILS = (" web browser", " browser", " media player", " remote desktop client", " desktop")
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
        self._index = None              # lookup tables over every installed .desktop entry
        self._index_at = 0.0
        self._app_cache = {}            # (WM instance, WM class, pid) -> (key, name, icon)
        self._recent = collections.deque(maxlen=IDLE_LIMIT_MS // 1000 // SAMPLE_S + 4)
        self._last_sample = None        # monotonic time of the last sample
        self._was_idle = False
        self._icons = {}
        self._day = None
        self._dirty_since = 0.0
        self._load_today()
        self._build_index()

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
        self._merge_aliases()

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
    def _dbus(self, name, path, iface, method, args, reply, default):
        try:
            return self.bus.call_sync(name, path, iface, method, args, GLib.VariantType(reply),
                                      Gio.DBusCallFlags.NONE, 300, None).unpack()[0]
        except GLib.Error:
            return default

    def _idle_ms(self):
        return self._dbus("org.gnome.Mutter.IdleMonitor", "/org/gnome/Mutter/IdleMonitor/Core",
                          "org.gnome.Mutter.IdleMonitor", "GetIdletime", None, "(t)", 0)

    def _locked(self):
        return self._dbus("org.gnome.ScreenSaver", "/org/gnome/ScreenSaver", "org.gnome.ScreenSaver",
                          "GetActive", None, "(b)", False)

    def _kept_awake(self):
        """True while an app inhibits idle, e.g. a video playing in VLC or a browser."""
        return self._dbus("org.gnome.SessionManager", "/org/gnome/SessionManager",
                          "org.gnome.SessionManager", "IsInhibited",
                          GLib.Variant("(u)", (INHIBIT_IDLE,)), "(b)", False)

    # ------------------------------------------------------------ app lookup
    def _build_index(self):
        """Every way a window can point at its .desktop entry: StartupWMClass, the file name
        (whole, or its last dotted part, so "Evince" finds org.gnome.Evince.desktop), and
        the program the entry runs (so a ChatGPT window finds chatgpt.desktop)."""
        wmclass, ids, tails, execs = {}, {}, {}, {}
        hidden_wm = []
        for info in Gio.AppInfo.get_all():
            if not isinstance(info, Gio.DesktopAppInfo):
                continue
            hidden = info.get_nodisplay()
            app_id = (info.get_id() or "")[:-len(".desktop")].lower()
            wm = (info.get_startup_wm_class() or "").lower()
            if wm and (wm not in wmclass or not hidden):
                wmclass[wm] = info
            if wm and hidden:
                hidden_wm.append((info.get_id(), wm))
            for table, k in ((ids, app_id), (tails, app_id.rsplit(".", 1)[-1]),
                             (tails, app_id.split("_", 1)[0])):     # snaps: spotify_spotify
                if k and (k not in table or not hidden):              # prefer entries shown in menus
                    table[k] = info
            try:
                argv = shlex.split(info.get_commandline() or "")
            except ValueError:
                argv = []
            if argv and os.path.basename(argv[0]) not in ("env", "flatpak", "snap", "sh", "bash"):
                k = os.path.basename(argv[0]).lower()
                if k not in execs or not hidden:
                    execs[k] = info
        self._index = (wmclass, ids, tails, execs)
        self._index_at = time.monotonic()
        # Hidden twins of a visible entry (com.google.Chrome vs google-chrome) were used as
        # keys before; fold their time into the visible one so an app never shows up twice.
        self._aliases = {hid: wmclass[wm].get_id() for hid, wm in hidden_wm
                         if wmclass[wm].get_id() != hid}
        self._merge_aliases()

    def _merge_aliases(self):
        for old, new in getattr(self, "_aliases", {}).items():
            if old not in self.data["apps"]:
                continue
            self.data["apps"][new] = self.data["apps"].get(new, 0) + self.data["apps"].pop(old)
            for per_hour in self.data["hours"].values():
                if old in per_hour:
                    per_hour[new] = per_hour.get(new, 0) + per_hour.pop(old)
            name = self.data["names"].pop(old, None)
            self.data["names"].setdefault(new, name or [new, ""])
            self._mark_dirty()

    def _find_info(self, instance, group, pid):
        wmclass, ids, tails, execs = self._index
        names = []
        for raw in (instance, group):
            raw = raw.strip()
            if raw:
                names += [raw.lower(), raw.split()[0].lower()]   # "chatgpt (/home/…)" -> "chatgpt"
        for table in (wmclass, ids, tails):
            for n in names:
                if n in table:
                    return table[n]
        exe = ""
        try:
            exe = os.path.basename(os.readlink(f"/proc/{pid}/exe")).lower() if pid else ""
        except OSError:
            pass
        for n in [exe] + names:
            if n and n in execs:
                return execs[n]
        return None

    @staticmethod
    def _short(name):
        low = name.lower()
        for tail in NAME_TAILS:
            if low.endswith(tail) and len(name) > len(tail) + 2:
                return name[:-len(tail)]
        return name

    def _app_for(self, win):
        """Window -> (stable key, display name, icon string) via the app's .desktop entry."""
        group = win.get_class_group_name() or ""
        instance = win.get_class_instance_name() or ""
        pid = win.get_pid()
        cache_key = (instance, group, pid)
        hit = self._app_cache.get(cache_key)
        if hit:
            return hit
        if self._index is None:
            self._build_index()
        info = self._find_info(instance, group, pid)
        if info is None and time.monotonic() - self._index_at > 60:
            self._build_index()                     # maybe installed since we last looked
            info = self._find_info(instance, group, pid)
        fallback = (group or instance or "Unknown").strip().split(" (")[0]
        key = (info.get_id() if info else None) or fallback
        name = self._short(info.get_display_name() if info else fallback.title())
        icon = info.get_icon().to_string() if info and info.get_icon() else ""
        if len(self._app_cache) > 200:
            self._app_cache.clear()
        if info:                                    # a miss is retried, a hit is kept
            self._app_cache[cache_key] = (key, name, icon)
        return key, name, icon

    # ------------------------------------------------------------ counting
    def _add(self, key, hour, secs):
        self.data["apps"][key] = self.data["apps"].get(key, 0) + secs
        per_hour = self.data["hours"].setdefault(hour, {})
        per_hour[key] = per_hour.get(key, 0) + secs

    def _take_back(self, seconds_away):
        """You've just gone idle: the last `seconds_away` were counted while nobody was there."""
        cutoff = time.monotonic() - seconds_away
        while self._recent and self._recent[-1][0] > cutoff:
            _, day, key, hour, secs = self._recent.pop()
            if day == self._day:
                self._add(key, hour, -secs)
                if self.data["apps"].get(key, 0) <= 0:
                    self.data["apps"].pop(key, None)
                if self.data["hours"].get(hour, {}).get(key, 1) <= 0:
                    self.data["hours"][hour].pop(key, None)
        self._mark_dirty()

    def _mark_dirty(self):
        now = time.monotonic()
        if not self._dirty_since:
            self._dirty_since = now
        elif now - self._dirty_since > 60:            # write at most once a minute
            self._save()

    def tick(self):
        if time.strftime("%Y-%m-%d") != self._day:   # midnight: close out yesterday
            self._save()
            self._load_today()
        now = time.monotonic()
        # Real time since the last sample (timers run late under load), capped so a
        # suspend or a stall can never add more than two samples' worth.
        elapsed = min(now - self._last_sample, 2 * SAMPLE_S) if self._last_sample else SAMPLE_S
        self._last_sample = now

        if self._locked():
            self._recent.clear()
            return False
        idle = self._idle_ms()
        if idle > IDLE_LIMIT_MS and not self._kept_awake():
            if not self._was_idle:
                self._was_idle = True
                self._take_back(idle / 1000)
                return True
            return False
        self._was_idle = False

        self.screen.force_update()
        win = self.screen.get_active_window()
        if win is None or win.is_skip_tasklist() or win.get_window_type() != Wnck.WindowType.NORMAL:
            return False                              # desktop, widgets, panels: not app time
        key, name, icon = self._app_for(win)
        hour = str(time.localtime().tm_hour)
        secs = round(elapsed, 1)
        self._add(key, hour, secs)
        self.data["names"][key] = [name, icon]
        self._recent.append((now, self._day, key, hour, secs))
        self._mark_dirty()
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
            name = self._short(name)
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
