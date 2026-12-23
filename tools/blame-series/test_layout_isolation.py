"""Совпадения проверочной геометрии, номеров стартов и семян действий."""
from unittest import TestCase

from layout_isolation import layout, separate


class Isolation(TestCase):
    def test_effective_geometry(self):
        wall = dict(X=4.1, Y=7.1, W=3, H=2)
        other = dict(X=11, Y=3, W=3, H=5)
        def signature(x):
            return layout(20, 20, 3, x)
        a = signature([wall, other])
        self.assertEqual(a, signature([other, dict(wall, X=4.2)]))
        self.assertNotEqual(a, signature([other, dict(wall, X=5.1)]))

    def test_noncontiguous_sets(self):
        hashes = {(1, 1): "a", (2, 2): "b", (2, 3): "a"}
        a = dict(maps=[[1, 1]], starts=[45, 54], policySeed=18)
        b = dict(maps=[[2, 2]], starts=[28, 29], policySeed=12)
        separate(a, b, hashes)
        for cfg in [dict(b, maps=[[1, 1]]), dict(b, maps=[[2, 3]]), dict(b, starts=[45]),
                    dict(b, policySeed=35), dict(b, policySeed=35 + 2**32)]:
            with self.assertRaises(ValueError):
                separate(a, cfg, hashes)
