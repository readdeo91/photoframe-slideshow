"""Next public transport departures near a point in Budapest, for the slideshow.

Data source: BKK Zrt., CC BY 4.0. It needs a key from https://opendata.bkk.hu/keys in
BKK_KEY, and the point as "latitude,longitude" in BKK_PLACE. Both are private: they
belong in the file .env, never in the repository.
"""
import math
import sys
import threading
import time
import urllib.error

import cairo
import gi

gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Pango, PangoCairo

from .config import secrets, settings
from .weather import DIM, WHITE, ask, panel

ADDRESS = "https://futar.bkk.hu/api/query/v1/ws/otp/api/where/arrivals-and-departures-for-location"
EVERY = 30              # seconds between updates
AGAIN = 60              # after a failure
REFUSED = 5 * 60        # while the key is not approved yet
OLD = 5 * 60            # without news for this long, nothing is shown
AHEAD = 90              # minutes to look ahead
LINES, TIMES = 7, 3     # most lines shown, and departures of each
WIDE, ROW, FOOT, EDGE = 484, 24, 16, 9


SCALE = settings["departures"]["size"] / 100


class Departures:
    def __init__(self, wanted):
        self.key, place = secrets["BKK_KEY"], secrets["BKK_PLACE"]
        self.rows, self.fetched, self.shown, self.picture, self.on = [], 0, [], None, False
        if not wanted:
            return
        if not self.key:
            self.tell("BKK_KEY is missing in .env")
            return
        try:
            self.where = tuple(float(part) for part in place.split(","))
            self.on = len(self.where) == 2
        except ValueError:
            pass
        if self.on:
            threading.Thread(target=self.keep_fresh, daemon=True).start()
        else:
            self.tell("BKK_PLACE must be latitude,longitude")

    @staticmethod
    def tell(problem):
        print(f"photoframe: departures: {problem}", file=sys.stderr, flush=True)

    def keep_fresh(self):
        told = None
        while True:
            try:
                latitude, longitude = self.where
                answer = ask(ADDRESS, key=self.key, version=4, lat=latitude, lon=longitude,
                             radius=settings["departures"]["radius"], minutesBefore=0, minutesAfter=AHEAD,
                             stopTimeType="DEPARTURE", groupLimit=4, limit=200, includeReferences="compact")
                if answer.get("status", "OK") != "OK":
                    raise ValueError(f"answer {answer['status']}")
                self.rows, self.fetched = sort(answer["data"], self.where), time.monotonic()
                wait, told = EVERY, None
            except Exception as problem:        # whatever happens, the slideshow goes on
                # The address holds the key, so only these short texts are printed
                refused = isinstance(problem, urllib.error.HTTPError) and problem.code in (401, 403)
                words = "the key is wrong or not approved yet" if refused else f"{type(problem).__name__}: {problem}"
                words = words.replace(self.key, "KEY")
                if words != told:
                    told = words
                    self.tell(told)
                wait = REFUSED if refused else AGAIN
            time.sleep(wait)

    def changed(self):
        """Draws the list again if a line, a time or the minutes left have changed."""
        fresh = self.fetched and time.monotonic() - self.fetched < OLD
        shown = coming(self.rows, time.time()) if fresh else []
        if shown == self.shown:
            return False
        self.shown = shown
        self.picture = draw(shown) if shown else None
        return True


def sort(data, where):
    """Departures by line and destination, each only from its nearest stop."""
    routes, stops = data["references"]["routes"], data["references"]["stops"]
    found = {}
    for group in data["list"]:
        route = routes.get(group.get("routeId")) or {}
        style = route.get("style") or {}
        icon = style.get("icon") or {}
        name = route.get("shortName") or icon.get("text") or "?"      # M3, where the icon says 3
        colours = (style.get("color") or route.get("color") or "555555",
                   icon.get("textColor") or route.get("textColor") or "FFFFFF")
        for stop_time in group.get("stopTimes") or []:
            live = stop_time.get("predictedDepartureTime")
            leaves = live or stop_time.get("departureTime")
            if not leaves or stop_time.get("pickupAllowed") is False:
                continue        # ends here
            stop = stops.get(stop_time.get("stopId")) or {}
            to = group.get("headsign") or stop_time.get("stopHeadsign") or ""
            away = distance(where, (stop.get("lat", 0), stop.get("lon", 0)))
            nearest = found.setdefault((name, to), {})
            if not nearest or away < nearest["away"] - 1:
                nearest.update(away=away, name=name, to=to, colours=colours, stop=stop.get("name", ""), times=set())
            if away <= nearest["away"] + 1:
                nearest["times"].add((leaves, bool(live) and not stop_time.get("uncertain")))
    return list(found.values())


def distance(a, b):
    """Metres between two points that are close to each other."""
    return math.hypot(a[0] - b[0], (a[1] - b[1]) * math.cos(math.radians(a[0]))) * 111_200


def coming(rows, now):
    """What to show at this moment: soonest first, with the minutes left."""
    result = []
    for row in rows:
        left = [(int((leaves - now) // 60), live) for leaves, live in sorted(row["times"]) if leaves >= now]
        if left:
            result.append((left[:TIMES], row["name"], row["to"], row["stop"], row["colours"]))
    return sorted(result, key=lambda row: (row[0][0][0], row[1], row[2]))[:LINES]


def draw(shown):
    height = EDGE + len(shown) * ROW + FOOT + 4
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, math.ceil(WIDE * SCALE), math.ceil(height * SCALE))
    cr = cairo.Context(surface)
    cr.scale(SCALE, SCALE)
    panel(cr, WIDE, height, 10)
    for i, (left, name, to, stop, (back, front)) in enumerate(shown):
        middle = EDGE + ROW * (i + 0.5) - 1
        cr.rectangle(EDGE, middle - 9, 42, 18)
        cr.set_source_rgb(*colour(back, (0.33, 0.33, 0.33)))
        cr.fill()
        write(cr, name, EDGE + 21, middle, 13, colour(front, WHITE), 0.5, 40)
        x = WIDE - EDGE
        for place, (minutes, live) in reversed(list(enumerate(left))):
            words = f"{minutes} min" if minutes else "now"
            write(cr, words, WIDE - EDGE - 52 * (TIMES - 1 - place), middle, 13, WHITE if live else DIM, 1)
        start, end = EDGE + 50, x - 52 * TIMES - 6
        start += write(cr, to, start, middle, 13, WHITE, 0, end - start) + 7
        if end - start > 30:
            write(cr, stop, start, middle + 0.5, 10.5, DIM, 0, end - start)
    write(cr, "Data source: BKK Zrt., CC BY 4.0", WIDE / 2, height - FOOT / 2 - 2, 9, DIM, 0.5)
    return surface


def colour(text, default):
    try:
        return tuple(int(text[i:i + 2], 16) / 255 for i in (0, 2, 4))
    except (TypeError, ValueError):
        return default


def write(cr, words, x, middle, size, paint, align, room=None):
    """One line of text, shortened to the room there is. Returns its width."""
    layout = PangoCairo.create_layout(cr)
    font = Pango.FontDescription("Sans Bold")
    font.set_absolute_size(size * Pango.SCALE)
    layout.set_font_description(font)
    layout.set_text(words, -1)
    if room and layout.get_pixel_size()[0] > room:
        layout.set_width(int(room * Pango.SCALE))
        layout.set_ellipsize(Pango.EllipsizeMode.END)
    _, area = layout.get_pixel_extents()
    cr.move_to(x - area.width * align - area.x, middle - area.height / 2)
    cr.set_source_rgb(*paint)
    PangoCairo.show_layout(cr, layout)
    cr.new_path()
    return area.width
