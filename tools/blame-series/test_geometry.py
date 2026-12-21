"""Проверки геометрии на малых полях с независимым перебором разрешённых позиций."""
import random
import unittest

from check_geometry import diagnose, mask


def box(x, y, w=2, h=2):
    return dict(X=x, Y=y, W=w, H=h)


class GeometryTest(unittest.TestCase):
    def test_mask_agrees_with_pixel_enumeration(self):
        rng = random.Random(1422)
        for size in (1, 2, 5):
            for _ in range(25):
                walls = [box(rng.randrange(16) / 2, rng.randrange(8) / 2, 1.5, 2) for _ in range(3)]
                def free(x, y):
                    return not any(x < b["X"] + b["W"] and x + size > b["X"]
                                   and y < b["Y"] + b["H"] and y + size > b["Y"] for b in walls)
                expected = [sum(1 << x for x in range(11 - size) if free(x, y)) for y in range(9 - size)]
                self.assertEqual(mask(10, 8, size, walls), expected)

    def test_gap_is_not_a_real_spawn(self):
        state = dict(width=12, height=8, speed=2, tank=box(0, 0), targets=[box(3, 5)],
                     walls=[box(6, 0, 1, 8)], family=1, mapSeed=4, start=1)
        result = diagnose(state)
        self.assertEqual(result["reachable"], 12)
        self.assertEqual(result["unreachableInitial"], 0)
        self.assertEqual(result["unreachable"], 4 * 7)
        self.assertEqual(result["example"], [7, 0])
        self.assertEqual(diagnose(dict(state, targets=[box(7, 1)]))["unreachableInitial"], 1)
        self.assertEqual(diagnose(dict(state, walls=[]))["unreachable"], 0)
        with self.assertRaises(ValueError):
            diagnose(dict(state, tank=box(.5, 0)))

    def test_changing_only_the_grid_origin(self):
        state = dict(width=10, height=3, speed=3, tank=box(0, 0), targets=[box(5, 0)],
                     walls=[], family=0, mapSeed=3, start=2)
        self.assertEqual(diagnose(state)["unreachable"], 2)
        self.assertEqual(diagnose(dict(state, tank=box(1, 0)))["unreachable"], 0)


if __name__ == "__main__":
    unittest.main()
