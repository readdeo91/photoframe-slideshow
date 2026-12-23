"""Run with: python3 -m unittest"""
import os
import tempfile
import tomllib
import unittest

from photoframe import config


class Config(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = os.path.join(self.folder.name, "config.toml")
        self.told = []

    def read(self, text):
        with open(self.path, "w") as file:
            file.write(text)
        return config.read(self.path, self.told.append)

    def test_defaults_without_a_file(self):
        self.assertEqual(config.read(self.path, self.told.append), config.DEFAULTS)
        self.assertEqual(config.DEFAULTS["photos"]["minutes"], 5)
        self.assertEqual(self.told, [])

    def test_example_holds_exactly_the_defaults(self):
        with open(os.path.join(os.path.dirname(__file__), "..", "config.example.toml"), "rb") as file:
            self.assertEqual(tomllib.load(file), config.DEFAULTS)

    def test_each_widget_can_be_switched(self):
        for name, default in config.DEFAULTS["widgets"].items():
            widgets = self.read(f"[widgets]\n{name} = {str(not default).lower()}")["widgets"]
            self.assertEqual(widgets, {**config.DEFAULTS["widgets"], name: not default})
        self.assertEqual(self.told, [])

    def test_photo_time(self):
        self.assertEqual(self.read("[photos]\nminutes = 0.5")["photos"]["minutes"], 0.5)
        self.assertEqual(self.read("[photos]\nminutes = 10")["photos"]["minutes"], 10)

    def test_mistakes_are_reported_and_ignored(self):
        for text in ("[photos]\nminutes = 0", "[photos]\nminutes = -1", "[photos]\nminutes = inf",
                     '[photos]\nminutes = "5"', "[photos]\nminutes = true", '[widgets]\nclock = "yes"',
                     "[widgets]\nclok = true", "[widget]\nclock = true", '[transitions]\neffects = "some"',
                     "[weather]\nplace = 5", "photos = 1", "[photos\nminutes = 1"):
            self.told.clear()
            self.assertEqual(self.read(text), config.DEFAULTS, text)
            self.assertEqual(len(self.told), 1, text)

    def test_private_values(self):
        with open(os.path.join(self.folder.name, ".env"), "w") as file:
            file.write('# BKK_KEY=no\nBKK_KEY="abc"\nBKK_PLACE=47.5,19.05\n')
        self.assertEqual(config.private(self.path), {"BKK_KEY": "abc", "BKK_PLACE": "47.5,19.05"})


if __name__ == "__main__":
    unittest.main()
