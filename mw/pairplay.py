"""PairPlay: send each app's sound to its own output device.

Chrome on the headphones while Spotify plays on the speaker, for example. Uses PipeWire
directly, so nothing extra needs installing:

  pw-dump        lists outputs (Audio/Sink), app streams (Stream/Output/Audio) and the links
                 between them, which tell us where each stream is playing right now
  pw-metadata    sets a stream's "target.object"; WirePlumber then moves the stream there
                 and remembers the choice for that app next time
  wpctl          sets the default output, used for new sound when no app is playing

Click an app row to move it to the next output. With nothing playing, click an output
to make it the default.
"""
import json
import math
import subprocess
import threading
import time

import cairo
from gi.repository import GLib

from .base import GlassWidget
from .draw import rounded_rect, text

MAX_ROWS = 3
ROW_TOP, ROW_H = 38, 30


def _short_name(props):
    """A label that fits a pill: 'Speakers', 'HDMI', or the Bluetooth device's own name."""
    name = (props.get("node.name") or "").lower()
    desc = props.get("node.description") or props.get("node.nick") or "Output"
    if props.get("device.api") == "bluez5" or name.startswith("bluez"):
        return desc
    if "hdmi" in name or "hdmi" in desc.lower():
        return "HDMI"
    if "usb" in name:
        return props.get("node.nick") or "USB audio"
    if "analog" in name:
        return "Speakers"
    return props.get("node.nick") or desc


def read_graph():
    """(outputs, streams, default sink name) from one pw-dump snapshot."""
    out = subprocess.run(["pw-dump"], capture_output=True, text=True, timeout=4).stdout or "[]"
    # If the graph changes mid-dump, pw-dump appends a second JSON array of updates;
    # the first one is the full snapshot, so read just that.
    objs = json.JSONDecoder().raw_decode(out.lstrip())[0]
    sinks, streams, links, default = {}, {}, {}, None
    # The laptop's analog output is one sink whose active *port* changes: plug in wired
    # headphones and it becomes "Headphones". Read the active output route of each device
    # so the label says what's really playing, not always "Speakers".
    routes = {}
    for o in objs:
        if o.get("type") == "PipeWire:Interface:Device":
            for r in ((o.get("info") or {}).get("params") or {}).get("Route") or []:
                if r.get("direction") == "Output" and r.get("description"):
                    routes[o["id"]] = r["description"]
    for o in objs:
        info = o.get("info") or {}
        props = info.get("props") or o.get("props") or {}   # metadata keeps props at the top level
        cls = props.get("media.class")
        if o.get("type") == "PipeWire:Interface:Node" and cls == "Audio/Sink":
            label = _short_name(props)
            if label == "Speakers" and routes.get(props.get("device.id")):
                label = routes[props.get("device.id")]
            sinks[o["id"]] = {"id": o["id"], "name": props.get("node.name"), "label": label}
        elif o.get("type") == "PipeWire:Interface:Node" and cls == "Stream/Output/Audio":
            streams[o["id"]] = {"id": o["id"],
                                "app": (props.get("application.name") or props.get("node.name") or "App").strip() or "App",
                                "running": info.get("state") == "running", "sink": None,
                                "sinks": [], "extra": {}}
        elif o.get("type") == "PipeWire:Interface:Link":
            # One app can feed several nodes (a speaker plus a recorder), so keep them all.
            lp = info.get("props") or {}
            # WirePlumber's own links belong to its client; the extra ones PairPlay adds with
            # pw-link outlive their creator ("linger") and belong to no client.
            ours = bool(lp.get("object.linger")) and "client.id" not in lp
            links.setdefault(info.get("output-node-id"), []).append((info.get("input-node-id"), o["id"], ours))
        elif o.get("type") == "PipeWire:Interface:Metadata" and props.get("metadata.name") == "default":
            for m in o.get("metadata") or []:
                if m.get("key") == "default.audio.sink":
                    default = (m.get("value") or {}).get("name")
    for s in streams.values():
        for target, link_id, ours in links.get(s["id"], ()):
            if target not in sinks:
                continue
            if target not in s["sinks"]:
                s["sinks"].append(target)
            if ours:
                s["extra"].setdefault(target, []).append(link_id)
        routed = [t for t in s["sinks"] if t not in s["extra"]]     # where WirePlumber sent it
        s["sink"] = (routed or s["sinks"] or [None])[0]
    # Hide silent leftovers (a paused tab keeps its stream) unless they're the only thing there.
    live = [s for s in streams.values() if s["sink"]]
    return list(sinks.values()), live, default


def output_for(ctx, player):
    """The PairPlay output {id, name, label} a media player's sound goes to, or None.

    MPRIS players and PipeWire streams name the app the same way in their first word
    ("Spotify" / "spotify", "Google Chrome" / "Google Chrome"), so that's the match."""
    pp = next((w for w in ctx.widgets if w.key == "pairplay"), None)
    if not pp or not player:
        return None
    ident = (player.get("identity") or player.get("name") or "").lower().split()
    word = ident[0] if ident else ""
    if not word:
        return None
    def matches(app):
        words = app.lower().split()
        return bool(words) and (word in app.lower() or words[0] in word)
    stream = next((s for s in pp.streams if matches(s["app"])), None)
    out = stream and next((o for o in pp.outputs if o["id"] == stream["sink"]), None)
    if out and pp.mirrored(stream) and len(pp.outputs) > 1:
        out = dict(out, label=pp.all_label())
    return out


class PairPlayWidget(GlassWidget):
    key = "pairplay"
    title = "PairPlay"
    interval_ms = 2000

    def setup(self):
        self.outputs, self.streams, self.default = [], [], None
        self.error = None
        self._polling = False
        # Apps you've set to play on every output, by app name; kept across restarts.
        self.everywhere = self.ctx.state.setdefault("pairplay_everywhere", [])
        self._tried = {}             # (stream id, sink id) -> when we last ran pw-link for it

    # ------------------------------------------------------------ data
    def tick(self):
        if not self._polling:
            self._polling = True
            threading.Thread(target=self._poll, daemon=True).start()

    def _poll(self):
        try:
            result, error = read_graph(), None
        except Exception as exc:          # pw-dump missing or hung: show it rather than freeze
            result, error = None, exc
        GLib.idle_add(self._on_poll, result, error)

    def _on_poll(self, result, error):
        self._polling = False
        self.error = error
        if result:
            self.outputs, self.streams, self.default = result
            self._link_everywhere()
        self.queue_draw()
        return False

    def mirrored(self, stream):
        return stream["app"] in self.everywhere

    def all_label(self):
        return "Both" if len(self.outputs) == 2 else "All"

    def _link_everywhere(self):
        """Every stream of an app set to "everywhere" gets a link to each output it isn't on:
        new browser streams, a speaker that reconnected, a third device switched on."""
        now = time.monotonic()
        for s in self.streams:
            if not self.mirrored(s):
                continue
            for o in self.outputs:
                pair = (s["id"], o["id"])
                if o["id"] in s["sinks"] or now - self._tried.get(pair, -1e9) < 6:
                    continue
                self._tried[pair] = now
                # Node to node: pw-link pairs FL->FL, FR->FR (or a mono stream to both).
                subprocess.Popen(["pw-link", str(s["id"]), str(o["id"])],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if len(self._tried) > 200:
            self._tried = {k: v for k, v in self._tried.items() if now - v < 60}

    def _unlink_extras(self, app):
        for s in self.streams:
            if s["app"] == app:
                for ids in s["extra"].values():
                    for link_id in ids:
                        subprocess.Popen(["pw-cli", "destroy", str(link_id)],
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                s["extra"] = {}

    def _run(self, *argv):
        subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        GLib.timeout_add(400, lambda: self.tick() and False)

    def next_output(self, stream):
        """One tap = the next step of: each output in turn, then all of them at once."""
        if len(self.outputs) < 2:
            return
        ids = [o["id"] for o in self.outputs]
        steps = ids + ["all"]
        cur = steps.index("all") if self.mirrored(stream) else (ids.index(stream["sink"]) if stream["sink"] in ids else -1)
        nxt = steps[(cur + 1) % len(steps)]
        if nxt == "all":
            self.everywhere.append(stream["app"])
            self.ctx.save_state_soon()
            self._link_everywhere()
        else:
            if self.mirrored(stream):
                self.everywhere.remove(stream["app"])
                self.ctx.save_state_soon()
                self._unlink_extras(stream["app"])
            target = self.outputs[ids.index(nxt)]
            stream["sink"], stream["sinks"] = target["id"], [target["id"]]  # optimistic repaint
            self._run("pw-metadata", str(stream["id"]), "target.object", target["name"])
        self.queue_draw()

    def set_default(self, output):
        self.default = output["name"]
        self.queue_draw()
        self._run("wpctl", "set-default", str(output["id"]))

    # ------------------------------------------------------------ drawing
    def _color(self, sink_id):
        t = self.ctx.theme
        palette = (t.blue, t.purple, t.orange, t.green, t.yellow)
        ids = [o["id"] for o in self.outputs]
        return palette[ids.index(sink_id) % len(palette)] if sink_id in ids else t.fg3

    def _label(self, sink_id):
        return next((o["label"] for o in self.outputs if o["id"] == sink_id), "—")

    def _pill(self, cr, label, color, right, cy, colors=None):
        t = self.ctx.theme
        pw = min(70, max(34, len(label) * 6 + 16))
        x = right - pw
        rounded_rect(cr, x, cy - 9, pw, 18, 9)
        if colors:                        # on every output: blend all their colours
            for alpha, stroke in ((0.22, False), (0.6, True)):
                grad = cairo.LinearGradient(x, 0, x + pw, 0)
                for k, c in enumerate(colors):
                    grad.add_color_stop_rgba(k / max(1, len(colors) - 1), *c[:3], alpha)
                cr.set_source(grad)
                if stroke:
                    cr.set_line_width(1)
                    cr.stroke()
                else:
                    cr.fill_preserve()
        else:
            cr.set_source_rgba(*color[:3], 0.22)
            cr.fill_preserve()
            cr.set_source_rgba(*color[:3], 0.55)
            cr.set_line_width(1)
            cr.stroke()
        text(cr, label, x + pw / 2, cy, 9.5, t.fg, weight=700, align="center", anchor="middle",
             max_width=pw - 10)
        return pw

    def _dividers(self, cr, w, n):
        cr.set_source_rgba(*self.ctx.theme.track)
        for i in range(1, n):
            cr.rectangle(16, ROW_TOP + i * ROW_H, w - 32, 1)
        cr.fill()

    def draw_content(self, cr, w, h):
        t = self.ctx.theme
        text(cr, "PAIRPLAY", 16, 14, 10, t.fg2, weight=700)
        n_out = len(self.outputs)
        text(cr, f"{n_out} output{'s' if n_out != 1 else ''}", w - 16, 14, 10, t.fg3, weight=600, align="right")

        if self.error:
            text(cr, "Can't reach PipeWire", w / 2, h / 2, 12, t.fg2, weight=600, align="center", anchor="middle")
            return

        if self.streams:
            rows = self.streams[:MAX_ROWS]
            self._dividers(cr, w, MAX_ROWS)
            for i, s in enumerate(rows):
                top = ROW_TOP + i * ROW_H
                cy = top + ROW_H / 2
                color = self._color(s["sink"])
                every = self.mirrored(s) and n_out > 1
                colors = [self._color(o["id"]) for o in self.outputs] if every else None
                for k, c in enumerate(colors or [color]):     # one dot per output it plays on
                    cr.set_source_rgba(*c)
                    cr.arc(21 + k * 5 - (len(colors or [color]) - 1) * 2.5, cy, 3.6 if not every else 2.6, 0, math.tau)
                    cr.fill()
                label = self.all_label() if every else self._label(s["sink"])
                pw = self._pill(cr, label, color, w - 14, cy, colors)
                text(cr, s["app"], 31, cy, 11.5, t.fg, weight=600, anchor="middle", max_width=w - 14 - pw - 6 - 31)
                self.add_hotspot(8, top, w - 16, ROW_H, lambda s=s: self.next_output(s))
            hint = (f"Tap to switch · then {self.all_label()}" if n_out > 1
                    else "Connect headphones to split")
            if len(self.streams) > MAX_ROWS:
                hint = f"+{len(self.streams) - MAX_ROWS} more apps"
            text(cr, hint, w / 2, h - 18, 9.5, t.fg3, weight=600, align="center", anchor="middle")
            return

        # Nothing playing: list outputs, the default one ticked; tap to change the default.
        rows = self.outputs[:MAX_ROWS]
        self._dividers(cr, w, MAX_ROWS)
        for i, o in enumerate(rows):
            top = ROW_TOP + i * ROW_H
            cy = top + ROW_H / 2
            color = self._color(o["id"])
            on = o["name"] == self.default
            cr.set_source_rgba(*color[:3], 1 if on else 0.35)
            cr.arc(21, cy, 3.6, 0, math.tau)
            cr.fill()
            text(cr, o["label"], 31, cy, 11.5, t.fg if on else t.fg2, weight=600 if on else 500,
                 anchor="middle", max_width=w - 31 - 34)
            if on:                        # check mark
                cr.set_source_rgba(*color)
                cr.set_line_width(2)
                cr.move_to(w - 30, cy)
                cr.line_to(w - 25.5, cy + 4.5)
                cr.line_to(w - 18, cy - 4)
                cr.stroke()
            self.add_hotspot(8, top, w - 16, ROW_H, lambda o=o: self.set_default(o))
        text(cr, "Nothing playing", w / 2, h - 18, 9.5, t.fg3, weight=600, align="center", anchor="middle")
