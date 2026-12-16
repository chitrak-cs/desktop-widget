"""Dev Ports: servers listening on local dev ports, with status lights.

Polls `ss -tlnp` every 3 s, off the UI thread. Only ports 1024-32767 count: below that are
system services (DNS, printing), and from 32768 up Linux hands out random ports that apps
use for their own internal plumbing, which aren't servers you started.

  green  web server: click the row to open http://localhost:PORT
  blue   database or other non-web service
  red    stopped in the last two minutes, so a crashed dev server doesn't vanish silently
"""
import math
import os
import re
import shutil
import subprocess
import threading
import time

from gi.repository import Gio, GLib

from .base import GlassWidget
from .draw import text

import cairo

PORT_MIN, PORT_MAX = 1024, 32767
GONE_S = 120
MAX_ROWS = 4
MONO = "Ubuntu Sans Mono"
HOME = os.path.expanduser("~")
PROC_RE = re.compile(r'\("([^"]+)",pid=(\d+)')
SERVICES = {5432: "PostgreSQL", 3306: "MySQL", 6379: "Redis", 27017: "MongoDB", 5672: "RabbitMQ",
            9092: "Kafka", 1883: "MQTT", 11211: "Memcached", 7687: "Neo4j", 9042: "Cassandra",
            1433: "SQL Server", 1521: "Oracle", 2181: "ZooKeeper", 11434: "Ollama", 9200: "Elasticsearch"}
NOT_WEB = {5432, 3306, 6379, 27017, 5672, 9092, 1883, 11211, 7687, 9042, 1433, 1521, 2181}


def scan_listeners():
    """{port: {"proc", "pid"}} for TCP ports in the dev range that something listens on."""
    out = subprocess.run(["ss", "-tlnpH"], capture_output=True, text=True, timeout=3).stdout
    found = {}
    for line in out.splitlines():
        cols = line.split()
        if len(cols) < 4:
            continue
        port = cols[3].rpartition(":")[2]
        if not port.isdigit() or not PORT_MIN <= int(port) <= PORT_MAX:
            continue
        entry = found.setdefault(int(port), {"proc": None, "pid": None})
        m = PROC_RE.search(line)
        if m and not entry["pid"]:        # only our own processes are named; root's are not
            entry["proc"], entry["pid"] = m.group(1), int(m.group(2))
    return found


def project_name(pid, proc):
    """The folder the server was started from (e.g. 'my-app'), else the process name."""
    try:
        cwd = os.readlink(f"/proc/{pid}/cwd")
        if cwd.startswith(HOME + os.sep):
            return os.path.basename(cwd)
    except OSError:
        pass
    return proc


def docker_ports():
    """{host port: container name}. Docker's port proxy runs as root, so ss can't name it."""
    if not shutil.which("docker"):
        return {}
    try:
        out = subprocess.run(["docker", "ps", "--format", "{{.Names}}\t{{.Ports}}"],
                             capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    ports = {}
    for line in out.splitlines():
        name, _, spec = line.partition("\t")
        for host_port in re.findall(r":(\d+)->", spec):
            ports[int(host_port)] = name
    return ports


class DevPortsWidget(GlassWidget):
    key = "devports"
    title = "Dev Ports"
    interval_ms = 3000

    def setup(self):
        self.items = []          # [{"port", "name", "kind": web|service|stopped}], display order
        self.seen = {}          # port -> row + "last" (monotonic time it was last listening)
        self.error = None
        self._busy = False
        self._docker, self._docker_key = {}, None

    # ------------------------------------------------------------ data
    def tick(self):
        if not self._busy:
            self._busy = True
            threading.Thread(target=self._worker, daemon=True).start()
        return False            # _done redraws when the scan lands

    def refresh(self):
        self.tick()

    def _worker(self):
        try:
            found = scan_listeners()
            unnamed = frozenset(p for p, e in found.items() if not e["pid"])
            if unnamed != self._docker_key:   # ask docker only when the unnamed set changes
                self._docker_key = unnamed
                self._docker = docker_ports() if unnamed else {}
            live = {}
            for port, e in found.items():
                name = (self._docker.get(port)
                        or (project_name(e["pid"], e["proc"]) if e["pid"] else None)
                        or SERVICES.get(port, "system"))
                live[port] = {"port": port, "name": name, "kind": "service" if port in NOT_WEB else "web"}
            GLib.idle_add(self._done, live, None)
        except (OSError, subprocess.SubprocessError) as exc:
            GLib.idle_add(self._done, None, exc)

    def _done(self, live, error):
        self._busy, self.error = False, error
        if live is not None:
            now = time.monotonic()
            for port, row in live.items():
                self.seen[port] = dict(row, last=now)
            for port, row in list(self.seen.items()):
                if port not in live:
                    if now - row["last"] > GONE_S:
                        del self.seen[port]
                    else:
                        row["kind"] = "stopped"
            order = {"web": 0, "service": 1, "stopped": 2}
            self.items = sorted(self.seen.values(), key=lambda r: (order[r["kind"]], r["port"]))
        self.queue_draw()
        return False

    def open_port(self, port):
        Gio.AppInfo.launch_default_for_uri(f"http://localhost:{port}", None)

    def menu_items(self):
        return [("Refresh", self.refresh)]

    # ------------------------------------------------------------ drawing
    @staticmethod
    def _led(cr, x, y, color, lit):
        if not lit:             # stopped: hollow ring
            cr.set_source_rgba(*color[:3], 0.85)
            cr.set_line_width(1.4)
            cr.arc(x, y, 3.4, 0, math.tau)
            cr.stroke()
            return
        glow = cairo.RadialGradient(x, y, 0, x, y, 9)
        glow.add_color_stop_rgba(0, *color[:3], 0.55)
        glow.add_color_stop_rgba(1, *color[:3], 0)
        cr.set_source(glow)
        cr.arc(x, y, 9, 0, math.tau)
        cr.fill()
        cr.set_source_rgba(*color[:3], 1)
        cr.arc(x, y, 3.6, 0, math.tau)
        cr.fill()
        cr.set_source_rgba(1, 1, 1, 0.7)
        cr.arc(x - 1.1, y - 1.1, 1.1, 0, math.tau)
        cr.fill()

    def draw_content(self, cr, w, h):
        t = self.ctx.theme
        colors = {"web": t.green, "service": t.blue, "stopped": t.red}
        live = sum(r["kind"] != "stopped" for r in self.items)
        text(cr, "DEV PORTS", 16, 14, 10, t.fg2, weight=700)
        if live:
            text(cr, f"{live} live", w - 16, 14, 10, t.fg3, weight=600, align="right")

        if not self.items:
            for i in range(3):    # three dark LEDs, like an idle rack
                self._led(cr, w / 2 - 18 + i * 18, 62, t.fg3, False)
            text(cr, "Can't read ports" if self.error else "All quiet", w / 2, 82, 15, t.fg2,
                 weight=600, align="center")
            text(cr, "Start a dev server and\nit lights up here", w / 2, 106, 10.5, t.fg3,
                 weight=500, align="center")
            return

        overflow = len(self.items) > MAX_ROWS
        shown = self.items[:MAX_ROWS - 1] if overflow else self.items
        cr.set_source_rgba(*t.track)               # row dividers, always four rows like a rack
        for i in range(MAX_ROWS - 1):
            cr.rectangle(33, 36 + (i + 1) * 28, w - 49, 1)
        cr.fill()
        for i in range(len(shown), MAX_ROWS - (1 if overflow else 0)):
            cy = 36 + i * 28 + 14                  # empty slot: dark LED and blank label bars
            cr.set_source_rgba(*t.fg[:3], 0.16)
            cr.arc(22, cy, 3.4, 0, math.tau)
            cr.fill()
            for x, bar_w in ((33, 38), (84, 46)):
                cr.set_source_rgba(*t.fg[:3], 0.06)
                cr.rectangle(x, cy - 2.5, bar_w, 5)
                cr.fill()
        for i, row in enumerate(shown):
            top = 36 + i * 28
            cy = top + 14
            dim = row["kind"] == "stopped"
            self._led(cr, 22, cy, colors[row["kind"]], not dim)
            text(cr, f":{row['port']}", 33, cy, 12.5, t.fg3 if dim else t.fg, weight=700,
                 anchor="middle", family=MONO)
            text(cr, row["name"], 84, cy, 11, t.fg3 if dim else t.fg2, weight=500,
                 anchor="middle", max_width=w - 16 - 84)
            if row["kind"] == "web":
                self.add_hotspot(10, top, w - 20, 28, lambda port=row["port"]: self.open_port(port))
        if overflow:
            text(cr, f"+{len(self.items) - len(shown)} more", 33, 36 + (MAX_ROWS - 1) * 28 + 14, 10.5,
                 t.fg3, weight=600, anchor="middle")
