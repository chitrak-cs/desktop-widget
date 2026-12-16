"""GitHub contribution heatmap + streak, via the `gh` CLI you're already signed in to."""
import json
import subprocess
import threading
import time
from datetime import date, timedelta

from gi.repository import Gio, GLib

from .base import GlassWidget
from .draw import hex_rgb, rounded_rect, text

QUERY = ("query { viewer { login contributionsCollection { contributionCalendar { totalContributions "
         "weeks { contributionDays { date contributionCount weekday } } } } } }")
LEVELS_DARK = [hex_rgb(c) for c in ("#0E4429", "#006D32", "#26A641", "#39D353")]
LEVELS_LIGHT = [hex_rgb(c) for c in ("#9BE9A8", "#40C463", "#30A14E", "#216E39")]


def _quartiles(counts):
    """Cut points between the four green shades, from the non-zero days (GitHub-style)."""
    nz = sorted(c for c in counts if c > 0)
    if not nz:
        return (1, 1, 1)
    return tuple(nz[min(len(nz) - 1, int(len(nz) * q))] for q in (0.25, 0.5, 0.75))


class GitHubWidget(GlassWidget):
    key = "github"
    title = "GitHub"
    cols = 2
    interval_ms = 60_000

    def setup(self):
        self.login, self.total, self.weeks = "", 0, []
        self.error, self.loading, self.last = None, False, 0.0

    def tick(self):
        if not self.loading and time.time() - self.last > (1800 if self.weeks and not self.error else 300):
            self.refresh()

    def refresh(self):
        self.loading, self.last = True, time.time()
        threading.Thread(target=self._worker, daemon=True).start()

    def _worker(self):
        try:
            out = subprocess.run(["gh", "api", "graphql", "-f", f"query={QUERY}"],
                                 capture_output=True, text=True, timeout=40)
            if out.returncode:
                raise RuntimeError((out.stderr.strip().splitlines() or ["gh failed"])[-1])
            viewer = json.loads(out.stdout)["data"]["viewer"]
            cal = viewer["contributionsCollection"]["contributionCalendar"]
            weeks = [[(d["date"], d["contributionCount"], d["weekday"]) for d in w["contributionDays"]]
                     for w in cal["weeks"]]
            GLib.idle_add(self._done, viewer["login"], cal["totalContributions"], weeks, None)
        except FileNotFoundError:
            GLib.idle_add(self._done, "", 0, [], RuntimeError("Install the GitHub CLI (gh) and run gh auth login"))
        except Exception as exc:
            GLib.idle_add(self._done, "", 0, [], exc)

    def _done(self, login, total, weeks, error):
        self.loading, self.error = False, error
        if weeks:
            self.login, self.total, self.weeks = login, total, weeks
        self.queue_draw()
        return False

    def _streak(self):
        counts = {d: c for week in self.weeks for (d, c, _) in week}
        day = date.today()
        if counts.get(day.isoformat(), 0) == 0:   # today isn't over yet: count up to yesterday
            day -= timedelta(days=1)
        streak = 0
        while counts.get(day.isoformat(), 0) > 0:
            streak += 1
            day -= timedelta(days=1)
        return streak, counts.get(date.today().isoformat(), 0)

    def open_profile(self):
        if self.login:
            Gio.AppInfo.launch_default_for_uri(f"https://github.com/{self.login}", None)

    def menu_items(self):
        return [("Open GitHub Profile", self.open_profile), ("Refresh", self.refresh)]

    def draw_content(self, cr, w, h):
        t = self.ctx.theme
        if not self.weeks:
            text(cr, "GitHub", 16, 16, 15, t.fg, weight=700)
            msg = "Loading contributions…" if not self.error else str(self.error)
            text(cr, msg, 16, 40, 11.5, t.fg2, weight=500, max_width=w - 32)
            return

        streak, today = self._streak()
        text(cr, self.login, 16, 13, 14, t.fg, weight=700, max_width=w * 0.55)
        self.add_hotspot(16, 13, w * 0.5, 18, self.open_profile)
        text(cr, f"{self.total:,} contributions this year", 16, 32, 11, t.fg2, weight=500)
        text(cr, f"{streak}", w - 16, 9, 24, t.green if streak else t.fg3, weight=700, align="right")
        text(cr, "day streak" if today == 0 else f"day streak · {today} today", w - 16, 38, 10,
             t.fg2, weight=600, align="right")

        cell, gap = 11, 3
        ncols = int((w - 32 + gap) // (cell + gap))
        shown = self.weeks[-ncols:]
        x0 = w - 16 - len(shown) * (cell + gap) + gap      # right-align so this week sits at the edge
        y0 = 56
        q1, q2, q3 = _quartiles([c for week in shown for (_, c, _) in week])
        levels = LEVELS_DARK if t.dark else LEVELS_LIGHT
        today_iso = date.today().isoformat()
        for col, week in enumerate(shown):
            for (d, c, weekday) in week:
                x, y = x0 + col * (cell + gap), y0 + weekday * (cell + gap)
                rounded_rect(cr, x, y, cell, cell, 2.5)
                if c == 0:
                    cr.set_source_rgba(*t.fg[:3], 0.08)
                else:
                    cr.set_source_rgba(*levels[0 if c <= q1 else 1 if c <= q2 else 2 if c <= q3 else 3])
                cr.fill()
                if d == today_iso:
                    rounded_rect(cr, x - 1, y - 1, cell + 2, cell + 2, 3)
                    cr.set_source_rgba(*t.fg[:3], 0.7)
                    cr.set_line_width(1.2)
                    cr.stroke()
