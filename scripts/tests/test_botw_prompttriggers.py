#!/usr/bin/env python3
"""Host tests for botw/prompttriggers.py: a made-up actor with one attention client (a FromPlayer fan around Link, a
RideHorse check answered by a fake guest call, a sphere on the actor) read from fake guest memory, tested and drawn;
the matrix helpers, the angle checks and the line of sight against a triangle.

    python3 scripts/tests/test_botw_prompttriggers.py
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
    """botw.prompttriggers imported against a stub cemu (the tests swap its memory), leaving sys.modules as it was."""
    before = dict(sys.modules)
    sys.modules["cemu"] = types.SimpleNamespace(memory=None, event=None)
    try:
        from botw import prompttriggers
    finally:
        for name in [name for name in sys.modules if name not in before]:
            del sys.modules[name]
        sys.modules.pop("cemu", None)
        if "cemu" in before:
            sys.modules["cemu"] = before["cemu"]
    return prompttriggers


pt = load()


class Call:
    def __init__(self, run):
        self.run, self.value, self.done = run, None, False

    def result(self):
        if not self.done:
            raise RuntimeError("The call has not run yet")
        return self.value, 0.0


class Memory:
    def __init__(self, functions=None):
        self.regions = {0x10400000: bytearray(0x200000), 0x30000000: bytearray(0x10000),
                        0x02000000: bytearray(0x1000)}
        self.functions, self.pending = functions or {}, []

    def call(self, address, args=(), expected_opcode=None):
        call = Call(lambda: self.functions[address](self, *args))
        self.pending.append(call)
        return call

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


HEAP = 0x30000000
INFO, LINK, OWNER, HOLDER, ENTRY, CLIENT, RESOURCE = (HEAP, HEAP + 0x100, HEAP + 0x2100, HEAP + 0x4100,
                                                      HEAP + 0x4200, HEAP + 0x4300, HEAP + 0x4400)
CHECKS, FAN, RIDE, SPHERE, MATRICES, LIST = (HEAP + 0x4A00, HEAP + 0x5000, HEAP + 0x5200, HEAP + 0x5400,
                                             HEAP + 0x5600, HEAP + 0x5800)
MANAGER, PLAYER_OBJECT, VTABLE, RIDING = HEAP + 0x6000, HEAP + 0x7000, HEAP + 0x7100, 0x02000100


def matrix(x, y, z):
    return (1.0, 0.0, 0.0, x, 0.0, 1.0, 0.0, y, 0.0, 0.0, 1.0, z)


def scene(memory, riding=0):
    """Link at the origin facing +Z (attention point 1.5 m up); an actor 2 m in front of him with one Talk client."""
    m = memory
    m.put(pt.PLAYER_INFO, "I", INFO)
    m.put(INFO + 0x30, "I", LINK)
    m.put(LINK + pt.MATRIX, "12f", *matrix(0.0, 0.0, 0.0))
    m.put(LINK + pt.POINT, "3f", 0.0, 1.5, 0.0)
    m.put(LINK + pt.SCALE, "f", 1.0)
    m.put(OWNER + pt.MATRIX, "12f", *matrix(0.0, 0.0, 2.0))
    m.put(OWNER + pt.POINT, "3f", 0.0, 1.6, 2.0)
    m.put(OWNER + pt.SCALE, "f", 1.0)
    m.put(OWNER + pt.HOLDER, "I", HOLDER)
    m.put(HOLDER + 8, "II", 1, ENTRY)
    m.put(ENTRY, "II", OWNER, CLIENT)
    m.put(ENTRY + pt.CLIENT_MATRICES, "II", 3, MATRICES)
    m.put(ENTRY + pt.CLIENT_SCALE, "f", 1.0)
    m.put(MATRICES + 0x60, "12f", *matrix(0.0, 0.0, 2.0))        # the sphere's matrix, as calcMtx left it
    m.put(CLIENT + pt.CLIENT_RESOURCE, "I", RESOURCE)
    m.put(RESOURCE + pt.ATT_TYPE, "II", 0, pt.NO_ACTION + 1)      # Action, Talk
    m.put(RESOURCE + pt.CHECK_COUNT, "II", 3, CHECKS)
    m.put(CHECKS, "III", FAN, RIDE, SPHERE)
    m.put(FAN + 0x48, "I", 0x102EE600)
    m.put(FAN + 0xAC, "B", 1)                                     # FromPlayer: a fan around Link
    m.put(FAN + 0xCC, "B", 1)                                     # ForceEditModelArea
    m.put(FAN + 0xDC, "f", 2.5)
    m.put(FAN + 0xEC, "f", 1.0)
    m.put(FAN + 0xFC, "f", 2.0)
    m.put(FAN + 0x10C, "f", -1.0)
    m.put(RIDE + 0x48, "I", 0x102EE7F8)
    m.put(SPHERE + 0x48, "I", 0x102EE5A0)
    m.put(SPHERE + 0xBC, "B", 1)
    m.put(SPHERE + 0xCC, "f", 1.0)
    m.put(pt.MANAGER, "I", MANAGER)
    m.put(MANAGER + pt.PLAYER_OBJECT, "I", PLAYER_OBJECT)
    m.put(PLAYER_OBJECT, "I", VTABLE)
    m.put(VTABLE + 0x9C, "I", RIDING)
    m.put(RIDING, "I", 0x38600000)
    m.put(MANAGER + pt.LISTS, "III", 1, 1, LIST)                  # the Action list: the game offers this one
    m.put(LIST, "I", ENTRY)
    m.functions[RIDING] = lambda _memory, _this: riding


class Triggers(unittest.TestCase):
    def setUp(self):
        self.memory = pt.memory = Memory()
        scene(self.memory)

    def test_client(self):
        triggers = pt.PromptTriggers()
        triggers.update([(OWNER, "Npc_Test"), (LINK, "GameROMPlayer")], 0, sight=False)
        self.memory.end_frame()
        clients = triggers.update([(OWNER, "Npc_Test")], 1, on_screen=lambda _p: True, sight=False)
        self.assertEqual(len(clients), 1)
        client = clients[0]
        self.assertEqual((client["name"], client["action"], client["type"], client["game"]),
                         ("Npc_Test", "Talk", 0, True))
        fan, ride, sphere = client["checks"]
        self.assertEqual((fan["kind"], fan["ok"], fan["from_player"]), ("Fan", True, True))
        self.assertEqual(fan["point"], (0.0, 1.600000023841858, 2.0))         # the actor's point, Link's fan
        self.assertEqual((ride["kind"], ride["ok"]), ("RideHorse", True))
        self.assertEqual((sphere["kind"], sphere["ok"]), ("Sphere", False))  # Link's point 2.5 m from it
        self.assertFalse(client["ok"])
        out, colors, labels = [], [], []
        triggers.lines(out, colors, labels)
        self.assertEqual(len(out), 6 * len(colors))
        self.assertIn(pt.FAIL_COLOR, colors)
        self.assertIn(pt.PASS_COLOR, colors)
        self.assertEqual(labels[0][2], "Npc_Test: Talk PROMPT  Fan+ RideHorse+ Sphere-")
        self.assertEqual(labels[0][1], pt.PROMPT_COLOR)
        self.assertEqual(triggers.rows()[0][1], "1 near, 1 offered now")
        self.assertEqual(triggers.rows()[1][1], "Talk: PROMPT")

    def test_riding_and_far(self):
        self.memory.functions[RIDING] = lambda _memory, _this: 1
        triggers = pt.PromptTriggers()
        triggers.update([(OWNER, "Npc_Test")], 0, sight=False)
        self.memory.end_frame()
        ride = triggers.update([(OWNER, "Npc_Test")], 1, sight=False)[0]["checks"][1]
        self.assertFalse(ride["ok"])
        self.memory.put(OWNER + pt.POINT, "3f", 0.0, 1.6, 60.0)        # past 40 m: not shown
        self.assertEqual(triggers.update([(OWNER, "Npc_Test")], 2, sight=False), [])

    def test_model_box(self):
        """Without ForceEditModelArea the sphere takes its size from the owner's model box."""
        self.memory.put(SPHERE + 0xBC, "B", 0)
        self.memory.put(OWNER + pt.MODEL, "I", 1)
        self.memory.put(OWNER + pt.BOUNDS_MIN, "6f", -1.0, -0.5, -3.0, 1.0, 2.0, 1.0)
        client = pt.PromptTriggers().update([(OWNER, "Npc_Test")], 0, sight=False)[0]
        sphere = client["checks"][2]
        self.assertEqual(sphere["shape"]["radius"], 3.0)
        self.assertTrue(sphere["ok"])


class Geometry(unittest.TestCase):
    def test_matrices(self):
        m = pt.make_rt((0.0, math.pi / 2, 0.0), (1.0, 2.0, 3.0))
        world = pt.apply(m, (0.0, 0.0, 1.0))
        self.assertAlmostEqual(world[0], 2.0)
        self.assertAlmostEqual(world[2], 3.0)
        back = pt.to_local(m, world)
        for got, want in zip(back, (0.0, 0.0, 1.0)):
            self.assertAlmostEqual(got, want)
        both = pt.multiply(matrix(5.0, 0.0, 0.0), m)
        self.assertAlmostEqual(pt.apply(both, (0.0, 0.0, 1.0))[0], 7.0)
        tilted = pt.make_rt((0.4, 0.9, 0.0), (0.0, 0.0, 0.0))
        flat = pt.yaw_only(tilted)
        self.assertAlmostEqual(flat[5], 1.0)
        self.assertAlmostEqual(math.atan2(flat[2], flat[10]), math.atan2(tilted[2], tilted[10]))

    def test_angles(self):
        self.assertTrue(pt.in_angle((0.0, 0.0, 1.0), 0.5))
        self.assertFalse(pt.in_angle((1.0, 0.0, 0.2), 0.5))
        self.assertFalse(pt.in_angle((0.0, 0.0, -1.0), 2.0))           # behind: 0.5 deg short of the full circle
        self.assertTrue(pt.in_angle((0.0, 0.0, -1.0), math.pi))
        door = matrix(0.0, 0.0, 2.0)                                    # faces +Z; Link at the origin faces +Z
        self.assertTrue(pt.facing_ok((0.0, 1.0, 2.0), (0.0, 1.5, 0.0), door, matrix(0.0, 0.0, 0.0), 0.5))
        turned = pt.make_rt((0.0, math.pi, 0.0), (0.0, 0.0, 0.0))       # Link turned away
        self.assertFalse(pt.facing_ok((0.0, 1.0, 2.0), (0.0, 1.5, 0.0), door, turned, 0.5))

    def test_sight(self):
        from array import array
        wall = array("f", (-5.0, -5.0, 1.0, 5.0, -5.0, 1.0, 0.0, 5.0, 1.0))        # a wall at z = 1
        sight = pt.Sight()
        sight.step({("E-7-0", 0, "Wall"): {"Mesh": (wall, array("I", [0]))}}, budget=1.0)
        self.assertTrue(sight.complete)
        self.assertTrue(sight.blocked_static((0.0, 1.0, 0.0), (0.0, 1.0, 2.0)))
        self.assertFalse(sight.blocked_static((0.0, 1.0, 0.0), (0.0, 1.0, 0.9)))
        self.assertFalse(sight.blocked_static((20.0, 1.0, 0.0), (20.0, 1.0, 2.0)))


if __name__ == "__main__":
    unittest.main()
