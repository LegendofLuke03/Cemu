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

    def test_draw_emits_geometry(self):
        lines, colors = array("f"), array("I")
        fill, fill_colors = array("f"), array("I")
        hard.draw(lines, colors, fill, fill_colors, (-1000.0, 250.0, 1800.0),
                  {"plateau_barrier": True, "obliterator": True}, filled=True)
        # 3 boxes × 12 edges; fills present
        self.assertEqual(len(colors), 36)
        self.assertEqual(len(lines), 36 * 6)
        self.assertGreater(len(fill), 0)
        self.assertEqual(len(fill_colors), 36)

    def test_switches_off(self):
        lines, colors = array("f"), array("I")
        hard.draw(lines, colors, array("f"), array("I"), (-1000.0, 250.0, 1800.0),
                  {"plateau_barrier": False, "obliterator": False})
        self.assertEqual(len(lines), 0)


if __name__ == "__main__":
    unittest.main()
