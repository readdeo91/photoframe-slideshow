"""Run with: python3 -m unittest"""
import unittest

from photoframe import gltransitions


class Effects(unittest.TestCase):
    def test_list(self):
        effects, twelve = gltransitions.table(), gltransitions.table(True)
        self.assertEqual(len(twelve), 12)
        self.assertLessEqual(twelve.items(), effects.items())
        self.assertGreater(len(effects), 400)
        self.assertLessEqual(set(effects.values()), {1, 2, 3, 4, 5, 6})

    @unittest.skipUnless(gltransitions.available(), "effects not downloaded")
    def test_every_listed_effect_can_be_read(self):
        for name in gltransitions.table():
            for turn in range(4):
                source = gltransitions.source(name, turn, 1.6)
                self.assertIn(b"transition", source, name)


if __name__ == "__main__":
    unittest.main()
