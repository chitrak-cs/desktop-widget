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
from .pairplay import output_for

MPRIS_PREFIX = "org.mpris.MediaPlayer2."
MPRIS_PATH = "/org/mpris/MediaPlayer2"
PROPS = "org.freedesktop.DBus.Properties"
PLAYER = "org.mpris.MediaPlayer2.Player"
ART = 58         # album art in a half (split) card
ART_WIDE = 126   # album art on the full-width card
THUMB = 128      # fetched once at this size, scaled down to either


def _fmt(us):
    s = max(0, int(us // 1_000_000))
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


class NowPlayingWidget(GlassWidget):
    key = "nowplaying"
    title = "Now Playing"
    cols = 2
    interval_ms = 1000

    def setup(self):
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.player = None
        self.players = []          # every MPRIS player seen in the last poll
        self.preferred = None
        self._polling = False
        self._split = None         # [(player, output), (player, output)] while two outputs play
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
        for p in self.shown():
            if p and p["art"] and p["art"] not in self._art:
                self._load_art(p["art"])
        self.queue_draw()
        return False

    def shown(self):
        """The players to draw: two halves when two apps play on two different outputs
        (PairPlay split them), otherwise just the current player."""
        playing = sorted((p for p in self.players if p["status"] == "Playing" and p["title"]),
                         key=lambda p: p["name"] != self.preferred)
        picked, outputs = [], set()
        for p in playing:
            out = output_for(self.ctx, p)
            if out and out["id"] not in outputs:
                outputs.add(out["id"])
                picked.append((p, out))
        if len(picked) >= 2:
            self._split = picked[:2]
            return [p for p, _ in self._split]
        self._split = None
        return [self.player]

    def _command(self, method, player=None):
        player = player or self.player
        if not player:
            return
        if method == "PlayPause":   # optimistic: flip the icon immediately
            player["status"] = "Paused" if player["status"] == "Playing" else "Playing"
            self.queue_draw()
        self.bus.call(player["name"], MPRIS_PATH, PLAYER, method, None, None,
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
            thumb = ImageOps.fit(img, (THUMB, THUMB), Image.LANCZOS)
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

    def _art_of(self, p):
        return self._art.get(p["art"]) if p and p["art"] else None

    # ------------------------------------------------------------ drawing
    def draw_background(self, cr, w, h):
        shown = self.shown()
        if len(shown) == 1:
            art = self._art_of(shown[0])
            if art:
                cr.set_source_surface(art[1], 0, 0)
                cr.paint()
            else:
                self.draw_glass(cr, w, h)
            return
        self.draw_glass(cr, w, h)
        hw = w / 2
        for k, p in enumerate(shown):          # each half gets its own song's blurred art
            art = self._art_of(p)
            if art:
                cr.save()
                cr.rectangle(k * hw, 0, hw, h)
                cr.clip()
                cr.set_source_surface(art[1], k * hw + hw / 2 - w / 2, 0)
                cr.paint()
                cr.restore()

    def _placeholder_art(self, cr, x, y, s):
        grad = cairo.LinearGradient(x, y, x, y + s)
        grad.add_color_stop_rgb(0, 0.99, 0.36, 0.45)
        grad.add_color_stop_rgb(1, 0.93, 0.18, 0.33)
        rounded_rect(cr, x, y, s, s, 12 if s < 100 else 16)
        cr.set_source(grad)
        cr.fill()
        media_glyph(cr, "note", x + s / 2, y + s / 2, s * 0.5, (1, 1, 1, 1))

    def _draw_art(self, cr, p, x, y, s):
        art = self._art_of(p)
        if not art:
            self._placeholder_art(cr, x, y, s)
            return
        cr.save()
        rounded_rect(cr, x, y, s, s, 10 if s < 100 else 14)
        cr.clip()
        cr.translate(x, y)
        cr.scale(s / THUMB, s / THUMB)
        cr.set_source_surface(art[0], 0, 0)
        cr.paint()
        cr.restore()

    def _colors(self, p):
        t = self.ctx.theme
        if self._art_of(p):
            return (1, 1, 1, 0.97), (1, 1, 1, 0.72), (1, 1, 1, 0.5)
        return t.fg, t.fg2, t.fg3

    def _position(self, p):
        length = p["length"]
        pos = p["position"] + ((time.monotonic() - p["polled"]) * 1e6 if p["status"] == "Playing" else 0)
        return (min(pos, length) if length else pos), length

    def _progress(self, cr, x0, x1, y, pos, length, fg):
        rounded_rect(cr, x0, y, x1 - x0, 3, 1.5)
        cr.set_source_rgba(*fg[:3], 0.22)
        cr.fill()
        if length:
            rounded_rect(cr, x0, y, max(3, (x1 - x0) * pos / length), 3, 1.5)
            cr.set_source_rgba(*fg[:3], 0.9)
            cr.fill()

    def _play_button(self, cr, p, cx, cy, r, fg):
        t = self.ctx.theme
        cr.set_source_rgba(*fg)
        cr.arc(cx, cy, r, 0, 6.2832)
        cr.fill()
        glyph = (0, 0, 0, 0.85) if (self._art_of(p) or t.dark) else (1, 1, 1, 0.95)
        kind = "pause" if p["status"] == "Playing" else "play"
        media_glyph(cr, kind, cx + (2 if kind == "play" else 0), cy, r * 0.95, glyph)
        self.add_hotspot(cx - r - 3, cy - r - 3, 2 * r + 6, 2 * r + 6, lambda: self._command("PlayPause", p))

    def _skip(self, cr, p, cx, cy, kind, fg):
        media_glyph(cr, kind, cx, cy, 15, fg)
        method = "Previous" if kind == "prev" else "Next"
        self.add_hotspot(cx - 16, cy - 14, 32, 28, lambda: self._command(method, p))

    def draw_content(self, cr, w, h):
        shown = self.shown()
        p = shown[0]
        if not p:
            fg, fg2, _ = self._colors(None)
            self._placeholder_art(cr, 22, 22, ART_WIDE)
            tx = 22 + ART_WIDE + 20
            text(cr, "Not Playing", tx, 58, 16, fg, weight=700)
            text(cr, "Play a song in Spotify", tx, 84, 11, fg2, weight=500)
            text(cr, "or a browser", tx, 100, 11, fg2, weight=500)
            return
        if len(shown) == 1:
            self._draw_wide(cr, p, w, h)
            return
        hw = w / 2
        t = self.ctx.theme
        cr.set_source_rgba(*t.fg[:3], 0.14)     # hairline between the two halves
        cr.rectangle(hw - 0.5, 16, 1, h - 32)
        cr.fill()
        for k, (p, out) in enumerate(self._split):
            self._draw_half(cr, p, out, k * hw, hw, h)

    def _draw_wide(self, cr, p, w, h):
        """One player across the whole card: big art on the left, details on the right."""
        fg, fg2, fg3 = self._colors(p)
        a = ART_WIDE
        ay = (h - a) / 2
        self._draw_art(cr, p, 22, ay, a)
        x0, x1 = 22 + a + 20, w - 20
        text(cr, p["identity"].upper(), x0, ay + 2, 9.5, fg3, weight=700, max_width=x1 - x0)
        text(cr, p["title"], x0, ay + 18, 15, fg, weight=700, max_width=x1 - x0)
        text(cr, p["artist"] or p["identity"], x0, ay + 40, 12, fg2, weight=500, max_width=x1 - x0)

        pos, length = self._position(p)
        self._progress(cr, x0, x1, ay + 70, pos, length, fg)
        if length:
            text(cr, _fmt(pos), x0, ay + 78, 9.5, fg3, weight=600)
            text(cr, "-" + _fmt(length - pos), x1, ay + 78, 9.5, fg3, weight=600, align="right")

        cy = ay + a - 16                         # transport: prev, play/pause, next
        mid = (x0 + x1) / 2
        self._skip(cr, p, mid - 48, cy, "prev", fg)
        self._play_button(cr, p, mid, cy, 17, fg)
        self._skip(cr, p, mid + 48, cy, "next", fg)

    def _draw_half(self, cr, p, out, x, w, h):
        """A compact player in one half, tagged with the output PairPlay sends it to."""
        fg, fg2, fg3 = self._colors(p)
        ax, ay = x + 14, 14
        self._draw_art(cr, p, ax, ay, ART)
        self._play_button(cr, p, x + w - 34, ay + ART / 2, 19, fg)

        tw = w - 28
        text(cr, p["title"], ax, ay + ART + 10, 13.5, fg, weight=700, max_width=tw)
        text(cr, p["artist"] or p["identity"], ax, ay + ART + 29, 11.5, fg2, weight=500, max_width=tw)

        pos, length = self._position(p)
        self._progress(cr, ax, x + w - 14, 128, pos, length, fg)

        cy = 149   # skip back, the output this half plays on, skip forward
        self._skip(cr, p, x + 24, cy, "prev", fg)
        self._skip(cr, p, x + w - 24, cy, "next", fg)
        pp = next((wd for wd in self.ctx.widgets if wd.key == "pairplay"), None)
        color = pp._color(out["id"]) if pp else fg
        label = out["label"]
        cr.set_source_rgba(*color[:3], 1)
        cr.arc(x + w / 2 - 38, cy, 3, 0, 6.2832)
        cr.fill()
        text(cr, label, x + w / 2 - 31, cy, 9.5, fg2, weight=600, anchor="middle", max_width=w - 100)
