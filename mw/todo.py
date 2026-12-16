"""To-do list backed by a plain Markdown file (`- [ ] task` / `- [x] done`).

Click a task to tick it, + to add one. Edit the file in any editor and the widget
follows along (it watches the file). Other lines in the file are left untouched.
"""
import os
import re

import cairo
from gi.repository import Gio, GLib, Gtk

from .base import GlassWidget
from .draw import rounded_rect, text

ITEM = re.compile(r"^(\s*[-*+]\s+\[)([ xX])(\]\s+)(.*)$")
STARTER = "# To-Do\n\n- [ ] Click a task to tick it off\n- [ ] Right-click the widget for more\n"
ROWS = 4


class TodoWidget(GlassWidget):
    key = "todo"
    title = "To-Do"
    cols = 2
    interval_ms = 0   # redraws when the file changes

    def setup(self):
        path = os.path.expanduser(self.ctx.config.get("todo_file") or "todo.md")
        if not os.path.isabs(path):
            path = os.path.join(os.path.dirname(self.ctx.config_path), path)
        self.path = path
        if not os.path.exists(path):
            with open(path, "w") as f:
                f.write(STARTER)
        self.items = []
        self._monitor = Gio.File.new_for_path(path).monitor_file(Gio.FileMonitorFlags.NONE, None)
        self._monitor.connect("changed", lambda *_: self.reload())
        self.reload()

    # ------------------------------------------------------------ file
    def _lines(self):
        try:
            with open(self.path) as f:
                return f.read().splitlines()
        except OSError:
            return []

    def _write(self, lines):
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            f.write("\n".join(lines) + "\n")
        os.replace(tmp, self.path)

    def reload(self):
        self.items = []
        for i, line in enumerate(self._lines()):
            m = ITEM.match(line)
            if m:
                self.items.append({"line": i, "done": m.group(2) != " ", "text": m.group(4).strip()})
        self.queue_draw()

    def toggle(self, item):
        lines = self._lines()
        m = ITEM.match(lines[item["line"]]) if item["line"] < len(lines) else None
        if m and m.group(4).strip() == item["text"]:   # file changed underneath us? then skip
            lines[item["line"]] = m.group(1) + (" " if item["done"] else "x") + m.group(3) + m.group(4)
            self._write(lines)
            self.reload()

    def add(self):
        dialog = Gtk.Dialog(title="New To-Do")
        dialog.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Add", Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.OK)
        dialog.set_keep_above(True)
        dialog.set_default_size(380, -1)
        box = dialog.get_content_area()
        box.set_border_width(16)
        entry = Gtk.Entry(activates_default=True, placeholder_text="What needs doing?")
        box.add(entry)
        dialog.show_all()
        dialog.present_with_time(Gtk.get_current_event_time())
        task = entry.get_text().strip() if dialog.run() == Gtk.ResponseType.OK else ""
        dialog.destroy()
        if task:
            lines = self._lines()
            last = max((it["line"] for it in self.items), default=len(lines) - 1)
            lines.insert(last + 1, f"- [ ] {task}")   # right after the last task
            self._write(lines)
            self.reload()

    def clear_done(self):
        done = {it["line"] for it in self.items if it["done"]}
        self._write([line for i, line in enumerate(self._lines()) if i not in done])
        self.reload()

    def menu_items(self):
        return [("Add To-Do…", self.add), ("Clear Completed", self.clear_done),
                ("Open todo.md", lambda: Gio.AppInfo.launch_default_for_uri(GLib.filename_to_uri(self.path), None))]

    # ------------------------------------------------------------ drawing
    def draw_content(self, cr, w, h):
        t = self.ctx.theme
        left = [it for it in self.items if not it["done"]]
        shown = (left + [it for it in self.items if it["done"]])[:ROWS]   # open tasks first

        text(cr, "To-Do", 16, 13, 15, t.blue, weight=700)
        summary = f"{len(left)} left" if left else ("All done ✓" if self.items else "Nothing yet")
        extra = len(self.items) - len(shown)
        text(cr, summary + (f" · +{extra} more" if extra > 0 else ""), 72, 17, 11, t.fg2, weight=600)

        cx, cy = w - 28, 23                     # + button
        cr.set_source_rgba(*t.blue)
        cr.arc(cx, cy, 11, 0, 6.2832)
        cr.fill()
        cr.set_source_rgba(1, 1, 1, 1)
        cr.set_line_width(2)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.move_to(cx - 5, cy)
        cr.line_to(cx + 5, cy)
        cr.move_to(cx, cy - 5)
        cr.line_to(cx, cy + 5)
        cr.stroke()
        self.add_hotspot(cx - 14, cy - 14, 28, 28, self.add)

        row_h, y0 = 28, 44
        for r, item in enumerate(shown):
            y = y0 + r * row_h
            mid = y + row_h / 2
            if item["done"]:
                cr.set_source_rgba(*t.blue)
                cr.arc(28, mid, 8, 0, 6.2832)
                cr.fill()
                cr.set_source_rgba(1, 1, 1, 1)
                cr.set_line_width(1.8)
                cr.move_to(24.5, mid)
                cr.line_to(27, mid + 2.8)
                cr.line_to(31.8, mid - 3)
                cr.stroke()
            else:
                cr.set_source_rgba(*t.fg3)
                cr.set_line_width(1.5)
                cr.arc(28, mid, 7.5, 0, 6.2832)
                cr.stroke()
            color = t.fg3 if item["done"] else t.fg
            tw, _ = text(cr, item["text"], 46, mid, 12.5, color, weight=500, anchor="middle", max_width=w - 66)
            if item["done"]:
                cr.set_source_rgba(*t.fg3)
                cr.set_line_width(1)
                cr.move_to(46, mid + 0.5)
                cr.line_to(46 + min(tw, w - 66), mid + 0.5)
                cr.stroke()
            if r < len(shown) - 1:
                cr.set_source_rgba(*t.fg[:3], 0.07)
                cr.rectangle(46, y + row_h - 0.5, w - 62, 1)
                cr.fill()
            self.add_hotspot(14, y, w - 28, row_h, lambda it=item: self.toggle(it))
