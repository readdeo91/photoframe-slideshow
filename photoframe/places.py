"""The town or village where a photo was taken, looked up on this device.

The localities come from a file made with make-localities.py. A prepared photo does not
keep its exact position, only the OpenStreetMap id of the locality. The name is read when
the photo is shown, so another language counts from the next opening.
"""
import array
import contextlib
import itertools
import json
import math
import os
import pathlib
import sqlite3
import sys
import zlib

from .config import settings

FILE = os.path.expanduser(settings["photo_place"]["file"])
LANGUAGE = settings["photo_place"]["language"].strip()
ON = settings["widgets"]["photo_place"]
GPS, AREA = 0x8825, 0x1C        # the position in a photo's details, and the area's name in it
MARK = b"ASCII\0\0\0osm:"
KINDS = "nwr"                   # OpenStreetMap's nodes, ways and relations
SCALE = 100_000                 # outlines are stored in steps of about a metre
told = set()


def tell(problem):
    if problem not in told:
        told.add(problem)
        print(f"photoframe: places: {problem}", file=sys.stderr, flush=True)


def number(osm):
    """n123 as one number, which is the key in the file."""
    return int(osm[1:]) * 3 + KINDS.index(osm[0])


def distance(lat, lon, other_lat, other_lon):
    """In kilometres, exact enough for a few dozen of them."""
    east = (lon - other_lon + 180) % 360 - 180
    return 111.2 * math.hypot(lat - other_lat, east * math.cos(math.radians(lat)))


def pack(rings):
    """Rings of whole numbers (x, y, x, y ...) as small data: only the steps between points."""
    out = array.array("i", [len(rings), *map(len, rings)])
    for ring in rings:
        for values in (ring[::2], ring[1::2]):
            out.append(values[0])
            out.extend(b - a for a, b in itertools.pairwise(values))
    if sys.byteorder == "big":
        out.byteswap()
    return zlib.compress(out.tobytes(), 9)


def inside(shape, lat, lon):
    """Whether the point is in the outline: a line from it crosses the border an odd number of times."""
    data = array.array("i", zlib.decompress(shape))
    if sys.byteorder == "big":
        data.byteswap()
    x, y, hit, at = lon * SCALE, lat * SCALE, False, 1 + data[0]
    for length in data[1:1 + data[0]]:
        half = length // 2
        xs = list(itertools.accumulate(data[at:at + half]))
        ys = list(itertools.accumulate(data[at + half:at + length]))
        at += length
        for (x1, x2), (y1, y2) in zip(itertools.pairwise(xs), itertools.pairwise(ys)):
            if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
                hit = not hit
    return hit


def ask(question, values):
    """The rows found, or none if the file is missing or damaged."""
    try:
        address = pathlib.Path(FILE).absolute().as_uri() + "?mode=ro"
        with contextlib.closing(sqlite3.connect(address, uri=True)) as file:
            return file.execute(question, values).fetchall()
    except sqlite3.Error as problem:
        tell(f"{FILE}: {problem}")
        return []


def locate(lat, lon):
    """The locality at a position, like "n123", or None far from all of them."""
    rows = ask("SELECT l.id, lat, lon, reach, size, shape FROM box JOIN locality l USING (id) "
               "WHERE south <= ? AND north >= ? AND west <= ? AND east >= ?", (lat, lat, lon, lon))
    # In an outline: the smallest one. Otherwise the nearest, where a big city reaches further.
    found = [(row[4], row[0]) for row in rows if row[5] and inside(row[5], lat, lon)]
    if not found:
        near = [(distance(lat, lon, row[1], row[2]) / row[3], row[0]) for row in rows]
        found = [place for place in near if place[0] <= 1]
    if not found:
        return None
    key = min(found)[1]
    return f"{KINDS[key % 3]}{key // 3}"


def name(osm, language=None):
    """In the wanted language, else in English, else as it is called there."""
    for english, local, names in ask("SELECT en, local, names FROM locality WHERE id = ?", (number(osm),)):
        names = json.loads(names) if names else {}
        return names.get(language or LANGUAGE) or english or names.get("en") or local
    return None


def position(exif):
    """Latitude and longitude from a photo's details, or None."""
    gps = exif.get_ifd(GPS)
    try:
        lat, lon = (float(d) + float(m) / 60 + float(s) / 3600 for d, m, s in (gps[2], gps[4]))
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return None
    lat, lon = -lat if gps.get(1) == "S" else lat, -lon if gps.get(3) == "W" else lon
    # 0, 0 is what some cameras write when they do not know
    return (lat, lon) if abs(lat) <= 90 and abs(lon) <= 180 and (lat or lon) else None


def write(exif, osm):
    exif.get_ifd(GPS)[AREA] = MARK + osm.encode()


def place_taken(exif):
    """The name of the place for a photo, prepared or not. Never stops the slideshow."""
    try:
        area = exif.get_ifd(GPS).get(AREA)
        if isinstance(area, bytes) and area.startswith(MARK):
            osm = area[len(MARK):].decode()
        else:
            where = position(exif)
            osm = where and locate(*where)
        return name(osm) if osm else None
    except Exception as problem:
        tell(f"{type(problem).__name__}: {problem}")
        return None
