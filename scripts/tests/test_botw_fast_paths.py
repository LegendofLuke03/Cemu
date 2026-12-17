"""The scripts' use of Cemu's C++ readers (cemu.fast: botw_actors, havok_shape, mesh_triangles; memory.read_many):
each is stood in for by its Python twin returning the C++ result format, and the drawing / actor list made through
it must equal the one made by the Python way. (That the C++ equals the Python twin is checked with synthetic guest
memory by a native harness; see docs/BotW/MenuTool/botw-port.md, Round 37.)"""
import math
import random
import struct
import sys
import types
import unittest
from array import array
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.dont_write_bytecode = True
BASE, SIZE = 0x30000000, 0x40000


class Memory:
    def __init__(self):
        self.data = bytearray(SIZE)

    def is_valid_address(self, address, size=1):
        return BASE <= address and address + size <= BASE + SIZE

    def read_bytes(self, address, size):
        if not self.is_valid_address(address, size):
            raise ValueError(hex(address))
        return bytes(self.data[address - BASE:address - BASE + size])

    def read_u32(self, address):
        return struct.unpack(">I", self.read_bytes(address, 4))[0]

    def read_s32(self, address):
        return struct.unpack(">i", self.read_bytes(address, 4))[0]

    def read_u8(self, address):
        return self.read_bytes(address, 1)[0]

    def read_many(self, addresses, size):
        return [self.read_bytes(a, size) if a and self.is_valid_address(a, size) else None for a in addresses]

    def read_u32_many(self, addresses):
        return [self.read_u32(a) if a and self.is_valid_address(a, 4) else 0 for a in addresses]

    def put(self, address, form, *values):
        struct.pack_into(">" + form, self.data, address - BASE, *values)


MEMORY = Memory()


def load():
    """botw.actors / livecollision against a stub cemu, leaving sys.modules and an already imported botw package as
    they were (a submodule import also sets an attribute on its package, which later imports would find)."""
    before = dict(sys.modules)
    package = sys.modules.get("botw")
    attributes = dict(vars(package)) if package is not None else None
    for name in [name for name in sys.modules if name == "botw" or name.startswith("botw.")]:
        del sys.modules[name]
    sys.modules["cemu"] = types.SimpleNamespace(memory=MEMORY, event=types.SimpleNamespace(get_frame_count=lambda: 0),
                                                controller=types.SimpleNamespace())
    try:
        from botw import actors, livecollision
    finally:
        for name in [name for name in sys.modules if name not in before or sys.modules[name] is not before[name]]:
            del sys.modules[name]
        sys.modules.update(before)
        if package is not None:
            vars(package).clear()
            vars(package).update(attributes)
    return actors, livecollision


actors, lc = load()


class Scene:
    """Six processes (one with a skewed matrix, one with a short name) on two jobs' lists; bodies of every shape kind;
    a BV compressed mesh with a material palette."""

    def __init__(self):
        self.at, m, rng = BASE + 0x100, MEMORY, random.Random(3)
        m.data[:] = bytes(SIZE)
        self.shapes = [self.shape(0, (0.7,)), self.shape(4, (0.4, 0, 0, 0, 0.1, -0.5, 0.2, 0, -0.1, 0.9, 0.3, 0)),
                       self.shape(1, (0, 0.6, 0, 0, 0, 0, 0, 0, 0, 1.5, 0, 0)), self.shape(3, (0, 0, 0, 0, 0.5, 0.25, 1)),
                       self.shape(5, (0, 0, 0, 0, 0.3, 0.4, 0.5, 0, 0.1, 0.2, -0.3)), self.shape(2, (1.0,))]
        table = self.alloc(32)
        m.put(table, "I", self.shapes[0])
        m.put(table + 16, "I", self.shapes[3])
        self.shapes.append(self.shape(8, (), 0, (table, 2)))
        self.mgr_ptr, mgr = self.alloc(16), self.alloc(0x80)
        m.put(self.mgr_ptr, "I", mgr)
        jobs = self.alloc(0xC0 * 2)
        m.put(mgr + 0x64, "iI", 2, jobs)
        self.vtable, self.procs = 0x10111110, []
        for k in range(6):
            p = self.alloc(0x500)
            matrix = (1, 0, 0, 10.0 * k, 0, 1, 0, 2.0, 0, 0, 1, -5.0 * k) if k != 4 else (5, 0, 0, 1, 0, 1, 0, 2, 0, 0, 1, 3)
            m.put(p + 0x1F8, "12f", *matrix)
            m.put(p + 0xE8, "I", self.vtable if k != 5 else 0x10222220)
            name = (b"Enemy_Bokoblin", b"Npc_Test", b"x1", b"Obj_Tree", b"Animal", b"Item_Apple")[k]
            text = self.alloc(0x40)
            m.data[text - BASE:text - BASE + len(name)] = name
            m.put(p + 4, "I", text)
            m.put(p + 0x408, "I", 0xC0DE0000 + k)
            holder = self.alloc(0x40)
            m.put(p + 0x30, "I", holder)
            for slot in range(2):
                body = self.alloc(0x140)
                a = rng.uniform(0, 6.28)
                m.put(body + 0x10, "4I", self.shapes[(2 * k + slot) % len(self.shapes)], 0, body + 0xF0, 0)
                m.put(body + 0xF0, "16f", math.cos(a), 0, -math.sin(a), 0, 0, 1, 0, 0, math.sin(a), 0, math.cos(a), 0,
                      10.0 * k, 2.0 + slot, -5.0 * k, 1.0)
                m.put(holder + 8 + 4 * slot, "I", body)
            self.procs.append(p)
        for li, plist in enumerate(([0, 1, 2], [3, 0], [4, 5])):
            head = jobs + (0 if li < 2 else 0xC0) + (li if li < 2 else 3) * 0xC
            nodes = [self.alloc(12) for _ in plist]
            for n, (node, k) in enumerate(zip(nodes, plist)):
                m.put(node + 4, "II", nodes[n + 1] if n + 1 < len(nodes) else head, self.procs[k])
            m.put(head + 4, "Ii", nodes[0], len(nodes))
        self.mesh = self.make_mesh(rng)

    def alloc(self, size):
        at = self.at
        self.at = (self.at + size + 15) & ~15
        return at

    def shape(self, kind, floats, _unused=0, children=None):
        at = self.alloc(0x60)
        MEMORY.put(at + 8, "B", kind)
        for i, value in enumerate(floats):
            MEMORY.put(at + 0x10 + 4 * i, "f", value)
        if children is not None:
            MEMORY.put(at + 0x18, "Ii", *children)
        return at

    def make_mesh(self, rng):
        m = MEMORY
        mesh = self.alloc(0x100)
        m.put(mesh + 8, "B", 17)
        m.put(mesh + 0xC, "I", 0xAAAA0001)
        m.put(mesh + 0x1E, "B", 1)
        palette = self.alloc(16)
        m.put(palette, "4I", 0x11, 0x22, 0x33, 0x44)
        m.put(mesh + 0x2C, "II", palette, 4)
        tree = mesh + 0x50
        m.put(tree + 0x10, "3f", -100.0, -10.0, -100.0)
        m.put(tree + 0x20, "3f", 100.0, 50.0, 100.0)
        sections, prims, packed, shared, index, runs = (self.alloc(n) for n in (0xC0, 48, 40, 32, 8, 24))
        for at, value in ((0x3C, (sections, 2)), (0x48, (prims, 12)), (0x60, (packed, 10)), (0x6C, (shared, 4)),
                          (0x54, (index, 4)), (0x78, (runs, 3))):
            m.put(tree + at, "II", *value)
        for k in range(10):
            m.put(packed + 4 * k, "I", rng.getrandbits(32))
        for k in range(4):
            m.put(shared + 8 * k, "Q", rng.getrandbits(64))
        m.put(index, "4H", 0, 1, 2, 3)
        m.put(runs, "IBB", 0x0100, 0, 2)
        m.put(runs + 8, "IBB", 0x0300, 2, 9)
        m.put(runs + 16, "IBB", 0x0900, 0, 1)
        for k, p in enumerate(((0, 1, 2, 2), (0, 1, 2, 3), (1, 1, 2, 3), (2, 3, 3, 4), (0xDE, 0xAD, 0xDE, 0xAD),
                               (4, 5, 6, 7), (0, 6, 7, 1), (0, 1, 9, 9), (3, 4, 5, 5), (0, 2, 4, 6), (1, 3, 5, 7),
                               (5, 6, 0, 0))):
            m.put(prims + 4 * k, "4B", *p)
        for i in range(2):
            b = sections + 0x60 * i
            m.put(b + 0x30, "6f", -20.0 * i, 0.0, -10.0, 0.01, 0.02, 0.01)
            m.put(b + 0x48, "4I", 5 * i, (2 * i) << 8, ((6 * i) << 8) | 6, (i * 2 << 8) | (2 if i == 0 else 1))
            m.put(b + 0x58, "BB", 5, 2)
        return mesh


# ---------------------------------------------------------------- the Python twins, in the C++ result format
def havok_shape(shape, columns, translation, fill=False):
    columns = (tuple(columns[0:3]), tuple(columns[3:6]), tuple(columns[6:9]))
    lines, colors, triangles = [], [], []
    kinds = actors.shape_lines(shape, columns, tuple(translation), lines, colors, {})
    if fill:
        actors.shape_fill(shape, columns, tuple(translation), triangles)
    return array("f", lines).tobytes(), array("I", colors).tobytes(), array("f", triangles).tobytes(), kinds


def botw_actors(manager, offset, hash_path, body_paths):
    saved, actors.PROC_MGR = actors.PROC_MGR, manager
    try:
        found = actors.procs()
    finally:
        actors.PROC_MGR = saved
    walker = actors.Actors()
    walker.hash_path = tuple(hash_path) or None
    rows = []
    for address in found:
        if not actors.valid(address + offset, 48) or not actors.valid(address + 0xE8):
            continue
        values = struct.unpack(">12f", MEMORY.read_bytes(address + offset, 48))
        if not actors.matrix_ok(values):
            continue
        vtable = MEMORY.read_u32(address + 0xE8)
        paths = body_paths.get(vtable)
        rows.append((address, values[3], values[7], values[11], vtable, actors.read_name(address),
                     walker.read_hash(address), tuple(walker.bodies_of(address, paths) if paths is not None else ())))
    return rows


def mesh_triangles(shape, columns, translation, materials=True):
    values, words = array("f"), array("I")
    place = lc.transformer((columns[0:3], columns[3:6], columns[6:9]), translation)
    for _ in lc.mesh_triangles(shape, place, values, words if materials else None):
        pass
    return values.tobytes(), words.tobytes()


FAST = types.SimpleNamespace(havok_shape=havok_shape, botw_actors=botw_actors, mesh_triangles=mesh_triangles)


class FastPaths(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.addCleanup(setattr, actors, "_fast", actors._fast)
        self.addCleanup(setattr, lc, "_fast", lc._fast)
        self.addCleanup(setattr, actors, "PROC_MGR", actors.PROC_MGR)
        actors.PROC_MGR = self.scene.mgr_ptr

    def walker(self):
        walker = actors.Actors()
        walker.matrix_offset, walker.hash_path = 0x1F8, (0x408,)
        walker.body_paths = {self.scene.vtable: [(0x30, 8), (0x30, 0xC)]}
        return walker

    def listing(self, fast):
        actors._fast = fast
        walker = self.walker()
        walker.refresh({})
        return walker, [(i.address, i.position, i.vtable, i.name, i.hash, i.bodies) for i in walker.items], \
            list(walker.pending)

    def test_actor_list(self):
        _w, python, pending = self.listing(None)
        _w, native, native_pending = self.listing(FAST)
        self.assertEqual(native, python)
        self.assertEqual(native_pending, pending)
        self.assertEqual([row[3] for row in python], ["Enemy_Bokoblin", "Npc_Test", "", "Obj_Tree", "Item_Apple"])
        self.assertEqual(pending, [0x10222220])                       # its body paths are still to be found

    def colliders(self, fast, by_shape):
        walker, _items, _pending = self.listing(None)
        actors._fast = fast
        out, colors, fill = array("f"), array("I"), (array("f"), array("I"))
        kinds = walker.collider_lines(walker.items, out, colors, by_shape=by_shape, fill=fill,
                                      fill_reach=((0.0, 0.0, 0.0), 1000.0))
        # again: unchanged bodies come from the cache
        again = array("f")
        walker.collider_lines(walker.items, again, array("I"), by_shape=by_shape, fill=(array("f"), array("I")))
        return out, colors, fill, kinds, again, walker.role_counts

    def test_collider_lines(self):
        for by_shape in (False, True):
            python = self.colliders(None, by_shape)
            native = self.colliders(FAST, by_shape)
            self.assertGreater(len(python[0]), 0)
            self.assertGreater(len(python[2][0]), 0)
            for got, want in zip(native, python):
                self.assertEqual(got, want)

    def test_mesh(self):
        groups = {}
        for fast in (None, FAST):
            lc._fast = fast
            found = {}
            for _ in lc.shape_triangles(self.scene.mesh, ((0.6, 0.0, -0.8), (0.0, 1.0, 0.0), (0.8, 0.0, 0.6)),
                                        (1000.5, 20.25, -300.75), found):
                pass
            groups[fast is None] = {name: (list(v), list(w)) for name, (v, w) in found.items()}
        self.assertEqual(groups[False], groups[True])
        values, words = groups[True][lc.MESH]
        self.assertEqual(len(values) // 9, len(words))
        self.assertIn(0x22, words)                                     # a palette word from the runs


if __name__ == "__main__":
    unittest.main()
