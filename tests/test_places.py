"""Run with: python3 -m unittest"""
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from PIL import Image

from photoframe import places

HERE = os.path.join(os.path.dirname(__file__), "..")
COLUMNS = "osm_id, place, name_en, name_local, localized_names, population, latitude, longitude, shape"


def outline(*rings):
    data = bytes.fromhex("0106000020E6100000") + struct.pack("<IBII", 1, 1, 3, len(rings))
    for ring in rings:
        data += struct.pack(f"<I{2 * len(ring)}d", len(ring), *(value for point in ring for value in point))
    return data.hex()


def square(west, south, side):
    return [(west, south), (west + side, south), (west + side, south + side), (west, south + side), (west, south)]


ROWS = [
    ("n1", "city", "Vienna", "Wien", '{"en": "Vienna", "hu": "Bécs"}', "2000000", "48.2", "16.37", "\\N"),
    ("n2", "village", "\\N", "Kisfalu", "\\N", "\\N", "48.11", "16.37", "\\N"),
    ("w3", "town", "Square", "Quadrat", '{"de": "Quadrat"}', "\\N", "10.5", "20.5",
     outline(square(20, 10, 1), square(20.4, 10.4, 0.1))),
    ("r4", "village", "Inner", "Innen", "\\N", "\\N", "10.15", "20.15", outline(square(20.1, 10.1, 0.1))),
]


class Places(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder, cls.file = folder.name, os.path.join(folder.name, "it's 100%.db")
        source = os.path.join(folder.name, "export.sql")
        with open(source, "w", encoding="utf-8") as file:
            file.write(f"-- test\nCOPY public.osm_locality ({COLUMNS}) FROM stdin;\n")
            file.writelines("\t".join(row) + "\n" for row in ROWS)
            file.write("\\.\n")
        subprocess.run([sys.executable, os.path.join(HERE, "make-localities.py"), source, cls.file],
                       check=True, capture_output=True)

    def setUp(self):
        for name, value in (("FILE", self.file), ("LANGUAGE", "en"), ("ON", True)):
            patch = mock.patch.object(places, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_big_city_reaches_further_than_a_near_village(self):
        self.assertEqual(places.locate(48.15, 16.38), "n1")
        self.assertEqual(places.locate(48.112, 16.37), "n2")
        self.assertIsNone(places.locate(47, 16.37))

    def test_outlines(self):
        self.assertEqual(places.locate(10.8, 20.8), "w3")
        self.assertEqual(places.locate(10.15, 20.12), "r4")      # the smaller of two
        self.assertAlmostEqual(places.distance(0, 179.9, 0, -179.9), places.distance(0, 0.1, 0, -0.1))

    def test_languages(self):
        self.assertEqual([places.name("n1", language) for language in ("hu", "en", "xx")], ["Bécs", "Vienna", "Vienna"])
        self.assertEqual([places.name("w3", language) for language in ("hu", "de")], ["Square", "Quadrat"])
        self.assertEqual(places.name("n2", "hu"), "Kisfalu")
        self.assertIsNone(places.name("n99"))

    def test_missing_file(self):
        with mock.patch.object(places, "FILE", self.file + ".no"), mock.patch.object(places, "tell") as tell:
            self.assertIsNone(places.locate(48.2, 16.37))
            tell.assert_called_once()

    def photo(self, folder, name, size, lat=48.2, lon=16.37):
        exif = Image.Exif()
        exif.get_ifd(0x8769)[0x9003] = "2026:11:28 15:00:00"
        if lat is not None:
            exif.get_ifd(places.GPS).update({1: "N" if lat >= 0 else "S", 2: (abs(lat), 0, 0),
                                             3: "E" if lon >= 0 else "W", 4: (abs(lon), 0, 0)})
        path = os.path.join(folder, name)
        Image.effect_noise(size, 50).convert("RGB").save(path, exif=exif, quality=90)
        os.utime(path, (1e9, 1e9))
        return path

    def details(self, path):
        with Image.open(path) as image:
            image.load()
            exif = image.getexif()
            return dict(exif.get_ifd(places.GPS)), exif.get_ifd(0x8769).get(0x9003), image.tobytes()

    def test_importer(self):
        folder = tempfile.mkdtemp(dir=self.folder)
        config, photos = os.path.join(folder, "config.toml"), os.path.join(folder, "in")
        os.mkdir(photos)
        for name, size, lat in (("big.jpg", (600, 300), 48.2), ("small.jpg", (90, 90), 48.2),
                                ("nowhere.jpg", (600, 300), None), ("sea.jpg", (600, 300), -40)):
            self.photo(photos, name, size, lat)

        def run(on):
            with open(config, "w") as file:
                file.write(f'[photos]\nfolder = "{folder}/out"\ninput_folder = "{photos}"\nmax_size = 200\n'
                           f'[widgets]\nphoto_place = {on}\n[photo_place]\nfile = "{self.file}"\n')
            return subprocess.run([sys.executable, "-m", "photoframe.importer"], cwd=HERE, text=True, check=True,
                                  capture_output=True, env={**os.environ, "PHOTOFRAME_CONFIG": config}).stderr

        made = os.path.join(folder, "out", "converted")
        self.assertIn("4 added", run("false"))
        before = {name: self.details(os.path.join(made, name)) for name in os.listdir(made)}
        self.assertEqual(before["big.jpg"][0], {})
        self.assertIn("added to 1 photos", run("true"))
        after = {name: self.details(os.path.join(made, name)) for name in os.listdir(made)}
        self.assertEqual(after["big.jpg"][0], {places.AREA: places.MARK + b"n1"})      # and no position
        self.assertEqual(after["big.jpg"][1:], before["big.jpg"][1:])                  # same date and picture
        for name in ("small.jpg", "nowhere.jpg", "sea.jpg"):
            self.assertEqual(after[name], before[name])
        self.assertEqual(run("true"), "")
        os.remove(os.path.join(made, "big.jpg"))
        self.assertIn("1 added", run("true"))
        self.assertEqual(self.details(os.path.join(made, "big.jpg"))[0], after["big.jpg"][0])
        for name in ("big.jpg", "small.jpg"):       # prepared, and used as it is
            with Image.open(os.path.join(made, name)) as image:
                self.assertEqual(places.place_taken(image.getexif()), "Vienna")


if __name__ == "__main__":
    unittest.main()
