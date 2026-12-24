#!/usr/bin/env python3
"""Makes the file with the world's localities for the widget photo_place.

	./make-localities.py osm_locality.sql localities.db

Reads a PostgreSQL export (COPY ... FROM stdin) of OpenStreetMap localities with the columns
in NEEDED. The position is latitude and longitude, the outline ("shape") a MultiPolygon as
hexadecimal EWKB, or empty. The data is (c) OpenStreetMap contributors, under the ODbL.
"""
import json
import math
import multiprocessing
import os
import re
import sqlite3
import struct
import sys

from photoframe.places import SCALE, number, pack

NEEDED = "osm_id place name_en name_local localized_names population latitude longitude shape".split()
REACH = {"village": 3, "town": 5, "city": 8}    # kilometres around the centre, at least
PEOPLE = 4000       # in a square kilometre: how far a big city reaches
FURTHEST = 30
ESCAPES = {"t": "\t", "n": "\n", "r": "\r", "b": "\b", "f": "\f", "v": "\v"}


def plain(field):
    if field == "\\N":
        return None
    return re.sub(r"\\(.)", lambda found: ESCAPES.get(found[1], found[1]), field) if "\\" in field else field


def rings_of(shape):
    data = bytes.fromhex(shape)
    if data[:9] != bytes.fromhex("0106000020E6100000"):
        raise ValueError("the outline is not a little-endian MultiPolygon in EPSG:4326")
    polygons, at, rings = struct.unpack_from("<I", data, 9)[0], 13, []
    for _ in range(polygons):
        count, at = struct.unpack_from("<I", data, at + 5)[0], at + 9
        for _ in range(count):
            points, at = struct.unpack_from("<I", data, at)[0], at + 4
            rings.append([round(value * SCALE) for value in struct.unpack_from(f"<{2 * points}d", data, at)])
            at += 16 * points
    return rings


def convert(line):
    """One line of the export as a row for each of the two tables."""
    osm, kind, english, local, names, people, lat, lon, shape = (
        plain(field) for field in (line.rstrip("\n").split("\t")[place] for place in columns))
    lat, lon = float(lat), float(lon)
    reach = min(FURTHEST, max(REACH.get(kind, 3), math.sqrt(int(people or 0) / PEOPLE / math.pi)))
    # Names that are used anyway when this one is missing do not need to be stored
    names = json.loads(names) if names else {}
    english = english or names.get("en")
    names = {language: name for language, name in names.items() if name != (english or local)}
    high = reach / 111.2
    wide = high / max(0.05, math.cos(math.radians(lat)))
    box, size, packed = [lat - high, lat + high, lon - wide, lon + wide], None, None
    if shape:
        rings = rings_of(shape)
        xs, ys = [x for ring in rings for x in ring[::2]], [y for ring in rings for y in ring[1::2]]
        box = [min(box[0], min(ys) / SCALE), max(box[1], max(ys) / SCALE),
               min(box[2], min(xs) / SCALE), max(box[3], max(xs) / SCALE)]
        size = sum(abs(sum(x1 * y2 - x2 * y1 for x1, y1, x2, y2 in zip(r[::2], r[1::2], r[2::2], r[3::2])))
                   for r in rings) / 2 / SCALE ** 2 * math.cos(math.radians(lat))
        packed = pack(rings)
    key = number(osm)
    return ((key, lat, lon, reach, size, english, local,
             json.dumps(names, ensure_ascii=False, separators=(",", ":")) if names else None, packed), (key, *box))


def start(places):
    global columns
    columns = places


def rows(file):
    for line in file:
        if line.startswith("\\."):
            return
        yield line


def main(source, target):
    partly = target + ".part"
    if os.path.exists(partly):
        os.remove(partly)
    with open(source, encoding="utf-8") as file:
        for line in file:
            if line.startswith("COPY "):
                break
        else:
            sys.exit("There is no COPY ... FROM stdin in this file.")
        names = [name.strip() for name in line[line.index("(") + 1:line.index(")")].split(",")]
        places, count = [names.index(name) for name in NEEDED], 0
        new = sqlite3.connect(partly)
        new.executescript("""
            PRAGMA journal_mode = OFF; PRAGMA synchronous = OFF;
            CREATE TABLE about (text TEXT);
            INSERT INTO about VALUES ('Localities (c) OpenStreetMap contributors, ODbL 1.0, openstreetmap.org/copyright');
            CREATE TABLE locality (id INTEGER PRIMARY KEY, lat REAL, lon REAL, reach REAL, size REAL,
                                   en TEXT, local TEXT, names TEXT, shape BLOB);
            CREATE VIRTUAL TABLE box USING rtree (id, south, north, west, east);""")
        with multiprocessing.Pool(min(6, os.cpu_count() or 1), start, (places,)) as pool:
            for place, box in pool.imap_unordered(convert, rows(file), 1000):
                new.execute("INSERT INTO locality VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", place)
                new.execute("INSERT INTO box VALUES (?, ?, ?, ?, ?)", box)
                count += 1
        new.commit()
        new.close()
    os.replace(partly, target)
    print(f"{count} localities, {os.path.getsize(target) >> 20} MB: {target}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(*sys.argv[1:])
