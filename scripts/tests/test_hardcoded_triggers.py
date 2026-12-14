"""Hard-coded Plateau / One-Hit Obliterator volumes (no live Cemu)."""
import unittest
from array import array

from botw import hardcoded_triggers as hard


class HardcodedTriggersTest(unittest.TestCase):
    def test_wiki_bounds(self):
        self.assertEqual(hard.PLATEAU_XZ, (-1600.0, -350.0, 1400.0, 2400.0))
        self.assertEqual(hard.OBLITERATOR_XZ, (-1900.0, 0.0, 1100.0, 3000.0))
        self.assertEqual(hard.OBLITERATOR_FLOOR_Y, 150.0)

    def test_inside_outside(self):
        on = {"plateau_barrier": True, "obliterator": True}
        inside = hard.state_key((-1000.0, 250.0, 1800.0), on)
        self.assertTrue(inside[0][2])
        self.assertTrue(inside[1][2])
        self.assertFalse(hard.state_key((-2000.0, 250.0, 1800.0), on)[0][2])
        self.assertFalse(hard.state_key((-500.0, 100.0, 2000.0), on)[1][2])

    def test_draw_walls_not_solid_volume(self):
        lines, colors = array("f"), array("I")
        fill, fill_colors = array("f"), array("I")
        hard.draw(lines, colors, fill, fill_colors, (-1000.0, 250.0, 1800.0),
                  {"plateau_barrier": True, "obliterator": True})
        # 2 tall boxes × 12 edges + 1 floor outline × 12 edges
        self.assertEqual(len(colors), 36)
        self.assertEqual(len(lines), 36 * 6)
        # Walls: 2 boxes × 8 tris + floor 2 tris (sides only — not 12 tris/box solid shell)
        self.assertEqual(len(fill_colors), 18)
        self.assertEqual(len(fill), 18 * 9)
        # Full vertex alpha; WorldView.trigger_opacity sets mesh opacity
        self.assertTrue(all((c & 0xFF000000) == hard.WALL_ALPHA for c in fill_colors))

    def test_wall_triangles_skip_caps(self):
        fill = array("f")
        n = hard._wall_triangles((0.0, 0.0, 0.0), (1.0, 2.0, 3.0), fill)
        self.assertEqual(n, 8)
        self.assertEqual(len(fill), 8 * 9)
        # No triangle should be horizontal (all three y equal) — caps omitted
        for i in range(0, len(fill), 9):
            ys = fill[i + 1], fill[i + 4], fill[i + 7]
            self.assertFalse(ys[0] == ys[1] == ys[2])

    def test_switches_off(self):
        lines, colors = array("f"), array("I")
        hard.draw(lines, colors, array("f"), array("I"), (-1000.0, 250.0, 1800.0),
                  {"plateau_barrier": False, "obliterator": False})
        self.assertEqual(len(lines), 0)


if __name__ == "__main__":
    unittest.main()
