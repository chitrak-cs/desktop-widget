"""Now Playing, in the style of the macOS Music widget.

Talks MPRIS over D-Bus, so it works with Spotify, Chrome/Firefox (YouTube etc.),
VLC, Rhythmbox, and any other player that exposes org.mpris.MediaPlayer2.
"""
import io
import threading
import time
import traceback
import urllib.request

import cairo
from gi.repository import Gio, GLib
from PIL import Image, ImageEnhance, ImageFilter, ImageOps

from .base import GlassWidget
from .draw import media_glyph, rounded_rect, text
from .glass import pil_to_surface

MPRIS_PREFIX = "org.mpris.MediaPlayer2."
MPRIS_PATH = "/org/mpris/MediaPlayer2"
PROPS = "org.freedesktop.DBus.Properties"
PLAYER = "org.mpris.MediaPlayer2.Player"
ART = 58   # album art size on the small card


def _fmt(us):
    s = max(0, int(us // 1_000_000))
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


class NowPlayingWidget(GlassWidget):
    key = "nowplaying"
    title = "Now Playing"
    cols = 1
    interval_ms = 1000

    def setup(self):
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.player = None
        self.players = []          # every MPRIS player seen in the last poll
        self.preferred = None
        self._polling = False
        self._art = {}            # url -> (thumbnail, background) | None while loading | False on error

    # ------------------------------------------------------------ D-Bus
    def _call(self, name, path, iface, method, args, reply):
        return self.bus.call_sync(name, path, iface, method, args, GLib.VariantType(reply),
                                  Gio.DBusCallFlags.NONE, 500, None).unpack()

    def tick(self):
        if not self._polling:     # D-Bus calls run off the UI thread: a hung player can't freeze widgets
            self._polling = True
            threading.Thread(target=self._poll, daemon=True).start()

    def _poll(self):
        players = []
        try:
            names = self._call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                               "ListNames", None, "(as)")[0]
            for name in names:
                if not name.startswith(MPRIS_PREFIX):
                    continue
                try:
                    props = self._call(name, MPRIS_PATH, PROPS, "GetAll", GLib.Variant("(s)", (PLAYER,)), "(a{sv})")[0]
                    ident = self._call(name, MPRIS_PATH, PROPS, "Get",
                                       GLib.Variant("(ss)", ("org.mpris.MediaPlayer2", "Identity")), "(v)")[0]
                except GLib.Error:
                    continue
                md = props.get("Metadata") or {}
                artist = md.get("xesam:artist") or []
                players.append({
                    "name": name, "identity": ident or name[len(MPRIS_PREFIX):].split(".")[0].title(),
                    "status": props.get("PlaybackStatus", "Stopped"),
                    "title": md.get("xesam:title") or "",
                    "album": md.get("xesam:album") or "",
                    "artist": ", ".join(artist) if isinstance(artist, list) else str(artist),
                    "art": md.get("mpris:artUrl") or "",
                    "length": int(md.get("mpris:length") or 0),
                    "position": int(props.get("Position") or 0),
                    "polled": time.monotonic(),
                })
        except Exception:
            traceback.print_exc()
        GLib.idle_add(self._on_poll, players)

    def _on_poll(self, players):
        self._polling = False
        self.players = players
        playing = [p for p in players if p["status"] == "Playing"]
        if playing:
            pick = next((p for p in playing if p["name"] == self.preferred), playing[0])
            self.preferred = pick["name"]
        else:
            pick = next((p for p in players if p["name"] == self.preferred and p["title"]), None) \
                or next((p for p in players if p["title"]), None)
        self.player = pick
        if pick and pick["art"] and pick["art"] not in self._art:
            self._load_art(pick["art"])
        self.queue_draw()
        return False

    def _command(self, method):
        if not self.player:
            return
        if method == "PlayPause":   # optimistic: flip the icon immediately
            self.player["status"] = "Paused" if self.player["status"] == "Playing" else "Playing"
            self.queue_draw()
        self.bus.call(self.player["name"], MPRIS_PATH, PLAYER, method, None, None,
                      Gio.DBusCallFlags.NONE, 1000, None, None, None)
        GLib.timeout_add(300, lambda: self.tick() and False)

    # ------------------------------------------------------------ album art
    def _load_art(self, url):
        self._art[url] = None
        if len(self._art) > 12:
            self._art.pop(next(iter(self._art)))
        threading.Thread(target=self._fetch_art, args=(url,), daemon=True).start()

    def _fetch_art(self, url):
        try:
            if url.startswith("file://"):
                img = Image.open(Gio.File.new_for_uri(url).get_path())
            elif url.startswith(("http://", "https://")):
                req = urllib.request.Request(url, headers={"User-Agent": "macwidgets/1.0"})
                with urllib.request.urlopen(req, timeout=10) as resp:
                    img = Image.open(io.BytesIO(resp.read()))
            else:
                raise ValueError(url)
            img = img.convert("RGB")
            thumb = ImageOps.fit(img, (ART, ART), Image.LANCZOS)
            bg = ImageOps.fit(img, (self.cw, self.ch), Image.LANCZOS).filter(ImageFilter.GaussianBlur(26))
            bg = ImageEnhance.Brightness(ImageEnhance.Color(bg).enhance(1.3)).enhance(0.55)
            GLib.idle_add(self._art_ready, url, (thumb, bg))
        except Exception:
            GLib.idle_add(self._art_ready, url, False)

    def _art_ready(self, url, images):
        if url in self._art:
            self._art[url] = (pil_to_surface(images[0]), pil_to_surface(images[1])) if images else False
            self.queue_draw()
        return False

    def _current_art(self):
        return self._art.get(self.player["art"]) if self.player and self.player["art"] else None

    # ------------------------------------------------------------ drawing
    def draw_background(self, cr, w, h):
        art = self._current_art()
        if art:
            cr.set_source_surface(art[1], 0, 0)
            cr.paint()
        else:
            self.draw_glass(cr, w, h)

    def _placeholder_art(self, cr, x, y, s):
        grad = cairo.LinearGradient(x, y, x, y + s)
        grad.add_color_stop_rgb(0, 0.99, 0.36, 0.45)
        grad.add_color_stop_rgb(1, 0.93, 0.18, 0.33)
        rounded_rect(cr, x, y, s, s, 12)
        cr.set_source(grad)
        cr.fill()
        media_glyph(cr, "note", x + s / 2, y + s / 2, s * 0.5, (1, 1, 1, 1))

    def draw_content(self, cr, w, h):
        t = self.ctx.theme
        p = self.player
        art = self._current_art()
        fg, fg2, fg3 = ((1, 1, 1, 0.97), (1, 1, 1, 0.72), (1, 1, 1, 0.5)) if art else (t.fg, t.fg2, t.fg3)

        if not p:
            self._placeholder_art(cr, (w - 56) / 2, 26, 56)
            text(cr, "Not Playing", w / 2, 96, 14, fg, weight=700, align="center")
            text(cr, "Play a song in Spotify", w / 2, 118, 10.5, fg2, weight=500, align="center")
            text(cr, "or a browser", w / 2, 133, 10.5, fg2, weight=500, align="center")
            return

        ax = ay = 14
        if art:
            cr.save()
            rounded_rect(cr, ax, ay, ART, ART, 10)
            cr.clip()
            cr.set_source_surface(art[0], ax, ay)
            cr.paint()
            cr.restore()
        else:
            self._placeholder_art(cr, ax, ay, ART)

        playing = p["status"] == "Playing"
        # Big play/pause beside the art, like the small macOS Music widget.
        bx, by = w - 14 - 20, ay + ART / 2
        cr.set_source_rgba(*fg)
        cr.arc(bx, by, 19, 0, 6.2832)
        cr.fill()
        glyph_color = (0, 0, 0, 0.85) if (art or t.dark) else (1, 1, 1, 0.95)
        kind = "pause" if playing else "play"
        media_glyph(cr, kind, bx + (2 if kind == "play" else 0), by, 18, glyph_color)
        self.add_hotspot(bx - 22, by - 22, 44, 44, lambda: self._command("PlayPause"))

        tw = w - 28
        text(cr, p["title"], 14, ay + ART + 10, 13.5, fg, weight=700, max_width=tw)
        text(cr, p["artist"] or p["identity"], 14, ay + ART + 29, 11.5, fg2, weight=500, max_width=tw)

        length = p["length"]
        pos = p["position"] + ((time.monotonic() - p["polled"]) * 1e6 if playing else 0)
        pos = min(pos, length) if length else pos
        x0, x1, py = 14, w - 14, 128
        rounded_rect(cr, x0, py, x1 - x0, 3, 1.5)
        cr.set_source_rgba(*fg[:3], 0.22)
        cr.fill()
        if length:
            rounded_rect(cr, x0, py, max(3, (x1 - x0) * pos / length), 3, 1.5)
            cr.set_source_rgba(*fg[:3], 0.9)
            cr.fill()

        cy = 149   # bottom row: skip back, elapsed / remaining, skip forward
        for bx, kind, method in ((24, "prev", "Previous"), (w - 24, "next", "Next")):
            media_glyph(cr, kind, bx, cy, 15, fg)
            self.add_hotspot(bx - 16, cy - 14, 32, 28, lambda m=method: self._command(m))
        if length:
            text(cr, f"{_fmt(pos)}  ·  -{_fmt(length - pos)}", w / 2, cy, 9.5, fg2, weight=600,
                 align="center", anchor="middle")
