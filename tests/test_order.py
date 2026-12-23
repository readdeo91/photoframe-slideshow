"""Run with: python3 -m unittest"""
import collections
import unittest

try:
    from photoframe.common import shuffled
except (ImportError, ValueError) as problem:      # GTK is not installed
    raise unittest.SkipTest(str(problem))


class Order(unittest.TestCase):
    def test_random_without_repeating(self):
        effects, last, first = ["a", "b", "c"], None, collections.Counter()
        for _ in range(3000):
            order = shuffled(effects, last)
            self.assertEqual(sorted(order), effects)
            self.assertNotEqual(order[-1], last)
            first[order[-1]] += 1
            last = order[0]
        self.assertTrue(all(800 < count < 1200 for count in first.values()), first)

    def test_single_effect(self):
        self.assertEqual(shuffled(["a"], "a"), ["a"])
