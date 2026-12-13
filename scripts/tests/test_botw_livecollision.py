#!/usr/bin/env python3
"""Host tests for botw/livecollision.py: the static collision read from a synthetic Havok world in guest memory
(physics system -> world -> fixed island -> static compound -> box and BV compressed mesh, with their material words),
the terrain and water heightfields sampled through fake guest calls, the quarter selection and the convex hull faces.

    python3 scripts/tests/test_botw_livecollision.py
"""
import math
import struct
import sys
import types
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.dont_write_bytecode = True


def load():
    """botw.livecollision imported against a stub cemu (the tests swap its memory), leaving sys.modules as it was:
    the other test modules import botw against their own cemu."""
    before = dict(sys.modules)
    sys.modules["cemu"] = types.SimpleNamespace(memory=None)
    try:
        from botw import livecollision
    finally:
        for name in [name for name in sys.modules if name not in before]:
            del sys.modules[name]
        sys.modules.pop("cemu", None)
        if "cemu" in before:
            sys.modules["cemu"] = before["cemu"]
    return livecollision


lc = load()

HEAP, SCRATCH = 0x30000000, 0x40000000


class Call:
    """A queued guest call: run by Memory.end_frame (after the frame's scripts, as Cemu does)."""
    def __init__(self, run):
        self.run, self.value, self.done = run, None, False

    def result(self):
        if not self.done:
            raise RuntimeError("The call has not run yet")
        return self.value, 0.0


class Memory:
    """Big-endian guest memory made of a few regions; with functions, memory.call / memory.scratch work too:
    functions {address: python function(memory, *args) -> r3}."""
    def __init__(self, functions=None):
        self.regions = {0x10400000: bytearray(0x100000), HEAP: bytearray(0x10000), SCRATCH: bytearray(0x100000)}
        self.functions, self.pending, self.free = functions or {}, [], SCRATCH

    def call(self, address, args=(), expected_opcode=None):
        if len(self.pending) >= 32:
            raise RuntimeError("At most 32 guest calls can wait at once")
        call = Call(lambda: self.functions[address](self, *args))
        self.pending.append(call)
        return call

    def scratch(self, size):
        address, self.free = self.free, self.free + (size + 15) // 16 * 16
        return address

    def end_frame(self):
        for call in self.pending:
            call.value, call.done = call.run(), True
        self.pending = []

    def find(self, address, size):
        for base, data in self.regions.items():
            if base <= address and address + size <= base + len(data):
                return base, data
        return None, None

    def is_valid_address(self, address, size=1):
        return self.find(address, size)[0] is not None

    def read_bytes(self, address, size):
        base, data = self.find(address, size)
        if base is None:
            raise ValueError(f"0x{address:08X} is not mapped")
        return bytes(data[address - base:address - base + size])

    def write_bytes(self, address, values):
        base, data = self.find(address, len(values))
        data[address - base:address - base + len(values)] = values

    def read_u32(self, address):
        return struct.unpack(">I", self.read_bytes(address, 4))[0]

    def read_u8(self, address):
        return self.read_bytes(address, 1)[0]

    def put(self, address, fmt, *values):
        self.write_bytes(address, struct.pack(">" + fmt, *values))


SYSTEM, HOLDERS, HOLDER, WORLD = HEAP, HEAP + 0x100, HEAP + 0x200, HEAP + 0x300
ISLAND, ENTITIES, NAME = HEAP + 0x800, HEAP + 0x900, HEAP + 0xA00
BODY, COMPOUND, INSTANCES, BOX, MESH = HEAP + 0x1000, HEAP + 0x2000, HEAP + 0x3000, HEAP + 0x4000, HEAP + 0x5000
SECTIONS, PRIMITIVES, PACKED, PALETTE, RUNS = HEAP + 0x6000, HEAP + 0x6100, HEAP + 0x6200, HEAP + 0x6300, HEAP + 0x6400
GRASS, STONE, WOOD = 0x80000006 | 2 << 6, 0x80000002, 0x80000007          # Grass_Long, Stone, Wood


def world(memory, name=b"E-7-0_EntityGround_0"):
    """One static compound body: a box (half extents 1, 2, 3) moved by (10, 0, 0) and a one-quad BV compressed mesh
    (the unit square in X / Z) scaled by 2 and moved up 5."""
    m = memory
    m.put(lc.PHYS_SYSTEM, "I", SYSTEM)
    m.put(SYSTEM + 0x14, "I", 2)
    m.put(SYSTEM + 0x1C, "I", HOLDERS)
    m.put(HOLDERS, "II", HOLDER, 0)
    m.put(HOLDER, "I", WORLD)
    m.put(WORLD + 0x20, "I", ISLAND)
    m.put(ISLAND + 0x4C, "II", ENTITIES, 1)
    m.put(ENTITIES, "I", BODY)
    m.put(BODY, "I", lc.RIGID_VTABLE)
    m.put(BODY + 0x10, "I", COMPOUND)
    m.put(BODY + 0x78, "I", NAME | 1)                  # hkStringPtr: low bit = owned
    m.write_bytes(NAME, name + b"\0")
    for column in range(3):
        m.put(BODY + 0xF0 + 16 * column, "3f", *[1.0 if row == column else 0.0 for row in range(3)])
    m.put(COMPOUND + 0x8, "B", 16)
    m.put(COMPOUND + 0x20, "II", INSTANCES, 2)
    m.put(INSTANCES, "3fI4f3f", 10.0, 0.0, 0.0, 0, 0.0, 0.0, 0.0, 1.0, 1.0, 1.0, 1.0)
    m.put(INSTANCES + 0x30, "I", BOX)
    m.put(INSTANCES + 0x40, "3fI4f3f", 0.0, 5.0, 0.0, 0, 0.0, 0.0, 0.0, 1.0, 2.0, 2.0, 2.0)
    m.put(INSTANCES + 0x70, "I", MESH)
    m.put(BOX + 0x8, "B", 3)
    m.put(BOX + 0xC, "I", WOOD)                         # a shape's own user data: its material
    m.put(BOX + 0x20, "3f", 1.0, 2.0, 3.0)
    m.put(MESH + 0x8, "B", 17)
    m.put(MESH + 0xC, "I", STONE)
    m.put(MESH + 0x1E, "B", 1)                          # per-primitive user data: palette[run value >> 8 & 0xFF]
    m.put(MESH + 0x2C, "II", PALETTE, 2)
    m.put(PALETTE, "2I", STONE, GRASS)
    tree = MESH + 0x50
    m.put(tree + 0x10, "3f", 0.0, 0.0, 0.0)
    m.put(tree + 0x20, "3f", 1.0, 1.0, 1.0)
    m.put(tree + 0x3C, "II", SECTIONS, 1)
    m.put(tree + 0x48, "II", PRIMITIVES, 1)
    m.put(tree + 0x60, "II", PACKED, 4)
    m.put(tree + 0x78, "II", RUNS, 1)
    m.put(RUNS, "IBB", 1 << 8, 0, 1)                                   # primitive 0: palette entry 1
    m.put(SECTIONS + 0x30, "6f", 0.0, 0.0, 0.0, 1.0, 1.0, 1.0)     # codec: offset, scale per step
    m.put(SECTIONS + 0x48, "IIII", 0, 0, (0 << 8) | 1, (0 << 8) | 1)   # packed, shared, primitives, data runs
    m.put(SECTIONS + 0x58, "BB", 4, 0)
    m.put(PRIMITIVES, "4B", 0, 1, 2, 3)                              # a quad: (0, 1, 2) and (0, 2, 3)
    m.put(PACKED, "4I", 0, 1, 1 | 1 << 22, 1 << 22)                  # (0,0,0) (1,0,0) (1,0,1) (0,0,1)


def triangles(values):
    return [tuple(tuple(round(values[t + 3 * k + i], 4) for i in range(3)) for k in range(3))
            for t in range(0, len(values), 9)]


class LiveStaticTest(unittest.TestCase):
    def setUp(self):
        self.memory = Memory()
        self.saved = lc.memory
        lc.memory = self.memory

    def tearDown(self):
        lc.memory = self.saved

    def decode(self, quarters):
        live = lc.LiveStatic()
        for _ in range(50):
            live.step(quarters, budget=0.05)
            if not live.busy:
                break
        return live

    def test_static_compound(self):
        world(self.memory)
        self.assertEqual(lc.static_bodies(), [(BODY, COMPOUND, "E-7-0_EntityGround_0")])
        live = self.decode(frozenset({"E-7-0"}))
        self.assertEqual(live.progress(), (1, 1))
        groups = live.groups(frozenset({"E-7-0"}))
        self.assertEqual(set(groups), {("ground", "hkpBoxShape"), ("ground", lc.MESH)})
        box = triangles(groups[("ground", "hkpBoxShape")][0])
        self.assertEqual(list(groups[("ground", "hkpBoxShape")][1]), [WOOD] * 12)
        self.assertEqual(len(box), 12)
        xs = [v[0] for t in box for v in t]
        ys = [v[1] for t in box for v in t]
        self.assertEqual((min(xs), max(xs), min(ys), max(ys)), (9.0, 11.0, -2.0, 2.0))
        mesh, words = groups[("ground", lc.MESH)]
        self.assertEqual(triangles(mesh), [((0.0, 5.0, 0.0), (2.0, 5.0, 0.0), (2.0, 5.0, 2.0)),
                                           ((0.0, 5.0, 0.0), (2.0, 5.0, 2.0), (0.0, 5.0, 2.0))])
        self.assertEqual(list(words), [GRASS, GRASS])                     # both halves of the quad
        self.assertEqual(live.groups(frozenset({"E-7-1"})), {})          # another quarter: nothing

    def test_odd_triangle_counts_are_evened(self):
        world(self.memory)
        self.memory.put(PRIMITIVES, "4B", 0, 1, 2, 2)                      # one triangle, repeated to keep lines whole
        self.memory.put(MESH + 0x1E, "B", 0)                               # no per-primitive data: the shape's own
        mesh, words = self.decode(None).groups(None)[("ground", lc.MESH)]
        self.assertEqual(triangles(mesh), [((0.0, 5.0, 0.0), (2.0, 5.0, 0.0), (2.0, 5.0, 2.0))] * 2)
        self.assertEqual(list(words), [STONE, STONE])

    def test_layers(self):
        world(self.memory, b"E-7-0_EntityTree_0")
        self.assertEqual({layer for layer, _kind in self.decode(None).groups(None)}, {"trees"})
        self.assertEqual([lc.layer_of(name) for name in ("E-7-0_EntityGroundSmooth_0", "E-7-0_EntityWallForClimb_0",
                                                         "E-7-0_EntityGroundObject_0", "Dungeon001_Static", "")],
                         ["ground", "climb", "objects", "other", "other"])

    def test_bodies_that_go_are_forgotten(self):
        world(self.memory)
        live = self.decode(None)
        self.assertTrue(live.groups(None))
        version = live.version
        self.memory.put(ISLAND + 0x50, "I", 0)                             # the game unloaded the section
        for _ in range(lc.RESCAN_FRAMES + 1):
            live.step(None)
        self.assertEqual(live.groups(None), {})
        self.assertGreater(live.version, version)

    def test_no_world(self):
        live = self.decode(None)
        self.assertEqual((live.groups(None), live.progress(), live.busy), ({}, (0, 0), False))


GROUND_SHAPE, WATER_SHAPE, GROUND_BODY, WATER_BODY = HEAP + 0x7000, HEAP + 0x7100, HEAP + 0x7200, HEAP + 0x7400
SOIL, HOT_WATER = 0x80000001, 0x80000008 | 2 << 6


def ground_height(x, z):
    return 100.0 + 0.1 * x


def water_height(x, z):
    return 105.0 if x < -440.0 else 50.0          # west of x = -440 above the ground; east of it under it (dry)


def spheres(height):
    """A fake collideSpheres(shape, {spheres, count}, out): (0, 1, 0, -height) for a sphere at y = 0, r = 0, as the
    game's (heightfield space: world - shape +0x88 / +0x90)."""
    def run(memory, shape, header, out):
        pointer, count = struct.unpack(">II", memory.read_bytes(header, 8))
        offset_x, offset_z = struct.unpack(">f", memory.read_bytes(shape + 0x88, 4))[0], \
            struct.unpack(">f", memory.read_bytes(shape + 0x90, 4))[0]
        for k in range(count):
            x, _y, z, _r = struct.unpack(">4f", memory.read_bytes(pointer + 16 * k, 16))
            memory.put(out + 16 * k, "4f", 0.0, 1.0, 0.0, -height(x + offset_x, z + offset_z))
        return 0
    return run


def material(word_at):
    def run(memory, shape, point):
        x, _y, z = struct.unpack(">3f", memory.read_bytes(point, 12))
        return word_at(x, z)
    return run


def heightfields(memory):
    """The entity world's fixed island with one ground and one water heightfield body (offsets -5000 / -4000)."""
    m = memory
    m.put(lc.PHYS_SYSTEM, "I", SYSTEM)
    m.put(SYSTEM + 0x14, "I", 2)
    m.put(SYSTEM + 0x1C, "I", HOLDERS)
    m.put(HOLDERS, "II", HOLDER, 0)
    m.put(HOLDER, "I", WORLD)
    m.put(WORLD + 0x20, "I", ISLAND)
    m.put(ISLAND + 0x4C, "II", ENTITIES, 2)
    m.put(ENTITIES, "II", GROUND_BODY, WATER_BODY)
    for body, shape, vtable in ((GROUND_BODY, GROUND_SHAPE, lc.HEIGHTFIELD_VTABLE),
                                (WATER_BODY, WATER_SHAPE, lc.WATER_VTABLE)):
        m.put(body, "I", lc.RIGID_VTABLE)
        m.put(body + 0x10, "I", shape)
        m.put(shape, "I", vtable)
        m.put(shape + 0x8, "B", 12)
        m.put(shape + 0x88, "f", -5000.0)
        m.put(shape + 0x90, "f", -4000.0)


class LiveTerrainTest(unittest.TestCase):
    def setUp(self):
        self.memory = Memory({
            lc.COLLIDE_SPHERES[0]: spheres(ground_height), lc.WATER_SPHERES[0]: spheres(water_height),
            lc.GROUND_MATERIAL[0]: material(lambda x, z: GRASS if z > 2000.0 else SOIL),
            lc.WATER_MATERIAL[0]: material(lambda x, z: HOT_WATER)})
        heightfields(self.memory)
        self.saved = lc.memory
        lc.memory = self.memory

    def tearDown(self):
        lc.memory = self.saved

    def run_terrain(self, position, frames=60, **wants):
        terrain = lc.LiveTerrain()
        terrain.HALF = 8.0                                   # 9 x 9 points, 2 m apart
        for name, on in wants.items():
            setattr(terrain, name, on)
        for _ in range(frames):
            terrain.step(position)
            self.assertLessEqual(len(self.memory.pending), 32)
            self.memory.end_frame()
        return terrain

    def test_heights_water_and_materials(self):
        terrain = self.run_terrain((-440.0, 60.0, 2000.0), want_water=True, want_materials=True)
        self.assertEqual(len(terrain.triangles), 2 * 8 * 8 * 9)          # every cell of the 16 m square
        first = triangles(terrain.triangles)[0]
        self.assertEqual(first[0], (-448.0, round(ground_height(-448.0, 1992.0), 4), 1992.0))
        self.assertEqual(len(terrain.water_triangles), 2 * 4 * 8 * 9)    # the four columns west of x = -440
        corners = sum(triangles(terrain.water_triangles), ())        # the shore cells' dry corners: on the ground
        self.assertEqual({y for x, y, _z in corners if x < -440.0}, {105.0})
        self.assertEqual({y for x, y, _z in corners if x >= -440.0}, {round(ground_height(-440.0, 0), 4)})
        self.assertEqual(terrain.material_progress()[0], terrain.material_progress()[1])
        words = terrain.material_words()
        for triangle, word in zip(triangles(terrain.triangles), words):
            cell_z = (triangle[0][2] + triangle[2][2]) / 2              # A and C share x, span the cell in z
            self.assertEqual(word, GRASS if round(cell_z / 4.0) * 4.0 > 2000.0 else SOIL, triangle)
        self.assertEqual(set(terrain.material_words(water=True)), {HOT_WATER})

    def test_no_water_or_materials_unless_wanted(self):
        terrain = self.run_terrain((-440.0, 60.0, 2000.0), frames=10)
        self.assertTrue(terrain.triangles)
        self.assertFalse(terrain.water_triangles)
        self.assertEqual(set(terrain.material_words()), {0})
        self.assertIsNone(terrain.under)

    def test_under_link(self):
        terrain = self.run_terrain((-445.0, 60.0, 2000.0), frames=20, want_under=True)
        under = terrain.under
        self.assertEqual((under["ground"], under["water"]), (SOIL, HOT_WATER))
        self.assertAlmostEqual(under["water_height"] - under["ground_height"], 105.0 - ground_height(-445.0, 0), 3)
        dry = self.run_terrain((-430.0, 60.0, 2000.0), frames=20, want_under=True).under
        self.assertEqual((dry["ground"], dry["water"], dry["water_height"]), (SOIL, None, None))

    def test_moving_samples_again(self):
        terrain = self.run_terrain((-440.0, 60.0, 2000.0), frames=10)
        version = terrain.version
        for _ in range(10):
            terrain.step((-300.0, 60.0, 2000.0))
            self.memory.end_frame()
        self.assertGreater(terrain.version, version)
        self.assertEqual(min(x for x, _y, _z in sum(triangles(terrain.triangles), ())), -308.0)


class Geometry(unittest.TestCase):
    def test_quarters_near(self):
        self.assertEqual(lc.quarters_near(-449.4, 2001.9), {"E-6-2", "E-6-3", "E-7-0", "E-7-1"})
        self.assertEqual(lc.quarters_near(-750.0, 2250.0, 100.0), {"E-7-0"})   # the middle of quarter 0
        self.assertEqual(lc.quarters_near(-250.0, 2750.0, 100.0), {"E-7-3"})   # +x +z: quarter 3
        self.assertEqual(lc.quarters_near(4990.0, -3990.0), {"J-1-1"})         # the map's corner
        self.assertEqual(lc.quarters_near(9000.0, 0.0), set())

    def test_hull_with_planes_outside_the_vertices(self):
        """BotW's planes lie ~0.08 m outside the stored vertices: every face of a cube is still found."""
        cube = [(x, y, z) for x in (-1.0, 1.0) for y in (-1.0, 1.0) for z in (-1.0, 1.0)]
        planes = [(nx, ny, nz, -1.08) for nx, ny, nz in
                  ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1))]
        hull = lc.hull_from_planes(cube, planes)
        self.assertEqual(len(hull), 12)
        for a, b, c in hull:                   # every triangle lies on a face of the cube
            self.assertTrue(any(all(abs(v[i]) == 1.0 for v in (a, b, c)) for i in range(3)))

    def test_capsule_and_quaternion(self):
        columns = lc.quat_columns(0.0, math.sin(math.pi / 4), 0.0, math.cos(math.pi / 4))   # 90 deg about +y
        place = lc.transformer(columns, (0.0, 0.0, 0.0))
        x, y, z = place([(1.0, 0.0, 0.0)])[0]
        self.assertAlmostEqual(x, 0.0, places=5)
        self.assertAlmostEqual(z, -1.0, places=5)
        self.assertEqual(len(lc.revolve((0, 0, 0), (0, 1, 0), 0.5, True)) % 2, 0)


if __name__ == "__main__":
    unittest.main()
