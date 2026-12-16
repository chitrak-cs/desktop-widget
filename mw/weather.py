"""Current conditions + hourly forecast, in the style of the macOS Weather widget.

Data comes from Open-Meteo (free, no API key). Nothing is fetched until you set a
city: click the widget, or right-click > Set Location.
"""
import json
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime

import cairo
from gi.repository import GLib, Gtk

from .base import GlassWidget
from .draw import hex_rgb, text, weather_icon

FORECAST = "https://api.open-meteo.com/v1/forecast"
GEOCODE = "https://geocoding-api.open-meteo.com/v1/search"

# WMO weather code -> (icon kind, description)
WMO = {0: ("clear", "Clear"), 1: ("clear", "Mostly Clear"), 2: ("partly", "Partly Cloudy"),
       3: ("cloudy", "Cloudy"), 45: ("fog", "Foggy"), 48: ("fog", "Foggy"),
       51: ("drizzle", "Light Drizzle"), 53: ("drizzle", "Drizzle"), 55: ("drizzle", "Heavy Drizzle"),
       56: ("drizzle", "Freezing Drizzle"), 57: ("drizzle", "Freezing Drizzle"),
       61: ("rain", "Light Rain"), 63: ("rain", "Rain"), 65: ("rain", "Heavy Rain"),
       66: ("rain", "Freezing Rain"), 67: ("rain", "Freezing Rain"),
       71: ("snow", "Light Snow"), 73: ("snow", "Snow"), 75: ("snow", "Heavy Snow"),
       77: ("snow", "Snow Grains"), 80: ("rain", "Showers"), 81: ("rain", "Showers"),
       82: ("rain", "Heavy Showers"), 85: ("snow", "Snow Showers"), 86: ("snow", "Snow Showers"),
       95: ("thunder", "Thunderstorm"), 96: ("thunder", "Thunderstorm"), 99: ("thunder", "Thunderstorm")}

# (icon kind group, is_day) -> sky gradient (top, bottom)
SKIES = {("clear", 1): ("#2F7FD8", "#6CB4F0"), ("clear", 0): ("#0B1A3C", "#2B3F72"),
         ("cloudy", 1): ("#5F7690", "#97A9BC"), ("cloudy", 0): ("#252E3B", "#46505F"),
         ("rain", 1): ("#45566B", "#71839A"), ("rain", 0): ("#1D2531", "#3A4554"),
         ("snow", 1): ("#7F97B2", "#B9C8D8"), ("snow", 0): ("#2C3850", "#55647D"),
         ("thunder", 1): ("#363B4C", "#5C6276"), ("thunder", 0): ("#191C26", "#363A49")}
SKY_GROUP = {"clear": "clear", "partly": "clear", "cloudy": "cloudy", "fog": "cloudy",
             "drizzle": "rain", "rain": "rain", "snow": "snow", "thunder": "thunder"}


def _get_json(url, params):
    req = urllib.request.Request(f"{url}?{urllib.parse.urlencode(params)}",
                                 headers={"User-Agent": "macwidgets/1.0"})
    with urllib.request.urlopen(req, timeout=12) as resp:
        return json.load(resp)


def _geocode(query):
    """'Paris' or 'Paris, FR' / 'Paris, France' -> (lat, lon, display name)."""
    name, _, country = (part.strip() for part in query.partition(","))
    results = _get_json(GEOCODE, {"name": name, "count": 10, "language": "en"}).get("results") or []
    if country:
        c = country.lower()
        results = [r for r in results
                   if c in (str(r.get("country", "")).lower(), str(r.get("country_code", "")).lower())] or results
    if not results:
        raise LookupError(f'No place called "{query}"')
    r = results[0]
    return r["latitude"], r["longitude"], r["name"]


class WeatherWidget(GlassWidget):
    key = "weather"
    title = "Weather"
    cols = 2
    interval_ms = 60_000

    def setup(self):
        self.data = None
        self.place_name = ""
        self.error = None
        self.loading = False
        self.last_fetch = 0.0

    @property
    def cfg(self):
        return self.ctx.config["weather"]

    def configured(self):
        c = self.cfg
        return bool(c.get("city")) or (c.get("latitude") is not None and c.get("longitude") is not None)

    def tick(self):
        stale_after = 900 if (self.data and not self.error) else 120
        if self.configured() and not self.loading and time.time() - self.last_fetch > stale_after:
            self.fetch()

    def fetch(self):
        if not self.configured():
            return
        self.loading = True
        self.last_fetch = time.time()
        threading.Thread(target=self._worker, args=(dict(self.cfg),), daemon=True).start()

    def _worker(self, c):
        try:
            lat, lon, name = c.get("latitude"), c.get("longitude"), c.get("city") or ""
            if lat is None or lon is None:
                cache = self.ctx.state.get("geocode", {})
                hit = cache.get(name.lower())
                if hit:
                    lat, lon, name = hit
                else:
                    lat, lon, name = _geocode(name)
                    GLib.idle_add(self._remember_geocode, c["city"].lower(), [lat, lon, name])
            data = _get_json(FORECAST, {
                "latitude": lat, "longitude": lon, "timezone": "auto", "forecast_days": 2,
                "current": "temperature_2m,weather_code,is_day",
                "hourly": "temperature_2m,weather_code,is_day",
                "daily": "temperature_2m_max,temperature_2m_min",
                "temperature_unit": "fahrenheit" if c.get("units") == "fahrenheit" else "celsius",
            })
            GLib.idle_add(self._done, data, name, None)
        except Exception as exc:  # network down, bad city, API change...
            GLib.idle_add(self._done, None, None, exc)

    def _remember_geocode(self, key, value):
        self.ctx.state.setdefault("geocode", {})[key] = value
        self.ctx.save_state_soon()
        return False

    def _done(self, data, name, error):
        self.loading = False
        self.error = error
        if data:
            self.data, self.place_name = data, name
        self.queue_draw()
        return False

    def ask_city(self):
        dialog = Gtk.Dialog(title="Weather Location")
        dialog.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Save", Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.OK)
        dialog.set_keep_above(True)
        box = dialog.get_content_area()
        box.set_spacing(8)
        box.set_border_width(16)
        box.add(Gtk.Label(label="City (for example: Paris, or Paris, FR)", xalign=0))
        entry = Gtk.Entry(text=self.cfg.get("city") or "", activates_default=True)
        box.add(entry)
        units = Gtk.ComboBoxText()
        units.append("celsius", "Celsius (°C)")
        units.append("fahrenheit", "Fahrenheit (°F)")
        units.set_active_id(self.cfg.get("units") or "celsius")
        box.add(units)
        dialog.show_all()
        dialog.present_with_time(Gtk.get_current_event_time())
        if dialog.run() == Gtk.ResponseType.OK and entry.get_text().strip():
            self.cfg.update(city=entry.get_text().strip(), latitude=None, longitude=None,
                            units=units.get_active_id())
            self.ctx.save_config()
            self.data, self.error = None, None
            self.fetch()
        dialog.destroy()

    def menu_items(self):
        return [("Set Weather Location…", self.ask_city), ("Refresh Weather", self.fetch)]

    # ------------------------------------------------------------ drawing
    def _now(self):
        cur = self.data["current"]
        kind, desc = WMO.get(cur["weather_code"], ("cloudy", "—"))
        return cur, kind, desc, int(cur.get("is_day", 1))

    def draw_background(self, cr, w, h):
        if not self.data:
            return self.draw_glass(cr, w, h)
        _, kind, _, day = self._now()
        top, bottom = SKIES[(SKY_GROUP[kind], day)]
        grad = cairo.LinearGradient(0, 0, 0, h)
        grad.add_color_stop_rgba(0, *hex_rgb(top))
        grad.add_color_stop_rgba(1, *hex_rgb(bottom))
        cr.set_source(grad)
        cr.paint()

    def draw_content(self, cr, w, h):
        t = self.ctx.theme
        if not self.data:
            weather_icon(cr, "partly", 52, h / 2, 54, True)
            text(cr, "Weather", 96, h / 2 - 22, 16, t.fg, weight=700)
            if not self.configured():
                msg = "Click to set your city"
                self.add_hotspot(0, 0, w, h, self.ask_city)
            elif self.error:
                msg = str(self.error) if isinstance(self.error, LookupError) else "Can't reach the weather service"
            else:
                msg = "Loading…"
            text(cr, msg, 96, h / 2 + 2, 12, t.fg2, weight=500, max_width=w - 112)
            return

        white, soft = (1, 1, 1, 1), (1, 1, 1, 0.82)
        cur, kind, desc, day = self._now()
        daily = self.data["daily"]
        text(cr, self.place_name, 16, 13, 14, white, weight=700, max_width=w / 2)
        text(cr, f"{round(cur['temperature_2m'])}°", 13, 28, 42, white, weight=300)
        weather_icon(cr, kind, w - 32, 30, 32, bool(day))
        text(cr, desc, w - 16, 47, 12, white, weight=600, align="right")
        text(cr, f"H:{round(daily['temperature_2m_max'][0])}°  L:{round(daily['temperature_2m_min'][0])}°",
             w - 16, 63, 12, white, weight=600, align="right")

        hourly = self.data["hourly"]
        now_hour = cur["time"][:13]               # 'YYYY-MM-DDTHH' in the location's timezone
        start = next((i for i, s in enumerate(hourly["time"]) if s[:13] >= now_hour), 0)
        cols = 6
        colw = (w - 24) / cols
        for k in range(cols):
            i = start + k
            if i >= len(hourly["time"]):
                break
            x = 12 + colw * (k + 0.5)
            hour = datetime.strptime(hourly["time"][i], "%Y-%m-%dT%H:%M")
            if k == 0:
                label = "Now"
            elif self.ctx.config.get("clock_24h"):
                label = hour.strftime("%H:00")
            else:
                label = hour.strftime("%I %p").lstrip("0")
            hkind = WMO.get(hourly["weather_code"][i], ("cloudy", ""))[0]
            text(cr, label, x, 98, 10.5, soft, weight=600, align="center")
            weather_icon(cr, hkind, x, 125, 25, bool(hourly["is_day"][i]))
            text(cr, f"{round(hourly['temperature_2m'][i])}°", x, 141, 12.5, white, weight=600, align="center")
