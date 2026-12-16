"""Fake macOS "vibrancy": blur the wallpaper once, then crop the patch behind each widget.

The widgets only ever sit on the bare desktop, so the only thing behind them is the
wallpaper. Blurring it ahead of time is far cheaper than real compositor blur, and
it keeps working while a widget is being dragged.
"""
import re

import cairo
from gi.repository import Gio
from PIL import Image, ImageEnhance, ImageFilter


def pil_to_surface(img):
    img = img.convert("RGBA")
    w, h = img.size
    data = bytearray(img.tobytes("raw", "BGRA"))  # cairo ARGB32 is BGRA in memory (little-endian)
    stride = cairo.ImageSurface.format_stride_for_width(cairo.FORMAT_ARGB32, w)
    return cairo.ImageSurface.create_for_data(data, cairo.FORMAT_ARGB32, w, h, stride)


def _fit(img, w, h, mode, fill):
    """Reproduce GNOME's picture-options so the crop lines up with the real wallpaper."""
    iw, ih = img.size
    if mode == "stretched":
        return img.resize((w, h), Image.LANCZOS)
    canvas = Image.new("RGB", (w, h), fill)
    if mode in ("scaled",):
        s = min(w / iw, h / ih)
    elif mode in ("centered", "none"):
        s = 1.0
    else:  # zoom / spanned / wallpaper -> cover
        s = max(w / iw, h / ih)
    nw, nh = max(1, round(iw * s)), max(1, round(ih * s))
    scaled = img.resize((nw, nh), Image.LANCZOS) if s != 1.0 else img
    canvas.paste(scaled, ((w - nw) // 2, (h - nh) // 2))
    return canvas


class Backdrop:
    def __init__(self, blur_radius=34, saturation=1.6):
        self.blur_radius = blur_radius
        self.saturation = saturation
        self.bg = Gio.Settings.new("org.gnome.desktop.background")
        self.iface = Gio.Settings.new("org.gnome.desktop.interface")
        self._cache = {}
        self._listeners = []
        for key in ("picture-uri", "picture-uri-dark", "picture-options", "primary-color"):
            self.bg.connect(f"changed::{key}", self._invalidate)
        self.iface.connect("changed::color-scheme", self._invalidate)

    def on_change(self, callback):
        self._listeners.append(callback)

    def _invalidate(self, *_):
        self._cache.clear()
        for cb in self._listeners:
            cb()

    def _wallpaper(self):
        dark = self.iface.get_string("color-scheme") == "prefer-dark"
        uri = self.bg.get_string("picture-uri-dark" if dark else "picture-uri") \
            or self.bg.get_string("picture-uri")
        path = Gio.File.new_for_uri(uri).get_path() if uri else None
        if path and path.endswith(".xml"):  # GNOME slideshow: use its first image
            try:
                m = re.search(r"<file>\s*([^<]+?)\s*</file>", open(path).read())
                path = m.group(1) if m else None
            except OSError:
                path = None
        return path

    def _fill_color(self):
        c = self.bg.get_string("primary-color").lstrip("#")
        try:  # GNOME stores either #rrggbb or #rrrrggggbbbb
            step = len(c) // 3
            return tuple(int(c[i * step:i * step + 2], 16) for i in range(3))
        except ValueError:
            return (30, 30, 30)

    def fitted(self, w, h):
        """The wallpaper exactly as GNOME paints it on a w x h monitor (unblurred)."""
        try:
            img = Image.open(self._wallpaper()).convert("RGB")
        except Exception:
            img = Image.new("RGB", (w, h), self._fill_color())
        return _fit(img, w, h, self.bg.get_string("picture-options"), self._fill_color())

    def _render(self, w, h):
        img = self.fitted(w, h)
        # Blur at quarter size: 16x less work, and invisible after a blur this strong.
        small = img.resize((max(1, w // 4), max(1, h // 4)), Image.BILINEAR)
        small = small.filter(ImageFilter.GaussianBlur(self.blur_radius / 4))
        small = ImageEnhance.Color(small).enhance(self.saturation)
        return small.resize((w, h), Image.BILINEAR)

    def patch(self, monitor, x, y, w, h):
        """Blurred wallpaper under screen rect (x, y, w, h) on the given Gdk.Rectangle monitor."""
        key = (monitor.width, monitor.height)
        if key not in self._cache:
            self._cache[key] = self._render(*key)
        img = self._cache[key]
        lx = min(max(0, x - monitor.x), max(0, monitor.width - w))
        ly = min(max(0, y - monitor.y), max(0, monitor.height - h))
        return pil_to_surface(img.crop((lx, ly, lx + w, ly + h)))
