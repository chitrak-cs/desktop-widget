"""Net Speed: live download / upload speed of your network hardware, with a one-minute graph.

Reads the kernel's byte counters in /proc/net/dev once a second. Only interfaces backed by
real hardware are counted (Wi-Fi, Ethernet): VPN tunnels, Docker bridges and loopback carry
traffic that also crosses a physical interface, so counting them would double it.
"""
import math
import os
import subprocess
import threading
import time
from collections import deque

import cairo
from gi.repository import GLib

from .base import GlassWidget
from .draw import text

SYS_NET = "/sys/class/net"
HISTORY = 60   # seconds on the graph


def physical_up():
    """Names of network interfaces that are real hardware and currently connected."""
    names = []
    for name in sorted(os.listdir(SYS_NET)):
        try:
            with open(f"{SYS_NET}/{name}/operstate") as f:
                up = f.read().strip() == "up"
        except OSError:
            continue
        if up and os.path.exists(f"{SYS_NET}/{name}/device"):
            names.append(name)
    return names


def read_bytes(ifaces):
    rx = tx = 0
    with open("/proc/net/dev") as f:
        for line in f.readlines()[2:]:
            name, _, data = line.partition(":")
            if name.strip() in ifaces:
                v = data.split()
                rx, tx = rx + int(v[0]), tx + int(v[8])
    return rx, tx


def fmt_rate(bps):
    """Bytes per second -> ("12.4", "MB/s")."""
    if bps < 1024:
        return f"{bps:.0f}", "B/s"
    for unit in ("KB/s", "MB/s", "GB/s"):
        bps /= 1024
        if bps < 1000 or unit == "GB/s":
            return (f"{bps:.1f}" if bps < 10 else f"{bps:.0f}"), unit


class NetSpeedWidget(GlassWidget):
    key = "netspeed"
    title = "Net Speed"
    interval_ms = 1000

    def setup(self):
        self.history = deque([(0.0, 0.0)] * HISTORY, maxlen=HISTORY)
        self.ifaces = []
        self.last = None          # (monotonic time, rx bytes, tx bytes)
        self.label = ""
        self._label_at = -1e9

    # ------------------------------------------------------------ data
    def tick(self):
        now = time.monotonic()
        ifaces = physical_up()
        if ifaces != self.ifaces:             # Wi-Fi reconnected, cable plugged in...
            self.ifaces, self.last, self._label_at = ifaces, None, -1e9
        if now - self._label_at > 30:
            self._label_at = now
            threading.Thread(target=self._find_label, args=(ifaces,), daemon=True).start()
        if not ifaces:
            self.history.append((0.0, 0.0))
            return True
        rx, tx = read_bytes(ifaces)
        if self.last:
            dt = max(now - self.last[0], 1e-3)
            self.history.append((max(rx - self.last[1], 0) / dt, max(tx - self.last[2], 0) / dt))
        self.last = (now, rx, tx)
        return True

    def _find_label(self, ifaces):
        """Wi-Fi network name from NetworkManager, else 'Ethernet'. Runs off the UI thread."""
        label = "Ethernet" if ifaces else ""
        if ifaces:
            try:
                out = subprocess.run(["nmcli", "-t", "-f", "NAME,DEVICE", "connection", "show", "--active"],
                                     capture_output=True, text=True, timeout=3).stdout
                for line in out.splitlines():
                    name, _, dev = line.rpartition(":")
                    if dev in ifaces:
                        label = name.replace("\\:", ":")
                        break
            except (OSError, subprocess.SubprocessError):
                pass
        GLib.idle_add(self._set_label, label)

    def _set_label(self, label):
        self.label = label
        self.queue_draw()
        return False

    # ------------------------------------------------------------ drawing
    @staticmethod
    def _arrow(cr, x, y, size, up, color):
        cr.save()
        cr.set_source_rgba(*color[:3], 1)
        cr.set_line_width(2.2)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        d, half = (-1 if up else 1), size / 2
        cr.move_to(x, y - d * half)
        cr.line_to(x, y + d * half)
        cr.move_to(x - half * 0.75, y + d * half * 0.25)
        cr.line_to(x, y + d * half)
        cr.line_to(x + half * 0.75, y + d * half * 0.25)
        cr.stroke()
        cr.restore()

    def draw_content(self, cr, w, h):
        t = self.ctx.theme
        down_c, up_c = t.blue, t.orange
        text(cr, "NETWORK", 16, 14, 10, t.fg2, weight=700)
        if self.label:
            text(cr, self.label, w - 16, 14, 10, t.fg3, weight=600, align="right", max_width=w - 92)

        if not self.ifaces:
            text(cr, "Offline", 16, 36, 26, t.fg3, weight=600)
            text(cr, "No Wi-Fi or cable", 16, 72, 11, t.fg3, weight=500)
        else:
            down, up = self.history[-1]
            num, unit = fmt_rate(down)
            self._arrow(cr, 23, 51, 14, False, down_c)
            tw, _ = text(cr, num, 36, 62, 28, t.fg, weight=600, anchor="baseline")
            text(cr, unit, 36 + tw + 4, 62, 11, t.fg2, weight=600, anchor="baseline")
            num, unit = fmt_rate(up)
            self._arrow(cr, 23, 81, 10, True, up_c)
            tw, _ = text(cr, num, 36, 87, 15, t.fg, weight=600, anchor="baseline")
            text(cr, unit, 36 + tw + 3, 87, 10, t.fg2, weight=600, anchor="baseline")
        self._graph(cr, 14, 102, w - 28, h - 116, down_c, up_c)

    def _graph(self, cr, x, y, gw, gh, down_c, up_c):
        t = self.ctx.theme
        peak = max(max(d, u) for d, u in self.history)
        scale = 64 * 1024
        while scale < peak:               # power-of-two ceilings, so the axis doesn't jitter
            scale *= 2
        cr.set_source_rgba(*t.track)
        cr.rectangle(x, y + gh - 1, gw, 1)
        cr.fill()
        cr.set_source_rgba(*t.fg[:3], 0.06)
        cr.rectangle(x, y + gh / 2, gw, 1)
        cr.fill()

        step = gw / (HISTORY - 1)

        def trace(i):
            cr.new_path()
            for n, sample in enumerate(self.history):
                px, py = x + n * step, y + gh - 1 - (gh - 2) * min(sample[i] / scale, 1)
                cr.line_to(px, py) if n else cr.move_to(px, py)

        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        trace(0)                          # download: glowing area + line
        cr.line_to(x + gw, y + gh)
        cr.line_to(x, y + gh)
        cr.close_path()
        fill = cairo.LinearGradient(0, y, 0, y + gh)
        fill.add_color_stop_rgba(0, *down_c[:3], 0.45)
        fill.add_color_stop_rgba(1, *down_c[:3], 0.02)
        cr.set_source(fill)
        cr.fill()
        trace(0)
        cr.set_source_rgba(*down_c[:3], 1)
        cr.set_line_width(1.6)
        cr.stroke()
        trace(1)                          # upload: line only
        cr.set_source_rgba(*up_c[:3], 0.95)
        cr.set_line_width(1.3)
        cr.stroke()
        if self.ifaces:
            last = self.history[-1]
            for i, color in ((0, down_c), (1, up_c)):   # live dot at the newest sample
                py = y + gh - 1 - (gh - 2) * min(last[i] / scale, 1)
                cr.set_source_rgba(*color[:3], 1)
                cr.arc(x + gw, py, 2.4, 0, math.tau)
                cr.fill()
        num, unit = fmt_rate(scale)
        text(cr, f"{num} {unit}", x + gw, y - 1, 8.5, t.fg3, weight=600, align="right", anchor="baseline")
