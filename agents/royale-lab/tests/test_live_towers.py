import unittest

import numpy as np

from arena_lab.live import StateBuilder


def perception(enemy):
    return {'elixir': 10.0, 'hand': ['Knight', 'Giant', 'Archer', 'Musketeer'], 'next': 'Minions',
            'towers': {'own': {0: 1.0, 1: 1.0, 2: 1.0}, 'enemy': enemy}, 'troops': []}


def pocket_tiles(mask, slot=0):
    """Tiles past the bridge (own-frame y >= 15) where the Knight may be deployed."""
    seg = mask[1 + 576 * slot:1 + 576 * (slot + 1)].reshape(32, 18)
    ys, xs = np.nonzero(seg[15:])
    return set(xs.tolist())


class EnemyTowerSides(unittest.TestCase):
    """Screen 'right enemy tower destroyed' must open the right-hand pocket."""

    def setUp(self):
        self.b = StateBuilder('arena1'); self.b.reset()

    def test_right_tower_down_opens_right_pocket(self):
        _, mask = self.b.build(perception({0: 1.0, 1: 1.0, 2: 0.0}))
        xs = pocket_tiles(mask)
        self.assertTrue(xs, 'no pocket opened')
        self.assertTrue(all(x >= 9 for x in xs), f'pocket opened on the left: {sorted(xs)}')

    def test_left_tower_down_opens_left_pocket(self):
        _, mask = self.b.build(perception({0: 1.0, 1: 0.0, 2: 1.0}))
        xs = pocket_tiles(mask)
        self.assertTrue(xs, 'no pocket opened')
        self.assertTrue(all(x <= 8 for x in xs), f'pocket opened on the right: {sorted(xs)}')

    def test_no_tower_down_no_pocket(self):
        _, mask = self.b.build(perception({0: 1.0, 1: 1.0, 2: 1.0}))
        self.assertFalse(pocket_tiles(mask))


if __name__ == '__main__':
    unittest.main()
