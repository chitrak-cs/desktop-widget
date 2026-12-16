"""Month calendar, in the style of the macOS Calendar widget (month view)."""
import calendar
from datetime import date

from .base import GlassWidget
from .draw import TAU, text


class CalendarWidget(GlassWidget):
    key = "calendar"
    title = "Calendar"
    interval_ms = 30_000

    def draw_content(self, cr, w, h):
        t = self.ctx.theme
        today = date.today()
        sunday_first = str(self.ctx.config.get("week_starts_on", "sunday")).lower().startswith("sun")
        weeks = calendar.Calendar(6 if sunday_first else 0).monthdayscalendar(today.year, today.month)
        weekend_cols = (0, 6) if sunday_first else (5, 6)
        initials = "SMTWTFS" if sunday_first else "MTWTFSS"

        pad = 13
        text(cr, today.strftime("%B").upper(), pad + 3, 13, 11.5, t.red, weight=700)
        colw = (w - 2 * pad) / 7
        for i, letter in enumerate(initials):
            text(cr, letter, pad + colw * (i + 0.5), 33, 9.5, t.fg2, weight=700, align="center")

        top = 50
        rowh = (h - top - 8) / len(weeks)
        for r, week in enumerate(weeks):
            for c, day in enumerate(week):
                if not day:
                    continue
                x, y = pad + colw * (c + 0.5), top + rowh * (r + 0.5)
                if day == today.day:
                    cr.set_source_rgba(*t.red)
                    cr.arc(x, y, min(colw, rowh) / 2 + 0.5, 0, TAU)
                    cr.fill()
                    color, weight = (1, 1, 1, 1), 700
                else:
                    color, weight = (t.fg2 if c in weekend_cols else t.fg), 600
                text(cr, str(day), x, y, 10.5, color, weight=weight, align="center", anchor="middle")
