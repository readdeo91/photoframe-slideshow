"""Small weather forecast for the slideshow: the rest of today by the hour, and 7 days.

Forecast by Open-Meteo.com (CC BY 4.0), free for private use without an account. The
place comes from the config: a town, or "latitude,longitude".
"""
import json
import math
import sys
import threading
import time
import urllib.parse
import urllib.request

import cairo
import gi

gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Pango, PangoCairo

from .config import settings

EVERY = 30 * 60         # seconds between updates
AGAIN = 3 * 60          # after a failure, for example while Wi-Fi is not ready
COLUMNS = 12            # most hours shown side by side
WIDE, EDGE = 48, 12     # one hour's width, and the space around everything
ROW, FOOT = 78, 15
SCALE = settings["weather"]["size"] / 100
WHITE, DIM, SUN, MOON = (1, 1, 1), (0.75, 0.8, 0.86), (1, 0.8, 0.2), (0.95, 0.93, 0.75)
CLOUD, DARK, DROP, FLAKE = (0.88, 0.91, 0.95), (0.62, 0.67, 0.74), (0.4, 0.72, 1), (1, 1, 1)


def ask(address, **what):
    request = urllib.request.Request(address + "?" + urllib.parse.urlencode(what),
                                     headers={"User-Agent": "photoframe"})
    with urllib.request.urlopen(request, timeout=20) as answer:
        return json.load(answer)


def find(place):
    """Position and name of a town, or of "latitude,longitude"."""
    try:
        latitude, longitude = (float(part) for part in place.split(","))
        return latitude, longitude, ""
    except ValueError:
        pass
    found = ask("https://geocoding-api.open-meteo.com/v1/search", name=place, count=1).get("results")
    if not found:
        raise ValueError(f"no place called {place}")
    return found[0]["latitude"], found[0]["longitude"], found[0]["name"]


class Weather:
    def __init__(self, place):
        self.place, self.where, self.data, self.version, self.drawn, self.picture = place, None, None, 0, None, None
        if place:
            threading.Thread(target=self.keep_fresh, daemon=True).start()

    def keep_fresh(self):
        told = None
        while True:
            try:
                self.where = self.where or find(self.place)
                self.data = ask("https://api.open-meteo.com/v1/forecast",
                                latitude=self.where[0], longitude=self.where[1], timezone="auto", forecast_days=8,
                                hourly="temperature_2m,weather_code,is_day",
                                daily="weather_code,temperature_2m_max,temperature_2m_min")
                self.version += 1
                wait, told = EVERY, None
            except (OSError, ValueError, KeyError) as problem:
                if str(problem) != told:
                    told = str(problem)
                    print(f"photoframe: weather: {told}", file=sys.stderr, flush=True)
                wait = AGAIN
            time.sleep(wait)

    def changed(self):
        """Draws the forecast again if it is new or the hour has changed."""
        now = time.localtime()
        state = self.version, now.tm_yday, now.tm_hour
        if not self.data or state == self.drawn:
            return False
        self.drawn = state
        try:
            self.picture = draw(self.data, self.where[2], now)
        except (KeyError, TypeError, ValueError) as problem:
            print(f"photoframe: weather: unexpected answer: {problem!r}", file=sys.stderr, flush=True)
            self.picture = None
        return True


def rows(data, now):
    """What to show: (label, code, daylight, temperatures) for the hours and for the days."""
    today = time.strftime("%Y-%m-%d", now)
    hours, days = data["hourly"], data["daily"]
    left = [(time_[11:13], code, light, (warm,)) for time_, code, light, warm in
            zip(hours["time"], hours["weather_code"], hours["is_day"], hours["temperature_2m"])
            if time_[:10] == today and int(time_[11:13]) >= now.tm_hour and None not in (code, warm)]
    # Early in the day there is only room for every second hour
    left = left[::math.ceil(len(left) / COLUMNS) or 1]
    week = [(time.strftime("%a", time.strptime(day, "%Y-%m-%d")), code, 1, (high, low)) for day, code, high, low in
            zip(days["time"], days["weather_code"], days["temperature_2m_max"], days["temperature_2m_min"])
            if day >= today and None not in (code, high, low)]
    return left, week[:7]


def draw(data, name, now):
    hours, week = rows(data, now)
    if not week:
        return None
    width = COLUMNS * WIDE + 2 * EDGE
    height = (ROW if hours else 0) + ROW + FOOT + EDGE
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, math.ceil(width * SCALE), math.ceil(height * SCALE))
    cr = cairo.Context(surface)
    cr.scale(SCALE, SCALE)
    panel(cr, width, height, 14)
    top = EDGE / 2
    for row in (hours, week):
        if not row:
            continue
        wide = WIDE if row is hours else COLUMNS * WIDE / 7
        for i, (label, code, light, degrees) in enumerate(row):
            x = EDGE + wide * (i + 0.5)
            write(cr, label, x, top, 14, DIM)
            icon(cr, code, light, x, top + 36, 17)
            if len(degrees) == 1:
                write(cr, f"{degrees[0]:.0f}°".replace("-0°", "0°"), x + 2, top + 54, 16, WHITE)
            else:
                high, low = (f"{d:.0f}°".replace("-0°", "0°") for d in degrees)
                write(cr, high, x - 17, top + 54, 16, WHITE)
                write(cr, low, x + 19, top + 54, 16, DIM)
        top += ROW
    write(cr, " · ".join(part for part in (name, "Weather data by Open-Meteo.com") if part),
          width / 2, height - FOOT - 5, 12.5, DIM)
    return surface


def panel(cr, width, height, r):
    """The dark, see-through background with round corners."""
    for x, y, start in ((width - r, r, -90), (width - r, height - r, 0), (r, height - r, 90), (r, r, 180)):
        cr.arc(x, y, r, math.radians(start), math.radians(start + 90))
    cr.set_source_rgba(0.05, 0.08, 0.13, 0.6)
    cr.fill()


def write(cr, words, middle, top, size, colour):
    layout = PangoCairo.create_layout(cr)
    font = Pango.FontDescription("Sans Bold")
    font.set_absolute_size(size * Pango.SCALE)
    layout.set_font_description(font)
    layout.set_text(words, -1)
    cr.move_to(middle - layout.get_pixel_size()[0] / 2, top)
    cr.set_source_rgb(*colour)
    PangoCairo.show_layout(cr, layout)
    cr.new_path()


def icon(cr, code, light, x, y, r):
    """The weather for a WMO code, r is about half its size."""
    cr.save()
    cr.translate(x, y)
    cr.scale(r / 10, r / 10)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    if code <= 1:
        sky(cr, light, 0, 0, 1)
    elif code == 2:
        sky(cr, light, 3.5, -3.5, 0.75)
        cloud(cr, CLOUD, -1.5, 2, 0.85)
    elif code == 3:
        cloud(cr, DARK, 2.5, -2, 0.8)
        cloud(cr, CLOUD, -1.5, 1.5, 0.9)
    elif code in (45, 48):
        cloud(cr, DARK, 0, -3, 0.85)
        lines(cr, DIM, [(-7, 4.5, 7, 4.5), (-5, 7.5, 5, 7.5)])
    else:
        cloud(cr, DARK if code >= 61 else CLOUD, 0, -2.5, 0.95)
        if code >= 95:
            cr.set_source_rgb(*SUN)
            for px, py in ((1, 0), (-3, 5.5), (-0.3, 5.5), (-1.5, 10), (3.5, 4), (0.8, 4)):
                cr.line_to(px, py)
            cr.fill()
        elif code in (71, 73, 75, 77, 85, 86):
            cr.set_source_rgb(*FLAKE)
            for px, py in ((-4.5, 5), (0, 5.5), (4.5, 5), (-2.2, 8.7), (2.3, 8.7)):
                cr.arc(px, py, 1.15, 0, 7)
                cr.fill()
        elif code in (56, 57, 66, 67):      # freezing rain
            lines(cr, DROP, [(-3.5, 4.5, -4.8, 8.5), (3.9, 4.5, 2.6, 8.5)])
            cr.set_source_rgb(*FLAKE)
            cr.arc(0, 7, 1.3, 0, 7)
            cr.fill()
        elif code < 60:                     # drizzle
            lines(cr, DROP, [(-3.6, 5, -4.1, 6.5), (0.3, 6.5, -0.2, 8), (4.1, 5, 3.6, 6.5)])
        else:
            drops = [(-4, 4.5, -5.3, 8.5), (0.6, 4.5, -0.7, 8.5), (5.2, 4.5, 3.9, 8.5)]
            lines(cr, DROP, drops[::2] if code in (61, 80) else drops)
    cr.restore()


def lines(cr, colour, parts):
    cr.set_source_rgb(*colour)
    cr.set_line_width(1.7)
    for x, y, x2, y2 in parts:
        cr.move_to(x, y)
        cr.line_to(x2, y2)
    cr.stroke()


def sky(cr, light, x, y, size):
    cr.save()
    cr.translate(x, y)
    cr.scale(size, size)
    if light:
        lines(cr, SUN, [(6.8 * math.cos(a), 6.8 * math.sin(a), 9 * math.cos(a), 9 * math.sin(a))
                        for a in (i * math.pi / 4 for i in range(8))])
        cr.arc(0, 0, 4.6, 0, 7)
        cr.fill()
    else:
        cr.set_source_rgb(*MOON)
        cr.arc(0, 0, 6.5, math.radians(-60), math.radians(150))
        cr.arc_negative(-2.8, -2.4, 5.6, math.radians(125), math.radians(-35))
        cr.fill()
    cr.restore()


def cloud(cr, colour, x, y, size):
    cr.save()
    cr.translate(x, y)
    cr.scale(size, size)
    cr.set_source_rgb(*colour)
    for px, py, r in ((-4.3, 1.5, 3.5), (-0.6, -1.5, 4.7), (4.4, 1.2, 3.8)):
        cr.arc(px, py, r, 0, 7)
        cr.fill()
    cr.rectangle(-4.3, 0, 8.7, 5)
    cr.fill()
    cr.restore()
