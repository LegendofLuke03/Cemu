"""botw.physlayers: collision filter words named, and what their layer collides with (a made-up table, not the
game's)."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
sys.dont_write_bytecode = True

from botw import physlayers  # noqa: E402


class PhysLayers(unittest.TestCase):
    def setUp(self):
        physlayers.TABLES.clear()
        self.folder = tempfile.mkdtemp()
        with open(os.path.join(self.folder, "physics_layers.json"), "w", encoding="utf-8") as out:
            json.dump({"entity": {"EntityObject": ["EntityObject", "EntityPlayer", "EntityMeshVisualizer"],
                                  "EntityNoHit": ["EntityMeshVisualizer"]},
                       "sensor": {"SensorEnemy": ["SensorAttackPlayer"]}}, out)
        physlayers.load(self.folder)

    def tearDown(self):
        physlayers.TABLES.clear()

    def test_layers(self):
        self.assertEqual(physlayers.decode_word(0x00000000, False)[0], "EntityObject")
        self.assertEqual(physlayers.decode_word(0x00000007, False)[0], "EntityAirWall")
        self.assertEqual(physlayers.decode_word(0x00000003, True)[0], "SensorEnemy")
        self.assertEqual(physlayers.decode_word(1 << 26, False)[2], "Animal")      # its own ground hit type

    def test_ground_hit_mask(self):
        word = 0x80000000 | (8 << 25) | (1 << (8 + 1))          # EntityGround, stops Animal only
        layer, stops, _own = physlayers.decode_word(word, False)
        self.assertEqual((layer, stops), ("EntityGround", ["Animal"]))
        self.assertIn("only stops Animal", physlayers.describe(word, False))

    def test_describe(self):
        self.assertEqual(physlayers.describe(0, False), "EntityObject, hits Object, Link")
        self.assertEqual(physlayers.describe(19, False), "EntityNoHit, hits nothing")
        self.assertEqual(physlayers.describe(3, True), "SensorEnemy, senses AttackPlayer")
        self.assertEqual(physlayers.describe(5, False), "EntityRagdoll")              # not in the table


if __name__ == "__main__":
    unittest.main()
