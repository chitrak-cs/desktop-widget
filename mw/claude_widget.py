"""Claude launcher: ask a question, open a new chat, or start Claude Code.

Ask bar  -> a small prompt box; send it to claude.ai (prompt prefilled) or Claude Code.
New chat -> the Claude desktop app (falls back to claude.ai/new in the browser).
Claude Code -> a terminal running `claude` in your home folder.
The subtitle counts today's Claude Code sessions from ~/.claude/projects (local only).
"""
import math
import os
import shutil
import subprocess
import time
import urllib.parse

import cairo
from gi.repository import Gio, GLib, Gtk

from .base import GlassWidget
from .draw import hex_rgb, rounded_rect, text

CORAL = hex_rgb("#D97757")
DESKTOP_APP = "com.anthropic.Claude.desktop"


def _spark(cr, cx, cy, size, color):
    """An eight-ray starburst: long and short rays alternating, tapered to the tips."""
    cr.save()
    cr.set_source_rgba(*color)
    for i in range(8):
        a = i * math.tau / 8 + 0.2
        length = size * (0.5 if i % 2 == 0 else 0.36)
        half = size * 0.075
        tip = (cx + math.cos(a) * length, cy + math.sin(a) * length)
        side = (math.cos(a + math.pi / 2) * half, math.sin(a + math.pi / 2) * half)
        cr.move_to(cx + side[0], cy + side[1])
        cr.line_to(*tip)
        cr.line_to(cx - side[0], cy - side[1])
        cr.close_path()
        cr.fill()
    cr.arc(cx, cy, size * 0.11, 0, math.tau)
    cr.fill()
    cr.restore()


def _sessions_today():
    root = os.path.expanduser("~/.claude/projects")
    midnight = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
    count = 0
    for folder, _, files in os.walk(root):
        for name in files:
            if name.endswith(".jsonl"):
                try:
                    count += os.path.getmtime(os.path.join(folder, name)) >= midnight
                except OSError:
                    pass
    return count


class ClaudeWidget(GlassWidget):
    key = "claude"
    title = "Claude"
    cols = 2
    interval_ms = 60_000

    def setup(self):
        self.sessions = 0
        self.cli = shutil.which("claude") or os.path.expanduser("~/.local/bin/claude")

    def tick(self):
        self.sessions = _sessions_today()

    # ------------------------------------------------------------ actions
    def _run(self, argv):
        subprocess.Popen(argv, cwd=os.path.expanduser("~"), start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def new_chat(self):
        app = Gio.DesktopAppInfo.new(DESKTOP_APP)
        if app:
            app.launch([], None)
        else:
            Gio.AppInfo.launch_default_for_uri("https://claude.ai/new", None)

    def claude_code(self, prompt=None):
        argv = ["gnome-terminal", f"--working-directory={os.path.expanduser('~')}", "--", self.cli]
        self._run(argv + ([prompt] if prompt else []))   # argv list: no shell, nothing to escape

    def ask(self):
        dialog = Gtk.Dialog(title="Ask Claude")
        dialog.add_buttons("Cancel", Gtk.ResponseType.CANCEL,
                           "Claude Code", 1,
                           "Ask on claude.ai", Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.OK)
        dialog.set_keep_above(True)
        dialog.set_default_size(460, -1)
        box = dialog.get_content_area()
        box.set_spacing(8)
        box.set_border_width(16)
        box.add(Gtk.Label(label="What do you want to ask?", xalign=0))
        entry = Gtk.Entry(activates_default=True, placeholder_text="Ask Claude anything…")
        box.add(entry)
        dialog.show_all()
        dialog.present_with_time(Gtk.get_current_event_time())
        response = dialog.run()
        prompt = entry.get_text().strip()
        dialog.destroy()
        if not prompt:
            return
        if response == Gtk.ResponseType.OK:
            Gio.AppInfo.launch_default_for_uri(
                "https://claude.ai/new?q=" + urllib.parse.quote(prompt), None)
        elif response == 1:
            self.claude_code(prompt)

    def menu_items(self):
        return [("Ask Claude…", self.ask), ("New Chat", self.new_chat), ("Open Claude Code", self.claude_code)]

    # ------------------------------------------------------------ drawing
    def draw_background(self, cr, w, h):
        self.draw_glass(cr, w, h)
        glow = cairo.RadialGradient(30, 26, 0, 30, 26, w * 0.75)
        glow.add_color_stop_rgba(0, *CORAL[:3], 0.30 if self.ctx.theme.dark else 0.22)
        glow.add_color_stop_rgba(1, *CORAL[:3], 0)
        cr.set_source(glow)
        cr.paint()

    def draw_content(self, cr, w, h):
        t = self.ctx.theme
        hour = time.localtime().tm_hour
        greeting = "Good morning" if 5 <= hour < 12 else "Good afternoon" if hour < 17 else "Good evening"
        activity = (f"{self.sessions} Claude Code session{'s' if self.sessions != 1 else ''} today"
                    if self.sessions else "Claude Code is ready")

        _spark(cr, 31, 31, 30, CORAL)
        text(cr, "Claude", 54, 14, 15, t.fg, weight=700)
        text(cr, f"{greeting} · {activity}", 54, 33, 11, t.fg2, weight=500, max_width=w - 70)

        # ask bar
        bx, by, bw, bh = 16, 62, w - 32, 38
        rounded_rect(cr, bx, by, bw, bh, bh / 2)
        cr.set_source_rgba(*t.fg[:3], 0.08)
        cr.fill_preserve()
        cr.set_source_rgba(*t.fg[:3], 0.14)
        cr.set_line_width(1)
        cr.stroke()
        text(cr, "Ask Claude anything…", bx + 16, by + bh / 2, 12.5, t.fg2, weight=500, anchor="middle")
        sx, sy = bx + bw - bh / 2, by + bh / 2
        cr.set_source_rgba(*CORAL)
        cr.arc(sx, sy, 13, 0, math.tau)
        cr.fill()
        cr.set_source_rgba(1, 1, 1, 1)                     # up arrow
        cr.set_line_width(2)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.move_to(sx, sy + 5)
        cr.line_to(sx, sy - 5)
        cr.move_to(sx - 4.5, sy - 0.5)
        cr.line_to(sx, sy - 5)
        cr.line_to(sx + 4.5, sy - 0.5)
        cr.stroke()
        self.add_hotspot(bx, by, bw, bh, self.ask)

        # buttons
        gap = 10
        btn_w, btn_y, btn_h = (w - 32 - gap) / 2, 114, 36
        for i, (label, action) in enumerate((("New chat", self.new_chat), ("Claude Code", self.claude_code))):
            x = 16 + i * (btn_w + gap)
            rounded_rect(cr, x, btn_y, btn_w, btn_h, 12)
            cr.set_source_rgba(*t.fg[:3], 0.10)
            cr.fill()
            text(cr, label, x + btn_w / 2, btn_y + btn_h / 2, 12.5, t.fg, weight=600,
                 align="center", anchor="middle")
            self.add_hotspot(x, btn_y, btn_w, btn_h, action)
