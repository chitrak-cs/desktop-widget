"""Music visualizer: live spectrum bars of whatever your speakers are playing.

Audio comes from the PipeWire monitor of the output the music app plays on (pw-record;
PairPlay may have sent it somewhere other than the default), only while a
media player reports "Playing", so GNOME's recording indicator shows only then. Samples
stay in memory and are turned into bar heights immediately; nothing is stored.
"""
import array
import collections
import math
import subprocess
import threading
import time

import cairo

from .base import GlassWidget
from .draw import hex_rgb, rounded_rect, text
from .pairplay import output_for

RATE, N, BARS = 16000, 512, 24
F_LO, F_HI = 50.0, 7000.0
COLORS = [hex_rgb(c) for c in ("#FF5E7E", "#C86BFA", "#5E8BFF", "#3DE0C8")]


class FFT:
    """Iterative radix-2 FFT with precomputed tables (no numpy on this machine)."""

    def __init__(self, n):
        bits = n.bit_length() - 1
        self.n = n
        self.rev = [int(format(i, f"0{bits}b")[::-1], 2) for i in range(n)]
        self.cos = [math.cos(-math.tau * k / n) for k in range(n // 2)]
        self.sin = [math.sin(-math.tau * k / n) for k in range(n // 2)]
        hann = [0.5 - 0.5 * math.cos(math.tau * i / (n - 1)) for i in range(n)]
        self.win_rev = [hann[r] for r in self.rev]

    def magnitudes(self, x):
        n, rev = self.n, self.rev
        re = [x[r] * w for r, w in zip(rev, self.win_rev)]
        im = [0.0] * n
        size = 2
        while size <= n:
            half, step = size // 2, n // size
            for start in range(0, n, size):
                k = 0
                for j in range(start, start + half):
                    l = j + half
                    wr, wi = self.cos[k], self.sin[k]
                    tr = wr * re[l] - wi * im[l]
                    ti = wr * im[l] + wi * re[l]
                    re[l], im[l] = re[j] - tr, im[j] - ti
                    re[j] += tr
                    im[j] += ti
                    k += step
            size *= 2
        return [math.hypot(re[i], im[i]) for i in range(n // 2)]


def _band_edges():
    bin_hz = RATE / N
    edges, prev = [], 1
    for b in range(BARS):
        hi_f = F_LO * (F_HI / F_LO) ** ((b + 1) / BARS)
        hi = max(prev + 1, round(hi_f / bin_hz))
        edges.append((prev, hi))
        prev = hi
    return edges


def spectrum_levels(samples, fft=FFT(N), edges=_band_edges()):
    """512 signed 16-bit samples -> BARS values in 0..1 (log-frequency bands, dB scale)."""
    mags = fft.magnitudes(samples)
    full_scale = 32768 * N / 4            # magnitude of a full-scale sine after the Hann window
    out = []
    for b, (lo, hi) in enumerate(edges):
        band = max(mags[lo:hi]) / full_scale
        db = 20 * math.log10(band + 1e-9) + 9 * b / (BARS - 1)   # tilt: music is quieter up high
        out.append(min(1.0, max(0.0, (db + 54) / 48)))
    return out


class Capture(threading.Thread):
    def __init__(self, sink, target=None):
        super().__init__(daemon=True)
        self.target = target                  # sink node.name to listen to; None = default output
        self.sink = sink                      # deque the UI drains, one frame per tick
        self.proc = None
        self.running = True

    def run(self):
        try:
            target = ["--target", self.target] if self.target else []
            self.proc = subprocess.Popen(
                ["pw-record", *target, "-P", '{ stream.capture.sink=true node.description="Desktop widgets visualizer" }',
                 "--format=s16", "--rate", str(RATE), "--channels=1", "--latency=32ms", "-"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except FileNotFoundError:
            return
        while self.running:
            buf = self.proc.stdout.read(N * 2)
            if len(buf) < N * 2:
                break
            samples = array.array("h", buf)
            if max(samples) - min(samples) < 60:    # silence: skip the FFT entirely
                self.sink.append([0.0] * BARS)
            else:
                self.sink.append(spectrum_levels(samples))
        self.stop()
        try:
            self.proc.wait(timeout=2)   # reap it: no zombie pw-record left behind
        except subprocess.TimeoutExpired:
            self.proc.kill()

    def stop(self):
        self.running = False
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()


BROWSERS = ("chrome", "chromium", "firefox", "brave", "edge", "vivaldi", "opera", "epiphany", "web")


def is_music(player):
    """Music apps always count. Browsers report every tab's media, and a YouTube
    video comes with no album, while YouTube Music, Spotify Web and the like set one."""
    ident = (player.get("identity", "") + " " + player.get("name", "")).lower()
    if any(b in ident for b in BROWSERS):
        return bool(player.get("album"))
    return True


class VisualizerWidget(GlassWidget):
    key = "visualizer"
    title = "Visualizer"
    cols = 1
    interval_ms = 33

    def setup(self):
        self.frames = collections.deque(maxlen=12)
        self.levels = [0.0] * BARS
        self.peaks = [0.0] * BARS
        self.remote = False
        self.capture = None
        self.last_playing = 0.0
        self._idle_drawn = False

    def _player(self):
        """The music player to follow: a playing song, never a video."""
        np = next((w for w in self.ctx.widgets if w.key == "nowplaying"), None)
        if not np:
            return None
        music = [p for p in getattr(np, "players", []) if is_music(p)]
        return next((p for p in music if p["status"] == "Playing"), None) \
            or (np.player if np.player in music else None)

    def _music_sink(self, player):
        """node.name of the output the player's audio goes to, from PairPlay's last poll."""
        out = output_for(self.ctx, player)
        return out["name"] if out else None

    def tick(self):
        player = self._player()
        playing = bool(player and player["status"] == "Playing")
        now = time.monotonic()
        if playing:
            self.last_playing = now
            target = self._music_sink(player)
            if self.capture and self.capture.is_alive() and target and target != self.capture.target:
                self.capture.stop()               # music moved to another output: follow it
                self.capture = None
            if not self.capture or not self.capture.is_alive():
                self.capture = Capture(self.frames, target)
                self.capture.start()
                self.listen_since = now
        elif self.capture and now - self.last_playing > 3:   # paused for 3 s: stop listening
            self.capture.stop()
            self.capture = None

        while len(self.frames) > 4:            # fell behind (bursty delivery): skip ahead
            self.frames.popleft()
        target = self.frames.popleft() if self.frames else [0.0] * BARS
        if any(target):
            self.last_sound = now
        # Playing, but nothing has come out of these speakers for a few seconds:
        # the music is on another device (Spotify Connect, a phone, a TV...).
        self.remote = bool(playing and self.capture
                           and now - max(getattr(self, "listen_since", now), getattr(self, "last_sound", 0)) > 4)
        for i, v in enumerate(target):
            cur = self.levels[i]
            self.levels[i] = cur + (v - cur) * 0.55 if v > cur else cur * 0.86 + v * 0.14
            self.peaks[i] = max(self.levels[i], self.peaks[i] - 0.012)
        active = any(v > 0.01 for v in self.levels) or any(p > 0.01 for p in self.peaks)
        if active:
            self._idle_drawn = False
            return True
        header = ((player.get("title"), player.get("artist"), player["status"]) if player else None, self.remote)
        if header != getattr(self, "_drawn_header", None):
            self._drawn_header = header           # track changed while resting: repaint the title
            self._idle_drawn = False
        if self._idle_drawn:
            return False                        # resting and already painted: no redraw
        self._idle_drawn = True
        return True

    def shutdown(self):
        if self.capture:
            self.capture.stop()

    def draw_content(self, cr, w, h):
        t = self.ctx.theme
        player = self._player()
        if player and player.get("title"):
            label = player["title"] + (f" — {player['artist']}" if player.get("artist") else "")
            text(cr, "♪  " + label, 16, 13, 11.5, t.fg2, weight=600, max_width=w - 32)
        else:
            text(cr, "Visualizer", 16, 13, 12, t.fg2, weight=700)
            if w > 250:
                text(cr, "Play some music", w - 16, 13, 11.5, t.fg3, weight=500, align="right")

        if getattr(self, "remote", False):
            text(cr, "Playing on another device", w / 2, h / 2 - 14, 11.5, t.fg3, weight=500,
                 align="center", anchor="middle")

        grad = cairo.LinearGradient(16, 0, w - 16, 0)
        for k, c in enumerate(COLORS):
            grad.add_color_stop_rgba(k / (len(COLORS) - 1), *c)
        # On a one-tile card, merge neighbouring bands so the bars stay chunky.
        group = 2 if w < 250 else 1
        levels = [max(self.levels[i:i + group]) for i in range(0, BARS, group)]
        peaks = [max(self.peaks[i:i + group]) for i in range(0, BARS, group)]
        slot = (w - 32) / len(levels)
        bar_w = slot * 0.62
        base = h * 0.66
        up_max, down_max = base - 38, h - base - 12

        def bars(scale, min_h):
            for i, v in enumerate(levels):
                x = 16 + i * slot + (slot - bar_w) / 2
                bh = max(min_h, v * scale)
                yield x, bh

        cr.set_source(grad)
        for x, bh in bars(up_max, bar_w):
            rounded_rect(cr, x, base - bh, bar_w, bh, bar_w / 2)
        cr.fill()

        cr.push_group()                          # mirrored reflection, fading out
        cr.set_source(grad)
        for x, bh in bars(down_max * 0.55, bar_w * 0.6):
            rounded_rect(cr, x, base + 4, bar_w, bh, bar_w / 2)
        cr.fill()
        fade = cairo.LinearGradient(0, base, 0, h)
        fade.add_color_stop_rgba(0, 0, 0, 0, 0.35)
        fade.add_color_stop_rgba(1, 0, 0, 0, 0)
        cr.pop_group_to_source()
        cr.mask(fade)

        cr.set_source_rgba(*t.fg[:3], 0.75)      # falling peak caps
        for i, p in enumerate(peaks):
            if p > 0.02:
                x = 16 + i * slot + (slot - bar_w) / 2
                rounded_rect(cr, x, base - p * up_max - 5, bar_w, 2.5, 1.2)
        cr.fill()
