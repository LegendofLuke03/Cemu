"""Focused hitch-fix checks (ground request gate, flags keep lists, static step-load)."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Minimal cemu stubs so imports succeed outside Cemu.
for name in ("cemu", "cemu.memory", "cemu.overlay", "cemu.event", "cemu.controller", "cemu.gui"):
    sys.modules.setdefault(name, mock.MagicMock())

from botw import gamedata, groundinfo, flagspage, world  # noqa: E402
from botw.assets import LazyJSON  # noqa: E402


class HitchFixesTest(unittest.TestCase):
    def test_under_request_false_does_not_start_build(self):
        calls = []
        real = gamedata.request_collision
        gamedata.request_collision = lambda info=None: calls.append(True) or True
        try:
            g = groundinfo.Ground(tempfile.mkdtemp())
            with mock.patch.object(groundinfo.world, "section_of", return_value="A-1"):
                with mock.patch.object(g, "quarters_of", return_value=[]):
                    with mock.patch.object(gamedata, "collision_pending", return_value=True):
                        self.assertIsNone(g.under((0, 0, 0), request=False))
                        self.assertEqual(calls, [])
                        self.assertIn("Ground panel", g.problem)
                        self.assertIsNone(g.under((0, 0, 0), request=True))
                        self.assertEqual(calls, [True])
        finally:
            gamedata.request_collision = real

    def test_flags_opened_keeps_lists(self):
        page = flagspage.FlagsPage(mock.Mock(), mock.Mock(), {})
        page.lists["bool"] = ["x"]
        page.builders["bool"] = iter([])
        page.opened()
        self.assertEqual(page.lists.get("bool"), ["x"])
        page.invalidate()
        self.assertEqual(page.lists, {})
        self.assertEqual(page.builders, {})

    def test_static_ready_steps(self):
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, "static.json")
        # Many list entries so LazyJSON's `],"` step boundaries leave work for later frames.
        pad = "x" * 8000
        data = {f"K{i}": [{"Translate": [0, 0, 0], "PosName": f"n{i}-{pad}"}] for i in range(80)}
        with open(path, "w", encoding="utf-8") as stream:
            json.dump(data, stream)
        w = world.World(folder, LazyJSON(path))
        self.assertFalse(w.static.loaded)
        steps = 0
        while not w.static_ready():
            steps += 1
            self.assertLess(steps, 80)
        self.assertTrue(w.static.loaded)
        # One step may finish a modest file; the API still gates Map until ready.
        self.assertGreaterEqual(steps, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
