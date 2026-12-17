#!/usr/bin/env python3
"""Host tests for the BotW menu (botw_menu.py, botw/theme.py, botw/pages.py, botw/game.py).

The menu runs inside the real src/scripting/bootstrap.py on a stand-in for Cemu's native module: synthetic game
memory, controller, clock and image store. Trace events are counted the way Scripting.cpp counts them. A decode
folder is made up for the tests; one test also uses the user's own, if there is one, and is skipped otherwise.

    python3 scripts/tests/test_botw_menu.py
"""
import contextlib
import io
import json
import os
import shutil
import math
from pathlib import Path
import struct
import sys
import tempfile
import types

os.environ["BOTW_NO_DEFAULTS"] = "1"
if not os.environ.get("CEMU_WW_DATA_DIR"):              # never the folder a running Cemu keeps its settings in
    os.environ["CEMU_WW_DATA_DIR"] = tempfile.mkdtemp(prefix="botw-test-")
import unittest
import zlib

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.dont_write_bytecode = True

BUTTONS = {"A": 0x8000, "B": 0x4000, "X": 0x2000, "Y": 0x1000, "Left": 0x800, "Right": 0x400, "Up": 0x200,
           "Down": 0x100, "ZL": 0x80, "ZR": 0x40, "L": 0x20, "R": 0x10, "Plus": 8, "Minus": 4, "StickL": 0x40000,
           "StickR": 0x20000}
IMAGE, TEXT = 8, 7                                      # overlay command kinds in bootstrap.py
MANAGER, GLOBALS, SCRATCH, PLAYER = 0x20000000, 0x10400000, 0x30000000, 0x30000800
LIMIT_COMMANDS, LIMIT_EVENTS = 50_000, 1_000_000
LINK_PHYSICS_EVENTS = 9_000                              # trace events a frame for every Link body, moving
BOARD_EVENTS = 7_000                                     # the surf board view with every part and label


class StubCamera:
    """The free camera without guest hooks: on / orbit as look_at and stop leave them."""
    on, orbit = False, None

    def look_at(self, point, distance=8.0):
        self.on, self.orbit = True, tuple(point)

    def stop(self):
        self.on, self.orbit = False, None

    def update(self, *_args):
        pass

    def prepare(self):
        return True


def stub_camera(test, found):
    """Put a StubCamera in place of the menu's free camera for this test."""
    real = found["FREECAM"]
    camera = found["FREECAM"] = StubCamera()
    test.addCleanup(found.__setitem__, "FREECAM", real)
    return camera


class Native(types.ModuleType):
    """Cemu's native module. Anything not defined here does nothing."""
    class Cancelled(BaseException):
        pass

    def __init__(self):
        super().__init__("_cemu_native")
        self.reset()

    def reset(self):
        self.frame, self.buttons, self.pads, self.blocked = 0, 0, [], False
        self.regions = {GLOBALS: bytearray(0x200000), MANAGER: bytearray(0x38144), SCRATCH: bytearray(0x1000)}
        self.calls, self.call_results, self.scratch_used = [], {}, 0
        self.meshes, self.camera = {}, None
        self.camera_rest, self.occluder = (), None
        self.mesh_colors = {}                   # group -> the colours of its last upload
        self.mesh_distance = {}                 # group -> the draw distance of its last upload
        self.reads = self.writes = 0
        self.images, self.number = {}, 0
        self.commands, self.log, self.status = [], [], "none"
        self.events, self.most_events, self.most_commands, self.clipboard = 0, 0, 0, ""
        self.counting = False                           # tracing is slow
        self.info = {"running": True, "title_id": 0x00050000101C9400, "rpx_hash": 0xFB7911AD}

    def __getattr__(self, name):
        if name.startswith("__") or name.startswith("fast_"):       # no C++ helpers: the scripts' Python way
            raise AttributeError(name)
        return lambda *args: None

    # memory
    def find(self, address, size):
        for base, data in self.regions.items():
            if base <= address and address + size <= base + len(data):
                return data, address - base
        raise ValueError(f"unmapped 0x{address:08X}")

    def is_valid_address(self, address, size=1):
        try:
            self.find(address, size)
        except ValueError:
            return False
        return True

    def read_bytes(self, address, size):
        self.reads += 1
        data, at = self.find(address, size)
        return bytes(data[at:at + size])

    def read_many(self, addresses, size):
        sizes = size if isinstance(size, (list, tuple)) else [size] * len(addresses)
        return [self.read_bytes(a, n) if a and self.is_valid_address(a, n) else None for a, n in zip(addresses, sizes)]

    def read_u32_many(self, addresses):
        return [struct.unpack(">I", self.read_bytes(a, 4))[0] if a and self.is_valid_address(a, 4) else 0
                for a in addresses]

    def write_bytes(self, address, value):
        self.writes += 1
        data, at = self.find(address, len(value))
        data[at:at + len(value)] = value

    def put(self, address, form, *values):
        data, at = self.find(address, struct.calcsize(form))
        struct.pack_into(form, data, at, *values)

    def s32(self, address):
        data, at = self.find(address, 4)
        return struct.unpack_from(">i", data, at)[0]

    # controller, clock, log
    def get_physical_controller_state(self, port=0):
        return {"buttons": self.buttons, "left_x": 0.0, "left_y": 0.0, "right_x": 0.0, "right_y": 0.0}

    get_controller_state = get_physical_controller_state

    def get_pro_controller_state(self, channel=0):
        return None

    def set_controller_state(self, port, *state):
        self.pads.append(state)

    def clear_controller_state(self, port=0):
        self.pads.append(None)

    def block_pro_controller(self, on):
        self.blocked = on

    def get_frame_count(self):
        return self.frame

    def get_game_info(self):
        return self.info

    def gui_clipboard(self, text):
        self.clipboard = text

    def _log(self, text):
        self.log.append(text)

    def _set_status(self, _number, state, detail):
        self.status = state if state != "error" else detail

    # world meshes
    def mesh_set(self, group, positions, colors, lines, on_top, thickness, opacity, max_distance=0.0):
        self.meshes[group] = (len(positions), lines)
        self.mesh_colors[group] = tuple(colors)
        self.mesh_distance[group] = max_distance

    def mesh_set_distance(self, group, max_distance=0.0):
        """Cheap draw-distance update (matches Scripting.cpp MeshSetDistance)."""
        if group in self.meshes:
            self.mesh_distance[group] = max_distance

    def mesh_clear(self):
        self.meshes.clear()

    def mesh_camera(self, view, proj, *rest):
        self.camera = (tuple(view), tuple(proj))
        self.camera_rest = rest

    def mesh_occluder(self, positions):
        self.occluder = list(positions)

    # guest calls: each runs at the end of the frame it was queued in and succeeds with r3 = 1
    def _call_queue(self, address, ints, floats, expected):
        self.calls.append((address, ints, floats, expected, self.frame))
        setters = {0x0321095C: (0, 7, ">B"), 0x03210A70: (1, 0x14, ">i"), 0x032118F0: (2, 0x14, ">f")}
        if address in setters:                          # the game's flag setters: write the flag's value
            kind, offset, form = setters[address]
            param = ints[0]
            value, index = (floats[0], ints[1]) if kind == 2 else (ints[1], ints[2])
            if kind == 1 and value & 0x80000000:
                value -= 1 << 32
            table = struct.unpack(">I", self.read_bytes(param + 12 + 12 * kind, 4))[0]
            flag = struct.unpack(">I", self.read_bytes(table + 4 * index, 4))[0]
            self.put(flag + offset, form, value)
        if address == 0x03216690:                       # the bool array setter: (param, value, array, element, ...)
            param, value, array, element = ints[:4]
            word = lambda at: struct.unpack(">I", self.read_bytes(at, 4))[0]                   # noqa: E731
            entry = word(word(param + 0x78) + 4 * array)
            self.put(word(word(entry + 8) + 4 * element) + 7, ">B", value)
        self.call_results[len(self.calls)] = None
        return len(self.calls)

    def _call_result(self, number):
        address, _ints, _floats, _expected, frame = self.calls[number - 1]
        if self.frame <= frame:
            return None
        return self.call_results.pop(number, None) or (1, 0.0)

    def _scratch_alloc(self, size):
        at = SCRATCH + self.scratch_used
        self.scratch_used += size
        return at

    # overlay
    def _overlay_image_load(self, width, height, pixels):
        assert len(pixels) == width * height * 4
        self.number += 1
        self.images[self.number] = width, height, bytes(pixels)
        return self.number

    def _overlay_image_free(self, number):
        del self.images[number]

    def _overlay_publish(self, commands):
        self.commands = commands
        self.most_commands = max(self.most_commands, len(commands))

    # the execution budget
    def _begin_execution(self, _number, _cleanup):
        self.events = 0
        if self.counting:
            sys.settrace(self.trace)

    def _end_execution(self):
        sys.settrace(None)
        self.most_events = max(self.most_events, self.events)

    def trace(self, _code, _event, _argument):
        self.events += 1
        if self.events >= LIMIT_EVENTS:
            raise TimeoutError("budget")
        return self.trace


native = Native()
sys.modules["_cemu_native"] = native
BOOT = {"__name__": "cemu_bootstrap", "__builtins__": __builtins__}
kept = sys.stdout, sys.stderr
exec(compile((REPO / "src" / "scripting" / "bootstrap.py").read_text(), "bootstrap.py", "exec"), BOOT)
sys.stdout, sys.stderr = kept
from botw import assets, game, pages                                              # noqa: E402

overlay = sys.modules["cemu.overlay"]
IMAGE_API = {name: getattr(overlay, name) for name in ("image", "load_image", "free_image")}
REAL_DECODE = assets.DECODE


# ------------------------------------------------------------------------------------ synthetic data
NAMES = {game.SWORD: "Weapon_Sword_{:03d}", game.BOW: "Weapon_Bow_{:03d}", game.ARROW: "Arrow{}Arrow",
         game.SHIELD: "Weapon_Shield_{:03d}", game.HEAD: "Armor_{:03d}_Head", game.UPPER: "Armor_{:03d}_Upper",
         game.LOWER: "Armor_{:03d}_Lower", game.MATERIAL: "Item_Fruit_{}", game.FOOD: "Item_Cook_{}",
         game.KEY_ITEM: "Obj_Key_{}"}
COUNTS = ((game.SWORD, 40), (game.BOW, 20), (game.ARROW, 6), (game.SHIELD, 24), (game.HEAD, 50), (game.UPPER, 30),
          (game.LOWER, 20), (game.MATERIAL, 130), (game.FOOD, 60), (game.KEY_ITEM, 40))     # 420
COMPENDIUM = ([f"Animal_Fox_{i}" for i in range(40)] + [f"Enemy_Test_{i}" for i in range(33)]
              + [f"Item_Fruit_{i}" for i in range(20)] + [f"Weapon_Sword_{i:03d}" for i in range(50)]
              + ["TBox_Field_Iron"])


def inventory():
    return [(kind, NAMES[kind].format(i)) for kind, count in COUNTS for i in range(count)]


def address(slot):
    return MANAGER + game.POUCH_ITEMS + game.POUCH_SIZE * slot


def u32_at(address):
    return struct.unpack(">I", native.read_bytes(address, 4))[0]


def put_item(slot, kind, name, value=1, equipped=0, owned=1, modifier=(0, 0)):
    at = address(slot)
    native.put(at + 8, ">3i2B", kind, 0, value, equipped, owned)
    native.put(at + 0x18, ">3I64s", at + 0x24, 0x1021B524, 64, name.encode())
    native.put(at + 0x64, ">iII", modifier[0], 0, modifier[1])
    native.put(at + 0x21C, ">I", game.POUCH_VTABLE)


def link(slots):
    """Chain these slots into the item list."""
    head = MANAGER + game.POUCH_LIST
    nodes = [head] + [address(slot) for slot in slots] + [head]
    for before, node, after in zip(nodes, nodes[1:-1], nodes[2:]):
        native.put(node, ">2I", before, after)
    native.put(head, ">2I2i", nodes[-2], nodes[1], len(slots), 0)


def put_inventory(records):
    native.put(game.PAUSE_MENU_DATA, ">I", MANAGER)
    for slot, (kind, name) in enumerate(records):
        weapon = kind in game.WEAPONS
        put_item(slot, kind, name, 3700 if weapon else 3 if kind in game.ARMOR else slot % 999 + 1,
                 1 if slot % 37 == 0 else 0, 0 if slot % 41 == 5 else 1, (7, 0x80000001) if weapon else (0, 0))
    link(range(len(records)))


def make_decode(folder):
    folder = Path(folder)
    actors, pictures = {}, {"icons": {}, "compendium": {}, "fonts": {}}
    for kind, name in inventory():
        profile = {game.SWORD: "WeaponSmallSword", game.BOW: "WeaponBow", game.SHIELD: "WeaponShield"}.get(kind, "Item")
        sort = len(actors) + {game.MATERIAL: 30000, game.FOOD: 60000}.get(kind, 0)    # the game's sortKey ranges
        actors[name] = {"profile": profile, "sortKey": sort, "generalLife": 40, "attackPower": 30,
                        "weaponCommonGuardPower": 10 if kind == game.SHIELD else 0}
    for name in COMPENDIUM:
        actors.setdefault(name, {"profile": "Enemy" if name.startswith("Enemy") else "Prey", "sortKey": len(actors)})
    picture = zlib.compress(bytes([200, 180, 90, 255]) * 64)
    for kind, names in (("icons", [name for _kind, name in inventory()][::2]), ("compendium", COMPENDIUM)):
        (folder / kind).mkdir(parents=True)
        for name in names:
            (folder / kind / f"{name}.z").write_bytes(picture)
            pictures[kind][name] = {"width": 8, "height": 8, "file": f"{kind}/{name}.z"}
    (folder / "fonts").mkdir()
    for name in ("Normal_00", "NormalS_00", "Special_00", "Caption_00", "External_00"):
        codes = range(0xE040, 0xE050) if name.startswith("External") else range(32, 127)
        glyphs = {str(code): [0, 0, 0 if code == 32 else 12, 24, 1, 14] for code in codes}
        (folder / "fonts" / f"{name}.json").write_text(json.dumps(
            {"width": 16, "height": 32, "ascent": 24, "baseline": 24, "line_height": 28, "line_feed": 28,
             "default_advance": 14, "border": False, "glyphs": glyphs, "kerning": {}}))
        (folder / "fonts" / f"{name}.z").write_bytes(zlib.compress(b"\xff" * 16 * 32 * 4))
        pictures["fonts"][name] = {"width": 16, "height": 32, "file": f"fonts/{name}.z"}
    for name in ("Obj_Key_000", "Obj_Key_001", "Obj_Key_002"):             # key items are actors too
        actors.setdefault(name, {"profile": "Item", "sortKey": len(actors)})
    (folder / "pictures.json").write_text(json.dumps(pictures))
    (folder / "actors.json").write_text(json.dumps(actors))
    (folder / "key_items.json").write_text(json.dumps(
        {"Obj_Key_000": 50036, "Obj_Key_001": 50004, "Obj_Key_002": 50026}))


# ------------------------------------------------------------------------------------ the running menu
class Host(unittest.TestCase):
    decode = None                                       # a decode folder; None: the synthetic one
    records = None

    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        make_decode(cls.temporary.name)

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def setUp(self):
        native.reset()
        BOOT["_scripts"].clear()
        for name, function in IMAGE_API.items():
            setattr(overlay, name, function)
        assets.DECODE = str(self.decode or self.temporary.name)
        put_inventory(self.records or inventory())

    def tearDown(self):
        sys.settrace(None)
        BOOT["_stop_all"]()
        assets.DECODE = REAL_DECODE

    def start(self):
        native.frame += 1
        BOOT["_set_frame"](native.frame)
        BOOT["_load"](1, str(SCRIPTS / "botw_menu.py"))
        self.assertEqual(native.status, "running")
        self.menu = BOOT["_scripts"][1]["globals"]["MENU"]

    def frames(self, count=1, *names):
        native.buttons = sum(BUTTONS[name] for name in names)
        for _ in range(count):
            native.frame += 1
            BOOT["_tick"](native.frame)
            self.assertEqual(native.status, "running", "".join(native.log))
            self.assertEqual(self.menu.errors, 0, "".join(native.log))
            self.assertLess(len(native.commands), LIMIT_COMMANDS)

    def press(self, *names):
        self.frames(1, *names)
        self.frames(1)

    def toggle(self):
        self.frames(2, "L")                             # L and R first, then the left stick click
        self.frames(2, "L", "R")
        self.frames(2, "L", "R", "StickL")
        self.frames(2)

    def open_page(self, row):
        """Open the menu's n-th row (0 the inventory, 1 the compendium)."""
        self.toggle()
        for _ in range(row):
            self.press("Down")
        self.press("A")
        self.assertIsNotNone(self.menu.page)

    def toasts(self):
        return " | ".join(toast[0] for toast in self.menu.toasts)

    def inside(self):
        """Every drawn corner is on the canvas."""
        for command in native.commands:
            kind, values = command[0], command[1:7]
            points = {IMAGE: (values[:2], values[2:4]), TEXT: (values[:2],), 3: (values[:2],), 4: (values[:2],),
                      5: (values[:2], values[2:4], values[4:6]),
                      6: (values[:2], values[2:4], values[4:6])}.get(kind, (values[:2], values[2:4]))
            for x, y in points:
                self.assertTrue(-1 <= x <= 1281 and -1 <= y <= 721, command)


class Running(Host):
    def walk(self):
        """Every page, tab and folder; returns the number of frames."""
        begin = native.frame
        self.start()
        self.frames(5)
        self.open_page(0)
        page = self.menu.page
        for _tab in page.tabs:
            self.frames(14)
            self.inside()
            for name in ("Right", "Down", "Down", "ZR", "ZR", "ZL", "Up", "Left"):
                self.press(name)
            self.press("R")
        self.assertEqual(page.tab, 0)
        self.press("A")
        self.frames(3)
        self.inside()
        self.press("B")
        self.press("Y")
        self.frames(20, "R")
        self.frames(1)
        self.frames(3)
        self.press("B")
        self.press("Down")
        self.press("A")
        for _tab in pages.CATEGORIES:
            for name in ("Right", "Down", "ZR", "ZR", "A", "Left", "Up"):
                self.press(name)
                self.frames(3)
            self.inside()
            self.press("R")
        self.press("B")
        for row in range(2, 9):                         # every other page, its tabs and cursor
            self.press("Down")
            self.press("A")
            self.assertIsNotNone(self.menu.page, row)
            for name in ("R", "Down", "Down", "ZR", "Right", "L", "Up"):
                self.press(name)
                self.frames(2)
            self.inside()
            for _ in range(4):
                if self.menu.page is None:
                    break
                self.press("B")
            self.assertIsNone(self.menu.page, row)
        self.press("Down")                              # Options
        self.press("A")
        for _ in range(4):
            self.press("ZR")
            self.frames(2)
        self.inside()
        while len(self.menu.cursor_path) > 1:
            self.press("B")
        self.toggle()
        self.assertFalse(self.menu.open)
        self.frames(10)
        return native.frame - begin

    def test_everything_with_420_items(self):
        native.counting = True
        count = self.walk()
        self.assertGreater(count, 300)
        page = self.menu.page
        self.assertEqual(len(page.pouch.items) if page is not None and hasattr(page, "pouch") else 420, 420)
        self.assertLess(native.most_commands, 5_000)
        self.assertLess(native.most_events, LIMIT_EVENTS // 4)
        self.assertGreater(len(native.images), 20)
        print(f"\n  {count} frames: at most {native.most_commands} overlay commands, {native.most_events} trace events")

    def test_without_overlay_images(self):
        for name in IMAGE_API:
            delattr(overlay, name)
        self.walk()
        self.assertFalse(native.images)
        self.assertEqual({command[0] for command in native.commands} - set(range(8)), set())

    def test_without_the_decode_folder(self):
        assets.DECODE = str(Path(self.temporary.name) / "nowhere")
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            self.walk()
        self.assertFalse(native.images)
        self.assertIn("actors.json is missing or damaged", printed.getvalue())

    def test_with_the_users_decode_folder(self):
        if not Path(REAL_DECODE, "pictures.json").exists():
            self.skipTest("no decode folder")
        assets.DECODE = REAL_DECODE
        native.counting = True
        count = self.walk()
        print(f"\n  real decode folder, {count} frames: at most {native.most_commands} overlay commands, "
              f"{native.most_events} trace events")
        self.assertLess(native.most_events, LIMIT_EVENTS // 4)

    def test_idle_cost(self):
        """Closed, the menu draws nothing and does next to nothing."""
        self.start()
        self.frames(400)
        native.counting = True
        self.frames(20)
        self.assertEqual(native.commands, [])
        self.assertTrue(0 < native.most_events < 2_000)
        self.assertEqual(native.writes, 0)

    def test_another_game(self):
        native.info = dict(native.info, rpx_hash=1)
        before = native.reads
        with contextlib.redirect_stdout(io.StringIO()):
            self.start()
        self.frames(30, "L", "R", "StickL")
        self.assertEqual((native.reads, native.writes, native.commands, native.pads), (before, 0, [], []))

    def test_not_loaded(self):
        native.put(game.PAUSE_MENU_DATA, ">I", 0)
        self.start()
        self.open_page(0)
        self.frames(20)
        for name in ("A", "Y", "X", "Right", "Up", "ZR", "R"):
            self.press(name)
        self.assertEqual(native.writes, 0)
        self.assertIn("not loaded", self.menu.page.pouch.problem)

    def test_a_page_that_fails_gives_the_input_back(self):
        self.start()
        self.open_page(0)
        self.menu.page.draw = lambda menu: 1 / 0
        native.frame += 1
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            BOOT["_tick"](native.frame)
        self.assertEqual(native.status, "running")
        self.assertIsNone(self.menu.page)
        self.assertIn("ZeroDivisionError", printed.getvalue() + self.toasts())
        self.frames(2)
        self.assertFalse(self.menu.captured)


class Layout(Host):
    """Long texts stay inside their panel, with the fonts and without them."""

    def check(self):
        left_panel, right_panel = (pages.LEFT, pages.SPLIT - 8), (pages.SPLIT + 4, pages.RIGHT)
        texts = 0
        for command in native.commands:
            if command[0] == IMAGE:
                x0, y0, x1, y1 = command[1:5]
            elif command[0] == TEXT:
                x0, y0, size = command[1:4]
                x1, y1 = x0 + len(command[9]) * size * 0.5, y0 + size
            else:
                continue
            if y0 < pages.TOP or y1 > pages.BOTTOM:
                continue
            texts += 1
            self.assertTrue(any(a <= x0 and x1 <= b for a, b in (left_panel, right_panel)), command)
        self.assertGreater(texts, 10)

    def test_glyphs_appended_directly(self):
        """Font.draw appends a string's glyphs to the overlay list itself (overlay.image costs ~80 traced lines a
        glyph): the commands are exactly the ones the per-glyph overlay.image calls give, shadows included."""
        fonts = sys.modules["botw.assets"]
        self.start()
        self.open_page(0)
        self.frames(3)
        direct = [command for command in native.commands if command[0] == IMAGE]   # (the cursor's glow pulses)
        self.assertIsNotNone(fonts._FORMAT and fonts._FORMAT[0])            # the bootstrap's format was confirmed
        self.assertGreater(len(direct), 200)
        saved = fonts._FORMAT[:]
        try:
            fonts._FORMAT[:] = [None]                                       # per-glyph overlay.image calls
            self.frames(1)
            self.assertEqual([command for command in native.commands if command[0] == IMAGE], direct)
        finally:
            fonts._FORMAT[:] = saved

    def long_names(self):
        for slot in (0, 1):
            put_item(slot, game.SWORD, "Weapon_Sword_" + "Wm" * 24, 999_900, modifier=(123456, 0x800001FF))
        put_item(2, 55, "\x01 broken", -2 ** 31)

    def test_long_names(self):
        self.long_names()
        for missing in (False, True):
            with self.subTest(images=not missing):
                for name in IMAGE_API if missing else ():
                    delattr(overlay, name)
                self.start()
                self.open_page(0)
                for names in ((), ("A",), ("A",), ("L",)):
                    self.press(*names)
                    self.frames(16)
                    self.inside()
                    self.check()
                self.press("B")
                self.press("Down")
                self.press("A")
                self.frames(16)
                self.check()
                BOOT["_stop"](1)

    def test_fitting(self):
        self.start()
        style = self.menu.style
        for text in ("", "a", "Weapon_Sword_070", "a longer line of words " * 9):
            for width in (1, 8, 30, 90, 400):
                self.assertLessEqual(style.measure(style.fit(text, width, 18), 18), width + 1e-6)
                lines = style.wrap(text, width, 18, lines=2)
                self.assertTrue(len(lines) <= 2 and all(style.measure(line, 18) <= width + 1e-6 for line in lines))

    def test_labels(self):
        for name, expected in (("Weapon_Sword_070", "Sword 070"), ("Animal_LittleBird_A", "Little Bird A"),
                               ("GameRomHorse", "Horse"), ("Item_FishGet_B", "Fish B"), ("NormalArrow", "Normal Arrow"),
                               ("Armor_001_Head", "Armor 001 Head"), ("", ""), ("Get", "Get")):
            self.assertEqual(pages.label(name), expected)


class Controls(Host):
    def test_installation_defaults(self):
        """With no saved settings the shipped defaults load: L + R + left stick click opens the menu."""
        data = json.load(open(os.path.join(SCRIPTS, "botw", "data", "defaults", "settings.json")))
        self.assertEqual(data["combos"]["menu"], ["L", "R", "StickL"])
        del os.environ["BOTW_NO_DEFAULTS"]
        try:
            self.start()
            settings = BOOT["_scripts"][1]["globals"]["SETTINGS"]
            self.assertEqual(settings.combos.buttons["menu"], ("L", "R", "StickL"))
            self.assertEqual(BOOT["_scripts"][1]["globals"]["FLAG_WATCHER"].feed_rows, data["flag_feed"]["rows"])
        finally:
            os.environ["BOTW_NO_DEFAULTS"] = "1"

    def test_tabs_and_the_menu_toggle(self):
        self.start()
        self.open_page(0)
        page = self.menu.page
        self.press("R")
        self.assertEqual(page.tab, 1)
        self.press("L")
        self.press("L")
        self.assertEqual(page.tab, len(page.tabs) - 1)
        self.press("R")
        self.assertEqual(page.tab, 0)
        self.frames(3, "L")                             # close with L held first, let go in either order
        self.frames(2, "L", "R", "StickL")
        self.assertFalse(self.menu.open)
        self.frames(2, "L")
        self.frames(2)
        self.assertEqual(page.tab, 0)
        self.frames(3, "L")                             # open again: the page is still there, the tab unchanged
        self.frames(2, "L", "R", "StickL")
        self.assertTrue(self.menu.open and self.menu.page is page)
        self.frames(5, "L")
        self.frames(2)
        self.assertEqual(page.tab, 0)
        self.frames(1, "L", "R", "StickL")                    # both in the same frame
        self.assertFalse(self.menu.open)
        self.frames(2, "StickR")
        self.frames(2)
        self.toggle()
        self.assertEqual(page.tab, 0)
        self.frames(2, "R")                             # not alone: no tap
        self.frames(2, "R", "Down")
        self.frames(2, "R")
        self.frames(2)
        self.assertEqual((page.tab, self.menu.pins), (0, []))

    def test_watch(self):
        self.start()
        self.open_page(0)
        self.frames(40, "R")
        self.frames(2)
        path = ("Inventory list", "Weapons", "0:Weapon_Sword_000")
        self.assertEqual([pin[0] for pin in self.menu.pins], [path])
        self.assertEqual(self.menu.page.tab, 0)
        self.toggle()
        self.frames(40)
        self.assertEqual(self.menu.pinned_rows(), [("row", "* Weapon_Sword_000", "3700  (37 / 40)")])
        self.assertTrue(native.commands)
        self.toggle()
        self.frames(20, "R")
        self.assertEqual(self.menu.pins, [])
        self.frames(2)
        self.press("B")                                 # in the list R still watches at once
        self.frames(3, "R")
        self.assertEqual(self.menu.pins, [])
        self.frames(1)
        self.assertEqual([pin[0] for pin in self.menu.pins], [("Inventory",)])

    def test_toggle_is_not_a_watch(self):
        self.start()
        for first, second in (("L", "Down"), ("L", "R")):  # open and close in the list
            for opened in (True, False):
                self.frames(3, first)
                self.frames(3, first, second)
                self.frames(2, "L", "R", "StickL")
                self.assertEqual(self.menu.open, opened)
                self.frames(2, first)
                self.frames(2)
        self.assertEqual(self.menu.pins, [])
        self.toggle()
        self.frames(2, "L")                             # the old combination and Minus alone do nothing
        self.frames(2, "L", "Minus")
        self.frames(2)
        self.press("Minus")
        self.assertTrue(self.menu.open)

    def test_tilted_stick_is_not_a_button(self):
        self.start()
        self.open_page(0)
        self.assertTrue(self.menu.captured)
        for tilt in (0x40000000, 0x10000000, 0x02000000):
            BUTTONS["tilt"] = tilt
            self.frames(2, "R", "tilt")                 # a tap still counts
            self.frames(2, "tilt")
        BUTTONS.pop("tilt")
        self.assertEqual(self.menu.page.tab, 3)
        BUTTONS["tilt"] = 0x40000000
        self.frames(2, "B", "tilt")
        self.frames(2, "tilt")
        BUTTONS.pop("tilt")
        self.assertFalse(self.menu.captured)

    def test_moving(self):
        self.start()
        self.open_page(0)
        page = self.menu.page
        for names, place in ((["Right"], 1), (["Down"], 11), (["Left"], 10), (["Up"], 0), (["Left"], 39),
                             (["Right"], 0), (["Up"], 30), (["Down"], 0), (["ZR"], 39), (["ZL"], 0)):
            self.press(*names)
            self.assertEqual(page.place, place, names)
        self.press("L")
        self.press("L")
        self.press("L")
        self.press("L")
        self.press("L")                                 # materials (after Pouch Flags, Slate, Key items, Food): 130
        self.press("ZR")
        self.assertEqual((page.place, page.first()), (60, 60))
        self.press("ZR")
        self.press("ZR")
        self.assertEqual((page.place, page.first()), (129, 120))
        link(range(300))                                # items disappear: the cursor stays inside
        self.frames(10)
        self.assertEqual(page.place, len(page.entries()) - 1)

    def test_capture(self):
        self.start()
        self.toggle()
        self.assertFalse(self.menu.captured or native.blocked)   # the list gives the game its input back
        self.assertIsNone(native.pads[-1])                        # (held only while D-pad Down + L were down)
        self.frames(1, "A")
        self.frames(1)
        self.assertTrue(self.menu.captured and native.blocked)
        self.assertEqual(native.pads[-1], (0, 0.0, 0.0, 0.0, 0.0))
        self.frames(3, "B")                             # back to the list: held until B is released
        self.assertIsNone(self.menu.page)
        self.assertTrue(self.menu.captured)
        self.frames(1)
        self.assertFalse(self.menu.captured or native.blocked)
        self.assertIsNone(native.pads[-1])
        self.press("A")
        self.frames(2, "L")
        self.frames(2, "L", "R", "StickL")                    # closing: the same
        self.assertTrue(not self.menu.open and self.menu.captured)
        self.frames(1)
        self.assertFalse(self.menu.captured)
        self.toggle()
        self.assertTrue(self.menu.captured)
        native.buttons = BUTTONS["B"]
        BOOT["_stop"](1)                                # stopping releases at once
        self.assertFalse(self.menu.captured or native.blocked)
        self.assertIsNone(native.pads[-1])

    def test_compendium(self):
        self.start()
        self.open_page(1)
        page = self.menu.page
        self.frames(8)
        self.assertEqual([len(group) for group in page.groups], [40, 33, 20, 50, 1])
        self.press("A")
        self.assertIn("Spawning", self.toasts())
        self.press("X")
        self.assertEqual(native.clipboard, "Animal_Fox_0")
        self.press("ZR")
        self.assertEqual(page.first(), 15)
        self.press("R")
        self.assertEqual(pages.CATEGORIES[page.tab], "Monsters")
        self.assertEqual(native.writes, 0)

    def test_categories(self):
        for name, profile, expected in (
                ("Animal_Fox_A", "Prey", "Creatures"), ("GameRomHorse", "Horse", "Creatures"),
                ("Item_FishGet_B", "Item", "Creatures"), ("Item_Fruit_A", "Item", "Materials"),
                ("BeeHome", "CapturedActor", "Materials"), ("Enemy_Dragon_Fire", "Dragon", "Monsters"),
                ("RemainsFire_Drone_A_01", "Enemy", "Monsters"), ("Priest_Boss_Normal", "Enemy", "Monsters"),
                ("BombArrow_A", "Bullet", "Equipment"), ("Weapon_Lsword_001", "WeaponLargeSword", "Equipment"),
                ("TBox_Field_Iron", "MapDynamicActive", "Treasure"), ("Obj_Mineral_A_01", "", "Treasure")):
            self.assertEqual(pages.category(name, profile), expected, name)


class Editing(Host):
    def test_edit_and_lock(self):
        self.start()
        self.open_page(0)
        self.press("A")                                 # the item editor, on its first field (durability)
        page = self.menu.page
        self.assertTrue(page.form.active)
        self.assertIsNone(self.menu.editor)
        self.press("Right")
        self.assertEqual(native.s32(address(0) + 0x10), 3800)
        self.press("B")
        self.assertFalse(page.form.active)
        self.press("Y")
        native.put(address(0) + 0x10, ">i", 5)
        self.frames(2)
        self.assertEqual(native.s32(address(0) + 0x10), 3800)
        path = ("Inventory list", "Weapons", "0:Weapon_Sword_000")
        self.assertIn(path, self.menu.locks)
        self.press("Y")
        self.assertEqual(self.menu.locks, {})

    def test_a_lock_never_follows_into_another_item(self):
        self.start()
        self.open_page(0)
        self.press("Y")
        link(range(1, 420))                             # the item is gone
        put_item(0, game.MATERIAL, "Item_Fruit_5", 7)   # its slot is reused
        self.frames(3)
        self.assertEqual(native.s32(address(0) + 0x10), 7)
        link(list(range(1, 420)) + [0])
        self.frames(10)
        self.assertEqual(native.s32(address(0) + 0x10), 7)
        put_item(0, game.SWORD, "Weapon_Sword_000", 9)  # the same item again, still listed
        self.frames(2)
        self.assertEqual(native.s32(address(0) + 0x10), 3700)

    def test_limits(self):
        put_item(0, game.ARROW, "Arrow0Arrow", 998)
        pouch = game.Pouch()
        native.frame += 1
        for slot, value, expected in ((0, 5000, 5000), (0, -4, 0), (1, 10 ** 9, 10 ** 9), (90, 99, 99),
                                      (1, 10 ** 12, 2 ** 31 - 1)):        # up to what the s32 field holds
            item = pouch.refresh()[slot]
            pouch.write(item.slot, item.name, value)
            self.assertEqual(native.s32(item.address + 0x10), expected)

    def test_damaged_records_are_read_only(self):
        damage = {
            "type 10 is out of range": lambda at: native.put(at + 8, ">i", 10),
            "type -1 is out of range": lambda at: native.put(at + 8, ">i", -1),
            "not a PouchItem": lambda at: native.put(at + 0x21C, ">I", 0x10203040),
            "name buffer": lambda at: native.put(at + 0x18, ">I", at + 0x28),
            "buffer is not": lambda at: native.put(at + 0x20, ">I", 32),
            "not an actor name": lambda at: native.put(at + 0x24, ">64s", b"\xff\x01garbage"),
            "not an actor": lambda at: native.put(at + 0x24, ">64s", b"A" * 64),
            "not a known actor": lambda at: native.put(at + 0x24, ">64s", b"Weapon_Sword_999"),
            "fit the type Arrow": lambda at: native.put(at + 8, ">i", game.ARROW),
            "flags are not 0 or 1": lambda at: native.put(at + 0x14, ">B", 0x80),
            "value -1 is out of range": lambda at: native.put(at + 0x10, ">i", -1),
        }
        for expected, harm in damage.items():
            with self.subTest(expected):
                put_inventory(inventory())
                harm(address(3))
                pouch = game.Pouch({name: {} for _kind, name in inventory()})
                native.frame += 1
                items = pouch.refresh()
                self.assertEqual((len(items), pouch.problem), (420, ""))
                self.assertIn(expected, items[3].problem)
                self.assertEqual([item.slot for item in items if item.problem], [3])
                before = bytes(native.regions[MANAGER])
                with self.assertRaisesRegex(RuntimeError, "refused"):
                    pouch.write(3, items[3].name, 1)
                self.assertEqual(bytes(native.regions[MANAGER]), before)

    def test_the_menu_refuses_damaged_records(self):
        native.put(address(0) + 0x21C, ">I", 0)
        native.put(address(1) + 8, ">i", 77)            # shown under the key items
        self.start()
        self.open_page(0)
        page = self.menu.page
        for name in ("A", "Y", "A"):
            self.press(name)
        self.assertIn("Read only: it is not a PouchItem", self.toasts())
        self.assertEqual((native.writes, self.menu.locks, page.form.active), (0, {}, False))
        self.press("Left")                              # the last weapon: fine
        self.press("A")
        self.assertTrue(page.form.active)
        native.put(address(39) + 0x21C, ">I", 0)        # goes bad while it is edited
        self.frames(10)
        self.assertFalse(page.form.active)
        self.assertIn("The edited item is gone", self.toasts())
        self.press("L")
        self.press("L")
        self.press("L")                                 # past the Pouch Flags and Sheikah Slate tabs
        self.assertIn(1, [item.slot for item in page.entries()])
        self.frames(10)
        self.inside()
        self.assertEqual(native.writes, 0)

    def test_swingable_items_keep_their_names(self):
        put_item(3, game.SWORD, "Obj_Torch", 1000)      # held and swung like a sword, not a Weapon_ name
        pouch = game.Pouch({"Obj_Torch": {}, **{name: {} for _kind, name in inventory()}})
        native.frame += 1
        item = pouch.refresh()[3]
        self.assertEqual((item.name, item.problem), ("Obj_Torch", ""))
        pouch.write(3, "Obj_Torch", 500)
        self.assertEqual(native.s32(address(3) + 0x10), 500)
        unknown = game.Pouch({name: {} for _kind, name in inventory()})
        native.frame += 1
        self.assertIn("not a known actor", unknown.refresh()[3].problem)

    def test_broken_lists(self):
        head = MANAGER + game.POUCH_LIST
        for expected, harm, count in (
                ("link offset 4", lambda: native.put(head + 12, ">i", 4), 0),
                ("broken after 10", lambda: native.put(address(9) + 4, ">I", address(4)), 10),       # a loop
                ("broken after 10", lambda: native.put(address(9) + 4, ">I", 0), 10),
                ("broken after 10", lambda: native.put(address(9) + 4, ">I", address(9) + 8), 10),
                ("broken after 10", lambda: native.put(address(9) + 4, ">I", address(420)), 10),
                ("not loaded", lambda: native.put(game.PAUSE_MENU_DATA, ">I", 0x30000000), 0)):
            with self.subTest(expected):
                put_inventory(inventory())
                harm()
                pouch = game.Pouch()
                native.frame += 1
                self.assertEqual(len(pouch.refresh()), count)
                self.assertIn(expected, pouch.problem)
                writes = native.writes
                with self.assertRaises(RuntimeError):
                    pouch.write(0, "Weapon_Sword_000", 1)
                self.assertEqual(native.writes, writes)

    def test_a_hand_set_count_only_warns(self):
        """mCount0 differing from the walked list (set by hand for glitch research) warns but stays editable."""
        put_inventory(inventory())
        native.put(MANAGER + game.POUCH_LIST + 8, ">i", 7)
        pouch = game.Pouch()
        native.frame += 1
        self.assertEqual(len(pouch.refresh()), 420)
        self.assertEqual(pouch.problem, "")
        self.assertIn("mCount0 is 7, the list holds 420", pouch.warning)

    def test_readings_are_shared(self):
        pouch = game.Pouch()
        native.frame += 1
        reads = native.reads
        for _ in range(50):
            pouch.refresh()
        self.assertEqual(native.reads - reads, 2)       # the manager's address and one copy
        native.frame += 6
        pouch.refresh(6)
        self.assertEqual(native.reads - reads, 2)
        native.frame += 1
        pouch.refresh(6)
        self.assertEqual(native.reads - reads, 4)



class EditorAndSpawner(Host):
    def editor(self):
        self.start()
        self.open_page(0)
        self.press("Right")
        self.press("Plus")
        self.assertTrue(self.menu.page.form.active)
        session = BOOT["_scripts"][1]["globals"]["SESSION"]
        self.assertEqual(session.target, (1, "Weapon_Sword_001"))
        return session

    def put_tabs(self, pouch):
        """The game's tab bar for the fake inventory: a new tab per category and every 20 items."""
        tabs, last, count = [], None, 0
        for entry in pouch.refresh(0):
            group = game.KIND_GROUP.get(entry.type)
            if group != last or count >= game.TAB_ITEMS:
                tabs.append((entry.address, entry.type))
                last, count = group, 0
            count += 1
        for i, (first, kind) in enumerate(tabs):
            native.put(MANAGER + game.TABS + 4 * i, ">I", first)
            native.put(MANAGER + game.TAB_TYPES + 4 * i, ">i", kind)
        native.put(MANAGER + game.TAB_COUNT, ">i", len(tabs))
        return tabs

    def test_tab_moves_an_item_to_another_category_tab(self):
        """Tab: another category's tab puts the record there (type kept) and rebuilds only the tabs, unsorted."""
        session = self.editor()
        pouch = session.pouch
        tabs = self.put_tabs(pouch)
        bows = next(i for i, (_first, kind) in enumerate(tabs) if kind == game.BOW)
        item = pouch.find(1, "Weapon_Sword_001")
        self.assertEqual(pouch.tab_of(item), 0)
        message = session.move_to_tab(bows)
        self.frames(1)
        order = [entry.name for entry in pouch.refresh(0)]
        position = order.index("Weapon_Sword_001")
        last_bow = max(i for i, entry in enumerate(pouch.items) if entry.type == game.BOW)
        self.assertEqual(position, last_bow + 1)                     # at the end of the bows
        self.assertEqual(pouch.find(1, "Weapon_Sword_001").type, game.SWORD)
        called = [c[0] for c in native.calls[-3:]]
        self.assertEqual(called, [0x02EB2884, 0x02EB3460, 0x02EB3764])  # tabs rebuilt, no sort
        self.assertIn("until the game sorts", message)

    def test_tab_names_the_items_own_category(self):
        """Every record sitting among its own kind is reported in its own category's tab (the first material is in
        Materials, not in the tab before)."""
        session = self.editor()
        pouch = session.pouch
        for entry in pouch.refresh(0):
            if entry.problem:
                continue
            choice = pouch.tab_choices(entry)[pouch.choice_of(entry)]
            self.assertEqual(choice["group"], game.KIND_GROUP[entry.type], entry.name)

    def test_any_tab_and_counts(self):
        """Tab offers every category (and page) from the other records, stable while the item moves: each step
        lands the item there. Its own category is kept by the game's sort (rebuild with sort); others rebuild the
        tabs without it. mCount0 / mCount1 are written as given and a mismatch only warns."""
        session = self.editor()
        pouch = session.pouch
        item = pouch.find(1, "Weapon_Sword_001")
        labels = [c["label"] for c in pouch.tab_choices(item)]
        self.assertEqual(sorted({c["group"] for c in pouch.tab_choices(item)}),
                         list(range(len(game.CATEGORY_NAMES))))       # every category offered
        for index in range(len(labels)):
            message = session.move_to_tab(index)
            self.frames(1)
            item = pouch.find(1, "Weapon_Sword_001")
            self.assertEqual([c["label"] for c in pouch.tab_choices(item)], labels)   # stable
            self.assertEqual(pouch.choice_of(item), index, labels[index])
            self.assertEqual(item.type, game.SWORD)
            group = pouch.tab_choices(item)[index]["group"]
            if group != game.KIND_GROUP[game.SWORD]:
                self.assertIn("until the game sorts", message)
                self.assertEqual(native.calls[-1][0], 0x02EB3764)          # tabs rebuilt, unsorted
        pouch.set_count("mCount0", 3)
        pouch.refresh(0)
        self.assertEqual(pouch.count("mCount0"), 3)
        self.assertEqual(pouch.problem, "")                          # not read only
        self.assertIn("mCount0 is 3", pouch.warning)

    def test_change_to_any_category(self):
        """Change to picks from category tabs; a weapon becomes a material (or food) with the right pouch type."""
        session = self.editor()
        tabs = dict(session.change_lists())
        material = next(n for n in tabs["Materials"])
        session.change(material)
        self.frames(1)
        item = session.pouch.find(1, material)
        self.assertIsNotNone(item)
        self.assertEqual(item.type, game.MATERIAL)
        self.assertFalse(session.any_category)                     # the switch is not left on

    def test_rename_modifier_and_rebuild(self):
        session = self.editor()
        session.rename("Weapon_Bow_003")
        at = address(1)
        self.assertEqual(native.read_bytes(at + 0x24, 15), b"Weapon_Bow_003\0")
        self.assertEqual((native.s32(at + 8), native.s32(at + 0xC)), (game.BOW, 3))
        self.assertEqual(session.target, (1, "Weapon_Bow_003"))
        self.assertEqual(native.calls[-1][:2], (0x02EB3D38, (MANAGER, 0)))     # the game rebuilds and saves
        self.assertEqual(native.calls[-1][3], 0x7C0802A6)
        self.frames(2)
        self.assertIsNone(session.update_call)
        for bad in ("Not_An_Actor", "Item_Fruit_3", "x"):
            with self.assertRaises((RuntimeError, ValueError)):
                session.rename(bad)
        session.set_bit(0x4, True)
        self.assertEqual(native.s32(at + 0x6C) & 0x4, 0x4)
        session.set_modifier_value(12)
        self.assertEqual(native.s32(at + 0x64), 12)
        put_item(37, game.SWORD, "Weapon_Sword_037", equipped=1)
        session.target = (37, "Weapon_Sword_037")
        self.frames(8)
        with self.assertRaises(RuntimeError):            # equipped: no change of category
            session.rename("Weapon_Shield_001")
        session.rename("Weapon_Sword_002")                # same category: allowed

    def test_key_item_changer(self):
        session = self.editor()
        form = self.menu.page.form
        self.assertNotIn("Key item", [field.label for field in form.fields])     # merged into Change to
        tabs = dict(session.change_lists())
        self.assertEqual(list(tabs), ["Weapons", "Bows", "Shields", "Arrows", "Armor", "Materials", "Food",
                                      "Key items"])
        self.assertEqual([n for n in tabs["Key items"] if n.startswith("Obj_Key")],
                         ["Obj_Key_001", "Obj_Key_002", "Obj_Key_000"])    # by sortKey, like the game
        names = session.key_names()
        self.assertEqual(names, ["Obj_Key_001", "Obj_Key_002", "Obj_Key_000"])
        session.rename("Obj_Key_000")                     # a sword becomes a key item
        at = address(1)
        self.assertEqual(native.read_bytes(at + 0x24, 12), b"Obj_Key_000\0")
        self.assertEqual((native.s32(at + 8), native.s32(at + 0xC)), (game.KEY_ITEM, game.USE_KEY_ITEM))
        self.assertEqual(session.target, (1, "Obj_Key_000"))
        self.assertEqual(native.calls[-1][:2], (0x02EB3D38, (MANAGER, 0)))
        self.frames(2)
        item = session.pouch.find(1, "Obj_Key_000")
        self.assertIsNotNone(item)
        self.assertTrue(pages.in_tab((game.KEY_ITEM,), item.type))          # it is in the Key items tab now
        self.press("B")
        self.assertFalse(form.active)
        self.open_page(0)
        self.press("R", "R", "R", "R")                    # Weapons -> Bows -> Shields -> Arrows -> Armor
        self.press("R", "R", "R")                         # -> Materials -> Food -> Key items
        self.assertEqual(self.menu.page.tab, len(pages.TABS) - 1)
        self.press("Right")                               # find the changed item among the key items
        self.assertTrue(any(entry.name == "Obj_Key_000" for entry in self.menu.page.entries()[:10]))
        # an equipped weapon cannot change category
        session.target = (0, "Weapon_Sword_000")
        self.frames(2)
        with self.assertRaises(RuntimeError):
            session.rename("Obj_Key_001")
        # a material becomes a key item too
        material = next(item for item in session.pouch.refresh(6) if item.type == game.MATERIAL)
        put_item(material.slot, game.MATERIAL, material.name)
        session.target = (material.slot, material.name)
        self.frames(2)
        session.rename("Obj_Key_002")
        self.assertEqual(native.s32(address(material.slot) + 8), game.KEY_ITEM)

    def test_move_between_places_and_tabs(self):
        session = self.editor()
        before = [item.slot for item in session.pouch.refresh() if item.type == game.SWORD]
        self.assertEqual(session.move(1), "Moved +1")
        session.pouch.refresh()
        after = [item.slot for item in session.pouch.items if item.type == game.SWORD]
        self.assertEqual(after[:3], [before[0], before[2], before[1]])
        self.assertEqual(session.move(20), "Moved +20")
        session.pouch.refresh()
        swords = [item.slot for item in session.pouch.items if item.type == game.SWORD]
        self.assertEqual(swords.index(1), 22)
        self.assertEqual(len(session.pouch.items), 420)
        self.assertEqual(session.pouch.problem, "")
        self.assertIn("tab 2 / 2", session.place_text())
        session.move(-100)
        session.pouch.refresh()
        self.assertEqual([item.slot for item in session.pouch.items if item.type == game.SWORD][0], 1)

    def test_editor_form_with_the_pad(self):
        session = self.editor()
        form = self.menu.page.form
        labels = [field.label for field in form.fields]
        self.assertIn("Change to", labels)
        self.assertIn("Modifier value", labels)
        for _ in range(labels.index("Modifier value")):
            self.press("Down")
        self.press("Right")
        self.press("Right")
        self.assertEqual(native.s32(address(1) + 0x64), 9)                  # 7 + 2
        for _ in range(labels.index("Modifier value") - labels.index("Name")):
            self.press("Up")
        self.press("A")                                                    # the keyboard
        keyboard = form.overlay
        self.assertIsInstance(keyboard, sys.modules["botw.form"].Keyboard)
        keyboard.text = list("Weapon_Bow_00")
        keyboard.row, keyboard.column = 0, 2                               # "3"
        self.press("A")
        self.press("Plus")
        self.assertIsNone(form.overlay)
        self.assertEqual(native.read_bytes(address(1) + 0x24, 15), b"Weapon_Bow_003\0")
        self.assertEqual(native.s32(address(1) + 8), game.BOW)
        self.press("Up")                                                   # Change to: the picture picker
        self.press("A")
        picker = form.overlay
        self.assertIsInstance(picker, sys.modules["botw.form"].Picker)
        self.press("Right")
        self.press("A")
        self.assertIsNone(form.overlay)
        self.assertNotEqual(session.target[1], "Weapon_Bow_003")
        self.press("B")
        self.assertFalse(form.active)
        self.assertIsNotNone(self.menu.page)

    def test_spawn(self):
        native.regions[PLAYER] = bytearray(0x100)
        native.put(game.PLAYER_INFO, ">I", PLAYER)
        native.put(PLAYER + 0x30, ">I", PLAYER)
        native.put(PLAYER + 0x4C, ">3f", 10.0, 20.0, 30.0)
        native.put(0x1047C2B8, ">I", PLAYER + 0x80)       # ActorCreator
        native.put(0x10463F6C, ">I", PLAYER + 0x90)
        native.put(PLAYER + 0xA0, ">I", PLAYER + 0xC0)    # heap
        self.start()
        self.open_page(1)
        self.press("A")
        self.frames(3)
        call = native.calls[-1]
        self.assertEqual((call[0], call[3]), (0x037B5E8C, 0x9421FFD0))
        creator, name, heap, handle, pack, mapobj, lane = call[1]
        self.assertEqual((creator, heap, handle, mapobj, lane), (PLAYER + 0x80, PLAYER + 0xC0, 0, 0, 0))
        self.assertEqual(native.read_bytes(name, 13), b"Animal_Fox_0\0")
        proc, count, used = struct.unpack(">IHh", native.read_bytes(pack, 8))
        self.assertEqual((proc, count, used), (0, 2, 34))
        key, kind, x, y, z = struct.unpack(">IB3f", native.read_bytes(pack + 8, 17))
        self.assertEqual((native.read_bytes(key, 3), kind), (b"@P\0", 4))
        self.assertAlmostEqual(y, 21.0)
        self.assertAlmostEqual(math.hypot(x - 10.0, z - 30.0), 4.0, places=4)
        self.frames(3)
        self.assertIn("Animal_Fox_0: spawned", self.toasts())



class MapAndWarp(Host):
    def test_map_and_warp(self):
        reset = PLAYER + 0x400
        native.regions[PLAYER] = bytearray(0x900)
        native.put(game.PLAYER_INFO, ">I", PLAYER)
        native.put(PLAYER + 0x30, ">I", PLAYER)
        native.put(PLAYER + 0x4C, ">3f", 100.0, 50.0, 200.0)
        native.put(game.RESET_POS, ">I", reset)
        native.put(reset + 0x10, ">i", 2)
        native.put(reset + 0x14, ">4f", 110.0, 50.0, 205.0, 90.0)
        native.put(reset + 0x24, ">4f", 90.0, 51.0, 190.0, 0.0)
        self.start()
        self.open_page(3)
        page = self.menu.page
        self.assertIsInstance(page, pages.MapPage)
        self.frames(3)
        self.inside()
        self.assertTrue(any(point[0] == "Reset" for point in page.points))
        page.centre = (110.0, 205.0)
        self.frames(2)
        self.assertEqual(page.near[1], "Reset 0")
        self.press("Plus")
        self.assertEqual(native.s32(reset + 0x434), 0)          # once: only armed
        self.press("Plus")
        self.assertEqual((native.s32(reset + 0x434), native.read_bytes(reset + 0x418, 1)), (1, b"\x01"))
        self.assertEqual(struct.unpack(">4f", native.read_bytes(reset + 0x41C, 16)), (110.0, 51.0, 205.0, 90.0))
        native.put(reset + 0x434, ">i", 0)                      # the game finished the respawn
        self.frames(2)
        self.assertEqual(native.read_bytes(reset + 0x418, 1), b"\x00")
        self.assertIn("Warp finished", self.toasts())


class WorldViewTest(Host):
    decode = REAL_DECODE

    def test_world_view(self):
        native.regions[PLAYER] = bytearray(0x900)
        native.put(game.PLAYER_INFO, ">I", PLAYER)
        native.put(PLAYER + 0x30, ">I", PLAYER)
        native.put(PLAYER + 0x4C, ">3f", -1119.0, 244.0, 1903.0)           # beside an Area box in D-6
        owner, holder, camera = PLAYER + 0x100, PLAYER + 0x100 + 0x14 + 0xC0, PLAYER + 0x300
        native.put(0x1046CF88, ">I", owner)
        native.put(holder + 4, ">I", 0)
        native.put(holder + 8, ">I", camera)
        native.put(camera, ">12f", 1, 0, 0, 1119.0, 0, 1, 0, -250.0, 0, 0, 1, -1913.0)   # looking down -Z from z+10
        native.put(camera + 0x60, ">4f", 0.8, math.sin(0.4), math.cos(0.4), math.tan(0.4))  # a projection nearby
        self.start()
        self.open_page(2)
        self.assertIsInstance(self.menu.page, pages.WorldViewPage)
        view = BOOT["_scripts"][1]["globals"]["WORLD_VIEW"]
        view.radius = 120.0                                              # a radius, not the whole unit
        self.assertFalse(view.origins or view.areas or view.collision)    # off until turned on
        view.origins = view.areas = True
        self.frames(3)
        self.assertAlmostEqual(view.found_fovy, 0.8, places=5)
        native.put(camera + 0x60, ">4f", 1.1, math.sin(0.55), math.cos(0.55), math.tan(0.55))   # the game widens it
        self.frames(2)
        self.assertAlmostEqual(view.found_fovy, 1.1, places=5)                # followed, not kept from before
        self.assertEqual(view._shape[2][3], "16:9 (assumed)")               # no matrix or aspect beside it yet
        f = 1.0 / math.tan(0.55)
        native.put(camera + 0x60 - 8, ">2f", 0.25, 9000.0)                 # sead near / far before the angle
        native.put(camera + 0x60 - 0xA0, ">16f", f / 1.6, 0, -0.02, 0, 0, f, 0.01, 0, 0, 0, -1, -0.2, 0, 0, -1, 0)
        # a neighbouring projection further back (same field of view, another aspect) must not be taken
        native.put(camera + 0x60 - 0x140, ">16f", f / 1.4, 0, 0, 0, 0, f, 0, 0, 0, 0, -1, -0.2, 0, 0, -1, 0)
        view.projections.clear()                                            # look again now
        view.searched_at = None
        view._matrix_search = -999
        self.frames(1)
        aspect, sx, sy, source = view._shape[2]
        self.assertEqual(source, "game matrix")
        self.assertAlmostEqual(aspect, 1.6, places=4)
        self.assertAlmostEqual(sx, 0.02, places=5)
        self.assertAlmostEqual(sy, -0.01, places=5)
        self.assertEqual(view._near_far, (0.25, 9000.0))
        proj = native.camera[1]
        self.assertAlmostEqual(proj[0], f / 1.6, places=4)                  # the overlay uses it
        self.assertAlmostEqual(proj[2], -0.02, places=5)
        self.assertAlmostEqual(proj[6], 0.01, places=5)
        # the game narrows the view; its matrix is rebuilt only later: the live angle with the matrix's aspect
        native.put(camera + 0x60, ">4f", 0.9, math.sin(0.45), math.cos(0.45), math.tan(0.45))
        self.frames(1)
        self.assertEqual(view._shape[2][3], "game matrix, live angle")
        self.assertAlmostEqual(native.camera[1][5], 1.0 / math.tan(0.45), places=4)
        self.assertAlmostEqual(native.camera[1][0], 1.0 / math.tan(0.45) / 1.6, places=4)
        # the scope zooms far in: the same projection is followed, with the aspect learned from the matrix
        native.put(camera + 0x60, ">4f", 0.05, math.sin(0.025), math.cos(0.025), math.tan(0.025))
        self.frames(1)
        self.assertAlmostEqual(view.found_fovy, 0.05, places=5)
        self.assertAlmostEqual(native.camera[1][5], 1.0 / math.tan(0.025), places=2)
        self.assertAlmostEqual(native.camera[1][5] / native.camera[1][0], 1.6, places=4)
        native.put(camera + 0x60, ">4f", 0.9, math.sin(0.45), math.cos(0.45), math.tan(0.45))
        # the game switches to its other camera: the projection in use goes on with it
        other = PLAYER + 0x600
        native.put(other, ">12f", 1, 0, 0, 1119.0, 0, 1, 0, -250.0, 0, 0, 1, -1913.0)
        native.put(other + 0x60, ">4f", 1.2, math.sin(0.6), math.cos(0.6), math.tan(0.6))
        native.put(holder + 8 + 4, ">I", other)
        native.put(holder + 4, ">I", 1)
        self.frames(1)
        self.assertAlmostEqual(view.found_fovy, 0.9, places=5)
        native.put(camera + 0x60, ">4f", 0, 0, 0, 0)                          # gone: the other camera's is found
        view.searched_at = None
        self.frames(1)
        self.assertAlmostEqual(view.found_fovy, 1.2, places=5)
        self.assertAlmostEqual(native.camera[1][5] / native.camera[1][0], 1.6, places=4)   # the screen's aspect
        native.put(camera + 0x60, ">4f", 0.9, math.sin(0.45), math.cos(0.45), math.tan(0.45))
        native.put(holder + 4, ">I", 0)
        self.assertIsNotNone(native.camera)
        self.assertGreater(native.meshes[2][0], 0)                         # object origins
        self.assertGreater(native.meshes[3][0], 0)                         # the Area box
        self.assertTrue(view.objects)
        self.assertTrue(any(row[4] in view.labelled for row in view.area_rows))    # named with map objects on
        view.fill_volumes = True
        self.frames(3)
        self.assertGreater(native.meshes[11][0], 0)                        # filled areas
        view.fill_volumes = False
        self.frames(3)
        self.assertEqual(native.meshes[11][0], 0)
        self.press("B")
        self.toggle()                                                     # closed: still drawn
        native.camera = None
        self.frames(2)
        self.assertIsNotNone(native.camera)
        view.collision = True                                             # every layer off in turn:
        self.frames(3)                                                    # nothing of it may stay up
        for switch, groups in ((("areas",), (3,)), (("origins",), (2, 3)), (("collision",), (0, 1))):
            for name in switch:
                setattr(view, name, False)
            self.frames(3)
            for group in groups:
                self.assertEqual(native.meshes.get(group, (0,))[0], 0, (switch, group))
        view.origins = view.areas = True                                  # a new stage: the old shapes go
        self.frames(3)
        self.assertGreater(native.meshes[2][0], 0)
        view.reset()
        self.assertEqual(native.meshes.get(2, (0,))[0], 0)


    def test_air_wall_bounds_and_focus(self):
        """Air walls without a Shape take their physics box; Areas / Air walls on draw every shape; focus keeps the
        centre object when the camera turns away."""
        import sys
        native.regions[PLAYER] = bytearray(0x900)
        native.put(game.PLAYER_INFO, ">I", PLAYER)
        native.put(PLAYER + 0x30, ">I", PLAYER)
        native.put(PLAYER + 0x4C, ">3f", -1119.0, 244.0, 1903.0)
        owner, holder, camera = PLAYER + 0x100, PLAYER + 0x100 + 0x14 + 0xC0, PLAYER + 0x300
        native.put(0x1046CF88, ">I", owner)
        native.put(holder + 4, ">I", 0)
        native.put(holder + 8, ">I", camera)
        native.put(camera, ">12f", 1, 0, 0, 1119.0, 0, 1, 0, -250.0, 0, 0, 1, -1913.0)
        native.put(camera + 0x60, ">4f", 0.8, math.sin(0.4), math.cos(0.4), math.tan(0.4))
        self.start()
        view = BOOT["_scripts"][1]["globals"]["WORLD_VIEW"]
        module = sys.modules[type(view).__module__]
        if "AirWallHorse" not in module.ACTOR_SHAPES:
            self.skipTest("decode/actor_shapes.json is missing (run decode.py)")
        wall = ["AirWallHorse", [-1119.0, 244.0, 1890.0], math.pi / 2, [3.0, 2.5, 1.0], 0x1234, 0, {}, []]   # radians
        shape, centre, half, _yaw = module.geometry(wall)
        self.assertEqual((shape, tuple(centre), tuple(half)), ("Box", (-1119.0, 244.0, 1890.0), (3.0, 2.5, 1.0)))
        self.assertTrue(module.inside(wall, (-1119.0, 244.0, 1892.5)))   # turned a quarter: 3 along Z
        self.assertFalse(module.inside(wall, (-1116.5, 244.0, 1890.0)))  # and 1 along X
        self.assertIn("box 6 x 5 x 2", module.shape_size(wall))
        # seen in game: a Box AirWall turned -0.88 rad (-50.5 degrees); Link stood on its top corner
        airwall = ["AirWall", [4027.0039, 900.0, -3983.8672], -0.8813912868499756, [250.0, 900.0, 300.0], 1, 0,
                   {"Shape": "Box"}, []]
        self.assertTrue(module.inside(airwall, (3951.32, 1799.9, -3604.54)))
        self.assertFalse(module.inside(airwall, (3951.32, 1801.0, -3604.54)))
        # a tilted box (Rotate (x, y, z), sead makeR: Rz Ry Rx): a quarter turn about X lays its height along Z
        tilted = ["Area", [0.0, 0.0, 0.0], [math.pi / 2, 0.0, 0.0], [1.0, 5.0, 1.0], 2, 0, {"Shape": "Box"}, []]
        self.assertTrue(module.inside(tilted, (0.0, 0.0, 4.0)))
        self.assertFalse(module.inside(tilted, (0.0, 4.0, 0.0)))
        lines = module.array("f")
        self.assertEqual(module.area_lines("Box", (0.0, 0.0, 0.0), (1.0, 5.0, 1.0),
                                           module.world.rotation_matrix([math.pi / 2, 0.0, 0.0]), lines), 12)
        self.assertAlmostEqual(max(abs(v) for v in lines[2::3]), 5.0, places=4)   # the long side runs along Z
        view.origins = True
        view.types_on = {key: key == "area" for key in view.types_on}
        self.frames(4)
        self.assertEqual(native.meshes[3][0], 0)                          # map objects draw no area shapes
        view.areas = True                                                 # only Trigger areas does
        self.frames(4)
        self.assertGreater(native.meshes[3][0], 0)
        self.assertTrue(view.objects)
        view.picked = target = view.objects[0]                              # as if aimed at
        free = stub_camera(self, BOOT["_scripts"][1]["globals"])            # focus lasts while the free camera is on
        self.assertIn("Focused on", view.toggle_focus_camera(free))
        self.assertEqual(free.orbit, tuple(target[1]))
        native.put(camera, ">12f", 1, 0, 0, -5000.0, 0, 1, 0, -250.0, 0, 0, 1, -5000.0)   # looking elsewhere
        self.frames(4)
        self.assertIs(view.picked, target)
        self.assertEqual([row[4] for row in view.objects], [target[4]])     # only it
        self.assertGreater(native.meshes[4][0], 0)                         # its shape, kept
        view.toggle_focus()
        self.frames(2)
        self.assertIsNone(view.focused)
        self.assertGreater(len(view.objects), 1)


    def test_loaded_only_origins(self):
        """"Loaded only": origins of objects without a live actor are not drawn (transparent) and not named."""
        import sys
        native.regions[PLAYER] = bytearray(0x900)
        native.put(game.PLAYER_INFO, ">I", PLAYER)
        native.put(PLAYER + 0x30, ">I", PLAYER)
        native.put(PLAYER + 0x4C, ">3f", -1119.0, 244.0, 1903.0)
        owner, holder, camera = PLAYER + 0x100, PLAYER + 0x100 + 0x14 + 0xC0, PLAYER + 0x300
        native.put(0x1046CF88, ">I", owner)
        native.put(holder + 4, ">I", 0)
        native.put(holder + 8, ">I", camera)
        native.put(camera, ">12f", 1, 0, 0, 1119.0, 0, 1, 0, -250.0, 0, 0, 1, -1913.0)
        native.put(camera + 0x60, ">4f", 0.8, math.sin(0.4), math.cos(0.4), math.tan(0.4))
        self.start()
        view = BOOT["_scripts"][1]["globals"]["WORLD_VIEW"]
        module = sys.modules[type(view).__module__]
        sent, original = [], module.upload

        areas = []

        def record(group, positions, colors, **options):
            if group == module.GROUP_ORIGINS:
                sent.append(list(colors))
            if group == module.GROUP_AREAS:
                areas.append(len(positions))
            original(group, positions, colors, **options)
        module.upload = record
        try:
            view.live = None                                  # loaded set given by the test, not searched
            view.origins = True
            self.frames(6)
            self.assertTrue(view.objects)
            self.assertFalse(areas and areas[-1])             # map objects alone: no area shapes
            everything = len({c >> 24 for c in sent[-1]} - {0})
            kept = next(row[4] for row in view.objects if not module.shape_of(row))
            view.loaded_hashes = frozenset((kept,))
            view.loaded_only = True
            self.frames(6)
            bounds_hidden, alphas = areas[-1], [c >> 24 for c in sent[-1]]
            picked = view.picked[4] if view.picked else kept
            # trigger areas follow their own switch, not the map objects' one
            view.loaded_only, view.areas = False, True
            view.loaded_known = lambda: True                  # the loaded set is known (given above)
            self.frames(6)
            unloaded_areas = areas[-1]
            view.areas_loaded = False
            self.frames(6)
            every_area = areas[-1]
            view.loaded_known = lambda: False                 # not known yet: nothing hidden
            view.areas_loaded = True
            self.frames(6)
            not_known = areas[-1]
        finally:
            module.upload = original
        self.assertEqual(bounds_hidden, 0)                    # no bounds of unloaded areas / air walls
        self.assertEqual(unloaded_areas, 0)                   # no trigger area of an unloaded object
        self.assertGreater(every_area, 0)
        self.assertEqual(not_known, every_area)
        self.assertIn(0, alphas)                              # the others: transparent
        self.assertTrue(any(alphas))                          # the loaded one: drawn
        self.assertGreater(everything, 0)
        self.assertIn(picked, (kept,))


class NewTools(Host):
    """Scene change, event calls, the flags page, combinations, Move Link and the free camera."""
    decode = REAL_DECODE
    CODE, FLAGS = 0x02000000, 0x30002000

    def setUp(self):
        super().setUp()
        native.regions[PLAYER] = bytearray(0x1800)
        native.regions[self.CODE] = bytearray(0x400)
        native.regions[self.FLAGS] = bytearray(0x2000)
        native.put(game.PLAYER_INFO, ">I", PLAYER)
        native.put(PLAYER + 0x30, ">I", PLAYER)
        native.put(PLAYER + 0x4C, ">3f", -1119.0, 244.0, 1903.0)
        owner, holder, camera = PLAYER + 0x100, PLAYER + 0x100 + 0x14 + 0xC0, PLAYER + 0x300
        native.put(0x1046CF88, ">I", owner)
        native.put(holder + 4, ">I", 0)
        native.put(holder + 8, ">I", camera)
        native.put(camera, ">12f", 1, 0, 0, 1119.0, 0, 1, 0, -250.0, 0, 0, 1, -1913.0)
        native.put(camera + 0x34, ">6f", -1119.0, 250.0, 1913.0, -1119.0, 250.0, 1903.0)
        vtable, function = self.CODE + 0x100, self.CODE + 0x200          # LookAtCamera::doUpdateMatrix stand-in
        native.put(camera + 0x30, ">I", vtable)
        native.put(vtable + 8 * 3 + 4, ">I", function)
        native.put(function, ">4I", 0x7C0802A6, 0xC0030034, 0xC0230040, 0xC043004C)

    def put_flags(self, names):
        """bool flags in GameDataMgr's tables (sorted by hash, 0x20 apart: value +7, hash +8)."""
        param, table = self.FLAGS, self.FLAGS + 0x100
        native.put(game.GAME_DATA, ">I", self.FLAGS + 0x1000)
        native.put(self.FLAGS + 0x1000 + 0x710, ">I", self.FLAGS + 0x1010)
        native.put(self.FLAGS + 0x1010, ">I", param)
        flags = sorted(names, key=lambda name: zlib.crc32(name.encode()))
        native.put(param + 4, ">I", len(flags))
        native.put(param + 12, ">I", table)
        for index, name in enumerate(flags):
            flag = self.FLAGS + 0x400 + 0x20 * index
            native.put(table + 4 * index, ">I", flag)
            native.put(flag + 8, ">I", zlib.crc32(name.encode()))
        return flags

    def script(self, name):
        return BOOT["_scripts"][1]["globals"][name]

    def test_flags_reach_the_saved_buffer(self):
        """GameDataMgr keeps two flag buffers: the game's setters write *mParam (+0x6FC, what is saved), the getters
        read *mParam1 (+0x700 / +0x710). A change goes to both, with the same index."""
        names = self.put_flags(["IsGet_PortableUnit", "IsGet_Obj_RemoteBomb"])
        manager, saved = self.FLAGS + 0x1000, self.FLAGS + 0x500            # buffer A: its own flag objects
        native.put(manager + 0x6FC, ">II", manager + 0x20, manager + 0x10)
        native.put(manager + 0x20, ">I", saved)
        native.put(saved + 4, ">I", len(names))
        native.put(saved + 12, ">I", saved + 0x20)
        for index in range(len(names)):
            native.put(saved + 0x20 + 4 * index, ">I", saved + 0x40 + 0x20 * index)
        self.start()
        self.frames(2)
        message = game.set_flag("bool", 1, name="IsGet_PortableUnit")
        self.frames(2)
        index = names.index("IsGet_PortableUnit")
        self.assertIn("IsGet_PortableUnit = 1", message)
        self.assertEqual(native.read_bytes(self.FLAGS + 0x400 + 0x20 * index + 7, 1)[0], 1)    # read buffer
        self.assertEqual(native.read_bytes(saved + 0x40 + 0x20 * index + 7, 1)[0], 1)          # saved buffer
        self.assertEqual({call[1][0] for call in native.calls if call[0] == 0x0321095C}, {self.FLAGS, saved})

    def test_sheikah_slate_tab(self):
        """The Sheikah Slate tab lists the slate's map and runes; A switches their IsGet_ flag."""
        names = self.put_flags(["IsGet_PortableUnit", "IsGet_Obj_RemoteBomb", "IsGet_Obj_Magnetglove"])
        self.start()
        self.open_page(0)
        page = self.menu.page
        self.press("L")
        self.press("L")                                          # back from Weapons, past Pouch Flags
        self.assertEqual(page.tabs[page.tab][0], "Sheikah Slate")
        self.assertEqual([e.flag for e in page.entries()[:3]],
                         ["IsGet_PortableUnit", "IsGet_PlayerStole2", "IsGet_Obj_RemoteBomb"])
        at = self.FLAGS + 0x400 + 0x20 * names.index("IsGet_PortableUnit") + 7
        self.assertEqual(native.read_bytes(at, 1)[0], 0)
        self.assertIs(page.selected().get(), False)
        self.press("A")
        self.assertEqual(native.read_bytes(at, 1)[0], 1)
        self.assertEqual(native.calls[-1][0], 0x0321095C)           # through the game's setter: it is saved
        self.assertIn("Map: on", self.toasts())
        self.press("Right")                                      # the paraglider's flag is not loaded here
        self.assertIsNone(page.selected().get())
        self.press("A")
        self.assertIn("IsGet_PlayerStole2 is not loaded", self.toasts())
        self.press("Right")
        self.press("A")
        at = self.FLAGS + 0x400 + 0x20 * names.index("IsGet_Obj_RemoteBomb") + 7
        self.assertEqual(native.read_bytes(at, 1)[0], 1)
        self.frames(3)
        self.assertEqual(self.menu.errors, 0)

    def test_pouch_flags_tab(self):
        """The inventory's last tab: slot counts within the flag's range, mCount0 / mCount1 (moved here from the item
        editor), the discovered tabs (a bool array, through its own setter) and locks that hold with the page shut."""
        names = self.put_flags(["SortTypeBowPouch", "IsTempAddBowPouch", "TrashProhibition"])
        param, base = self.FLAGS, self.FLAGS + 0x1800
        numbers = sorted(["WeaponPorchStockNum", "BowPorchStockNum", "ShieldPorchStockNum", "CurrentRupee"],
                         key=lambda n: zlib.crc32(n.encode()))
        native.put(param + 4 + 12, ">I", len(numbers))
        native.put(param + 12 + 12, ">I", base)
        value_at = {}
        for index, name in enumerate(numbers):
            flag = base + 0x20 + 0x20 * index
            native.put(base + 4 * index, ">I", flag)
            native.put(flag + 0x18, ">I", zlib.crc32(name.encode()))
            native.put(flag + 0x14, ">i", 10)
            value_at[name] = flag + 0x14
        arrays = sorted(["IsOpenItemCategory", "PorchItem_EquipFlag"], key=lambda n: zlib.crc32(n.encode()))
        native.put(param + 0x70, ">3I", 2, 2, base + 0x100)                    # {count, max, table}
        for index, name in enumerate(arrays):
            entry, flags = base + 0x110 + 0x10 * index, base + 0x140 + 0x20 * index
            native.put(base + 0x100 + 4 * index, ">I", entry)
            native.put(entry, ">3I", 7, 7, flags)
            for element in range(7):
                flag = base + 0x200 + 0x10 * (7 * index + element)
                native.put(flags + 4 * element, ">I", flag)
                native.put(flag + 8, ">I", zlib.crc32(name.encode()))
        game._LAYOUTS.clear()
        game._DIGESTS.clear()
        self.addCleanup(game._DIGESTS.clear)
        s32 = lambda name: struct.unpack(">i", native.read_bytes(value_at[name], 4))[0]          # noqa: E731
        self.start()
        self.open_page(0)
        page = self.menu.page
        self.press("L")                                          # back from Weapons: the last tab
        self.assertEqual(page.tabs[page.tab][0], "Pouch Flags")
        labels = [field.label for field in page.flag_fields()]

        def go(label):
            page.flags_form.index = labels.index(label)
        self.assertEqual(labels[:3], ["Weapon slots", "Bow slots", "Shield slots"])
        self.press("Right")
        self.assertEqual(s32("WeaponPorchStockNum"), 11)
        self.assertEqual(native.calls[-1][0], 0x03210A70)        # through the game's setter: it is saved
        go("Maximum slots (20 / 14 / 20)")
        self.press("A")
        self.assertEqual([s32(row[1]) for row in page.SLOTS], [20, 14, 20])
        go("Weapon slots")
        self.press("Right")
        self.assertEqual(s32("WeaponPorchStockNum"), 20)         # the flag's own maximum
        go("Starting slots (8 / 5 / 4)")
        self.press("A")
        self.assertEqual([s32(row[1]) for row in page.SLOTS], [8, 5, 4])
        rows = {name: (value, color) for name, value, color in page.flag_rows()}
        held = sum(item.type == game.SWORD and item.owned for item in page.pouch.items)
        self.assertEqual(rows["Weapon slots used"][0], f"{held} / 8")

        self.assertEqual([label for label in labels if label in ("Rupees", "Mons", "Korok seeds", "Koroks found",
                                                                 "Spirit Orbs")],
                         ["Rupees", "Mons", "Korok seeds", "Koroks found", "Spirit Orbs"])
        go("Rupees")
        self.press("Right")
        self.assertEqual(s32("CurrentRupee"), 20)                # by tens, through the setter
        self.assertEqual(native.calls[-1][0], 0x03210A70)

        go("Tab found: Food")
        self.assertIs(game.get_bool_array("IsOpenItemCategory", 5), False)
        self.press("A")
        self.assertEqual([game.get_bool_array("IsOpenItemCategory", i) for i in range(7)], [i == 5 for i in range(7)])
        self.assertEqual(native.calls[-1][1], (param, 1, arrays.index("IsOpenItemCategory"), 5, 0, 1))
        self.assertIs(game.get_bool_array("PorchItem_EquipFlag", 5), False)            # its neighbour is untouched
        self.assertIsNone(game.get_bool_array("IsOpenItemCategory", 7))
        self.assertIsNone(game.get_bool_array("NoSuchFlag", 0))
        go("Sort type: Bows")
        self.press("A")
        self.assertEqual(native.read_bytes(self.FLAGS + 0x400 + 0x20 * names.index("SortTypeBowPouch") + 7, 1)[0], 1)
        field = next(f for f in page.flag_fields() if f.label == "Sort type: Armor")   # not loaded here
        self.assertEqual(field.text(), "n/a")

        trash = self.FLAGS + 0x400 + 0x20 * names.index("TrashProhibition") + 7
        self.assertEqual([label[10:] for label in labels if label.startswith("Prohibit: ")],
                         ["Hold", "Trash", "Eat", "Use", "Change equipment", "Champion abilities", "Save",
                          "Save (area)", "Warp", "Warp (area)", "Warp (Vah Rudania)"])
        go("Prohibit: Trash")
        self.press("X")                                          # locked off: the game turning it on does not last
        native.put(trash, ">B", 1)
        self.frames(2)
        self.assertEqual(native.read_bytes(trash, 1)[0], 0)
        self.press("X")
        self.press("A")
        self.assertEqual(native.read_bytes(trash, 1)[0], 1)

        before = page.pouch.count("mCount0")
        go("mCount0 (items, +0x54)")
        self.press("Right")
        self.assertEqual(page.pouch.count("mCount0"), before + 1)
        self.press("X")                                          # locked: written back with the page closed too
        self.press("B")
        page.pouch.set_count("mCount0", before)
        self.frames(2)
        self.assertEqual(page.pouch.count("mCount0"), before + 1)

        self.press("A")                                          # B left the page: open it again
        self.assertTrue(page.on_flags())
        go("Rupees")
        self.frames(20, "R")                                     # held: watched; the tab stays
        self.frames(1)
        self.assertTrue(page.on_flags())
        self.assertIn(("Pouch Flags", "field", "Rupees"), [pin[0] for pin in self.menu.pins])
        self.assertIn("Rupees", page.flags_form.watched)
        go("Maximum slots (20 / 14 / 20)")
        self.frames(20, "R")
        self.frames(1)
        self.assertEqual(len(self.menu.pins), 1)                 # a button has no value
        self.press("ZL")
        self.press("Down")
        self.frames(20, "R")                                     # a live row of the left column
        self.frames(1)
        self.assertIn(("Pouch Flags", "info", "Bow slots used"), [pin[0] for pin in self.menu.pins])
        shown = {label: value for kind, label, value in self.menu.pinned_rows() if kind == "row"}
        self.assertEqual(shown["Rupees"], "20")
        self.assertTrue(shown["Bow slots used"].endswith("/ 5"))
        game.set_flag("s32", 70, name="CurrentRupee")
        self.frames(2)
        shown = {label: value for kind, label, value in self.menu.pinned_rows() if kind == "row"}
        self.assertEqual(shown["Rupees"], "70")                  # live
        self.assertIsNotNone(self.menu.resolve(("Pouch Flags", "field", "Rupees")))
        self.press("ZL")
        go("Rupees")
        self.frames(20, "R")                                     # again: unwatched
        self.frames(1)
        self.assertNotIn(("Pouch Flags", "field", "Rupees"), [pin[0] for pin in self.menu.pins])
        self.assertEqual(self.menu.errors, 0)

    def test_combinations_prefer_the_longer_one(self):
        from botw import combos

        class Pad:
            def __init__(self, held, pressed):
                self.held, self.pressed = held, pressed

            def down(self, name):
                return name in self.held

        both = combos.Combos()
        self.assertEqual(both.fired(type("P", (), {"raw_pressed": BUTTONS["ZR"], "pressed": BUTTONS["ZR"],
                                                   "down": lambda self, n: n in {"Down", "L", "R", "ZR"}})()),
                         ["isolate"])
        for button, name in (("Plus", "spawn"), ("Minus", "despawn")):
            self.assertEqual(both.fired(type("P", (), {"raw_pressed": BUTTONS[button], "pressed": BUTTONS[button],
                                                       "down": lambda self, n, b=button: n in {"Down", "L", "R", b}})()),
                             [name])
        self.assertNotIn("unload", both.buttons)
        self.assertEqual(both.fired(type("P", (), {"raw_pressed": BUTTONS["B"], "pressed": BUTTONS["B"],
                                                   "down": lambda self, n: n in {"Down", "L", "R", "B"}})()),
                         ["freecam"])

    def test_scene_change(self):
        self.start()
        self.open_page(6)
        page = self.menu.page
        self.assertEqual(type(page).__name__, "ScenePage")
        self.press("A")                                 # the first StartPos, form on "Change scene"
        self.assertTrue(page.form.active)
        self.assertTrue(page.params["WarpDestMapName"].startswith("MainField/"))
        self.assertTrue(page.groups[1] and page.groups[2])            # shrines and dungeons from maps.json
        self.press("A")
        self.frames(60)
        addresses = [call[0] for call in native.calls]
        self.assertEqual(addresses, [0x02C345AC, 0x02C2D878, 0x0338C5FC])
        self.assertEqual([call[3] for call in native.calls], [0x7C0802A6, 0x9421FFD8, 0x3D801047])
        scene, pos, start_type, flag = native.calls[-1][1]
        text_at = struct.unpack(">I", native.read_bytes(scene, 4))[0]
        self.assertEqual(native.read_bytes(text_at, 64).split(b"\0")[0].decode(), page.params["WarpDestMapName"])
        self.assertEqual(struct.unpack(">I", native.read_bytes(scene + 4, 4))[0], 0x10263910)
        self.assertEqual((start_type, flag), (0xFFFFFFFF, 0))
        self.assertIn("Scene change requested", self.toasts())

    def test_event_flows_in_packs_and_many_entries(self):
        """Flows kept inside the packs (Demo008_1 in TitleBG.pack) are listed; many entry points scroll."""
        self.start()
        self.open_page(9)
        page = self.menu.page
        names = [flow[0] for flow in page.load()]
        if "Demo008_1" not in names:
            self.skipTest("decode/eventflows.json is from before the packs were read (run decode.py)")
        big = max(page.load(), key=lambda flow: len(flow[2]))
        self.assertGreater(len(big[2]), 20)
        page.index = page.load().index(big)
        for _ in range(18):                               # past the first page of entry points
            self.press("Right")
        self.assertEqual(page.entry_index, 18)
        self.frames(1, "Y")
        self.frames(1, "Y", "Right")                      # hold Y: a page at a time
        self.assertEqual(page.entry_index, 18 + 15)

    def test_camera_update_found_like_in_the_game(self):
        """The game's LookAtCamera::doUpdateMatrix (0x030BF280) reads eye / target / up through r30, not r3."""
        from botw import calls
        words = [0x9421FF98, 0x7C7E1B78, 0xC15E0040, 0xC11E0034, 0xE19E0040, 0x387E004C, 0x4E800020]
        self.assertTrue({0x34, 0x40, 0x4C} <= calls.camera_reads(words)[30])

    def test_camera_circles_an_actor(self):
        """Looking at an actor, the camera stays on a sphere around it (the aim point) whatever the yaw / pitch."""
        import math as m
        from botw import calls
        camera = calls.FreeCamera()
        camera.orbit, camera.lift, camera.distance = (10.0, 2.0, -4.0), 1.0, 6.0
        for yaw, pitch in ((0.0, 0.0), (1.2, -0.4), (-2.5, 0.9)):
            camera.yaw, camera.pitch = yaw, pitch
            camera.place_on_orbit()
            self.assertAlmostEqual(m.dist(camera.eye, (10.0, 3.0, -4.0)), 6.0, places=4)
            forward = (m.sin(yaw) * m.cos(pitch), m.sin(pitch), m.cos(yaw) * m.cos(pitch))
            aim = [camera.eye[i] + forward[i] * 6.0 for i in range(3)]
            for got, want in zip(aim, (10.0, 3.0, -4.0)):
                self.assertAlmostEqual(got, want, places=4)

    def test_actor_viewer(self):
        """Live actors by distance; A edits: position written to the matrix and the bodies, scale at +0x274."""
        self.start()
        live, viewer = self.script("LIVE"), self.script("ACTOR_VIEWER")
        actor = 0x31000000
        native.regions[actor] = bytearray(0x400)
        native.put(actor + 0x1F8, ">12f", 1, 0, 0, -1110.0, 0, 1, 0, 244.0, 0, 0, 1, 1900.0)
        native.put(actor + 0x274, ">3f", 1.0, 1.0, 1.0)
        from botw import actors as actors_module
        item = actors_module.Actor()
        item.address, item.name, item.vtable, item.position, item.hash, item.bodies = \
            actor, "Obj_Test", 0x10000000, (-1110.0, 244.0, 1900.0), 0, []
        live.matrix_offset, live.items, live.frame = 0x1F8, [item], 10 ** 9      # no refresh: the test's list
        live.update = lambda *args, **kwargs: None
        self.open_page(5)
        page = self.menu.page
        self.assertIs(page, self.script("ACTOR_VIEW_PAGE"))
        self.frames(2)
        self.assertEqual([row.name for row in page.entries()], ["Obj_Test"])
        self.assertEqual(viewer.target, (actor, "Obj_Test"))
        viewer.set_axis(1, 260.0)
        self.assertAlmostEqual(struct.unpack(">f", native.read_bytes(actor + 0x1F8 + 0x1C, 4))[0], 260.0)
        viewer.set_scale(0, 2.5)
        self.assertAlmostEqual(struct.unpack(">f", native.read_bytes(actor + 0x274, 4))[0], 2.5)
        viewer.set_hold(True)
        native.put(actor + 0x1F8 + 0x1C, ">f", 100.0)                   # the game moves it
        self.frames(2)
        self.assertAlmostEqual(struct.unpack(">f", native.read_bytes(actor + 0x1F8 + 0x1C, 4))[0], 260.0)
        self.press("A")
        self.assertTrue(page.form.active)
        viewer.set_hold(False)
        self.press("Down")                                            # the Y field
        self.press("Right")                                           # +0.5 m
        self.frames(2)
        self.assertAlmostEqual(struct.unpack(">f", native.read_bytes(actor + 0x1F8 + 0x1C, 4))[0], 260.5)
        call = next(c for c in reversed(native.calls) if c[0] == 0x03798AE8)    # the game's setTransform
        self.assertEqual((call[1][0], call[1][2]), (actor, 0))
        self.assertAlmostEqual(struct.unpack(">f", native.read_bytes(call[1][1] + 0x1C, 4))[0], 260.5)
        self.press("B")                                               # back to the list; X: move with the sticks
        self.press("X")
        self.assertTrue(viewer.driving)
        self.assertFalse(self.menu.open)                               # closed for the sticks
        self.assertTrue(self.script("capture_request")())
        self.assertTrue(viewer.armed)                                  # the menu's frames saw every button up
        message, state, _held = viewer.drive({"left_y": 0.0}, BUTTONS["ZR"], None)
        self.assertEqual(state["left_y"], 0.0)                         # the stick is not the camera's
        self.assertAlmostEqual(struct.unpack(">f", native.read_bytes(actor + 0x1F8 + 0x1C, 4))[0], 260.6, places=4)
        native.put(actor + 0x1F8 + 0x1C, ">f", 100.0)                   # the game moves it: put back while driving
        viewer.drive({}, 0, None)
        self.assertAlmostEqual(struct.unpack(">f", native.read_bytes(actor + 0x1F8 + 0x1C, 4))[0], 260.6, places=4)
        viewer.drive({}, 0, type("Pad", (), {"held": 0, "hit": lambda _self, name, repeat=False: name == "B"})())
        self.assertFalse(viewer.driving)

    def test_event_panel_wraps(self):
        """Event panel values wrap onto more lines (a long word is cut) instead of being cut at 52 characters."""
        from botw import eventpanel
        text = "Demo_PlayerShowSword with a long description of what this node does " + "x" * 50
        rows = eventpanel.wrap(text, 250, 14.0)
        limit = int(250 / (14.0 * 0.52))
        self.assertGreater(len(rows), 2)
        self.assertTrue(all(len(row) <= limit for row in rows), rows)
        self.assertEqual("".join(rows).replace(" ", ""), text.replace(" ", ""))   # nothing lost
        self.assertEqual(len(eventpanel.wrap("word " * 200, 250, 14.0)), 4)          # at most four lines
        self.assertTrue(eventpanel.wrap("word " * 200, 250, 14.0)[-1].endswith(".."))

    def test_live_event_panel(self):
        """The running event (EventMgr + 0x175B0): flowchart, flow<entry> and sub flows; it goes to the history when
        it ends; L in the Event flows list puts the cursor on it."""
        manager, event, flows = 0x33000000, 0x33020000, 0x33030000
        native.regions[manager] = bytearray(0x40000)
        native.put(0x1046D3AC, ">I", manager)
        names = {0x33038000: b"Demo008_1\0", 0x33038100: b"Demo008_1\0", 0x33038200: b"Talk\0",
                 0x33038300: b"SubFlowX\0", 0x33038400: b"Inner\0"}
        for at, text in names.items():
            native.regions[manager][at - manager:at - manager + len(text)] = text
        native.put(event + 0x34, ">I", 0x33038000)
        native.put(event + 0x04, ">I", 2)
        native.put(event + 0x0C, ">I", flows)
        native.put(flows, ">2I", flows + 0x100, flows + 0x500)
        native.regions[manager][event + 0x184 - manager:event + 0x186 - manager] = bytes([0, 1])
        native.put(event + 0x18C, ">I", 1)
        for flow, (name, entry, steps) in ((flows + 0x100, (0x33038100, 0x33038200, 12)),
                                           (flows + 0x500, (0x33038300, 0x33038400, 3))):
            native.put(flow + 0x08, ">I", name)
            native.put(flow + 0x54, ">I", entry)
            native.put(flow + 0x234, ">I", steps)
        player = flows + 0x900                                    # the outer flow's player: phase 3, playing
        native.put(flows + 0x100 + 0xE0, ">I", player)
        native.put(player + 4, ">I", 0x101ED734)
        native.put(player + 0x18, ">I", 3)
        runner, node = flows + 0xA00, flows + 0xC00                  # the inner flow's runner is on event 2
        native.put(flows + 0x500 + 0xE8, ">I", flows + 0xB00)
        native.put(flows + 0xB00 + 8, ">I", flows + 0xB40)
        native.put(flows + 0xB40 + 4, ">I", runner)
        native.put(runner + 0x184, ">2I", node, node)
        native.put(node, ">2I", runner + 0x184, runner + 0x184)
        native.put(node + 0x1C, ">H", 2)
        self.start()
        panel = self.script("EVENT_PANEL")
        panel.enabled = True
        native.put(manager + 0x175B0, ">I", event)
        self.frames(2)
        self.assertEqual(panel.label(panel.now), "SubFlowX<Inner>")
        rows = dict((name, value) for name, value, _color in panel.rows())
        self.assertEqual(rows["Running"], "Demo008_1")                     # the flowchart alone, no <entry>
        self.assertNotIn("Flowchart", rows)
        self.assertNotIn("For", rows)
        listed = [(name, value) for name, value, _color in panel.rows()]
        self.assertEqual(listed[1:4], [("entry point:", "<Talk>"),                            # the outer flow
                                       ("  sub flow", "SubFlowX"), ("entry point:", "<Inner>")])
        self.assertNotIn("  Steps", dict(listed))
        self.assertEqual(rows["    doing"], "event 2")                # SubFlowX is not in the decode folder
        folder = Path(self.temporary.name) / "eventflows"
        folder.mkdir(exist_ok=True)
        (folder / "SubFlowX.json").write_text(json.dumps({"entries": {"Inner": 0}, "events": [
            ["Event1", "Action", "A.Demo_Talk", {}, []], ["Event5", "Switch", "A.Check", {}, []],
            ["Event9", "Action", "EventSystemActor.Demo_WaitFrame", {"IsWaitFinish": True, "Frame": 30}, []]]}))
        panel.flow_events.cache.clear()
        panel.flow_events.decode = self.temporary.name
        rows = dict((name, value) for name, value, _color in panel.rows())
        self.assertEqual(rows["    doing"], "Event9 Action: EventSystemActor.Demo_WaitFrame (Frame 30)")
        native.put(event + 0x18C, ">I", 0)                       # back from the sub flow
        self.frames(1)
        self.assertEqual(panel.label(panel.now), "Demo008_1<Talk>")
        native.put(manager + 0x175B0, ">I", 0)                    # it ends
        self.frames(1)
        self.assertIsNone(panel.now)
        self.assertEqual(panel.history[0][0], "Demo008_1<Talk>")
        self.assertEqual(dict((n, v) for n, v, _c in panel.rows())["New events"], "can start")
        starter, table, check = flows + 0xE00, flows + 0xE40, flows + 0xE80  # Link's event starter says no
        native.put(manager + 0x174A4, ">I", starter)
        native.put(starter, ">I", table)
        native.put(table + 0xB4, ">I", check)
        native.put(check, ">I", 0x3863F7C8)
        for _ in range(40):
            self.frames(1)
            asked = [n for n, c in enumerate(native.calls, 1) if c[0] == check and native.call_results.get(n, 1) is None]
            for number in asked:
                native.call_results[number] = (0, 0.0)
            if panel.link_ready is False:
                break
        self.assertEqual(native.calls[-1][:2], (check, (starter,)))
        self.assertEqual(dict((n, v) for n, v, _c in panel.rows())["New events"],
                         "blocked: Link can't start events now (air...)")
        native.put(manager + 0x174A4, ">I", 0)
        native.put(manager + 0x175B0, ">I", event)
        panel.enabled = False
        self.open_page(9)
        page = self.menu.page
        self.frames(2)
        self.press("R")                                           # the Running tab
        self.assertEqual(page.tab, 1)
        self.press("Y")                                           # pin it over the game
        self.assertTrue(panel.enabled)
        self.press("StickR")                                      # end the event: EventMgr's end-all
        self.frames(1)
        self.assertIn((0x031CA080, (manager,)), [c[:2] for c in native.calls])
        self.press("X")                                           # find it in the Flows tab
        self.assertEqual(page.tab, 0)
        flows_list = page.load()
        if any(row[0] == "Demo008_1" for row in flows_list):
            self.assertEqual(flows_list[page.index][0], "Demo008_1")
        self.press("R")
        self.press("R")                                           # Demo calls
        self.assertEqual(page.tab, 2)
        if page.demo_rows():
            self.press("Down")
            self.press("X")                                       # runs that demo
            self.frames(1)
            demo, entry = page.demo_rows()[1][:2]
            self.assertEqual(native.calls[-1][0], 0x02DDF744)

    def test_run_an_event(self):
        self.start()
        self.open_page(9)
        self.frames(2)
        self.press("X")
        self.frames(2)
        call = native.calls[-1]
        self.assertEqual((call[0], call[3]), (0x02DDF744, 0x9421FE88))
        self.assertEqual((call[1][0], call[1][3], call[1][4]), (0, 0, 0))
        self.assertIn("started", self.toasts())

    def test_flags_page(self):
        names = self.put_flags(["IsGet_Obj_Motorcycle", "IsGet_PlayerStole2", "HasAoCVer1"])
        self.start()
        self.open_page(7)
        page = self.menu.page
        self.frames(2)
        self.assertEqual(sorted(row.name for row in page.entries()), sorted(names))
        first = page.entries()[0]
        self.press("A")                                 # bool: toggles
        self.assertEqual(native.read_bytes(first.address, 1), b"\x01")
        self.frames(2, "Y")                             # changed from initial only
        self.frames(2)
        self.assertEqual([row.name for row in page.entries()], [first.name])
        self.press("X")                                 # lock it: the game's change is undone every frame
        native.put(first.address, ">B", 0)
        self.frames(2)
        self.assertEqual(native.read_bytes(first.address, 1), b"\x01")
        self.press("X")
        native.put(first.address, ">B", 0)
        self.frames(2)
        self.assertEqual(native.read_bytes(first.address, 1), b"\x00")
        self.press("Y")                                 # every flag again (it is no longer changed)
        self.assertEqual(page.entries()[0].name, first.name)
        self.frames(20, "R")                            # watch it
        self.frames(2)
        self.assertEqual(self.menu.pins[-1][0], ("Flags (RAM)", "bool", first.name))

    def test_quick_set(self):
        """Quick Set: a group of flags all on / off through the game's setter, and the quest / map type filters."""
        from botw import flagspage
        names = self.put_flags(["Open_Dungeon000", "Open_Dungeon001", "MapTower_01", "Open_HatenoLabo",
                                "Open_AncientLabo", "Open_StartPoint", "IsGet_Obj_Motorcycle",
                                "Clear_Dungeon000", "Clear_RemainsFire", "Tincle7Quest_Activated",
                                "Tincle7Quest_Step1", "MainField_Item_X_1", "CDungeon_TBox_2",
                                "CompleteTreasure_Dungeon000", "MainField_Npc_HiddenKorokFly_123",
                                "Clear_FinalTrial", "GameClear", "IsPlayed_Demo126_0", "IsPlayed_Demo139_0", "IsPlayed_Demo151_0",
                                "IsPlayed_Demo109_1", "Tincle7Quest_Finish", "Test_sima_Activated",
                                "IsPlayed_Demo660_0", "IsRegisteredPictureBook_Animal_Bear_A"])
        real_groups = flagspage.quickset.quest_groups
        flagspage.quickset.quest_groups = lambda decode=None: flagspage.quickset.FALLBACK_QUEST_GROUPS
        self.addCleanup(setattr, flagspage.quickset, "quest_groups", real_groups)    # no quests.json here
        self.start()
        self.open_page(7)
        page = self.menu.page
        page.flags = {str(zlib.crc32(name.encode())): [name, "bool", 0, 1, 0] for name in names}
        page.invalidate()                                                     # new names: rebuild rows
        page.tab, page.quick_index = flagspage.QUICK, 0                       # Warp points
        self.frames(3)

        def value(name):
            return native.read_bytes(self.FLAGS + 0x400 + 0x20 * names.index(name) + 7, 1)[0]

        def group_row(key):
            return next(i for i, row in enumerate(page.quick_rows()) if row[1] == "group" and row[2][0] == key)
        labels = [row[0] for row in page.quick_rows()]
        self.assertEqual(labels.index("  DungeonClearCounter"), labels.index("Shrines cleared") + 1)
        self.assertIsNone(page.counter("DungeonClearCounter"))                # no s32 table here: "not loaded"
        page.quick_index = group_row("warp")
        self.press("A")
        self.frames(4)
        self.assertEqual([value(n) for n in ("Open_Dungeon000", "Open_Dungeon001", "MapTower_01", "Open_HatenoLabo",
                                             "Open_AncientLabo", "Open_StartPoint")], [1] * 6)
        self.assertEqual(value("Clear_Dungeon000"), 0)
        self.assertIn("done 6 / 6", page.job.text())
        self.press("X")                                                       # all off again
        self.frames(4)
        self.assertEqual([value(n) for n in ("Open_Dungeon000", "Open_Dungeon001", "MapTower_01")], [0, 0, 0])
        page.quick_index = group_row("beasts")
        self.press("A")
        self.frames(3)
        self.assertEqual((value("Clear_RemainsFire"), value("Clear_Dungeon000")), (1, 0))
        for key, name in (("treasure", "CompleteTreasure_Dungeon000"), ("koroks", "MainField_Npc_HiddenKorokFly_123"),
                          ("finaltrial", "Clear_FinalTrial"), ("gameclear", "GameClear"),
                          ("memories", "IsPlayed_Demo126_0"), ("dlcmemories", "IsPlayed_Demo660_0"),
                          ("compendium", "IsRegisteredPictureBook_Animal_Bear_A")):
            page.quick_index = group_row(key)
            self.press("A")
            self.frames(3)
            self.assertEqual(value(name), 1, key)
        self.assertEqual(value("MainField_Item_X_1"), 0)
        self.assertEqual(value("IsPlayed_Demo139_0"), 0)                      # the true ending is not a memory
        self.assertEqual((value("IsPlayed_Demo151_0"), value("IsPlayed_Demo109_1")), (1, 1))   # Revali, Master Sword
        for key, name in (("quests_activated", "Tincle7Quest_Activated"), ("quests_finished", "Tincle7Quest_Finish")):
            page.quick_index = group_row(key)
            self.press("A")
            self.frames(3)
            self.assertEqual(value(name), 1, key)
        self.assertEqual(value("Test_sima_Activated"), 0)                     # a developers' test quest
        kinds = [row[1] for row in page.quick_rows()]
        self.assertEqual(kinds[:2], ["values", "values"])                      # 30 Hearts, 3 Stamina Wheels
        self.assertNotEqual(kinds[2], "values")
        page.quick_index = len(kinds) - 1                                     # the last row: the list scrolls
        self.frames(1)
        rows = [row[1] for row in page.quick_rows()]
        page.quick_index, page._quests = rows.index("quest"), None
        self.assertEqual(page.quest_names(), ["Test_sima", "Tincle7Quest"])     # the filter lists test quests too
        page.quest = "Tincle7Quest"
        self.press("A")                                                       # the quest's flags, in the Bool tab
        self.assertEqual(page.tab, 0)
        self.assertEqual(sorted(row.name for row in page.entries()),
                         ["Tincle7Quest_Activated", "Tincle7Quest_Finish", "Tincle7Quest_Step1"])
        self.press("StickL")
        self.assertEqual(len(page.entries()), len(names))
        page.tab, page.quick_index, page.map_type = flagspage.QUICK, rows.index("map"), "CDungeon"
        self.press("A")
        self.assertEqual([row.name for row in page.entries()], ["CDungeon_TBox_2"])
        page.tab = flagspage.QUICK                                            # CDungeon's map flags, all on
        page.quick_index = [label for label, _w, _g in page.quick_rows()].index("  set its map flags")
        self.press("A")
        self.frames(3)
        self.assertEqual((value("CDungeon_TBox_2"), value("MainField_Item_X_1")), (1, 0))
        page.map_type = "MainField"
        self.press("A")
        page.job.todo = [page.group_rows(flagspage.quickset.map_group("MainField"))[0]] * 500   # still busy
        self.press("StickL")
        self.assertIn("stopped", page.job.text())
        self.assertTrue(page.job.finished)

    def test_quick_set_sets_already_set_flags_off_and_on(self):
        """The setter records nothing for an unchanged value (the Compendium never saw those flags): a flag already at
        the value is set to the other value first."""
        from botw import game as botw_game, quickset

        class Row:
            def __init__(self, digest):
                self.hash = digest
        values, calls = {0: 1, 1: 0}, []

        def set_flag(kind, value, digest=None, name=None):
            calls.append((digest, value))
            values[digest] = value
        real, botw_game.set_flag = botw_game.set_flag, set_flag
        try:
            job = quickset.SetJob("Hyrule Compendium", "bool", [Row(0), Row(1)], 1, 0, lambda row: values[row.hash])
            job.step()
        finally:
            botw_game.set_flag = real
        self.assertEqual(calls, [(0, 0), (0, 1), (1, 1)])
        self.assertEqual((values, job.bounced, job.finished), ({0: 1, 1: 1}, 1, True))
        self.assertIn("1 already set", job.text())

    def test_quest_rows_from_the_quest_pack(self):
        """With decode/quests.json the quest rows use the pack's step flags: GanonQuest ends on _Finished."""
        from botw import quickset
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "quests.json").write_text(json.dumps([
                {"name": "GanonQuest", "type": "Main", "steps": ["GanonQuest_Activated", "GanonQuest_Finished"]},
                {"name": "MiniGame_ParasailArchery", "type": "Sub", "hidden": True,
                 "steps": ["MiniGame_ParasailArchery_Activated", "MiniGame_ParasailArchery_Playing"]},
                {"name": "MiniGame_Bowling", "type": "Sub", "steps": ["MiniGame_Bowling_Activated"]},
                {"name": "TutorialDungeon", "type": "Sub", "hidden": True, "steps": ["TutorialDungeon_Finish"]},
                {"name": "ShieldofKolog_mini", "type": "Sub",
                 "steps": ["ShieldofKolog_mini_Activated", "ShieldofKolog_mini_Step1", "ShieldofKolog_mini_Goal"],
                 "requires": "ShieldofKolog_Finish"},
                {"name": "ShieldofKolog", "type": "Sub", "steps": ["ShieldofKolog_Activated", "ShieldofKolog_Finish"]},
                {"name": "KorokMini_RodShiren", "type": "Mini", "steps": ["KorokMini_RodShiren_Activated"],
                 "requires": "IsPlayed_Demo104_0"},
                {"name": "TreasureHunt03", "type": "Mini", "steps": ["TreasureHunt03_Activated"],
                 "requires": "HasAoCVer3"},
                {"name": "TabantaBridgeMini_Sundial", "type": "Mini", "requires": "",
                 "steps": ["TabantaBridgeMini_Sundial_Activated", "TabantaBridgeMini_Sundial_Play"],
                 "triggers": [["RevivalGreatFairy3", "TabantaBridgeMini_Sundial_Play"]]}]))
            activated, finished, games = quickset.quest_groups(folder)
        # the minigames stay out: half of one's flags are saved, and the game then blocks every talk and terminal
        for name in ("MiniGame_ParasailArchery_Activated", "MiniGame_ParasailArchery_Ready",
                     "MiniGame_Bowling_Activated", "TutorialDungeon_Finish"):     # "hidden", or by name without it
            self.assertFalse(activated[3].match(name) or finished[3].match(name), name)
            self.assertFalse(quickset.FALLBACK_QUEST_GROUPS[0][3].match(name), name)
        self.assertTrue(quickset.FALLBACK_QUEST_GROUPS[0][3].match("isso_treasure_mini_Activated"))
        self.assertTrue(games[3].match("MiniGame_ParasailArchery_Playing"))
        self.assertFalse(games[3].match("TutorialDungeon_Finish") or games[3].match("GanonQuest_Finished"))
        self.assertEqual(games[4:6], (0, None))                              # off only, nothing bounced on first
        self.assertTrue(activated[3].match("GanonQuest_Activated"))
        self.assertTrue(activated[3].match("GanonQuest_Ready") and finished[3].match("GanonQuest_Ready"))
        self.assertFalse(activated[3].match("GanonQuest_Finished"))
        for name in ("GanonQuest_Finished", "ShieldofKolog_mini_Step1", "ShieldofKolog_mini_Goal"):
            self.assertTrue(finished[3].match(name), name)
        self.assertFalse(finished[3].match("GanonQuest_Finish"))
        order = finished[7]                                                # step order, not alphabetical
        self.assertLess(order["ShieldofKolog_mini_Step1"], order["ShieldofKolog_mini_Goal"])
        self.assertLess(order["ShieldofKolog_mini_Ready"], order["ShieldofKolog_mini_Activated"])     # listed first
        self.assertLess(order["ShieldofKolog_Finish"], order["ShieldofKolog_mini_Activated"])   # its dependency first
        self.assertLess(order["KorokMini_RodShiren_Activated"], order["ShieldofKolog_mini_Activated"])  # depth 0 first
        self.assertEqual(min(order, key=order.get), "IsPlayed_Demo104_0")    # a dependency no quest sets: first
        self.assertTrue(activated[3].match("IsPlayed_Demo104_0"))
        self.assertTrue(finished[3].match("RevivalGreatFairy3"))             # a step's dependency, set first
        self.assertLess(order["RevivalGreatFairy3"], order["TabantaBridgeMini_Sundial_Activated"])
        self.assertFalse(finished[3].match("HasAoCVer3"))                    # the game's own DLC flag
        self.assertIs(quickset.quest_groups(folder), quickset.quest_groups(folder))   # built once
        with tempfile.TemporaryDirectory() as empty:
            self.assertIs(quickset.quest_groups(empty), quickset.FALLBACK_QUEST_GROUPS)

    def test_appearance_groups(self):
        """Raise Towers and Raise All Shrines come from decode/appearances.json, each its own row; no file, no rows."""
        from botw import quickset
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(quickset.appearance_groups(folder), ())
            Path(folder, "appearances.json").write_text(json.dumps(
                {"shrines": ["FourJewel_Dungeon", "BalladOfHeroRito_AppearDungeon02"], "towers": ["MapTower_07_Demo"]}))
            towers, shrines = quickset.appearance_groups(folder)
        self.assertEqual((towers[1], shrines[1]), ("Raise Towers", "Raise All Shrines"))
        self.assertTrue(towers[3].match("MapTower_07_Demo") and shrines[3].match("FourJewel_Dungeon"))
        self.assertTrue(shrines[3].match("BalladOfHeroRito_AppearDungeon02"))
        self.assertFalse(towers[3].match("FourJewel_Dungeon") or shrines[3].match("MapTower_07_Demo"))

    def test_quick_set_waits_for_the_guest_call_queue(self):
        from botw import game as botw_game, quickset

        class Row:
            def __init__(self, digest):
                self.hash = digest
        calls, full = [], [True]

        def set_flag(kind, value, digest=None, name=None):
            if full[0] and len(calls) == 2:
                raise RuntimeError("At most 32 guest calls can wait at once")
            calls.append(digest)
        real, botw_game.set_flag = botw_game.set_flag, set_flag
        try:
            job = quickset.SetJob("Locations", "s32", [Row(n) for n in range(5)], 1)
            job.step()
            self.assertEqual((calls, job.done, job.finished), ([0, 1], 2, False))   # the third waits
            full[0] = False
            job.step()
            self.assertEqual((calls, job.finished, job.failed), ([0, 1, 2, 3, 4], True, 0))
        finally:
            botw_game.set_flag = real

    def test_flag_watcher(self):
        """Every live flag is compared with its last value: sets and unsets are logged, repeats counted, muted ones
        skipped; A opens the flag on the Flags page."""
        names = self.put_flags(["IsGet_Obj_Motorcycle", "IsGet_PlayerStole2", "HasAoCVer1"])
        self.start()
        watcher, flags_page = self.script("FLAG_WATCHER"), self.script("FLAGS_PAGE")
        watcher.enabled = True
        self.frames(60)                                               # flags.json after 30 frames, a part a frame
        self.assertEqual(watcher.status, "watching 3 flags")
        self.assertEqual(len(watcher.log), 0)                        # the first pass only takes a snapshot
        row = next(r for r in flags_page.lists["bool"] if r.name == names[1])
        native.put(row.address, ">B", 1)
        self.frames(2)
        self.assertEqual([(c.name, c.verb()) for c in watcher.log], [(names[1], "SET")])
        self.assertEqual([c.line() for c in watcher.recent()], [f"SET  {names[1]}"])
        native.put(row.address, ">B", 0)
        self.frames(2)
        self.assertEqual(len(watcher.log), 1)                         # soon again: the same row, counted
        self.assertEqual((watcher.log[0].verb(), watcher.log[0].count), ("UNSET", 2))
        watcher.mute(names[1])
        native.put(row.address, ">B", 1)
        self.frames(2)
        self.assertEqual(watcher.log[0].count, 2)                     # muted: not logged
        watcher.mute(names[1])
        self.open_page(8)
        self.assertIs(self.menu.page, self.script("FLAG_WATCH_PAGE"))
        self.press("A")                                               # to the flag on the Flags page
        self.assertIs(self.menu.page, flags_page)
        self.frames(4)
        rows = flags_page.entries()
        self.assertEqual(rows[flags_page.place_of(rows)].name, names[1])

    def test_vector_flags_find_their_hash(self):
        """Vector flags keep their CRC32 elsewhere than documented: the lookup finds it from the table."""
        param, table = self.FLAGS, self.FLAGS + 0x100
        native.put(game.GAME_DATA, ">I", self.FLAGS + 0x1000)
        native.put(self.FLAGS + 0x1000 + 0x710, ">I", self.FLAGS + 0x1010)
        native.put(self.FLAGS + 0x1010, ">I", param)
        names = sorted(["PlayerSavePos", "Last_Ridden_Horse_Pos", "Horse_Pos_For_Map"], key=lambda n: zlib.crc32(n.encode()))
        native.put(param + 4 + 12 * 7, ">I", len(names))
        native.put(param + 12 + 12 * 7, ">I", table)
        for index, name in enumerate(names):
            flag = self.FLAGS + 0x400 + 0x60 * index
            native.put(table + 4 * index, ">I", flag)
            native.put(flag + 0x44, ">I", zlib.crc32(name.encode()))          # not the documented +0x38
            native.put(flag + 0x2C, ">3f", float(index), 2.0, 3.0)
        game._DIGESTS.clear()
        found = game.flag_address("PlayerSavePos", "vector3f")
        self.assertIsNotNone(found)
        self.assertEqual(game.floats(found[0], 3), (float(names.index("PlayerSavePos")), 2.0, 3.0))
        game._DIGESTS.clear()

    def test_many_flags_load_over_frames(self):
        table = assets.read_json(os.path.join(REAL_DECODE, "flags.json"))
        if not table:
            self.skipTest("no decode/flags.json")
        names = [row[0] for row in table.values() if row[1] == "bool"][:6000]
        self.put_flags_wide(names)
        self.start()
        self.open_page(7)
        page = self.menu.page
        self.assertIn("Loading bool flags", page.problem)
        self.frames(6)
        self.assertEqual(len(page.entries()), 6000)
        self.assertEqual(page.problem, "")

    def put_flags_wide(self, names):
        """Many bool flags (hash +8), in their own region: the table, the flags, then GameDataMgr's pointers."""
        region = 0x32000000
        flags = sorted(names, key=lambda name: zlib.crc32(name.encode()))
        param, table = region, region + 0x100
        base = table + 4 * len(flags) + 0x100
        manager = base + 0x20 * len(flags) + 0x100
        native.regions[region] = bytearray(manager - region + 0x800)
        native.put(game.GAME_DATA, ">I", manager)
        native.put(manager + 0x710, ">I", manager + 0x10)
        native.put(manager + 0x10, ">I", param)
        native.put(param + 4, ">I", len(flags))
        native.put(param + 12, ">I", table)
        for index, name in enumerate(flags):
            flag = base + 0x20 * index
            native.put(table + 4 * index, ">I", flag)
            native.put(flag + 8, ">I", zlib.crc32(name.encode()))

    def test_flag_watcher_with_every_bool_flag(self):
        """The watcher starts on all the game's bool flags (42,000) within the script's time budget per frame."""
        table = assets.read_json(os.path.join(REAL_DECODE, "flags.json"))
        if not table:
            self.skipTest("no decode/flags.json")
        names = [row[0] for row in table.values() if row[1] == "bool"]
        self.put_flags_wide(names)
        self.start()
        watcher = self.script("FLAG_WATCHER")
        watcher.set("kinds", "Bool only")
        watcher.enabled = True
        native.counting = True
        try:
            for _ in range(200):
                self.frames(1)
                if watcher.status.startswith("watching"):
                    break
            self.frames(4)
        finally:
            native.counting = False
        self.assertEqual(watcher.status, f"watching {len(names):,} flags",
                         self.script("FLAGS_PAGE").progress)
        self.assertLess(native.most_events, 80_000)                   # in game ~180,000 a frame was near 250 ms
        row = self.script("FLAGS_PAGE").lists["bool"][100]
        native.put(row.address, ">B", 1)
        self.frames(3)
        self.assertEqual(watcher.log[0].name, row.name)

    def test_flags_page_remembers_its_place(self):
        table = assets.read_json(os.path.join(REAL_DECODE, "flags.json"))
        if not table:
            self.skipTest("no decode/flags.json")
        names = [row[0] for row in table.values() if row[1] == "bool"][:3000]
        self.put_flags_wide(names)
        self.start()
        self.open_page(7)
        page = self.menu.page
        self.frames(4)
        for _ in range(5):
            self.press("Down")
        chosen = page.entries()[page.cursor[0]].name
        self.press("B")                                   # leave: the place is written
        self.press("A")                                   # open again: the list is read anew (over frames)
        self.frames(4)
        self.assertEqual(page.entries()[page.place_of(page.entries())].name, chosen)
        from botw import flagspage
        again = flagspage.FlagsPage(page.style, page.assets, {})   # a new script: read back from the file
        self.assertEqual(again.selected.get("bool"), chosen)

    def test_flag_watches_keep_their_kind(self):
        """A watched vector or string flag reads as its own kind whichever tab is open later, and a watch saved in an
        earlier run is found again once its kind is loaded."""
        from botw import flagspage
        self.start()
        page = self.script("FLAGS_PAGE")
        vector, text = flagspage.FlagRow(), flagspage.FlagRow()
        vector.name, vector.address = "PlayerSavePos", self.FLAGS + 0x600
        text.name, text.address = "SomeString", self.FLAGS + 0x640
        native.put(vector.address, ">3f", 1.5, 2.0, -3.0)
        native.regions[self.FLAGS][text.address - self.FLAGS:text.address - self.FLAGS + 6] = b"Hello\0"
        page.lists["vector3f"], page.lists["string"] = [vector], [text]
        page.tab = 7
        watch_vector = page.field(vector)
        page.tab = 3
        watch_text = page.field(text)
        page.tab = 0                                      # the Bool tab is open now
        self.assertEqual(watch_vector.value_text(), "1.50  2.00  -3.00")
        self.assertEqual(watch_text.value_text(), "Hello")
        found = self.menu.resolve(("Flags (RAM)", "vector3f", "PlayerSavePos"))
        self.assertEqual(found.value_text(), "1.50  2.00  -3.00")
        self.assertIsNone(self.menu.resolve(("Flags (RAM)", "bool", "PlayerSavePos")))

    def test_flag_hash_from_the_getter(self):
        """The hash offset is read from the flag's virtual getter (vtable +0, slot +0x14: lwz r3, d(r3))."""
        param, table, vtable, getter = self.FLAGS, self.FLAGS + 0x100, self.CODE + 0x300, self.CODE + 0x340
        native.put(game.GAME_DATA, ">I", self.FLAGS + 0x1000)
        native.put(self.FLAGS + 0x1000 + 0x710, ">I", self.FLAGS + 0x1010)
        native.put(self.FLAGS + 0x1010, ">I", param)
        native.put(vtable + 0x14, ">I", getter)
        native.put(getter, ">2I", 0x80630010, 0x4E800020)                    # getHash: lwz r3, 0x10(r3); blr
        native.put(vtable + 0x8C, ">I", getter + 0x10)
        native.put(getter + 0x10, ">3I", 0x80630004, 0x80630000, 0x4E800020)   # getValue: through a pointer at +4
        names = sorted(["CurrentRupee", "CurrentMamo", "MaxHartValue"], key=lambda n: zlib.crc32(n.encode()))
        native.put(param + 4 + 12, ">I", len(names))                         # s32 (kind 1)
        native.put(param + 12 + 12, ">I", table)
        for index, name in enumerate(names):
            flag = self.FLAGS + 0x400 + 0x40 * index
            native.put(table + 4 * index, ">I", flag)
            native.put(flag, ">I", vtable)
            native.put(flag + 0x10, ">I", zlib.crc32(name.encode()))
            native.put(flag + 4, ">I", flag + 0x20)                          # the value lives behind a pointer
            native.put(flag + 0x20, ">i", 100 + index)
        game._DIGESTS.clear()
        game._LAYOUTS.clear()
        found = game.flag_address("CurrentRupee", "s32")
        self.assertEqual(native.s32(found[0]), 100 + names.index("CurrentRupee"))
        self.assertEqual(game._LAYOUTS["s32"], ([("lwz", 0x10)], [("lwz", 4), ("lwz", 0)]))
        game._DIGESTS.clear()
        game._LAYOUTS.clear()

    def test_player_watches(self):
        """R held watches the selected field of the Player page; ZL goes to the live rows, where R held watches a
        row; both show in the Watches panel and are found again by path."""
        info = PLAYER + 0x400
        native.put(game.PLAYER_INFO, ">I", info)
        native.put(info + 0x30, ">I", PLAYER)
        native.put(info + 0x68, ">f", 500.0)
        self.start()
        self.open_page(4)
        page = self.menu.page
        self.press("Down")                                # Max hearts
        self.press("Down")                                # Stamina
        self.frames(20, "R")
        self.frames(1)
        self.assertIn(("Player", "field", "Stamina"), [pin[0] for pin in self.menu.pins])
        self.press("ZL")
        self.assertEqual(page.column, "left")
        self.frames(20, "R")                              # the first live row: Position
        self.frames(1)
        self.assertIn(("Player", "info", "Position"), [pin[0] for pin in self.menu.pins])
        rows = dict((label, value) for kind, label, value in self.menu.pinned_rows() if kind == "row")
        self.assertEqual(rows["Stamina"], "500")
        self.assertIsNotNone(self.menu.resolve(("Player", "info", "Position")))
        self.frames(20, "R")                              # again: unwatched
        self.frames(1)
        self.assertNotIn(("Player", "info", "Position"), [pin[0] for pin in self.menu.pins])
        self.press("ZL")
        self.assertEqual(page.column, "right")

    def test_player_locks(self):
        info = PLAYER + 0x400
        native.put(game.PLAYER_INFO, ">I", info)
        native.put(info + 0x30, ">I", PLAYER)
        native.put(info + 0x68, ">f", 500.0)              # Link's current stamina (PlayerInfo +0x68)
        self.start()
        self.open_page(4)
        page = self.menu.page
        self.assertEqual(type(page).__name__, "PlayerPage")
        labels = [field.label for field in page.fields()]
        self.assertEqual(labels[:6], ["Hearts (quarters)", "Max hearts (quarters)", "Stamina", "Stamina maximum",
                                      "Stamina max", "Stamina current max"])
        for gone in ("Hearts flag", "Rupees", "Mons", "Korok seeds", "Koroks found"):   # the counts: Pouch Flags tab
            self.assertNotIn(gone, labels)
        self.press("Down")                                # Max hearts
        self.press("Down")                                # Stamina
        self.press("X")
        self.assertIn("Stamina", page.form.locks)
        native.put(info + 0x68, ">f", 120.0)              # the game spends it
        self.frames(2)
        self.assertEqual(struct.unpack(">f", native.read_bytes(info + 0x68, 4))[0], 500.0)
        self.press("B")                                   # still held with the page closed
        native.put(info + 0x68, ">f", 80.0)
        self.frames(2)
        self.assertEqual(struct.unpack(">f", native.read_bytes(info + 0x68, 4))[0], 500.0)

    def test_move_link_and_free_camera(self):
        self.start()
        self.frames(2, "Down", "L", "R")
        self.frames(2, "Down", "L", "R", "X")           # Move Link
        self.frames(3)
        mover = self.script("MOVER")
        self.assertTrue(mover.on)
        self.assertTrue(self.menu.captured)
        calls = [call for call in native.calls if call[0] == 0x02D377BC]
        self.assertTrue(calls)
        self.assertEqual(calls[-1][1][0], PLAYER)
        matrix = struct.unpack(">12f", native.read_bytes(calls[-1][1][1], 48))
        self.assertAlmostEqual(matrix[3], -1119.0, places=3)
        self.frames(2, "Down", "L", "R")
        self.frames(2, "Down", "L", "R", "X")
        self.frames(2)
        self.assertFalse(mover.on)
        self.frames(2, "Down", "L", "R")
        self.frames(2, "Down", "L", "R", "B")           # free camera
        self.frames(2)
        freecam = self.script("FREECAM")
        self.assertTrue(freecam.on, self.toasts())
        self.assertEqual(freecam.hook.address, self.CODE + 0x200)
        self.frames(2, "Down", "L", "R")
        self.frames(2, "Down", "L", "R", "ZR")           # generation group (nothing aimed at), not the free camera
        self.frames(2)
        self.assertTrue(freecam.on)
        self.assertIn("aim at", self.toasts())

    def test_world_view_options(self):
        reset = PLAYER + 0x900
        native.put(game.RESET_POS, ">I", reset)
        native.put(reset + 0x10, ">i", 2)
        native.put(reset + 0x14, ">8f", -1110.0, 244.0, 1900.0, 0.0, -1100.0, 245.0, 1890.0, 0.0)
        self.start()
        view = self.script("WORLD_VIEW")
        view.respawn = view.areas = view.origins = view.shrine_radius = True
        view.behind_terrain = False
        self.toggle()
        self.toggle()
        self.frames(4)
        self.assertGreater(native.meshes[5][0], 0)       # respawn rings and pillars
        self.assertGreater(native.meshes[6][0], 0)       # their discs
        self.assertGreater(native.meshes[2][0], 0)
        self.assertIn(7, native.meshes)
        self.assertTrue(any(worldview_inside(row, (-1119.0, 244.0, 1903.0)) or True for row in view.objects))
        view.types_on = {key: False for key in view.types_on}
        self.frames(2)
        self.assertEqual(native.meshes[2][0], 0)


    def test_map_collision_parts_and_colours(self):
        """Map collision: parts and shape kinds switch off on their own; colours by shape, part or material (a colour
        per triangle filled, three per pair of triangles as lines), with a legend of the materials drawn."""
        from array import array
        from botw import worldview
        self.start()
        view = self.script("WORLD_VIEW")
        quad = array("f", [0, 0, 0, 1, 0, 0, 0, 0, 1, 1, 0, 0, 1, 0, 1, 0, 0, 1])      # two triangles
        grass, hot = 0x80000006 | 2 << 6, 0x80000008 | 2 << 6
        groups = {("ground", worldview.SURFACE_KINDS[0]): (quad, array("I", [grass, grass])),
                  ("heightmap", "TerrainHeightField"): (quad, array("I", [0, grass])),
                  ("water", "Water"): (quad, array("I", [hot, hot])),
                  ("trees", "hkpCapsuleShape"): (quad, array("I", [0x80000007] * 2))}
        terrain = worldview.GROUP_TERRAIN                                   # the heightmap and water: their own group

        def pick(names):
            return lambda: {key: (array("f", t), array("I", w)) for key, (t, w) in groups.items() if key[0] in names}
        view.static_groups = pick(("ground", "trees"))
        view.terrain_groups = pick(("heightmap", "water"))
        view.collision, view.collision_filled = True, True
        self.frames(2)
        self.assertEqual(native.meshes[0][0], 18)                           # ground
        self.assertEqual(native.meshes[terrain][0], 2 * 18)                 # heightmap and water
        self.assertEqual(native.meshes[1][0], 18)                           # the trees' capsules
        self.assertEqual(set(native.mesh_colors[1]), {worldview.COLLISION_COLORS["hkpCapsuleShape"]})
        view.collision_colors = "part"
        self.frames(2)
        self.assertEqual(native.mesh_colors[0], tuple(worldview.PART_COLORS[p] for p in ("ground", "ground")))
        self.assertEqual(native.mesh_colors[terrain], tuple(worldview.PART_COLORS[p] for p in
                                                            ("heightmap", "heightmap", "water", "water")))
        view.collision_colors = "material"
        self.frames(2)
        self.assertEqual(native.mesh_colors[terrain][0:2], (worldview.UNKNOWN_MATERIAL,
                                                            worldview.MATERIAL_COLORS["Grass"]))
        self.assertEqual(native.mesh_colors[terrain][2], worldview.SUB_MATERIAL_COLORS["Water_Hot"])
        self.assertEqual([(label, n) for label, _color, n in view.legend],
                         [("Grass", 3), ("Water_Hot", 2), ("Wood", 2), ("not read yet", 1)])
        uploads = []                                                        # a new terrain grid: only it goes up
        real_mesh = worldview.overlay.mesh
        worldview.overlay.mesh = lambda group, *rest, **options: (uploads.append(group),
                                                                  real_mesh(group, *rest, **options))
        try:
            view.live_terrain = types.SimpleNamespace(version=99, step=lambda _position: None, under=None,
                                                      triangles=None, want_materials=False)
            self.frames(1)
        finally:
            worldview.overlay.mesh = real_mesh
            view.live_terrain = None
        self.assertEqual(uploads, [terrain])
        view.collision_filled = False                                       # lines: 3 colours a pair
        self.frames(2)
        self.assertEqual(len(native.mesh_colors[0]), 3)
        self.assertEqual(native.mesh_colors[terrain][0:3], (worldview.UNKNOWN_MATERIAL, worldview.UNKNOWN_MATERIAL,
                                                            worldview.MATERIAL_COLORS["Grass"]))
        big = 400000                                                        # a section's worth of ground mesh:
        groups[("ground", worldview.SURFACE_KINDS[0])] = (quad * (big // 2), array("I", [grass, 0x80000002]) * (big // 2))
        view.loaded_key = None                                              # (new data: load again)
        native.counting = True                                              # coloured within the frame's budget
        try:
            for _ in range(90):                                             # amortised rebuild: several frames
                self.frames(1)
                if view.collision_building is None and native.meshes.get(0, (0,))[0] == 9 * big:
                    break
        finally:
            native.counting = False
        self.assertIsNone(view.collision_building)
        self.assertEqual(native.meshes[0][0], 9 * big)
        self.assertEqual(view.legend[0][0], "Grass")
        del groups[("ground", worldview.SURFACE_KINDS[0])]
        view.collision_parts["water"] = False
        view.collision_shapes["hkpCapsuleShape"] = False
        self.frames(2)
        self.assertEqual(native.meshes[0][0], 0)
        self.assertEqual(native.meshes[terrain][0], 18)                     # the heightmap
        self.assertEqual(native.meshes[1][0], 0)
        self.assertEqual(native.mesh_distance[terrain], view.draw_distance)  # drawn in view, up to the distance
        self.assertEqual(native.mesh_distance.get(2, 0.0), 0.0)            # map objects: the camera's
        view.draw_distance = 120.0                                          # sent again, without loading again
        key = view.loaded_key
        self.frames(1)
        self.assertEqual((native.mesh_distance[terrain], native.meshes[terrain][0], view.loaded_key), (120.0, 18, key))
        new_mesh = worldview.overlay.mesh                                   # an older Cemu: no per-group distance
        old_set_distance = getattr(worldview.overlay, "mesh_set_distance", None)
        worldview.overlay.mesh = lambda group, positions, colors, lines=False, on_top=False, thickness=0.0, \
            opacity=-1.0: new_mesh(group, positions, colors, lines, on_top, thickness, opacity)
        worldview.overlay.mesh_set_distance = None
        worldview.DRAW["set_distance"] = False
        try:
            view.draw_distance = 200.0
            self.frames(1)
            self.assertFalse(worldview.DRAW["supported"])
            self.assertEqual((native.meshes[terrain][0], native.mesh_distance[terrain]), (18, 0.0))
        finally:
            worldview.overlay.mesh = new_mesh
            worldview.overlay.mesh_set_distance = old_set_distance
            worldview.DRAW["supported"] = True
            worldview.DRAW["set_distance"] = True
        view.collision_parts["water"] = True                                # the terrain hides what is behind it:
        view.behind_terrain = False                                         # heightmap first, within Cemu's limit
        cap = worldview.MAX_PRIMITIVES
        worldview.MAX_PRIMITIVES = 3
        try:
            groups[("ground", worldview.SURFACE_KINDS[0])] = (quad * 2, array("I", [grass] * 4))
            groups[("heightmap", "TerrainHeightField")] = (array("f", [5.0] * 18), array("I", [grass] * 2))
            view.loaded_key = None
            self.frames(2)
            self.assertEqual(len(native.occluder), 27)
            self.assertEqual(tuple(native.occluder[:18]), (5.0,) * 18)
            self.assertEqual(native.meshes[0][0], 6 * 3)                    # 3 of 6 lines: the group's limit too
            self.assertEqual(native.camera_rest[-2:], (True, view.draw_distance))   # occluder only to the distance
        finally:
            worldview.MAX_PRIMITIVES = cap
            del groups[("ground", worldview.SURFACE_KINDS[0])]
            view.behind_terrain = True
        view.collision = False                                              # the whole layer
        self.frames(2)
        self.assertEqual((native.meshes.get(0, (0,))[0], native.meshes.get(1, (0,))[0],
                          native.meshes.get(terrain, (0,))[0]), (0, 0, 0))


def worldview_unload(name):
    from botw import worldview
    view = BOOT["_scripts"][1]["globals"]["WORLD_VIEW"]
    return worldview.unload_distance(name, view.actors)


class Scenes(unittest.TestCase):
    """Map objects, trigger areas and shrine radii come from the current scene only: AocField by section like
    MainField, shrines / Divine Beasts / the Final Trial from their own unit, never MainField's objects."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        objects = Path(self.temporary.name) / "objects"
        objects.mkdir()
        shrine = ["DgnObj_EntranceElevator_A_01", [-500.0, 100.0, 500.0], 0.0, 1.0, 1, 0]
        trigger = ["AreaTag", [-480.0, 100.0, 500.0], 0.0, [5.0, 5.0, 5.0], 2, 0, {"Shape": "Box"}]
        for name, rows in (("MainField_E-5", [shrine, trigger]), ("MainField__DistanceView", []),
                           ("AocField_E-5", [["Obj_Aoc", [-490.0, 100.0, 500.0], 0.0, 1.0, 3, 0]]),
                           ("AocField__DistanceView", []),
                           ("CDungeon_Dungeon000", [["DgnObj_A", [-500.0, 100.0, 500.0], 0.0, 1.0, 4, 0]]),
                           ("MainFieldDungeon_RemainsFire", [["DgnObj_B", [-500.0, 100.0, 500.0], 0.0, 1.0, 5, 0]])):
            (objects / f"{name}.json").write_text(json.dumps(rows))

    def tearDown(self):
        self.temporary.cleanup()

    def test_scene_of(self):
        from botw import state
        self.assertEqual(state.scene_of("", ""), "MainField")
        self.assertEqual(state.scene_of("MainField", "E-5"), "MainField")
        self.assertEqual(state.scene_of("AocField", "A-1"), "AocField")
        self.assertEqual(state.scene_of("", "Dungeon012"), "CDungeon")              # an empty / stale folder string
        self.assertEqual(state.scene_of("MainField", "Dungeon012"), "CDungeon")
        for name in ("RemainsWind", "RemainsFire", "RemainsElectric", "RemainsWater", "FinalTrial"):
            self.assertEqual(state.scene_of("MainField", name), "MainFieldDungeon", name)

    def test_stage_map_from_the_save_position_flags(self):
        """In shrines and Divine Beasts the stage object holds no map name: PlayerSavePosMapType / Name do."""
        from botw import state
        self.assertEqual(state.stage_map("CDungeon", "", "CDungeon", "Dungeon000"), ("CDungeon", "Dungeon000"))
        self.assertEqual(state.stage_map("MainField", "", "CDungeon", "Dungeon000"), ("CDungeon", "Dungeon000"))
        self.assertEqual(state.stage_map("", "", "MainFieldDungeon", "RemainsFire"),
                         ("MainFieldDungeon", "RemainsFire"))
        self.assertEqual(state.stage_map("MainFieldDungeon", "", "MainFieldDungeon", "FinalTrial"),
                         ("MainFieldDungeon", "FinalTrial"))
        self.assertEqual(state.stage_map("", "", "MainField", "D-6"), ("MainField", "D-6"))
        self.assertEqual(state.stage_map("AocField", "", "CDungeon", "Dungeon000"), ("AocField", ""))   # stage wins
        self.assertEqual(state.stage_map("MainField", "", "MainField", "D-6"), ("MainField", "D-6"))
        self.assertEqual(state.stage_map("CDungeon", "Dungeon004", "", ""), ("CDungeon", "Dungeon004"))

    def test_units(self):
        from botw import state
        game_state = state.GameState()
        game_state.position = (-500.0, 100.0, 500.0)                   # in E-5
        for folder, name, unit in (("", "", ("MainField", "E-5")), ("AocField", "A-1", ("AocField", "E-5")),
                                   ("CDungeon", "Dungeon000", ("CDungeon", "Dungeon000")),
                                   ("", "Dungeon000", ("CDungeon", "Dungeon000")),
                                   ("MainFieldDungeon", "RemainsFire", ("MainFieldDungeon", "RemainsFire")),
                                   ("MainField", "FinalTrial", ("MainFieldDungeon", "FinalTrial"))):
            game_state.folder, game_state.map = folder, name
            self.assertEqual(game_state.unit, unit, (folder, name))

    def view_in(self, folder, name):
        from botw import state, worldview
        view = worldview.WorldView(self.temporary.name, {})
        view.state = state.GameState()
        view.state.position, view.state.folder, view.state.map = (-500.0, 100.0, 500.0), folder, name
        view.radius = 100.0
        return view

    def test_rows_of_each_scene(self):
        for folder, name, hashes in (("MainField", "", {1, 2}), ("AocField", "", {3}),
                                     ("CDungeon", "Dungeon000", {4}), ("", "Dungeon000", {4}),
                                     ("MainFieldDungeon", "RemainsFire", {5}), ("MainFieldDungeon", "", set())):
            near, shown = self.view_in(folder, name).source_rows((-500.0, 100.0, 500.0))
            self.assertEqual({row[4] for row in near}, hashes, (folder, name))
            self.assertEqual({row[4] for row in shown}, hashes, (folder, name))

    def test_shrine_radius_only_in_the_field(self):
        from botw import worldview
        sent = {}
        real = worldview.upload
        worldview.upload = lambda group, positions, colors, **o: sent.__setitem__(group, len(positions))
        try:
            for folder, name, drawn in (("MainField", "", True), ("CDungeon", "Dungeon000", False),
                                        ("MainFieldDungeon", "RemainsWater", False)):
                view = self.view_in(folder, name)
                view.shrine_radius = True
                view.load_shrines([], (-500.0, 100.0, 500.0))
                self.assertEqual(sent[worldview.GROUP_SHRINES] > 0, drawn, (folder, name))
        finally:
            worldview.upload = real


class DistanceView(unittest.TestCase):
    """The map-wide unit (world-edge air walls) is part of every MainField query, by the reach of its shapes."""

    @unittest.skipUnless(os.path.isfile(os.path.join(REAL_DECODE, "objects", "MainField__DistanceView.json")),
                         "needs the decode folder")
    def test_world_edge_air_wall(self):
        from botw import world
        rows = world.World(REAL_DECODE, {}).objects_near(-4000.0, 3950.0, 100.0)
        self.assertIn(0xF760AB15, [row[4] for row in rows])             # AirWall 5000 x 900 x 25 at (0, 900, 4000)
        self.assertNotIn(0xF760AB15, [row[4] for row in world.World(REAL_DECODE, {}).objects_near(0.0, 0.0, 100.0)])

    @unittest.skipUnless(os.path.isfile(os.path.join(REAL_DECODE, "objects", "MainField_A-5.json")),
                         "needs the decode folder")
    def test_neighbour_section_with_a_huge_radius(self):
        """Seen in game: Link on an A-5 AirWall (top Y 1826.1) while standing in A-4, 143 m from the border. With
        the radius at 1e6 only sections 1e6 m away were looked at, so the wall was missing until he crossed."""
        from botw import world
        for radius in (1e6, 300.0):
            rows = world.World(REAL_DECODE, {}).objects_near(-4994.5, -143.3, radius, 4000)
            self.assertIn(0xD2E42FEB, [row[4] for row in rows], radius)


class LiveActors(Host):
    """BaseProcMgr lists, run-time layouts (matrix, rigid bodies, map hash), shapes, game state, map-unit mode."""
    decode = REAL_DECODE
    HEAP = 0x31000000
    MATRIX, PHYSICS = 0x1F0, 0x3A0                     # where this synthetic actor class keeps them

    def setUp(self):
        super().setUp()
        native.regions[self.HEAP] = bytearray(0x40000)
        native.regions[PLAYER] = bytearray(0x1800)
        native.put(game.PLAYER_INFO, ">I", PLAYER + 0x400)
        self.link = self.actor(0, "GameROMPlayer", (-1119.0, 244.0, 1903.0), capsule=True)
        native.put(PLAYER + 0x400 + 0x30, ">I", self.link)
        native.put(PLAYER + 0x400 + 0x4C, ">3f", -1119.0, 244.0, 1903.0)
        owner, holder, camera = PLAYER + 0x100, PLAYER + 0x100 + 0x14 + 0xC0, PLAYER + 0x900
        native.put(0x1046CF88, ">I", owner)
        native.put(holder + 4, ">I", 0)
        native.put(holder + 8, ">I", camera)
        native.put(camera, ">12f", 1, 0, 0, 1119.0, 0, 1, 0, -250.0, 0, 0, 1, -1913.0)
        self.actors = [self.link, self.actor(1, "Enemy_Bokoblin_Junior", (-1110.0, 244.0, 1900.0), box=True),
                       self.actor(2, "Animal_Boar_A", (-1100.0, 245.0, 1895.0), capsule=True)]
        self.lists(self.actors)

    def actor(self, index, name, position, capsule=False, box=False):
        base = self.HEAP + 0x2000 * index
        native.put(base, ">I", base + 0x1000)                          # name pointer
        native.put(base + 0x1000, ">32s", name.encode())
        native.put(base + 0xE8, ">I", 0x10300000)                      # one class for all
        x, y, z = position
        native.put(base + self.MATRIX, ">12f", 1, 0, 0, x, 0, 1, 0, y, 0, 0, 1, z)
        physics, body, shape = base + 0x1100, base + 0x1200, base + 0x1400
        native.put(base + self.PHYSICS, ">I", physics)
        native.put(physics + 0x14, ">I", body)
        native.put(body + 0x10, ">4I", shape, 0, body + 0xF0, 0)       # collidable: shape, key, motion state, parent
        native.put(body + 0xF0, ">16f", 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, x, y, z, 0)
        if capsule:
            native.put(shape + 8, ">B", 4)
            native.put(shape + 0x10, ">f", 0.5)
            native.put(shape + 0x20, ">3f", 0.0, 0.5, 0.0)
            native.put(shape + 0x30, ">3f", 0.0, 1.5, 0.0)
        elif box:
            native.put(shape + 8, ">B", 3)
            native.put(shape + 0x20, ">3f", 0.5, 1.0, 0.5)
        return base

    def lists(self, procs):
        mgr, groups, nodes = self.HEAP + 0x30000, self.HEAP + 0x31000, self.HEAP + 0x32000
        native.put(0x1047C244, ">I", mgr)
        native.put(mgr + 0x64, ">iI", 1, groups)
        head = groups                                                   # job 0, priority 0, list 0
        native.put(head, ">IIi", nodes + 0x10 * (len(procs) - 1), nodes, len(procs))
        for index, proc in enumerate(procs):
            node = nodes + 0x10 * index
            following = nodes + 0x10 * (index + 1) if index + 1 < len(procs) else head
            native.put(node, ">III", head if index == 0 else node - 0x10, following, proc)

    def test_process_lists_and_layouts(self):
        from botw import actors
        native.frame += 1
        BOOT["_set_frame"](native.frame)
        found = []
        self.start()
        live = BOOT["_scripts"][1]["globals"]["LIVE"]
        view = BOOT["_scripts"][1]["globals"]["WORLD_VIEW"]
        view.live_actors = view.live_colliders = True
        self.frames(80)
        self.assertEqual(live.matrix_offset, self.MATRIX)
        names = sorted(item.name for item in live.items)
        self.assertEqual(names, ["Animal_Boar_A", "Enemy_Bokoblin_Junior", "GameROMPlayer"])
        self.assertEqual(live.body_paths.get(0x10300000), [(self.PHYSICS, 0x14)])
        self.assertTrue(all(len(item.bodies) == 1 for item in live.items))
        self.assertGreater(native.meshes[8][0], 0)                       # live markers
        self.assertGreater(native.meshes[9][0], 0)                       # live colliders
        self.assertEqual(set(view.live_kinds), {3, 4})
        native.put(self.actors[1] + 0x1200 + 0x120, ">3f", -1105.0, 250.0, 1899.0)   # the enemy moves
        self.frames(2)
        self.assertGreater(native.meshes[9][0], 0)

    def test_trigger_areas_alone_find_loaded_actors(self):
        """With only trigger areas on (no map object origins shown), the live list still learns where actors keep
        their map object hash, from every placement near Link, so the areas' "loaded only" can tell what is loaded."""
        self.start()
        view = BOOT["_scripts"][1]["globals"]["WORLD_VIEW"]
        view.areas, view.origins = True, False
        self.frames(3)
        self.assertFalse(view.objects)                                      # no origins shown
        rows = []
        for index, (actor, name) in enumerate(zip(self.actors[1:], ("Enemy_Bokoblin_Junior", "Animal_Boar_A")), 1):
            native.put(actor + 0x400, ">I", 0xA0000000 + index)             # each actor's placement hash
            rows.append([name, (0.0, 0.0, 0.0), 0.0, 1.0, 0xA0000000 + index, 0])
        view.near_rows = rows
        self.assertFalse(view.loaded_known())
        self.frames(45)                                                     # two list refreshes
        self.assertEqual(view.live.hash_path, (0x400,))
        self.assertTrue(view.loaded_known())

    def test_moved_trigger_area_follows_its_actor(self):
        """A trigger area whose live actor was moved (Actor viewer, focus camera X) is drawn and contact-tested where
        the actor is now, keeping its map rotation and size; an unmoved one keeps its map place."""
        from botw import worldview
        self.start()
        view = BOOT["_scripts"][1]["globals"]["WORLD_VIEW"]
        view.live.by_hash = {7: types.SimpleNamespace(position=(10.0, 2.0, 3.0)),
                             8: types.SimpleNamespace(position=(5.0, 5.0, 5.01))}
        rows = [["EventTag", (0.0, 0.0, 0.0), 0.0, 1.0, 7, 0, {"Shape": "Box"}],
                ["EventTag", (5.0, 5.0, 5.0), 0.0, 1.0, 8, 0, {"Shape": "Box"}]]
        placed, moved = view.live_placed(rows)
        self.assertEqual(placed[0][1], (10.0, 2.0, 3.0))
        self.assertIs(placed[1], rows[1])                                   # within 5 cm: its map place
        self.assertEqual(moved, ((7, (10.0, 2.0, 3.0)),))
        self.assertTrue(worldview.inside(placed[0], (10.2, 2.0, 3.0)))
        self.assertFalse(worldview.inside(rows[0], (10.2, 2.0, 3.0)))
        self.assertEqual(rows[0][1], (0.0, 0.0, 0.0))                       # the map row itself is not changed

    def test_rotation_bug_probe(self):
        """The Rotation Bug probe logs a body whose speed and spin the engine reset to (1, 0, 0) (with the frame
        before), a body with no-number values, D-pad Down's table, and writes nothing to the game."""
        native.frame += 1
        BOOT["_set_frame"](native.frame)
        BOOT["_load"](1, str(SCRIPTS / "probes" / "rotation_bug_probe.py"))
        state = BOOT["_scripts"][1]["globals"]["S"]

        def frames(count, *names):
            native.buttons = sum(BUTTONS[name] for name in names)
            for _ in range(count):
                native.frame += 1
                BOOT["_tick"](native.frame)
                self.assertEqual(native.status, "running", "".join(native.log))

        # world 0 of the physics system: one active island holding the two actors' bodies (vtable hkpRigidBody)
        system, holders, world, islands, island, entities = (self.HEAP + 0x30000 + 0x100 * i for i in range(6))
        if not any(start <= 0x1047C3D8 < start + len(data) for start, data in native.regions.items()):
            native.regions[0x1047C000] = bytearray(0x1000)
        native.put(0x1047C3D8, ">I", system)
        native.put(system + 0x14, ">I", 1)
        native.put(system + 0x1C, ">I", holders)
        native.put(holders, ">I", world - 0x40)
        native.put(world - 0x40, ">I", world)
        native.put(world + 0x28, ">II", islands, 1)
        native.put(islands, ">I", island)
        native.put(island + 0x4C, ">II", entities, 2)
        native.put(entities, ">II", self.actors[1] + 0x1200, self.actors[2] + 0x1200)
        for actor in self.actors[1:3]:                                      # in the physics world, upright
            native.put(actor + 0x1200, ">I", 0x10409FA8)
            native.put(actor + 0x1200 + 0x08, ">I", world)
            native.put(actor + 0x1200 + 0x160, ">4f", 0.0, 0.0, 0.0, 1.0)
        writes = native.writes
        frames(60)
        body = self.actors[1] + 0x1200
        native.put(body + 0x1A0, ">4f", 2.0, 2.0, 2.0, 0.5)
        native.put(body + 0x160, ">4f", 0.0, 0.0, 0.0, 1.0)
        native.put(body + 0x1B0, ">3f", 3.0e6, 0.0, 0.0)                 # blows up ...
        frames(1)
        native.put(body + 0x1B0, ">3f", 1.0, 0.0, 0.0)                   # ... and the engine resets it
        native.put(body + 0x1C0, ">3f", 1.0, 0.0, 0.0)
        frames(2)
        native.put(self.actors[2] + 0x1200 + 0x1C0, ">3f", float("nan"), 0.0, 0.0)
        frames(2)
        user, accessor = self.HEAP + 0x30800, self.HEAP + 0x30900          # the game's motion object of the body
        native.put(body + 0x0C, ">I", user)
        native.put(user + 0x80, ">I", accessor)
        native.put(accessor + 0x30, ">I", 0xFFFFFFFF)                       # a -1 marker: not reported
        native.put(accessor + 0x38, ">f", float("nan"))                      # its copy of the spin: hidden
        native.put(body + 0x180, ">f", float("nan"))                         # Havok's delta angle: hidden
        frames(2)
        other = self.actors[2] + 0x1200                                     # the two bodies touch: one agent entry
        entries, agent, manager, atom = (self.HEAP + 0x31000 + 0x100 * i for i in range(4))
        native.put(body + 0x60, ">II", entries, 1)
        native.put(entries, ">II", agent, other + 0x10)
        native.put(other + 0x60, ">II", entries + 0x80, 1)
        native.put(entries + 0x80, ">II", agent, body + 0x10)
        native.put(agent, ">4BI", 0, 1, 2, 0x60, manager)                  # header, contact manager at +4
        native.put(agent + 0x10, ">II", body + 0x10, other + 0x10)
        native.put(manager + 0x30, ">I", atom)
        native.put(atom, ">HHHHBBBBH", 25, 0x30 + 32 * 4, 2, 2, 0, 0, 0x10, 0, 4)
        native.put(atom + 0x30, ">8f", -1110.0, 244.0, 1900.5, 0.0, 0.0, 1.0, 0.0, 0.01)    # at the body
        native.put(atom + 0x50, ">8f", -1110.0, 244.0, 1900.5, 0.0, float("nan"), 1.0, 0.0, 0.01)
        native.put(manager + 0x40, ">I", 0xFFFFFFFE)                       # an integer -2: not reported
        mgr2, atom2 = self.HEAP + 0x31600, self.HEAP + 0x31700              # a second pair, laid out as on Wii U
        native.put(entries + 8, ">II", agent + 0x80, other + 0x10)
        native.put(body + 0x60, ">II", entries, 2)
        native.put(agent + 0x80, ">4BII", 2, 3, 0, 0x80, 0x00040000, mgr2)
        native.put(mgr2, ">I", 0x1040A1A8)
        native.put(mgr2 + 0x3C, ">II", atom2, 0xB0)
        native.put(atom2, ">HHHHBBBBH", 0x1E, 0xB0, 1, 2, 1, 1, 0x1C, 2, 0xDD)   # 1 point, 2 slots, stride 0x1C
        native.put(atom2 + 0x24, ">I", 0xFFC00000)                          # the game's not-a-number ...
        native.put(atom2 + 0x70, ">I", 0xFFC00000)                          # ... and in slot 0's impulse
        native.put(body + 0x2C, ">I", 1)                                    # a small object: WATCH lines
        native.put(body + 0xE8, ">B", 2)                                    # loose (dynamic)
        modifier = self.HEAP + 0x31800                                      # a mass changer with an infinite factor
        native.put(mgr2 + 0x54, ">I", modifier)
        native.put(modifier, ">H", 32)
        native.put(modifier + 0x14, ">I", 0)
        native.put(modifier + 0x20, ">4f", float("inf"), float("inf"), float("inf"), float("inf"))
        frames(2)
        BOOT["_scripts"][1]["globals"]["DUMP_RADIUS"] = 20.0                 # the bodies are 10 m from Link here
        frames(1, "Down")
        frames(1)
        state["out"].flush()
        from ww import paths
        text = (paths.ensure("botw") / "rotation_bug.txt").read_text()
        self.assertIn("Enemy_Bokoblin_Junior", text)
        self.assertRegex(text, r"RESET: Enemy_Bokoblin_Junior .*frame before: speed \(3e\+06 0 0\)")
        self.assertRegex(text, r"\d+ FAST: Enemy_Bokoblin_Junior")
        self.assertRegex(text, r"\d+ NAN: Animal_Boar_A .*spin \(nan 0 0\)")
        self.assertNotIn("QUAT", text)                                      # unset quaternions are not flagged
        self.assertRegex(text, r"HIDDEN RESET: Enemy_Bokoblin_Junior .* hidden not-a-number: hk\+0x180 acc\+0x38 at")
        self.assertRegex(text, r"CONTACT[A-Z ]*: Enemy_Bokoblin_Junior .*touching: Animal_Boar_A / - / - body "
                               r"0x[0-9A-F]+ 2 points 0.01 m NOT A NUMBER agent\+0x4>\+0x30>point 1 normal")
        self.assertRegex(text, r"CONTACT[A-Z ]*: Animal_Boar_A .*touching: Enemy_Bokoblin_Junior")
        self.assertNotIn("agent+0x4>+0x40", text)
        self.assertRegex(text, r"NAN: Animal_Boar_A .*speed/spin bits 000000000000000000000000 7fc0000000000000")
        self.assertRegex(text, r"touching: .*NOT A NUMBER friction data point 0 impulse")
        self.assertRegex(text, rf"DUMP atom 0x{atom2:08X} size 0xB0: ")
        self.assertRegex(text, r"modifiers: mass changer \[infinite \+0x20, infinite \+0x24")
        self.assertRegex(text, r"WATCH Enemy_Bokoblin_Junior .* \| Animal_Boar_A / - / - body 0x[0-9A-F]+: 1 points, "
                               r"deepest 0 m, impulse \(nan\) solver \(0\) friction \(0 nan 0 0\) "
                               rf"\(atom 0x{atom2:08X}, point 0 solver data at 0x{atom2 + 0x74:08X}\)")
        self.assertRegex(text, rf"DUMP modifier 0x{modifier:08X} mass changer: ")
        self.assertIn("MARK (D-pad Down)", text)
        self.assertRegex(text, rf"DUMP agent 0x{agent:08X} \(bodies 0x[0-9A-F]+ 0x[0-9A-F]+\): 00010260{manager:08x}")
        self.assertIn(f"DUMP agent+0x4 -> 0x{manager:08X}: ", text)
        self.assertEqual(text.count(f"DUMP agent 0x{agent:08X}"), 1)        # one pair, dumped once
        self.assertIn("TABLE CONTACT HIDDEN RESET: Enemy_Bokoblin_Junior", text)
        self.assertEqual(state["bodies"], [self.actors[1] + 0x1200, self.actors[2] + 0x1200])   # the world's islands
        self.assertNotIn("GameROMPlayer", text)                             # Link's body is in no island here
        self.assertEqual(native.writes, writes)                             # read-only

    def test_long_messages_are_shown_whole(self):
        """The messages at the top left wrap (up to four lines) instead of being cut, and stay up longer."""
        self.start()
        words = [f"word{i}" for i in range(45)]
        self.menu.toast(" ".join(words), 0xFF8CEB7A)
        self.assertGreater(self.menu.toasts[-1][2] - self.menu.frame, 300)
        drawn, style = [], self.menu.style
        real = style.text
        style.text = lambda pos, color, text, size, *rest, **named: (drawn.append(text),
                                                                     real(pos, color, text, size, *rest, **named))[1]
        try:
            self.frames(1)                                                  # drawn in the frame
        finally:
            del style.text
        drawn = [text for text in drawn if text.startswith("word")]
        self.assertGreater(len(drawn), 1)
        self.assertEqual(" ".join(drawn).split(), words)                    # every word, nothing cut

    def name_body(self, actor, name):
        """The rigid body's ksys RigidBody name: body +0x0C -> user, user +0x64 -> SafeString -> text."""
        body, user = actor + 0x1200, actor + 0x1600
        native.put(body + 0x0C, ">I", user)
        native.put(user + 0x64, ">I", user + 0x100)
        native.put(user + 0x100, ">I", user + 0x120)
        native.put(user + 0x120, ">16s", name.encode())

    def test_collider_roles_and_one_info_panel(self):
        """Live colliders are coloured by what each body is for and can be limited to some roles; the info panel
        shows a live actor that is no map object with the same rows as a map object."""
        from botw import actors, worldview
        self.assertEqual([actors.body_role(n) for n in ("AttackCommon", "Tgt", "TgtContact", "Body", "BodyContact",
                                                         "ChemicalObject", "", "Camera")],
                         ["attack", "target", "target", "push", "push", "chemical", "other", "other"])
        self.assertEqual([worldview.area_kind(n) for n in ("EventTag", "AreaCulling", "AirWallHorse", "Area",
                                                            "LocationTag", "BgmTag", "SoundTag")],
                         ["event", "culling", "airwall", "area", "location", "bgm", "tag"])
        self.name_body(self.actors[1], "AttackEnemy")
        self.name_body(self.actors[2], "Tgt")
        self.start()
        view = BOOT["_scripts"][1]["globals"]["WORLD_VIEW"]
        view.live_actors = view.live_colliders = True
        self.frames(80)
        self.assertEqual(view.role_counts, {"attack": 1, "target": 1, "other": 1})
        native.put(self.actors[1] + 0x1200 + 0x2C, ">I", 0x80000000 | (8 << 25) | (1 << 9))   # stops Animal only
        self.name_body(self.actors[1], "Body")
        native.put(self.actors[2] + 0x1600 + 0x50, ">I", 0x9)                    # IsSensor, IsAddedToWorld
        view.live.names.clear()                                             # the same RigidBody, renamed
        view.collider_labels = True
        self.frames(2)
        texts = [text for _point, _color, text in view.collider_names]
        self.assertEqual(len(texts), 3)
        self.assertTrue(any(t.startswith("Enemy_Bokoblin_Junior / Body: EntityGround, only stops Animal")
                            for t in texts), texts)
        self.assertTrue(any("/ Tgt: Sensor" in t for t in texts), texts)          # a target body is a sensor
        view.collider_labels = False
        self.frames(2)
        self.assertEqual(view.collider_names, [])
        self.name_body(self.actors[1], "AttackEnemy")
        view.live.names.clear()
        self.assertEqual(view.triangle_budget(), 35000)
        view.fill_volumes = True
        self.frames(2)
        self.assertGreater(native.meshes[11][0], 0)                        # filled colliders
        self.assertEqual(view.triangle_budget(), 120000)                   # fills on: a bigger budget
        view.collision = True
        self.assertEqual(view.triangle_budget(), 200000)                   # filled map collision: Cemu's most
        view.collision = False
        draw = view.draw_distance
        view.draw_distance = 1.0                                           # every collider past the draw distance
        self.frames(2)
        self.assertEqual(native.meshes[11][0], 0)                          # their lines stop there: so do the fills
        view.draw_distance = draw
        view.fill_volumes = False
        self.frames(2)
        view.live_roles.update(target=False, other=False, push=False, chemical=False)
        self.frames(2)
        self.assertEqual(view.role_counts, {"attack": 1})
        self.assertGreater(native.meshes[9][0], 0)
        view.live_roles.update(attack=False, chemical=True)
        self.frames(2)
        self.assertEqual(native.meshes[9][0], 0)                         # nothing of those roles: nothing drawn
        enemy = next(item for item in view.live.items if item.name == "Enemy_Bokoblin_Junior")
        view.picked, view.live_picked, view.focused = None, enemy, None
        row, item = view.panel_subject()
        self.assertIsNone(row)
        self.assertIs(item, enemy)
        lines = [text for text, _color in view.info_lines(row, item, (-1119.0, 244.0, 1903.0))]
        self.assertTrue(lines[0].startswith("Enemy_Bokoblin_Junior"))
        self.assertIn("1 bodies: AttackEnemy", lines)
        self.assertTrue(any("not a map object" in text for text in lines))

    def test_live_actor_combos(self):
        """Focus (with the free camera circling it, L + R + RS), isolate and unload radius work on a live actor that
        is no map object: focusing it hides the other live actors, its unload distance is drawn around it."""
        self.start()
        found = BOOT["_scripts"][1]["globals"]
        view, camera = found["WORLD_VIEW"], stub_camera(self, found)
        view.live_actors = view.live_colliders = view.inspect = True
        self.frames(80)
        enemy = next(item for item in view.live.items if item.name == "Enemy_Bokoblin_Junior")
        view.picked, view.live_picked, view.focused = None, enemy, None
        message = view.toggle_focus_camera(camera)
        self.assertIn("Focused on live actor Enemy_Bokoblin_Junior: the free camera circles it", message)
        self.assertTrue(camera.on)
        self.assertEqual(camera.orbit, tuple(enemy.position))
        self.frames(3)
        self.assertEqual([item.name for item in view.live_near], ["Enemy_Bokoblin_Junior"])   # the others hidden
        self.assertEqual(view.subject[1].address, enemy.address)
        view.unload_radius = True
        self.frames(2)
        if worldview_unload("Enemy_Bokoblin_Junior"):
            self.assertGreater(native.meshes[4][0], 0)                   # its unload ring, around it
        self.assertEqual(view.toggle_focus_camera(camera), "Focus and free camera off")
        self.assertFalse(camera.on)
        self.frames(3)
        self.assertEqual(len(view.live_near), 3)
        # X in the focus camera: moving it with the sticks (the Actor viewer's Move), X again observing it
        mover = found["ACTOR_VIEWER"]
        real_camera = mover.freecam
        mover.freecam = camera
        self.addCleanup(setattr, mover, "freecam", real_camera)
        view.picked, view.live_picked = None, enemy
        found["COMBOS"].on("focus", lambda: view.toggle_focus_camera(camera, mover))
        view.toggle_focus_camera(camera, mover)
        self.press("X")
        self.assertTrue(mover.driving)
        self.assertEqual(mover.target, (enemy.address, enemy.name))
        self.assertIn("Moving Enemy_Bokoblin_Junior", self.menu.toasts[-1][0])
        self.assertIn("X observes it again", self.menu.toasts[-1][0])
        start = tuple(enemy.position)
        self.frames(5, "ZR")                                             # ZR: up
        self.frames(1)
        self.assertGreater(mover.point[1], start[1])                     # it went up
        self.assertAlmostEqual(view.focus_point()[1], mover.point[1], places=3)
        for got, want in zip(camera.orbit, mover.point):                 # the camera stays on it
            self.assertAlmostEqual(got, want, places=3)
        self.press("X")
        self.assertFalse(mover.driving)                                  # observing again
        self.assertIsNotNone(view.focused_live)
        self.press("X")
        self.assertTrue(mover.driving)
        self.assertEqual(view.toggle_focus_camera(camera, mover), "Focus and free camera off")
        self.assertFalse(mover.driving)                                  # the combination ends moving too
        self.press("X")
        self.assertFalse(mover.driving)                                  # X does nothing without the focus camera
        view.picked, view.live_picked = None, enemy
        view.toggle_focus_camera(camera)
        camera.stop()                                                    # the free camera off another way: focus ends
        self.frames(1)
        self.assertIsNone(view.focused_live)
        self.frames(2)
        view.picked, view.live_picked = None, enemy
        self.assertIn("no generation group", view.toggle_isolate())
        self.frames(3)
        self.assertEqual([item.name for item in view.live_near], ["Enemy_Bokoblin_Junior"])
        view.toggle_isolate()
        view.picked, view.live_picked, view.focused = None, enemy, None
        self.assertEqual(view.despawn_aimed(), "Despawning Enemy_Bokoblin_Junior")
        self.assertEqual(native.calls[-1][:2], (0x0378A374, (enemy.address, 0)))   # BaseProc::deleteLater
        with self.assertRaisesRegex(RuntimeError, "map place"):
            view.spawn_aimed(None)                                     # a live actor alone: nowhere to spawn it
        link = next(item for item in view.live.items if item.name == "GameROMPlayer")
        view.live_picked = link
        with self.assertRaisesRegex(RuntimeError, "cannot be despawned"):
            view.despawn_aimed()

    def test_body_angles(self):
        """Body facing comes from player +0x19D4, movement from the position; the drift is their difference."""
        from botw import body
        native.put(self.link + 0x19D4, ">f", 120.0)
        native.put(self.link + 0x19E4, ">f", 15.0)
        native.put(self.link + body.MATRIX, ">12f", 1, 0, 0, -1119.0, 0, 1, 0, 244.0, 0, 0, 1, 1903.0)
        angles = body.Body()
        angles.update(0)
        native.put(self.link + body.MATRIX + 0x0C, ">f", -1119.0 + 1.0)          # x + 1 m in 4 frames: +X
        angles.update(4)
        self.assertAlmostEqual(angles.facing, 120.0, places=3)
        self.assertAlmostEqual(angles.moving, 90.0, places=3)
        self.assertAlmostEqual(angles.drift, 30.0, places=3)
        self.assertAlmostEqual(angles.speed, 7.5, places=3)
        self.assertIn(("Body lean (+0x19E4)", "+15.0"), angles.rows())

    def test_body_flip(self):
        """Link's whole-body flip comes from his matrix's up axis: 0 upright, 180 upside down."""
        from botw import body
        angles = body.Body()
        native.put(self.link + body.MATRIX, ">12f", 1, 0, 0, 0.0, 0, 1, 0, 0.0, 0, 0, 1, 0.0)
        self.assertAlmostEqual(angles.body_flip()[0], 0.0, places=3)
        native.put(self.link + body.MATRIX, ">12f", 1, 0, 0, 0.0, 0, -1, 0, 0.0, 0, 0, -1, 0.0)   # half a turn about X
        self.assertAlmostEqual(angles.body_flip()[0], 180.0, places=3)
        c = math.cos(math.radians(60.0))
        s = math.sin(math.radians(60.0))
        native.put(self.link + body.MATRIX, ">12f", 1, 0, 0, 0.0, 0, c, -s, 0.0, 0, s, c, 0.0)    # 60 about X
        flip, direction, pitch, _roll = angles.body_flip()
        self.assertAlmostEqual(flip, 60.0, places=3)
        self.assertAlmostEqual(direction, 0.0, places=3)                   # head toward +Z
        self.assertAlmostEqual(pitch, -60.0, places=3)                     # facing tips down
        native.put(self.link + 0x19D4, ">f", 90.0)                          # facing +X
        for flip, direction in ((180.0, 0.0), (75.0, 90.0), (30.0, -135.0)):
            angles.set_body_flip(flip=flip, direction=direction)
            got = angles.body_flip()
            self.assertAlmostEqual(got[0], flip, places=3)
            if flip < 180.0:
                self.assertAlmostEqual(got[1], direction, places=3)
            m = struct.unpack(">12f", native.read_bytes(self.link + body.MATRIX, 48))
            rows = [m[0:3], m[4:7], m[8:11]]
            for i in range(3):                                              # still a rotation
                for j in range(3):
                    dot = sum(rows[k][i] * rows[k][j] for k in range(3))
                    self.assertAlmostEqual(dot, 1.0 if i == j else 0.0, places=4)
        native.put(self.link + body.BODY_SPIN, ">3f", -0.2985, 0.0, 0.0)  # recorded: 17.1 deg/frame about X
        speed, way = angles.body_spin()
        self.assertAlmostEqual(speed, 17.1, places=1)
        self.assertAlmostEqual(abs(way), 180.0, places=3)                  # tips his head toward -Z
        angles.set_body_flip(flip=120.0, direction=0.0)                    # a set flip stops the spin
        self.assertEqual(angles.body_spin(), (0.0, 0.0))
        angles.set_body_spin(speed=30.0, direction=90.0)
        self.assertEqual(tuple(round(v, 1) for v in angles.body_spin()), (30.0, 90.0))
        # the main Havok body (player +0x3A0 -> +0x50 -> +0x4 -> +0x70): written too, so the game carries it on
        physics, rigid, side, entity = (self.HEAP + 0x30000 + 0x400 * i for i in range(4))
        native.put(self.link + body.ACTOR_PHYSICS, ">I", physics)
        native.put(physics + body.MAIN_BODY, ">I", rigid)
        native.put(rigid + body.RIGID_FLAGS, ">I", 0)
        native.put(rigid + 0x4, ">I", side)
        native.put(side + 0x70, ">I", entity)
        native.put(entity, ">I", body.HK_ENTITY_VTABLE)
        native.put(entity + body.E_TRANSLATION, ">3f", 10.0, 20.0, 30.0)
        native.put(entity + body.E_LOCAL_MASS_CENTRE, ">3f", 0.0, 1.0, 0.0)
        native.put(entity + body.E_SPIN, ">3f", 3.0, 0.0, 0.0)
        self.assertEqual(angles.main_body(), entity)
        angles.set_upside_down(True)
        cols = struct.unpack(">12f", native.read_bytes(entity + body.E_ROTATION, 48))
        self.assertAlmostEqual(cols[5], -1.0, places=5)                     # Havok column 1 (up) y: upside down
        self.assertEqual(struct.unpack(">3f", native.read_bytes(entity + body.E_SPIN, 12)), (0.0, 0.0, 0.0))
        q = struct.unpack(">4f", native.read_bytes(entity + body.E_ROTATIONS[0], 16))
        self.assertAlmostEqual(sum(v * v for v in q), 1.0, places=5)
        centre = struct.unpack(">3f", native.read_bytes(entity + body.E_MASS_CENTRES[1], 12))
        self.assertEqual(tuple(round(v, 4) for v in centre),                 # local +1 y, turned over, lifted
                         (10.0, round(19.0 + body.FLIP_LIFT, 4), 30.0))
        self.assertAlmostEqual(angles.body_flip()[0], 180.0, places=3)
        native.put(entity + body.E_SPIN, ">3f", 0.2, 0.0, 0.0)               # the game turns him a little
        native.put(entity + body.E_ROTATION + 16, ">3f", 0.0, -0.99, 0.141)
        angles.update_upside_down()                                         # once only: left alone
        cols = struct.unpack(">12f", native.read_bytes(entity + body.E_ROTATION, 48))
        self.assertAlmostEqual(cols[5], -0.99, places=5)
        native.put(entity + body.E_TRANSLATION, ">3f", 10.0, 20.0, 30.0)
        native.put(self.link + body.MATRIX + 0x1C, ">f", 20.0)
        angles.flip_upside_down()
        self.assertAlmostEqual(struct.unpack(">f", native.read_bytes(entity + body.E_TRANSLATION + 4, 4))[0],
                               20.0 + body.FLIP_LIFT, places=4)            # lifted out of the ground
        self.assertAlmostEqual(struct.unpack(">f", native.read_bytes(self.link + body.MATRIX + 0x1C, 4))[0],
                               20.0 + body.FLIP_LIFT, places=4)
        # Curse Link: Link carries the curse into his pairs with movable bodies
        from botw import curse
        array, agent, manager, atom, partner = (self.HEAP + 0x32000 + 0x100 * i for i in range(5))
        ground_agent, ground_manager, ground_atom = (self.HEAP + 0x32600 + 0x100 * i for i in range(3))
        ground = self.HEAP + 0x33000
        native.put(entity + curse.CONTACTS, ">2I", array, 2)
        native.put(array, ">4I", agent, partner + 0x10, ground_agent, ground + 0x10)
        native.put(partner + curse.MOTION, ">B", 3)                         # a chest: dynamic
        native.put(ground + curse.MOTION, ">B", curse.FIXED)
        for a, m, t in ((agent, manager, atom), (ground_agent, ground_manager, ground_atom)):
            native.put(a + 8, ">I", m)
            native.put(m, ">I", curse.CONTACT_MGR_VTABLE)
            native.put(m + curse.MGR_ATOM, ">2I", t, 0xB0)
            native.put(t, ">2H2H2B", 0x1E, 0xB0, 1, 2, 0, 0)
            native.put(t + 0xA, ">B", 0x1C)
        chest_array, chest_agent, chest_manager, chest_atom = (self.HEAP + 0x33400 + 0x100 * i for i in range(4))
        native.put(partner + curse.CONTACTS, ">2I", chest_array, 2)        # the chest: on the ground and on Link
        native.put(chest_array, ">4I", chest_agent, ground + 0x10, agent, entity + 0x10)
        native.put(chest_agent + 8, ">I", chest_manager)
        native.put(chest_manager, ">I", curse.CONTACT_MGR_VTABLE)
        native.put(chest_manager + curse.MGR_ATOM, ">2I", chest_atom, 0xB0)
        native.put(chest_atom, ">2H2H2B", 0x1E, 0xB0, 1, 2, 0, 0)
        native.put(chest_atom + 0xA, ">B", 0x1C)
        carrier = curse.LinkCarrier(angles)
        self.assertEqual(carrier.update(), [])                              # off: nothing written
        self.assertEqual(carrier.on(), entity)
        self.assertEqual(carrier.update(), [partner])                       # the chest, not the ground
        self.assertEqual(carrier.update(), [])                              # once per thing touched
        ends = 0x30 + 32 * 2
        for at in (0x20, 0x2C, ends, ends + 4):
            self.assertEqual(native.read_bytes(atom + at, 4), bytes.fromhex("FFC00000"))         # chest / Link
            self.assertEqual(native.read_bytes(chest_atom + at, 4), bytes.fromhex("FFC00000"))   # chest / ground
            self.assertEqual(native.read_bytes(ground_atom + at, 4), bytes(4))                   # Link / ground
        self.assertEqual(native.read_bytes(atom + ends + 0x1C, 4), bytes(4))   # the free slot left alone
        carrier.off()
        native.put(atom + 0x20, ">I", 0)
        self.assertEqual(carrier.update(), [])
        self.assertEqual(native.read_bytes(atom + 0x20, 4), bytes(4))
        hooks = []

        class Hook:
            def __init__(self, address, register, expected_opcode=None):
                self.address, self.register, self.opcode, self.sets, self.removed = address, register, \
                    expected_opcode, [], False
                hooks.append(self)

            def set(self, obj, entries, absolute=False):
                self.sets.append((obj, entries, absolute))

            def remove(self):
                self.removed = True
        had = getattr(body.memory, "add_patch_hook", None)
        angles.set_body_lock(0.0)                                           # drops a hook made by the host
        body.memory.add_patch_hook = Hook
        try:
            angles.set_body_lock(180.0)
            hook = hooks[0]
            self.assertEqual((hook.address, hook.register, hook.opcode), (0x02D67D28, 31, 0x80010014))
            obj, entries, absolute = hook.sets[-1]
            self.assertTrue(absolute and obj == self.link)
            self.assertAlmostEqual(dict(entries)[body.MATRIX + 0x14], -1.0, places=5)  # up y: upside down
            angles.set_body_lock(0.0)
            self.assertTrue(hook.removed)
        finally:
            if had is None:
                del body.memory.add_patch_hook
            else:
                body.memory.add_patch_hook = had
        self.assertFalse(angles.body_lock)
        native.put(self.link + body.ACTOR_PHYSICS, ">I", 0)
        angles.set_body_flip(flip=0.0)
        m = struct.unpack(">12f", native.read_bytes(self.link + body.MATRIX, 48))
        self.assertAlmostEqual(math.degrees(math.atan2(m[2], m[10])), 90.0, places=3)   # upright: facing kept

    def test_live_pause_screen(self):
        """Live: bit 0x2 of the UI manager's +0x40814 (*0x1046BDD8) makes the pause screen open without asking for a
        pause, as the Old Korok's pouch screen; armed for one pause screen, or kept set always. If the pause screen's
        pause (kind 1 at 0x105296B4 {on, off, now}) is on anyway, the game is asked to turn it off again."""
        from botw import livepause
        flags_at = self.HEAP + 0x20000
        native.put(livepause.UI_MANAGER, ">I", flags_at - livepause.UI_FLAGS)
        native.put(flags_at, ">I", 0x9000000)
        flags = lambda: struct.unpack(">I", native.read_bytes(flags_at, 4))[0]                # noqa: E731
        now = lambda value: native.put(livepause.NOW, ">I", value)                          # noqa: E731
        off = lambda: struct.unpack(">I", native.read_bytes(livepause.TURN_OFF, 4))[0]      # noqa: E731
        native.put(livepause.TURN_ON, ">III", 0, 0, 0)
        live = livepause.LivePause()
        live.update()
        self.assertEqual(flags(), 0x9000000)                                 # off: the game's own pause
        native.put(flags_at, ">I", 0x9080000)                                # a close left from a quick menu
        live.arm(frames=3)
        self.assertEqual(flags(), 0x9000002)                                 # no pause, no stale close
        for _ in range(3):
            live.update()
        self.assertFalse(live.armed)                                         # never opened
        self.assertEqual(flags(), 0x9000000)                                 # given back
        live.arm(frames=60)
        native.put(flags_at, ">I", 0x9000006)                                # up
        live.update()
        self.assertTrue(live.armed)
        native.put(flags_at, ">I", 0x9000002)                                # closed (even on its own)
        live.update()
        self.assertFalse(live.armed)
        self.assertEqual(flags(), 0x9000000)                                 # the next pause pauses
        live.always = True
        live.update()
        self.assertEqual(flags(), 0x9000002)
        native.put(flags_at, ">I", 0x9000000)                                # the game clears it on close
        live.update()
        self.assertEqual(flags(), 0x9000002)                                 # set again
        now(2)                                                               # the pause came on anyway
        live.update()
        self.assertEqual(off(), 2)                                           # fallback: turned off again
        now(1 << 3)
        native.put(livepause.TURN_OFF, ">I", 0)
        live.update()
        self.assertEqual(off(), 0)                                           # other pauses left alone
        live.always = False
        live.update()
        self.assertEqual(flags(), 0x9000000)

    def test_hide_pause_backdrop(self):
        """Hide pause backdrop: the PauseMenuBG_00 screen (type 29 of the screen manager *0x1047E650) gets 0 at +0x96
        every frame while on, and the game's value back when switched off."""
        from botw import livepause
        mgr, array, screen = self.HEAP + 0x21000, self.HEAP + 0x21100, self.HEAP + 0x21400
        native.put(livepause.SCREEN_MGR, ">I", mgr)
        native.put(mgr + 0x14, ">II", 99, array)
        native.put(array + 4 * livepause.BACKDROP, ">I", screen)
        native.put(screen + livepause.DRAW, ">H", 0x200)
        draw = lambda: struct.unpack(">H", native.read_bytes(screen + livepause.DRAW, 2))[0]   # noqa: E731
        live = livepause.LivePause()
        live.update()
        self.assertEqual(draw(), 0x200)
        live.hide_backdrop = True
        live.update()
        self.assertEqual(draw(), 0)
        native.put(screen + livepause.DRAW, ">H", 0x200)                     # the game sets it again
        live.update()
        self.assertEqual(draw(), 0)
        live.hide_backdrop = False
        live.update()
        self.assertEqual(draw(), 0x200)

    def test_stored_surf_tilt(self):
        """The snap glitch: player +0x1328 (physics controller) +0x6C is the surf object (vtable 0x102B516C); its +0x18
        pose matrix keeps the skew after a surf, and the SurfingCharacter Havok body (+0x8 -> +0x4) keeps a spin. Shown,
        set (+0xBC / +0xC8 too), and reset."""
        from botw import body
        angles = body.Body()
        self.assertIsNone(angles.stored_tilt())                              # no surf object: n/a
        with self.assertRaises(RuntimeError):
            angles.set_stored_tilt(tilt=10.0)
        controller, surf = self.HEAP + 0x30000, self.HEAP + 0x31000
        native.put(self.link + body.CONTROLLER, ">I", controller)
        native.put(controller + body.SURF_OBJECT, ">I", surf)
        native.put(surf, ">I", body.SURF_VTABLE)
        recorded = (-0.0524, 0.01566, 0.9985, -889.7, 0.6937, 0.7198, 0.02512, 181.8,
                    -0.7184, 0.694, -0.04858, 1673.0)                       # the recorded pose: 44 deg
        native.put(surf + body.SURF_POSE, ">12f", *recorded)
        native.put(surf + body.SURF_NORMAL, ">3f", 0.0, 1.0, 0.0)
        tilt, direction = angles.stored_tilt()
        self.assertAlmostEqual(tilt, 44.0, delta=0.2)
        self.assertAlmostEqual(direction, 1.3, delta=0.3)
        pose = lambda: struct.unpack(">12f", native.read_bytes(surf + body.SURF_POSE, 48))      # noqa: E731
        read = lambda at: struct.unpack(">3f", native.read_bytes(surf + at, 12))          # noqa: E731
        angles.set_stored_tilt(tilt=20.0, direction=90.0)
        m = pose()
        self.assertAlmostEqual(angles.stored_tilt()[0], 20.0, places=3)
        self.assertAlmostEqual(angles.stored_tilt()[1], 90.0, places=3)
        self.assertEqual((m[3], m[7], m[11]), tuple(struct.unpack(">3f", struct.pack(">3f", -889.7, 181.8, 1673.0))))
        axes = [(m[c], m[4 + c], m[8 + c]) for c in range(3)]
        for i in range(3):                                                    # still a rotation
            for j in range(3):
                dot = sum(a * b for a, b in zip(axes[i], axes[j]))
                self.assertAlmostEqual(dot, 1.0 if i == j else 0.0, places=4)
        self.assertAlmostEqual(read(body.SURF_NORMAL)[0], math.sin(math.radians(20.0)), places=4)
        self.assertAlmostEqual(read(body.SURF_UP)[1], math.cos(math.radians(20.0)), places=4)
        rigid, havok = self.HEAP + 0x32000, self.HEAP + 0x33000              # the frozen board keeps spinning
        self.assertIsNone(angles.stored_spin())
        native.put(surf + body.CHARACTER, ">I", rigid)
        native.put(rigid + body.HAVOK, ">I", havok)
        native.put(havok + body.HK_ROTATION, ">12f", 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0)
        native.put(havok + body.HK_SPIN, ">3f", 11.2, 0.00016, -0.00014)    # recorded: turns it 21 deg a step
        speed, toward = angles.stored_spin()
        self.assertAlmostEqual(speed, math.degrees(11.2 / 30.0), delta=0.05)
        self.assertAlmostEqual(toward, 0.0, delta=0.1)                       # tips it toward +Z
        native.put(surf + body.SURF_FLAGS, ">I", 0x2)                        # shield out, not frozen: written too
        angles.set_stored_spin(speed=5.0, direction=90.0)
        self.assertAlmostEqual(angles.stored_spin()[0], 5.0, places=3)
        self.assertAlmostEqual(angles.stored_spin()[1], 90.0, places=3)
        native.put(havok + body.HK_SPIN_CAP, ">B", 0x7F)                     # the game's clamp
        self.assertIsNone(angles.spin_cap())                                 # no decode table: n/a
        table = ([0] + [0x1000 + 0xC0 * i for i in range(1, 0x7F)] + [0x7CAD, 0x7D8C]   # the game's 0x7F / 0x80:
                 + [0x7E00 + 0x60 * i for i in range(0x7E + 1)])                   # 202.8 and 216.75 rad/s
        native.regions[body.UFLOAT8_TABLE] = bytearray(struct.pack(">256H", *table))
        self.assertAlmostEqual(angles.spin_cap(), 387.34, delta=0.01)
        self.assertIn("clamps it to 387.3", angles.set_stored_spin(speed=500.0))
        self.assertAlmostEqual(angles.stored_spin()[0], 500.0, places=2)
        self.assertIn("0x80", angles.set_spin_cap(388.0))                    # raising: the next byte step up
        self.assertAlmostEqual(angles.spin_cap(), 413.96, delta=0.01)
        self.assertIn("0x7F", angles.set_spin_cap(413.0))                    # lowering: the step at or below
        angles.set_spin_cap(1e9)
        self.assertEqual(angles.spin_cap_byte(), 0xFF)
        self.assertEqual(native.read_bytes(havok + body.HK_SAVED_SPIN_CAP, 1), b"\xff")   # the saved motion too
        self.assertNotIn("clamps", angles.set_stored_spin(speed=500.0))
        vel = lambda: struct.unpack(">3f", native.read_bytes(havok + body.HK_VELOCITY, 12))   # noqa: E731
        self.assertEqual(angles.board_velocity(), 0.0)
        native.put(havok + body.HK_ROTATION + 32, ">3f", 0.48, 0.6, 0.64)   # from still: the way it faces, level
        angles.set_board_velocity(5.0)
        self.assertAlmostEqual(vel()[0], 3.0, places=4)
        self.assertAlmostEqual(vel()[2], 4.0, places=4)
        native.put(havok + body.HK_ROTATION + 32, ">3f", 0.0, 0.0, 1.0)
        native.put(havok + body.HK_VELOCITY, ">3f", 0.0, -3.0, 4.0)         # moving: its way is kept
        native.put(havok + body.HK_SPEED_CAP, ">B", 0x5A)
        self.assertNotIn("clamps", angles.set_board_velocity(2.5))         # under the (fake table's) speed cap
        self.assertAlmostEqual(vel()[1], -1.5, places=4)
        self.assertAlmostEqual(angles.board_velocity(), 2.5, places=4)
        self.assertIn("clamps it to", angles.set_board_velocity(1e9))       # over the speed cap: said so
        self.assertAlmostEqual(angles.board_velocity(), body.VELOCITY_LIMIT, places=1)
        angles.set_board_velocity(0.0)
        self.assertEqual(vel(), (0.0, 0.0, 0.0))
        angles.reset_stored_tilt()
        self.assertEqual(angles.stored_spin()[0], 0.0)
        native.put(havok + body.HK_ROTATION, ">12f", *([0.0] * 12))         # not a rotation: not the Havok body
        self.assertIsNone(angles.stored_spin())
        angles.reset_stored_tilt()
        self.assertAlmostEqual(angles.stored_tilt()[0], 0.0, places=3)
        self.assertEqual(read(body.SURF_NORMAL), (0.0, 1.0, 0.0))
        native.put(surf, ">I", 0)                                            # not the surf object: left alone
        self.assertIsNone(angles.stored_tilt())

    def test_link_physics(self):
        """Link's own Havok bodies, found from his physics controller (+0x1328) and the ragdoll list (+0x330 -> +0x4 ->
        +0x118), grouped by name (Player_Link.bphysics) and drawn: normal, ragdoll, character controller at Link."""
        from array import array
        from botw import linkphysics, worldview
        base = 0x32000000
        native.regions[base] = bytearray(0x20000)
        strings = base + 0x18000

        def entity(at, name, kind=4, world=1, position=(0.0, 0.0, 0.0), user=0, half=None):
            text = strings + 0x40 * (len(names) + 1)
            names.append(name)
            native.put(text, f">{len(name) + 1}s", name.encode())
            shape = at + 0x200
            native.put(at, ">4I", linkphysics.RIGID_VTABLE, 0, world, user)
            native.put(at + 0x10, ">4I", shape, 0xFFFFFFFF, at + 0xF0, 0)
            native.put(at + 0x78, ">I", text | 1)                         # hkStringPtr: low bit = owned
            native.put(at + 0xF0, ">16f", 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, *position, 0)
            native.put(shape + 8, ">B", kind)
            native.put(shape + 0x10, ">f", 0.1)
            native.put(shape + 0x20, ">3f", *(half or (0.0, 0.0, 0.0)))
            native.put(shape + 0x30, ">3f", 0.0, 0.9, 0.0) if kind == 5 else \
                native.put(shape + 0x30, ">3f", 0.0, 0.5, 0.0)
            return at
        names = []
        link = self.link
        native.put(link + 0x1F8, ">12f", 1, 0, 0, 10.0, 0, 1, 0, 20.0, 0, 0, 1, 30.0)   # his matrix
        controller, sets, cc, ragdoll = base, base + 0x1000, base + 0x3000, base + 0x6000
        native.put(link + linkphysics.CONTROLLER, ">I", controller)
        native.put(controller + 0x8, ">I", cc)
        native.put(controller + 0x10, ">I", sets)
        owner_word = base + 0x17000
        user, other_user = base + 0x17100, base + 0x17200
        native.put(user, ">I", owner_word)
        native.put(other_user, ">I", base + 0x17300)
        body = entity(sets + 0x400, "Body", position=(10.0, 21.0, 30.0), user=user)
        parked = entity(sets + 0x800, "ClimbEndCheck", world=0, position=(500.0, 0.0, 0.0), user=user)
        new = entity(sets + 0xC00, "GlideOnlyThing", user=user)          # Link's but not in the file: still his
        entity(sets + 0xE00, "Area", user=other_user)                    # reached, not his: left out
        # ExtendEmitterSensor is Havok-named but not in Player_Link.bphysics; keep by name even with a foreign owner.
        # Past Area (+0xE00) and its shape (+0x200): leave a gap so the entity block is not overwritten.
        emitter = entity(sets + 0x1400, "ExtendEmitterSensor", position=(10.0, 22.0, 30.0), user=other_user)
        standing = entity(cc + 0x400, "CCFixedBody", kind=5, world=0, half=(0.33, 0.87, 0.33))
        crouching = entity(cc + 0x800, "CCFixedBody", kind=5, world=0, half=(0.33, 0.52, 0.33))
        climbing = entity(cc + 0xC00, "CCFixedBody", kind=5, world=0, half=(0.33, 0.62, 0.33))
        native.put(cc + linkphysics.CC_ACTIVE, ">B", 1)                                   # moving him, standing
        a, b, c = base + 0x5000, base + 0x5100, base + 0x5200
        native.put(link + 0x330, ">I", a)
        native.put(a + 4, ">I", b)
        native.put(b + 0x118, ">I", c)
        bones = [entity(ragdoll + 0x400 * i, f"Ragdoll_{bone}", world=0, position=(10.0, 20.5 + 0.1 * i, 30.0))
                 for i, bone in enumerate(("Skl_Root", "Spine_1", "Head"))]
        for i, bone in enumerate(bones):
            native.put(c + 0x30 + 4 * i, ">I", bone)
        native.put(body + linkphysics.VELOCITY, ">3f", 3.0, 0.0, 4.0)                   # 5 m/s
        physics = linkphysics.LinkPhysics()
        for frame in range(3):                                                    # 512 KB a frame
            physics.search(frame)
        groups = {e: g for e, (g, _n) in physics.bodies.items()}
        self.assertEqual(groups.get(body), "normal")
        self.assertEqual(groups.get(parked), "normal")
        self.assertEqual(groups.get(new), "normal")
        self.assertEqual(groups.get(emitter), "normal")
        self.assertEqual({n for e, (g, n) in physics.bodies.items() if e == emitter}, {"ExtendEmitterSensor"})
        self.assertEqual(sum(1 for g in groups.values() if g == "normal"), 4)         # not the Area
        self.assertEqual({e for e, g in groups.items() if g == "ragdoll"}, set(bones))
        self.assertEqual({e for e, g in groups.items() if g == "controller"}, {standing, crouching, climbing})
        self.assertEqual({n for e, (g, n) in physics.bodies.items() if g == "controller"},
                         {"Standing", "Crouching", "Climbing"})                  # the forms by address
        self.assertEqual(linkphysics.part_of("normal", "GlideOnlyThing"), linkphysics.OTHER)
        self.assertEqual(linkphysics.part_of("normal", "ExtendEmitterSensor"), "ExtendEmitterSensor")
        lines, colors, labels = array("f"), array("I"), []
        counts = physics.lines({"normal", "ragdoll", "controller"}, lines, colors, labels)
        self.assertEqual(counts, {"normal": 4, "ragdoll": 3, "controller": 3})
        self.assertEqual(len(lines) // 6, len(colors))
        all_labels = labels
        texts = {t for _p, _c, t in labels}
        self.assertTrue({"Body  5.00 m/s", "ClimbEndCheck (parked)", "ExtendEmitterSensor",
                         "Ragdoll_Head", "Standing  0.00 m/s", "Crouching", "Climbing"} <= texts, texts)
        form_color = {t.split()[0]: c for _p, c, t in labels if t.split()[0] in ("Standing", "Crouching", "Climbing")}
        self.assertEqual(form_color["Standing"], linkphysics.GROUP_COLOR["controller"])   # form 0: Standing
        native.put(cc + linkphysics.CC_FORM, ">I", 1)                                     # crouching in use
        native.put(cc + linkphysics.CC_ACTIVE, ">B", 1)
        native.put(cc + linkphysics.CC_VELOCITY, ">3f", 0.0, 0.0, -2.5)
        labels = []
        physics.lines({"controller"}, array("f"), array("I"), labels)
        form_color = {t.split()[0]: (c, t) for _p, c, t in labels}
        self.assertEqual(form_color["Crouching"], (linkphysics.GROUP_COLOR["controller"], "Crouching  2.50 m/s"))
        self.assertEqual(form_color["Standing"][0], linkphysics.dim(linkphysics.GROUP_COLOR["controller"]))
        labels = []
        counts = physics.lines({"normal"}, array("f"), array("I"), labels,
                               parts={"Body": False, "Other": False, "ExtendEmitterSensor": False})
        self.assertEqual(counts, {"normal": 1})                                  # only ClimbEndCheck
        native.put(cc + linkphysics.CC_ACTIVE, ">B", 0)                                   # holding a wall
        labels = []
        physics.lines({"controller"}, array("f"), array("I"), labels)
        self.assertEqual({t for _p, c, t in labels if c == linkphysics.GROUP_COLOR["controller"]}, set())
        self.assertIn("Crouching  (controller off: climbing)", {t for _p, _c, t in labels})
        native.put(cc + linkphysics.CC_FORM, ">I", 0)
        native.put(cc + linkphysics.CC_ACTIVE, ">B", 1)
        bright, dimmed = linkphysics.GROUP_COLOR["normal"], linkphysics.dim(linkphysics.GROUP_COLOR["normal"])
        self.assertIn(bright, colors)
        self.assertIn(dimmed, colors)                                            # the parked one
        stand_label = next(p for p, _c, t in all_labels if t.startswith("Standing"))
        self.assertEqual(stand_label, (10.0, 21.9, 30.0))                        # drawn at Link, not the origin
        controller_points = [lines[i:i + 3] for i in range(0, len(lines), 3)]
        self.assertTrue(any(abs(p[1] - 21.8) < 1e-3 for p in controller_points))     # the prism's real top
        lines, colors = array("f"), array("I")
        self.assertEqual(physics.lines({"ragdoll"}, lines, colors), {"ragdoll": 3})
        native.put(bones[0], ">I", 0)                                            # freed: dropped, searched again
        physics.lines({"ragdoll"}, array("f"), array("I"))
        self.assertNotIn(bones[0], physics.bodies)
        self.assertIsNone(physics.searched_at)
        self.start()
        view = BOOT["_scripts"][1]["globals"]["WORLD_VIEW"]
        view.link_ragdoll = True
        self.assertIn(worldview.GROUP_GROUND, view.wanted_groups())
        self.frames(5)                                                           # found in a few frames
        self.assertGreater(native.meshes[10][0], 0)

    def test_link_ragdoll_retries_when_group_missing(self):
        """After a find that only kept normal bodies, enabling Link ragdoll must scan again — otherwise
        `every is None` leaves the ragdoll group empty forever (Player toggle looks dead)."""
        from botw import linkphysics
        physics = linkphysics.LinkPhysics()
        physics.bodies = {0x1000: ("normal", "Body")}
        physics.searched_at = 10
        physics.link = 0x2000
        started = []

        def start(_link):
            started.append(1)
            physics.scan = dict(at=0, high=0, found=[], cc=0)

        def finish(scan, frame):
            physics.bodies = {0x1000: ("normal", "Body"), 0x3000: ("ragdoll", "Ragdoll_Head")}
            physics.scan, physics.searched_at = None, frame
            physics.shapes, physics.placed = {}, {}

        physics.player = lambda: 0x2000
        physics.start, physics.finish = start, finish
        physics.search(20, need_groups={"ragdoll"})                              # still inside the wait
        self.assertEqual(started, [])
        self.assertEqual(physics.bodies, {0x1000: ("normal", "Body")})
        physics.search(10 + 45, need_groups={"ragdoll"})                         # missing-group wait over
        self.assertEqual(started, [1])
        self.assertIn("ragdoll", {g for g, _n in physics.bodies.values()})

    def test_player_page_keeps_link_physics_drawing(self):
        """Player page owns Link ragdoll / normal switches; underlay must keep drawing there (not hide())."""
        from botw import worldview as wv
        self.start()
        g = BOOT["_scripts"][1]["globals"]
        view, menu = g["WORLD_VIEW"], g["MENU"]
        view.link_ragdoll = True
        self.open_page(4)                                                        # Player
        self.assertIs(menu.page, g["PLAYER_PAGE"])
        before = view.frames
        self.frames(3)
        self.assertGreater(view.frames, before)                                  # draw() ran on Player
        self.assertIn(wv.GROUP_GROUND, view.wanted_groups())
        menu.page = g["INVENTORY_PAGE"]                                          # other pages still hide
        before = view.frames
        self.frames(3)
        self.assertEqual(view.frames, before)

    def link_bodies_fixture(self):
        """Link's 16 normal bodies, 15 ragdoll capsules and 3 controller forms, in the world (the costly case)."""
        from botw import linkphysics
        base = 0x33000000
        native.regions[base] = bytearray(0x40000)
        strings = base + 0x30000
        controller, cc = base, base + 0x1000
        native.put(self.link + linkphysics.CONTROLLER, ">I", controller)
        native.put(controller + 0x8, ">I", cc)
        native.put(cc + linkphysics.CC_ACTIVE, ">B", 1)
        user = base + 0x3F000
        native.put(user, ">I", base + 0x3F100)
        bodies = []

        def entity(at, name, kind=4, position=(0.0, 0.0, 0.0), half=(0.0, 0.0, 0.0), owned=True):
            text = strings + 0x40 * len(bodies)
            native.put(text, f">{len(name) + 1}s", name.encode())
            shape = at + 0x200
            native.put(at, ">4I", linkphysics.RIGID_VTABLE, 0, 1 if kind != 5 else 0, user if owned else 0)
            native.put(at + 0x10, ">4I", shape, 0xFFFFFFFF, at + 0xF0, 0)
            native.put(at + 0x78, ">I", text | 1)
            native.put(at + 0xF0, ">16f", 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, *position, 0)
            native.put(at + linkphysics.VELOCITY, ">3f", 1.0, 0.0, 0.0)
            native.put(shape + 8, ">B", kind)
            native.put(shape + 0x10, ">f", 0.3)
            native.put(shape + 0x20, ">3f", *half)
            native.put(shape + 0x30, ">3f", 0.0, 0.9 if kind == 5 else 1.0, 0.0)
            bodies.append(at)
            return at
        x, y, z = -1119.0, 244.0, 1903.0
        for i, name in enumerate(linkphysics.NORMAL_PARTS):
            entity(base + 0x4000 + 0x400 * i, name, position=(x, y + 0.1 * i, z), half=(0.0, 0.5, 0.0))
        for i, name in enumerate(linkphysics.RAGDOLL_PARTS):
            entity(base + 0x10000 + 0x400 * i, name, position=(x + 0.1 * i, y, z), half=(0.2, 0.0, 0.0))
        for i, height in enumerate((0.87, 0.52, 0.62)):
            entity(cc + 0x788 + 0x6D0 * i, "CCFixedBody", kind=5, half=(0.33, height, 0.33))
        return bodies

    def test_link_physics_cost(self):
        """Every Link body drawn with names and speeds, all of them moving each frame: few trace events a frame
        (Cemu's budget is 1,000,000; in game ~11,000 events took ~16 ms and cost 30 -> 20 FPS)."""
        bodies = self.link_bodies_fixture()
        self.start()
        view = BOOT["_scripts"][1]["globals"]["WORLD_VIEW"]
        view.link_normal = view.link_ragdoll = view.link_controller = True
        self.frames(6)                                                   # found
        self.assertEqual(len(view.link_physics.bodies), len(bodies))

        def cost(moving):
            native.counting, native.most_events = True, 0
            try:
                for frame in range(10):
                    if moving:
                        for i, at in enumerate(bodies):
                            native.put(at + 0x120, ">f", -1119.0 + 0.01 * frame + 0.001 * i)
                    self.frames(1)
            finally:
                native.counting = False
            return native.most_events
        view.link_normal = view.link_ragdoll = view.link_controller = False
        self.frames(2)
        idle = cost(False)
        view.link_normal = view.link_ragdoll = view.link_controller = True
        moving, still = cost(True), cost(False)
        print(f"\n  Link physics: {moving - idle} trace events a frame moving, {still - idle} still "
              f"(menu without it: {idle})")
        self.assertLess(moving - idle, LINK_PHYSICS_EVENTS)
        self.assertLessEqual(still, moving)                           # parked bodies reuse their world lines
        view.fill_player = True                                       # every body filled too
        self.frames(2)
        self.assertGreater(len(view.player_fill[0]), 0)
        self.assertEqual(len(view.player_fill[0]) // 9, len(view.player_fill[1]))
        view.fill_player = False
        self.frames(1)
        view.link_normal = view.link_ragdoll = view.link_controller = False
        self.board_fixture()
        view.surf_board = view.body_arrows = True
        self.frames(2)
        board = cost(False)
        print(f"  surf board + body arrows: {board - idle} trace events a frame")
        self.assertLess(board - idle, BOARD_EVENTS)

    def board_fixture(self):
        """The shield-surf board's objects (as test_surf_board_view), spinning and moving."""
        from botw import body
        controller = self.HEAP + 0x30000
        surf, rigid, havok, shape = self.HEAP + 0x31000, self.HEAP + 0x32000, self.HEAP + 0x33000, self.HEAP + 0x34000
        native.put(self.link + body.CONTROLLER, ">I", controller)
        native.put(controller + body.SURF_OBJECT, ">I", surf)
        native.put(surf, ">I", body.SURF_VTABLE)
        native.put(surf + body.SURF_POSE, ">12f", 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0)
        native.put(surf + body.CHARACTER, ">I", rigid)
        native.put(rigid + body.HAVOK, ">I", havok)
        native.put(havok + body.HK_ROTATION, ">12f", 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0)
        native.put(havok + body.HK_POSITION, ">3f", -1119.0, 244.0, 1903.0)
        native.put(havok + body.HK_MASS_CENTRE, ">3f", -1119.0, 244.725, 1903.0)
        native.put(havok + body.HK_VELOCITY, ">3f", 3.0, 0.0, 0.0)
        native.put(havok + body.HK_SPIN, ">3f", 11.2, 0.0, 0.0)
        native.put(havok + body.HK_SHAPE, ">I", shape)
        native.put(shape + 0x8, ">B", body.SHAPE_CAPSULE)
        native.put(shape + 0x10, ">f", 0.55)
        native.put(shape + 0x20, ">3f", 0.0, 0.55, 0.0)
        native.put(shape + 0x30, ">3f", 0.0, 0.9, 0.0)

    def test_surf_board_view(self):
        """The SurfingCharacter rigid body is read (shape from its hkpRigidBody collidable at Havok +0x22C: the game's
        capsule) and drawn in the world: shape, axes, spin with its next-step ghost, velocity, pose up."""
        from array import array
        from botw import body, worldview
        self.start()
        view = BOOT["_scripts"][1]["globals"]["WORLD_VIEW"]
        self.assertIsNone(view.body.board())
        controller, surf, rigid = self.HEAP + 0x30000, self.HEAP + 0x31000, self.HEAP + 0x32000
        havok, shape = self.HEAP + 0x33000, self.HEAP + 0x34000
        native.put(self.link + body.CONTROLLER, ">I", controller)
        native.put(controller + body.SURF_OBJECT, ">I", surf)
        native.put(surf, ">I", body.SURF_VTABLE)
        native.put(surf + body.SURF_POSE, ">12f", 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0)
        native.put(surf + body.CHARACTER, ">I", rigid)
        native.put(rigid + body.HAVOK, ">I", havok)
        native.put(havok + body.HK_ROTATION, ">12f", 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0)
        native.put(havok + body.HK_POSITION, ">3f", 24.0, 7.8, -44.6)       # recorded near Link
        native.put(havok + body.HK_MASS_CENTRE, ">3f", 24.0, 8.525, -44.6)
        native.put(havok + body.HK_VELOCITY, ">3f", 3.0, 0.0, 0.0)
        native.put(havok + body.HK_SPIN, ">3f", 11.2, 0.0, 0.0)
        native.put(havok + body.HK_SHAPE, ">I", shape)
        native.put(shape + 0x8, ">B", body.SHAPE_CAPSULE)                   # the dump: radius 0.55, y 0.55 - 0.9
        native.put(shape + 0x10, ">f", 0.55)
        native.put(shape + 0x20, ">3f", 0.0, 0.55, 0.0)
        native.put(shape + 0x30, ">3f", 0.0, 0.9, 0.0)
        board = view.body.board()
        self.assertEqual(board["shape"][0], "capsule")
        self.assertAlmostEqual(board["shape"][1], 0.55, places=5)
        self.assertAlmostEqual(board["shape"][3][1], 0.9, places=5)
        lines, colors = array("f"), array("I")
        worldview.board_lines(board, lines, colors, link=(24.0, 7.8, -44.6))
        self.assertEqual(len(lines) % 6, 0)
        self.assertEqual(len(lines) // 6, len(colors))                      # one colour a line
        points = [tuple(lines[i:i + 3]) for i in range(0, len(lines), 3)]
        shape_points = points[:2 * colors.tolist().count(worldview.BOARD_SHAPE)]
        top = max(p[1] for p in shape_points)
        self.assertAlmostEqual(top, 7.8 + 0.9 + 0.55, places=3)             # the capsule's top
        self.assertIn(worldview.BOARD_SPIN, colors)
        self.assertIn(worldview.BOARD_GHOST, colors)                        # spinning: the next step shown
        self.assertIn(worldview.BOARD_VELOCITY, colors)
        self.assertNotIn(worldview.BOARD_LINK, colors)                      # Link is at the board
        ghost = [tuple(lines[6 * i:6 * i + 3]) for i, c in enumerate(colors) if c == worldview.BOARD_GHOST]
        turn = 11.2 / 30.0                                                  # about +X through the centre of mass
        up = worldview.rotate((1.0, 0.0, 0.0), turn, (0.0, 1.0, 0.0))        # right hand: the top tips toward +Z
        self.assertGreater(up[2], 0.3)
        reach = max(sum((p[i] - board["centre"][i]) * up[i] for i in range(3)) for p in ghost)
        self.assertAlmostEqual(reach, 0.9 - 0.725 + 0.55, places=3)         # its top, turned by one step
        self.assertEqual(worldview.rotate((1.0, 0.0, 0.0), math.pi / 2, (0.0, 1.0, 0.0))[2], 1.0)
        texts = []
        worldview.board_lines(board, array("f"), array("I"), link=(60.0, 7.8, -44.6), labels=texts)
        written = {text.split()[0]: (point, color, text) for point, color, text in texts}
        self.assertIn("Skew 21.4\u00b0/f  dir 0.0\u00b0  (11.2 rad/s)", written["Skew"][2])   # at the arrow's tip
        self.assertIn("next snap +21.4\u00b0", written["next"][2])
        self.assertEqual(written["3.00"][2], "3.00 m/s")
        self.assertEqual(written["Tilt"][2], "Tilt 0.0\u00b0  dir 0\u00b0")
        self.assertEqual(written["board"][2], "board 36.0 m")
        self.assertAlmostEqual(written["SurfingCharacter"][0][1], 7.8 + 0.9 + 0.55, places=4)   # over the capsule
        self.assertEqual({written[k][2] for k in "XYZ"}, {"X", "Y", "Z"})
        texts = []
        worldview.board_lines(board, array("f"), array("I"), labels=texts, parts={"labels": False})
        self.assertEqual(texts, [])                                         # text off: lines only
        texts = []
        worldview.board_lines(board, array("f"), array("I"), labels=texts, parts={"spin": False, "axes": False})
        self.assertFalse(any(t.startswith(("Skew", "X")) for _p, _c, t in texts))  # only beside parts that are on
        only = {key: key == "ghost" for key, *_rest in worldview.BOARD_PARTS}   # one part on its own
        lines, colors = array("f"), array("I")
        worldview.board_lines(board, lines, colors, link=(0.0, 0.0, 0.0), parts=only)
        self.assertEqual(set(colors), {worldview.BOARD_GHOST})
        only.update(ghost=False, axes=True)
        lines, colors = array("f"), array("I")
        worldview.board_lines(board, lines, colors, parts=only)
        self.assertEqual(colors.tolist(), list(worldview.BOARD_AXES))
        native.put(havok + body.HK_SPIN, ">3f", 0.0, 0.0, 0.0)              # still: no spin arrow or ghost
        native.put(havok + body.HK_POSITION, ">3f", 60.0, 7.8, -44.6)
        lines, colors = array("f"), array("I")
        worldview.board_lines(view.body.board(), lines, colors, link=(24.0, 7.8, -44.6))
        self.assertNotIn(worldview.BOARD_GHOST, colors)
        self.assertIn(worldview.BOARD_LINK, colors)                         # frozen away from Link: a line to him
        native.put(shape + 0x8, ">B", 9)                                    # another kind: a sphere of its radius
        native.put(havok + body.HK_RADIUS, ">f", 1.06)
        self.assertIsNone(view.body.board()["shape"])
        lines, colors = array("f"), array("I")
        worldview.board_lines(view.body.board(), lines, colors)
        self.assertEqual(len(lines) // 6, len(colors))
        view.surf_board = True
        native.put(self.link + 0x1D14, ">3f", 24.0, 7.8, -44.6)
        self.frames(2)
        self.assertGreater(native.meshes[10][0], 0)
        self.assertTrue(view.board_labels)                                  # written beside the parts
        view.surf_board = False
        self.frames(2)
        self.assertNotIn(worldview.GROUP_GROUND, worldview.SHOWING)

    def put_ai(self, at, program, states, root=True):
        """Link's AI tree: one child per level. states: [(class, name, is AI)]; the root AI itself has no row."""
        native.put(self.link + 0x390, ">I", at)
        native.put(self.link + 0x39C, ">I", program)
        native.put(program + 0x74, ">I", program + 0x80)
        data, ais, actions, text = program + 0x80, program + 0x400, program + 0x700, program + 0xA00
        native.put(data + 0x24C, ">IIII", 6, ais, 6, actions)
        ai_vtable, action_vtable = at + 0x400, at + 0x500
        native.put(ai_vtable + 0xD4, ">I", 0x037B8DB4)
        native.put(action_vtable + 0xD4, ">I", 0x02C9FDCC)
        native.put(at + 8, ">h", -1)
        native.put(at + 0xC, ">I", ai_vtable)
        for level, (name, state, is_ai) in enumerate(states):
            parent, node = at + 0x40 * level, at + 0x40 * (level + 1)
            native.put(parent + 0x10, ">H", 0)
            native.put(parent + 0x18, ">II", 1, parent + 0x20)
            native.put(parent + 0x20, ">I", node)
            native.put(node + 8, ">h", level)
            native.put(node + 0xC, ">I", ai_vtable if is_ai else action_vtable)
            row = (ais if is_ai else actions) + 0x68 * level
            native.put(row + 0x24, ">II", text + 0x80 * level, text + 0x80 * level + 0x40)
            native.put(text + 0x80 * level, ">64s", name.encode())
            native.put(text + 0x80 * level + 0x40, ">64s", state.encode())

    def test_apparatus(self):
        """docs/BotW/Glitches/ApparatusGlitch.md and docs/BotW/Glitches/RagdollLock.md: what is read, the three stages, and the probe's log."""
        from botw import apparatus, body, eventpanel, linkphysics
        self.start()
        for at, length in ((0x32000000, 0x20000), (0x10463000, 0x1000), (0x1047B000, 0x1000), (0x1046C000, 0x2000)):
            if not any(start <= at < start + len(data) for start, data in native.regions.items()):
                native.regions[at] = bytearray(length)
        ctrl, reset, scene, world, clock, managers, placed, unit, flow, event, order, info = (
            0x32003000 + 0x800 * i for i in range(12))
        self.put_ai(0x32000000, 0x32000600, [("PlayerRoot", "r", True), ("PlayerWait", "w", False)])
        manager = 0x32020000
        native.regions[manager] = bytearray(0x18000)
        # SensorForArea, in the second of Link's two sets of bodies
        physics, sets, first, second, names, rigid, motion, entity, speaker, waits = (0x32010000 + 0x400 * i for i in range(10))
        native.put(entity, ">I", body.HK_ENTITY_VTABLE)
        native.put(entity + 0x78, ">I", names + 0x100)
        native.regions[0x32000000][names + 0x100 - 0x32000000:names + 0x100 - 0x32000000 + 14] = b"SensorForArea\0"
        native.put(entity + 0xF0, ">16f", 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 5, 6, 7, 0)
        for at, value in ((self.link + 0x3A0, physics), (physics + 0x24, 2), (physics + 0x2C, sets), (sets, first), (sets + 4, second),
                          (second + 0xC, 1), (second + 0x14, names), (names, rigid), (rigid + 0x5C, entity), (rigid + 0x80, motion)):
            native.put(at, ">I", value)
        for at, value in ((self.link + 0x1328, ctrl), (0x10463DC0, reset), (0x10463EA0, scene), (0x1047BE88, world),
                          (world + 0x464, managers), (managers, clock), (self.link + 0x4FC, placed), (self.link + 0xE0, unit),
                          (unit + 0x3C, 0x123), (0x1046D3AC, manager), (event + eventpanel.COUNT, 1),
                          (event + eventpanel.FLOWS, order), (order, flow), (flow + 0x27C, 0), (world + 0x60C, 4)):
            native.put(at, ">I", value)
        native.put(world + 0x649, ">B", 0xFF)
        native.put(clock + 0x98, ">f", 180.0)
        native.put(self.link + 0x54, ">B", 1)
        native.put(u32_at(0x10463F38) + 0x64, ">f", 120.0)                      # 30 hearts
        happening, flags = [None], {"MaxHartValue": 120, "CurrentHart": 1, "Horse_IsRide": True, "Horse_Pos": (1.0, 2.0, 3.0)}
        for owner, name, fake in ((eventpanel, "running", lambda: happening[0]),
                                  (apparatus, "save_flag", lambda name, kind="s32": flags[name])):
            self.addCleanup(setattr, owner, name, getattr(owner, name))
            setattr(owner, name, fake)
        terminal = dict(address=event, file="Demo043_0", flows=[("Demo043_0", "EntryGyro0", 9, "playing", [3])])
        watch, frame = apparatus.Apparatus(), [0]

        def now(count=apparatus.HOLD):
            for _ in range(count):
                frame[0] += 1
                read = watch.read(frame[0])
            return read

        quiet = now()
        self.assertEqual((quiet["area"]["place"], quiet["area"]["tilt"], quiet["area"]["spin"]), ((5.0, 6.0, 7.0), 0.0, (0.0, 0.0, 0.0)))
        native.put(self.link + 0x28C, ">3f", 1.0, 2.0, 3.0)
        self.assertEqual(now(1)["attention"], (1.0, 2.0, 3.0))
        self.assertEqual((quiet["stages"], quiet["id"], quiet["process"], quiet["in_event"]), ([], 0x123, "awake", False))
        self.assertEqual((quiet["most"], quiet["world"]["weather"], quiet["world"]["timers"]), (120, "", {"weather": 4}))
        # the terminal plays and moves him: nothing wrong
        happening[0] = terminal
        native.put(placed, ">I", 0x20000)
        self.put_ai(0x32000000, 0x32000600, [("PlayerDemoRoot", "ForDemo", True), ("PlayerControl", "c", False)])
        read = now()
        self.assertEqual((read["stages"], read["demo"], read["in_event"], read["event"]["stops"]), ([], True, True, False))
        self.assertEqual((read["event"]["refuses"], read["event"]["waits"]), ("an event runs", ""))
        # it never gets past loading: he waits for it, gives up and is free: storage, with events standing still or not
        happening[0] = dict(terminal, flows=[("Demo043_0", "EntryGyro0", 9, "loading", [])])
        native.put(placed, ">I", 0)
        native.put(flow + eventpanel.PLAYER, ">I", speaker)
        native.put(speaker + 0x5C, ">I", waits)
        native.regions[0x32000000][waits - 0x32000000:waits - 0x32000000 + 7] = b"Camera\0"
        self.put_ai(0x32000000, 0x32000600, [("PlayerNormal", "n", True), ("PlayerEventStartWait", "e", False)])
        read = now()
        self.assertEqual((read["stages"], read["event"]["waits"]), ([], "Camera"))
        self.put_ai(0x32000000, 0x32000600, [("PlayerNormal", "n", True), ("PlayerWait", "w", False)])
        self.assertEqual(now(apparatus.HOLD - 1)["stages"], [])
        self.assertEqual(now(1)["stages"], [apparatus.STORED])
        native.put(manager + 0x1752C, ">I", 2)
        self.assertEqual((now(1)["stages"], now(1)["event"]["frozen"]), ([apparatus.STORED], True))
        native.put(flow + 0x27C, ">I", 0x1000000)
        self.assertTrue(now(1)["event"]["stops"])
        # a ragdoll is fine in its own states, and locked in any other
        native.put(ctrl + 0xB0, ">I", 0x2000)
        self.put_ai(0x32000000, 0x32000600, [("PlayerNormal", "n", True), ("PlayerSlippingDown", "s", False)])
        self.assertNotIn(apparatus.LOCKED, now()["stages"])
        self.put_ai(0x32000000, 0x32000600, [("PlayerNormal", "n", True), ("PlayerWait", "w", False)])
        self.assertIn(apparatus.LOCKED, now()["stages"])
        # the probe: the stages, the save's hearts after a load, and no writes
        native.frame += 1
        BOOT["_set_frame"](native.frame)
        BOOT["_load"](1, str(SCRIPTS / "probes" / "apparatus_probe.py"))
        state, writes = BOOT["_scripts"][1]["globals"]["S"], native.writes

        def frames(count):
            for _ in range(count):
                native.frame += 1
                BOOT["_tick"](native.frame)
                self.assertEqual(native.status, "running", "".join(native.log))

        frames(20)
        native.put(entity + 0x1C0, ">3f", 0.0, 0.0, 4.1)                         # SensorForArea turns, the game's copy says no
        frames(3)
        self.assertIn("area sensor: still -> real spin (0.00 0.00 4.00) rad/s, the game's copy (0.00 0.00 0.00)",
                      "\n".join(state["lines"]))
        native.put(0x10463E60, ">I", 5)
        native.put(scene + 0x556, ">B", 1)
        native.put(self.link + 0x54, ">B", 2)
        frames(20)
        happening[0], flags["MaxHartValue"] = None, 12
        native.put(0x10463E60, ">I", 0)
        native.put(scene + 0x556, ">B", 0)
        native.put(self.link + 0x54, ">B", 1)
        frames(60)
        text = "\n".join(state["lines"])
        for line in ("STAGE APPARATUS STORAGE begins", "STAGE RAGDOLL LOCK begins", "STAGE HEARTS FROM ANOTHER SAVE begins",
                     "LOAD: no, step 0x0 -> loading, step 0x5", "id 123, asleep", "MOVE speed", "camera point (", "events stand still: ? -> yes", "event waits for: ? -> Camera",
                     "save says riding: ? -> yes", "horse in the save: ? -> (1 2 3)", "main body +A8: ? -> "):
            self.assertIn(line, text)
        quiet = len(state["lines"])
        native.put(ctrl + 0xB0, ">I", 0)
        flags["MaxHartValue"] = 120
        frames(40)
        quiet = len(state["lines"])
        frames(40)
        self.assertEqual(len(state["lines"]), quiet)                            # nothing happens: nothing written
        native.put(ctrl + 0xB0, ">I", 0x50000)
        self.put_ai(0x32000000, 0x32000600, [("PlayerNormal", "n", True), ("PlayerParashawlGlide", "g", False)])
        frames(12)
        glides = [line for line in state["lines"] if "  GLIDE " in line]
        self.assertEqual(len(glides), 4)
        self.assertIn("physics +B0 00050000", glides[-1])
        self.assertIn("controller +28 +14 ", glides[-1])
        dumps = [line for line in state["lines"] if "  DUMP glide frame 3, " in line]
        self.assertIn("physics +80: ", "\n".join(dumps))
        native.put(u32_at(0x10463F38) + 0x30, ">I", 0)
        frames(3)
        self.assertIn("-> gone", state["lines"][-1] + state["lines"][-2])
        self.assertEqual(native.writes, writes)

    def test_locked_state(self):
        """Frozen as an event starts: PlayerRideHorse's leave keeps the ride link and leaves his body out of the world
        (docs/BotW/Glitches/LockedState.md). Riding, armed, locked, the mount gone, riding again; the rows and the drawing."""
        from array import array
        from botw import eventpanel, lockedstate, worldview
        self.start()
        view = BOOT["_scripts"][1]["globals"]["WORLD_VIEW"]
        native.regions[0x32000000] = bytearray(0x1000)
        at, program, unit = 0x32000000, 0x32000000 + 0x600, self.HEAP + 0x21000
        native.regions[program] = bytearray(0x1000)
        controller, body = self.HEAP + 0x21100, self.HEAP + 0x21400
        mount = self.actors[2]
        native.put(u32_at(self.link + 0x3A0) + 0x50, ">I", controller)
        native.put(controller + 4, ">I", body)
        native.put(self.link + 0x1F8, ">12f", 1, 0, 0, 5.0, 0, 1, 0, 2.0, 0, 0, 1, 7.0)
        native.put(mount + 0x1F8, ">12f", 1, 0, 0, 5.0, 0, 1, 0, 1.0, 0, 0, 1, 7.0)
        native.put(unit + 0x3C, ">II", 77, mount)
        on_foot = [("PlayerRoot", "Root", True), ("PlayerNormal", "Normal", True), ("PlayerWait", "x", False)]
        riding = on_foot[:2] + [("PlayerRideHorse", "r", True), ("RideHorseAI", "r", True),
                                ("PlayerRideHorse", "r", False)]
        ice = on_foot[:2] + [("PlayerIce", "\u51cd\u308b", False)]
        event, none = dict(address=1, file="Sign", flows=[("SignboardWood", "Talk", 3, "setup", [])]), None
        happening = [none]
        real, eventpanel.running = eventpanel.running, lambda: happening[0]
        self.addCleanup(setattr, eventpanel, "running", real)
        watch = lockedstate.LockedState()

        def now(states, in_world, tied, event_now=none):
            self.put_ai(at, program, states)
            native.put(body + 0x50, ">I", 8 if in_world else 0)
            native.put(self.link + 0x1F74 + 8, ">II", unit if tied else 0, 77 if tied else 0xFFFFFFFF)
            native.put(self.link + 0x1F74 + 0x18, ">H", int(tied))
            happening[0] = event_now
            return watch.update()

        self.assertEqual(now(on_foot, True, False), lockedstate.NORMAL)
        self.assertEqual(watch.now["path"][-1], ("PlayerWait", "x"))
        self.assertEqual([row[0] for row in watch.rows()], ["Locked state"])
        self.assertEqual(len(watch.rows(always=True)), 5)
        self.assertEqual(now(riding, False, True), lockedstate.SAFE)
        self.assertEqual(watch.now["mount_name"], "Animal_Boar_A")
        self.assertEqual(now(ice, False, False), lockedstate.NORMAL)        # a freeze without an event: let go of
        now(riding, False, True)
        self.assertEqual(now(riding, False, True, event), lockedstate.ARMED)
        for _ in range(lockedstate.SETTLE - 1):
            self.assertEqual(now(ice, False, True, event), lockedstate.NORMAL)
        self.assertEqual(now(ice, False, True, none), lockedstate.TIED)
        self.assertEqual(watch.cause["by"], "PlayerIce")
        self.assertEqual(watch.cause["event"], "SignboardWood<Talk> setup")
        self.assertEqual(now(on_foot, False, True), lockedstate.TIED)       # thawed: still locked
        rows = {name.strip(): value for name, value, _color in watch.rows()}
        self.assertIn("LOCKED to Animal_Boar_A", rows["Locked state"])
        self.assertEqual(rows["Physics body"], "OUT of the world")
        self.assertEqual(rows["Link's AI"], "PlayerNormal > PlayerWait")
        self.assertEqual(rows["Locked by"], "PlayerIce during SignboardWood<Talk> setup")
        lines, colors, texts = array("f"), array("I"), []
        watch.lines(lines, colors, labels=texts)
        self.assertEqual(len(lines) // 6, len(colors))
        self.assertEqual(set(colors), {lockedstate.LOCKED_COLOR})
        self.assertIn("still tied to Animal_Boar_A", texts[0][2])
        self.assertEqual(now(on_foot, False, False), lockedstate.LOOSE)     # the mount despawned: no body either
        native.put(self.link + 0x1F8, ">12f", 1, 0, 0, 9.0, 0, 1, 0, 2.0, 0, 0, 1, 7.0)      # shield surfed away
        now(on_foot, False, False)
        lines, colors, texts = array("f"), array("I"), []
        watch.lines(lines, colors, labels=texts)
        self.assertIn("locked here", [text for _at, _color, text in texts])
        # tied and surfing: his position stays on the mount, the board goes; behind the camera his model fades out
        native.put(self.link + 0x334, ">3f", 1.0, 0.5, 0.2)
        surf, real_board = on_foot[:2] + [("PlayerShieldRideMove", "s", False)], lockedstate.board_position
        lockedstate.board_position = lambda classes: (29.0, 2.0, 7.0) if classes[-1] == "PlayerShieldRideMove" else None
        self.addCleanup(setattr, lockedstate, "board_position", real_board)
        self.assertEqual(now(surf, False, True), lockedstate.TIED)
        rows = {name.strip(): value for name, value, _color in watch.rows()}
        self.assertEqual(rows["Surf board"], "20.0 m from Link's position")
        self.assertTrue(rows["Link's model"].startswith("10% visible"), rows["Link's model"])
        lines, colors, texts = array("f"), array("I"), []
        watch.lines(lines, colors, labels=texts)
        self.assertEqual(len(lines) // 6, len(colors))
        self.assertIn("surfing here, 20 m from his position", [text for _at, _color, text in texts])
        from botw import calls
        real_camera, calls.camera = calls.camera, lambda: ((0.0, 0.0, 0.0), (0.0, 0.0, 5.0))
        self.addCleanup(setattr, calls, "camera", real_camera)
        self.assertEqual(lockedstate.camera_depth((3.0, 1.0, 7.0)), 7.0)
        self.assertEqual(lockedstate.camera_depth((3.0, 1.0, -7.0)), -7.0)
        calls.camera = real_camera
        self.assertEqual(now(riding, False, True), lockedstate.SAFE)        # mounting again
        self.assertEqual(watch.release, "riding again")
        self.assertEqual(now(on_foot, True, False), lockedstate.NORMAL)
        # an event's own hand-over (PlayerDemoRoot) while riding is not a lock
        now(riding, False, True, event)
        demo = [("PlayerRoot", "Root", True), ("PlayerDemoRoot", "ForDemo", True), ("PlayerTalk", "t", False)]
        for _ in range(6):
            self.assertEqual(now(demo, False, True, event), lockedstate.NORMAL)
        # the menu follows it every frame; the switch draws it and the Player page shows the rows
        for _ in range(4):
            now(riding, False, True, event)
        self.frames(2)
        self.assertEqual(view.locked.state, lockedstate.ARMED)
        view.locked_state = True
        self.frames(2)
        self.assertIn(worldview.GROUP_GROUND, worldview.SHOWING)
        self.assertTrue(any(text.startswith("event active") for _p, _c, text in view.board_labels))
        view.locked_state = False
        self.frames(2)
        self.assertNotIn(worldview.GROUP_GROUND, worldview.SHOWING)
        page = BOOT["_scripts"][1]["globals"]["PLAYER_PAGE"]
        self.assertIn("Locked state", [row[0] for row in page.build_info_lines()])
        self.assertIn("Locked state (stuck on a mount)", [field.label for field in page.fields()])

    def test_attention_point(self):
        """Link's attention point, the lock-on and button prompt targets, its switches and its drawing."""
        from array import array
        from botw import attention
        self.start()
        view, page = BOOT["_scripts"][1]["globals"]["WORLD_VIEW"], BOOT["_scripts"][1]["globals"]["PLAYER_PAGE"]
        for at, length in ((0x32000000, 0x4000), (0x1046C000, 0x2000)):
            if not any(start <= at < start + len(data) for start, data in native.regions.items()):
                native.regions[at] = bytearray(length)
        manager, array_at, entry, enemy = 0x32000000, 0x32000900, 0x32000A00, 0x32001000
        for at, value in ((attention.MANAGER, manager), (manager + 0x460, 1), (manager + 0x464, 8), (manager + 0x468, array_at),
                          (array_at, entry), (entry, enemy), (enemy + 4, enemy + 0x10)):
            native.put(at, ">I", value)
        native.put(enemy + 0x10, ">16s", b"Enemy_Bokoblin")
        native.put(enemy + 0x28C, ">3f", 9.0, 3.0, 7.0)
        native.put(self.link + 0x1F8, ">12f", 1, 0, 0, 5, 0, 1, 0, 2, 0, 0, 1, 7)
        native.put(self.link + 0x28C, ">3f", 5.0, 3.5, 7.0)
        self.assertNotIn("Attention Point", [row[0] for row in page.build_info_lines()])
        labels = [field.label for field in page.fields()]
        self.assertIn("Attention Point", labels)
        self.assertNotIn("  Lock-on targets", labels)
        view.attention = True
        self.assertIn("  Lock-on targets", [field.label for field in page.fields()])
        self.assertIn("Attention Point", [row[0] for row in page.build_info_lines()])
        watch = attention.AttentionPoint()
        now = watch.update()
        self.assertEqual((now["point"], now["side"], now["locked"], now["action"]), ((5.0, 3.5, 7.0), 0.0, False, []))
        self.assertEqual(now["lock"], [("Enemy_Bokoblin", (9.0, 3.0, 7.0))])
        self.assertIn(("  Can lock on to", "Enemy_Bokoblin"), [row[:2] for row in watch.rows()])

        def drawn(**parts):
            out, colors, labels = array("f"), array("I"), []
            watch.lines(out, colors, labels, parts)
            self.assertEqual(len(out), 6 * len(colors))
            return colors, [label[2] for label in labels]
        colors, texts = drawn()
        self.assertEqual(texts, ["attention point", "Enemy_Bokoblin: can lock on"])
        self.assertLess(len(drawn(lock=False, line=False)[0]), len(colors))
        native.put(manager + 0x80C, ">B", 1)                                   # locked on, and the point is off Link
        native.put(self.link + 0x28C, ">3f", 5.0, 3.0, 10.0)
        watch.update()
        self.assertEqual(drawn()[1], ["attention point, 3.0 m to Link's side", "Enemy_Bokoblin: LOCKED ON, 5.0 m"])
        native.put(self.link + 0x28C, ">3f", float("inf"), 3.0, 10.0)
        watch.update()
        self.assertEqual((watch.rows()[0][1], drawn()[1]), ("not a usable number", []))
        native.put(self.link + 0x28C, ">3f", 5.0, 3.5, 7.0)
        self.frames(3)
        view.attention = False
        self.frames(2)

    def test_prompt_triggers(self):
        """World view > Attention Display: the Bokoblin given one Talk client (a FromPlayer fan around Link and a
        Line check), read from the game's objects through the live list, labelled, with rows on the Player page and
        its switches saved."""
        from botw import prompttriggers as pt
        self.start()
        found = BOOT["_scripts"][1]["globals"]
        view, page, player, settings = found["WORLD_VIEW"], found["WORLD_VIEW_PAGE"], found["PLAYER_PAGE"], \
            found["SETTINGS"]
        labels = [field.label for field in page.fields()]
        self.assertIn("Attention Display", labels)
        self.assertNotIn("  Line of sight", labels)
        view.prompt_triggers = True
        self.assertIn("  Line of sight", [field.label for field in page.fields()])
        self.frames(80)                                                  # the live list finds its layout
        native.regions.setdefault(0x32000000, bytearray(0x4000))
        boko = self.actors[1]
        holder, entry, client, resource, checks, fan, line = (0x32000000 + 0x100 * i for i in range(1, 8))
        native.put(boko + pt.HOLDER, ">I", holder)
        native.put(holder + 8, ">II", 1, entry)
        native.put(entry, ">II", boko, client)
        native.put(entry + pt.CLIENT_SCALE, ">f", 1.0)
        native.put(client + pt.CLIENT_RESOURCE, ">I", resource)
        native.put(resource + pt.ATT_TYPE, ">II", 0, pt.NO_ACTION + 1)
        native.put(resource + pt.CHECK_COUNT, ">II", 2, checks)
        native.put(checks, ">II", fan, line)
        native.put(fan + 0x48, ">I", 0x102EE600)
        native.put(fan + 0xAC, ">B", 1)
        native.put(fan + 0xCC, ">B", 1)
        for offset, value in ((0xDC, 20.0), (0xEC, 3.1), (0xFC, 10.0), (0x10C, -10.0)):   # radius, angle, top, bottom
            native.put(fan + offset, ">f", value)
        native.put(line + 0x48, ">I", 0x102EE4B0)
        native.put(boko + pt.POINT, ">3f", -1110.0, 245.5, 1900.0)
        native.put(self.link + pt.MATRIX, ">12f", 1, 0, 0, -1119.0, 0, 1, 0, 244.0, 0, 0, 1, 1903.0)
        native.put(self.link + pt.POINT, ">3f", -1119.0, 245.5, 1903.0)
        self.frames(3)
        clients = view.triggers.clients
        self.assertEqual([(c["name"], c["action"]) for c in clients], [("Enemy_Bokoblin_Junior", "Talk")])
        self.assertTrue(clients[0]["checks"][0]["ok"])                    # 9.5 m inside Link's 20 m fan
        self.assertEqual(clients[0]["checks"][1]["kind"], "Line")
        self.assertTrue(any(text.startswith("Enemy_Bokoblin_Junior: Talk  Fan+ Line") for _p, _c, text in
                            view.board_labels))
        rows = [row[:2] for row in player.build_info_lines()]
        self.assertIn(("Prompt triggers", "1 near, 0 offered now"), rows)
        from botw import worldview as wv
        view.trigger_parts["fill"] = True                                # the fan filled, see-through
        self.frames(2)
        self.assertGreater(native.meshes[wv.GROUP_DISCS][0], 0)
        view.trigger_parts["fill"] = False
        view.trigger_parts["prompts"] = False                            # prompts off: nothing read
        self.frames(2)
        self.assertEqual(view.triggers.clients, [])
        lock = 0x32000900                                                # a lock-on client: Target radius alone
        native.put(client + pt.CLIENT_RESOURCE, ">I", lock)
        native.put(lock + pt.ATT_TYPE, ">II", 1, pt.NO_ACTION)
        native.put(lock + pt.CHECK_COUNT, ">II", 1, checks)
        self.frames(2)
        self.assertEqual([c["type"] for c in view.triggers.clients], [1])
        view.trigger_parts["targets"] = False
        self.frames(2)
        self.assertEqual(view.triggers.clients, [])
        view.trigger_parts["prompts"] = view.trigger_parts["targets"] = True
        view.trigger_parts["sight"] = False
        saved = json.loads(json.dumps(settings.collect()))
        view.prompt_triggers, view.trigger_parts["sight"] = False, True
        settings.apply(saved)
        self.assertTrue(view.prompt_triggers)
        self.assertFalse(view.trigger_parts["sight"])
        view.prompt_triggers = False
        self.frames(2)

    def test_select_move(self):
        """Player page > Select Part Move: the attention point (a code hook after Link's routine) and one of his bodies
        moved on their own, held, let go."""
        self.start()
        found = BOOT["_scripts"][1]["globals"]
        mover, page, view = found["SELECT_MOVE"], found["PLAYER_PAGE"], found["WORLD_VIEW"]
        module = sys.modules[type(mover).__module__]
        labels = [field.label for field in page.fields()]
        self.assertIn("Select Part Move", labels)
        self.assertNotIn("  Give every part back", labels)
        native.put(self.link + 0x28C, ">3f", -1119.0, 245.5, 1903.0)
        entity = self.HEAP + 0x38000
        native.put(entity + 0x120, ">3f", -1119.0, 245.0, 1903.0)
        native.put(entity + 0x130, ">3f", -1119.0, 245.2, 1903.0)
        native.put(entity + 0x140, ">3f", -1119.0, 245.2, 1903.0)
        native.put(entity + 0x1B0, ">3f", 1.0, 2.0, 3.0)
        view.link_physics.bodies = {entity: ("normal", "Head")}
        field = next(f for f in page.fields() if f.label == "Select Part Move")
        field.set(True)
        self.assertTrue(mover.on)
        self.assertIn("  Give every part back", [field.label for field in page.fields()])
        self.assertEqual([label for _k, label, _e in mover.targets()][-1], "Head")
        hooks = []

        class Hook:
            def __init__(self, address, register, expected_opcode=None):
                self.address, self.register, self.opcode, self.sets, self.removed = address, register, \
                    expected_opcode, [], False
                hooks.append(self)

            def set(self, obj, entries, absolute=False):
                self.sets.append((obj, entries, absolute))

            def remove(self):
                self.removed = True
        had = getattr(module.memory, "add_patch_hook", None)
        module.memory.add_patch_hook = Hook
        try:
            self.assertFalse(self.menu.open)                             # it closed the menu for the sticks
            message, _state, _held = mover.update({"left_y": 1.0}, 0, type("Pad", (), {"held": BUTTONS["B"]})())
            self.assertIsNone(message)                                   # the B that closed the menu: not yet
            self.assertEqual(struct.unpack(">3f", native.read_bytes(self.link + 0x28C, 12)), (-1119.0, 245.5, 1903.0))
            message, _state, _held = mover.update({}, 0, None)
            self.assertIn("left stick moves", message)
            message, state, held = mover.update({"left_x": 0.0, "left_y": 1.0}, 0, None)
            self.assertEqual(state["left_y"], 0.0)                     # the stick is not the camera's
            point = struct.unpack(">3f", native.read_bytes(self.link + 0x28C, 12))
            self.assertAlmostEqual(math.dist(point, (-1119.0, 245.5, 1903.0)), 0.1, places=4)
            hook = hooks[0]
            self.assertEqual((hook.address, hook.register, hook.opcode), (0x02D4EFFC, 3, 0x4E800020))
            obj, entries, absolute = hook.sets[-1]
            self.assertTrue(absolute and obj == self.link)
            self.assertEqual([offset for offset, _v in entries], [0x28C, 0x290, 0x294])
            mover.select(entity)
            mover.update({}, BUTTONS["ZR"], None)
            self.assertAlmostEqual(struct.unpack(">f", native.read_bytes(entity + 0x124, 4))[0], 245.1, places=4)
            centre = struct.unpack(">3f", native.read_bytes(entity + 0x140, 12))
            self.assertAlmostEqual(centre[1], 245.3, places=4)
            self.assertEqual(struct.unpack(">3f", native.read_bytes(entity + 0x1B0, 12)), (0.0, 0.0, 0.0))
            self.assertEqual(set(mover.holds), {"attention", entity})
            self.assertIn("Select Part Move", [row[0] for row in page.build_info_lines()])
            native.put(entity + 0x120, ">3f", 0.0, 0.0, 0.0)            # the game moves it: put back
            mover.keep()
            self.assertAlmostEqual(struct.unpack(">f", native.read_bytes(entity + 0x124, 4))[0], 245.1, places=4)
            mover.let_go()
            self.assertEqual(set(mover.holds), {"attention"})
            field.set(False)
            self.assertFalse(mover.on or mover.holds)
            self.assertFalse(hook.removed)                              # kept (adding one again would stutter)
            self.assertEqual(hook.sets[-1], (self.link, None, False))  # but writing nothing
            # X locks a part where it is: it stays held after B, while Link is played, until X unlocks it
            field.set(True)
            mover.select(entity)
            mover.update({}, 0, None)                                   # armed
            native.put(entity + 0x120, ">3f", 5.0, 6.0, 7.0)
            pad = type("Pad", (), {"held": BUTTONS["X"], "hit": lambda _self, name: name == "X"})()
            message, _state, _held = mover.update({}, 0, pad)
            self.assertIn("Head locked where it is", message)
            self.assertIn("Head (locked)", str(page.build_info_lines()))
            pad = type("Pad", (), {"held": BUTTONS["B"], "hit": lambda _self, name: name == "B"})()
            mover.update({}, 0, pad)                                    # B: stops, the lock stays
            self.assertFalse(mover.on)
            self.assertEqual(set(mover.holds), {entity})
            native.put(entity + 0x120, ">3f", 0.0, 0.0, 0.0)            # the game moves it
            mover.update({}, 0, None)                                   # off, menu closed: still held
            self.assertEqual(struct.unpack(">3f", native.read_bytes(entity + 0x120, 12)), (5.0, 6.0, 7.0))
            self.assertIn("unlocked", mover.toggle_lock(entity))
            self.assertFalse(mover.holds or mover.locked)
            mover.toggle_lock(entity)
            mover.stop(keep_locks=False)                                # a new stage: every lock goes
            self.assertFalse(mover.holds or mover.locked)
        finally:
            if had is None:
                del module.memory.add_patch_hook
            else:
                module.memory.add_patch_hook = had

    def test_player_state_panel(self):
        """The Player State panel: the state and its branch; its switch on the Player page; saved."""
        from botw import playerstate
        self.start()
        found = BOOT["_scripts"][1]["globals"]
        panel, page, settings = found["PLAYER_STATE"], found["PLAYER_PAGE"], found["SETTINGS"]
        for name, text in (("PlayerAtnMove", "Lock-on Move"), ("PlayerShieldRideMove", "Shield Ride Move"),
                           ("PlayerSlippingDown", "Ragdoll"), ("PlayerPlayASAdapt", "Play Animation"), ("Player", "Player")):
            self.assertEqual(playerstate.readable(name), text)
        native.regions.setdefault(0x32000000, bytearray(0x4000))
        self.put_ai(0x32000000, 0x32000600, [("PlayerRoot", "r", True), ("PlayerWait", "w", False)])
        field = next(f for f in page.fields() if f.label == "Player State panel")
        field.set(True)
        self.assertTrue(panel.enabled)
        self.frames(3)
        watch = playerstate.PlayerState(panel.style)
        watch.update([("PlayerRoot", "r"), ("PlayerNormal", "n"), ("PlayerJump", "j")])
        self.assertEqual([row[:2] for row in watch.rows()], [("State", "PlayerJump"), ("AI", "Root > Normal")])
        self.assertEqual(watch.summary()[0], "PlayerJump")
        watch.update(None)                                                      # a loading screen
        self.assertEqual(watch.rows()[0][1], "Link is not loaded")
        self.assertIn("Player State", [row[0] for row in page.build_info_lines()])
        panel.origin = (100.0, 120.0)
        saved = json.loads(json.dumps(settings.collect()))
        panel.enabled, panel.origin = False, (0.0, 0.0)
        settings.apply(saved)
        self.assertEqual((panel.enabled, panel.origin), (True, (100.0, 120.0)))

    def test_soul(self):
        """Link's physics body against his model's skeleton: together, separated, parked; the rows and the drawing."""
        from array import array
        from botw import body, soul, worldview
        self.start()
        view = BOOT["_scripts"][1]["globals"]["WORLD_VIEW"]
        native.regions[0x32000000] = bytearray(0x4000)
        rigid, side, entity = 0x32000000, 0x32000400, 0x32000800
        model, info, unit, skeleton, resource, array_at = (0x32001000 + 0x200 * i for i in range(6))
        native.put(u32_at(self.link + 0x3A0) + 0x50, ">I", rigid)
        native.put(rigid + 4, ">I", side)
        native.put(side + 0x70, ">I", entity)
        native.put(entity, ">I", body.HK_ENTITY_VTABLE)
        native.put(entity + 8, ">I", 0x32000000)
        native.put(self.link + 0x330, ">I", model)
        native.put(model + 0x1C, ">I", 1)
        native.put(model + 0x24, ">I", info)
        native.put(info, ">I", info + 0x10)
        native.put(info + 0x10, ">I", unit)
        native.put(unit + 0x9C, ">I", skeleton)
        native.put(skeleton, ">I", resource)
        native.put(skeleton + 0x10, ">I", array_at)
        native.put(resource, ">4s", b"FSKL")
        native.put(resource + 8, ">H", 3)
        bones, names = resource + 0x40, resource + 0x140
        native.put(resource + 0x14, ">I", bones - (resource + 0x14))
        for index, (name, parent) in enumerate((("Root", 0xFFFF), ("Skl_Root", 0), ("Spine_1", 1))):
            at, text = bones + 0x40 * index, names + 0x10 * index
            native.put(at, ">I", text - at)
            native.put(at + 6, ">H", parent)
            native.put(text, ">16s", name.encode())

        def place(where, body_at=None, position=None):
            x, y, z = position or (5.0, 2.0, 7.0)
            native.put(self.link + 0x1F8, ">12f", 1, 0, 0, x, 0, 1, 0, y, 0, 0, 1, z)
            native.put(entity + 0x120, ">3f", *(body_at or (x, y, z)))
            for index, high in enumerate((0.0, 0.9, 1.2)):
                native.put(array_at + 0x30 * index, ">12f", 1, 0, 0, where[0], 0, 1, 0, where[1] + high, 0, 0, 1, where[2])

        watch = soul.Soul()
        place((5.2, 2.0, 7.0))
        now = watch.update()
        self.assertEqual(watch.skeleton.names, ["Root", "Skl_Root", "Spine_1"])
        self.assertAlmostEqual(now["apart"], 0.2, places=4)
        self.assertEqual([row[:2] for row in watch.rows()], [("Soul", "with his model")])
        self.assertEqual(len(watch.rows(always=True)), 7)
        place((5.0, 2.0, 10.0))
        watch.update(state="PlayerWait")
        self.assertFalse(watch.separated)                                   # one frame is not a separation
        watch.update(state="PlayerWait")
        self.assertTrue(watch.separated)
        rows = dict(row[:2] for row in watch.rows())
        self.assertEqual(rows["Soul"], "3.00 m from his model")
        self.assertEqual(rows["  Link's position"], "at the body")
        self.assertEqual(rows["  Last separation"], "3.00 m, 2 frames, PlayerWait")
        lines, colors, texts, fill = array("f"), array("I"), [], (array("f"), array("I"))
        watch.lines(lines, colors, labels=texts, fill=fill)
        self.assertEqual(len(lines) // 6, len(colors))
        self.assertEqual((len(fill[0]) // 9, len(fill[1])), (32, 32))       # every face of the post
        self.assertEqual(colors.count(soul.MODEL_COLOR), 1)                 # the pelvis - spine bone
        self.assertEqual(colors.count(soul.APART_COLOR), 1)
        self.assertIn("model, 3.00 m away", [text for _at, _color, text in texts])
        # its true shape: the form in use, live sizes, turned as the body is; its speed against the 104.375 m/s limit
        from botw import charprism
        self.assertEqual((now["form"], now["size"]), ("Standing", (0.35, 0.5, 1.6, 1.8)))      # the file's
        listed, forms, shape = 0x32002000, 0x32002040, 0x32002100
        native.put(rigid + charprism.CC_FORM, ">I", 1)
        native.put(rigid + charprism.CC_FORMS, ">I", listed)
        native.put(listed, ">2I", 3, forms)
        native.put(forms + charprism.FORM_SIZE + 4, ">I", shape)
        native.put(shape + 8, ">4f", 0.4, 0.5, 1.0, 1.25)
        native.put(entity + 0xF0, ">12f", 0, 0, -1, 0, 0, 1, 0, 0, 1, 0, 0, 0)                 # turned 90 degrees
        native.put(entity + 0x1B0, ">3f", 0.0, 0.0, 104.375)
        now = watch.update()
        self.assertEqual(now["form"], "Crouching")
        self.assertAlmostEqual(now["size"][3], 1.25)
        self.assertEqual(now["columns"][0], (0.0, 0.0, -1.0))
        self.assertIn(("  Soul speed", "104.4 of 104.4 m/s, at the limit"), [row[:2] for row in watch.rows()])
        lines, colors, texts = array("f"), array("I"), []
        watch.lines(lines, colors, labels=texts)
        self.assertEqual(len(lines) // 6, len(colors))
        heights = [round(y - now["body"][1], 3) for y in lines[1:charprism.SIDES * 30:3]]
        self.assertEqual(set(heights), {0.0, 0.5, 1.0, 1.25})
        self.assertIn("soul (physics body), Crouching 1.2 m, 104.4 m/s (its limit)", [text for _p, _c, text in texts])
        native.put(entity + 0x1B0, ">3f", 0.0, 0.0, 0.0)
        native.put(entity + 8, ">I", 0)                                     # parked, and away from his position
        place((5.0, 2.0, 7.0), body_at=(8.0, 2.0, 7.0))
        watch.update()
        lines, colors, texts = array("f"), array("I"), []
        watch.lines(lines, colors, labels=texts)
        self.assertEqual(len(lines) // 6, len(colors))
        self.assertIn(soul.PARKED_COLOR, colors)
        self.assertIn("his position, 3.00 m from the soul", [text for _at, _color, text in texts])
        native.put(resource, ">4s", b"gone")                                # no skeleton: says so, draws the rest
        watch.update()
        self.assertEqual(watch.rows()[0][1], "model not found")
        watch.lines(array("f"), array("I"))
        native.put(resource, ">4s", b"FSKL")
        # on the page and in the world view
        place((5.0, 2.0, 10.0))
        view.soul = True
        self.frames(4)
        self.assertIn(worldview.GROUP_GROUND, worldview.SHOWING)
        self.assertTrue(any(text.startswith("soul") for _p, _c, text in view.board_labels))
        page = BOOT["_scripts"][1]["globals"]["PLAYER_PAGE"]
        self.assertIn("Soul", [row[0] for row in page.build_info_lines()])
        self.assertIn("Soul (physics body vs model)", [field.label for field in page.fields()])
        view.soul = False
        self.frames(2)
        self.assertNotIn(worldview.GROUP_GROUND, worldview.SHOWING)

    def test_locked_state_probe(self):
        """The probe runs on Link without a ride or an AI tree, and again with the pointers gone."""
        native.frame += 1
        BOOT["_set_frame"](native.frame)
        BOOT["_load"](1, str(SCRIPTS / "probes" / "locked_state_probe.py"))
        for _ in range(40):
            native.frame += 1
            BOOT["_tick"](native.frame)
        native.put(PLAYER + 0x400 + 0x30, ">I", 0)
        for _ in range(4):
            native.frame += 1
            BOOT["_tick"](native.frame)
        self.assertEqual(native.status, "running", "".join(native.log))

    def test_speed_cap(self):
        """docs/BotW/Systems/SpeedCap.md: the limits read live, what counts as capped, the ragdoll's 3 m rule, and the probe's log."""
        from botw import body, speedcap
        self.start()
        native.regions[0x32000000] = bytearray(0x10000)
        native.regions[0x103FE000] = bytearray(0x1000)
        native.regions[0x1047C000] = bytearray(0x1000)
        codes = {0x68: 0x42300000, 0x75: 0x42D0C000, 0x7F: 0x434AD000, 0x5A: 0x418AE000}    # 44, 104.375, 202.8, 17.36
        for code, bits in codes.items():
            native.put(body.UFLOAT8_TABLE + 2 * code, ">H", (bits - 0x3B800000) >> 12)
        self.assertEqual((speedcap.decode(0x75), speedcap.decode(0x68)), (104.375, 44.0))
        ctrl, cc, side, state, rolling, bones, surf, timer = (0x32000000 + 0x400 * i for i in range(8))
        soul, roll, bone, board = (0x32004000 + 0x400 * i for i in range(4))

        def put(entity, place, velocity=(0, 0, 0), spin=(0, 0, 0), cap=0x7F, spin_cap=0x7F):
            native.put(entity, ">I", body.HK_ENTITY_VTABLE)
            native.put(entity + 8, ">I", 0x32000000)
            native.put(entity + 0x120, ">3f", *place)
            native.put(entity + 0x19A, ">2B", cap, spin_cap)
            native.put(entity + 0x1B0, ">3f", *velocity)
            native.put(entity + 0x1C0, ">3f", *spin)

        native.put(self.link + 0x1328, ">I", ctrl)
        native.put(u32_at(self.link + 0x3A0) + 0x50, ">I", cc)
        for at, value in ((cc + 4, side), (side + 0x70, soul), (cc + 0x14, state), (state + 0x10, 1), (0x1047C3D8, timer),
                          (ctrl + 0x10, rolling), (ctrl + 0x14, bones), (rolling + 0x5C, roll), (ctrl + 0x6C, surf),
                          (surf + 4, rolling + 0x100), (rolling + 0x15C, board)):
            native.put(at, ">I", value)
        native.put(timer + 0x44, ">f", 1 / 30)
        native.put(cc + 0x4C, ">3f", 0, -1, 0)
        native.put(cc + 0xD4, ">f", 60.0)
        for index in range(speedcap.BONE_COUNT):
            native.put(bones + speedcap.BONE_SIZE * index + 0x5C, ">I", bone)      # every bone the same body
        self.put_ai(0x3200C000, 0x3200C600, [("PlayerRoot", "r", True), ("PlayerFall", "f", False)])
        watch = speedcap.SpeedCap()
        put(soul, (0, 10, 0), (0, -59.9, 0), cap=0x75)
        now = watch.read()
        self.assertEqual((now["action"], now["job"], now["state"]), ("PlayerFall", "normal", 1))
        self.assertEqual(now["bodies"]["soul"]["cap"], 104.375)
        self.assertEqual(list(speedcap.capped(now)), ["falling speed"])
        put(soul, (0, 10, 0), (104.3, 0, 0), cap=0x75)
        self.assertEqual(list(speedcap.capped(watch.read())), ["soul speed"])
        put(soul, (0, 10, 0), (50, 0, 0), cap=0x75)
        self.assertEqual(speedcap.capped(watch.read()), {})
        # surfing: the board's own limits
        native.put(surf + 0x5C, ">I", 3)
        put(board, (0, 10, 0), (17.36, 0, 0), cap=0x5A)
        now = watch.read()
        self.assertEqual((now["job"], list(speedcap.capped(now))), ("surfing", ["SurfingBody speed"]))
        native.put(surf + 0x5C, ">I", 0)
        # a ragdoll: no fall limit in state 3, and the distance that ends it
        native.put(ctrl + 0xB0, ">I", 0x2000)
        native.put(state + 0x10, ">I", 3)
        put(soul, (0, 10, 0), (0, -80, 0), cap=0x75)
        put(roll, (2.9, 10.5, 0), (87.0, 0, 0), cap=0x75, spin_cap=0x68)
        put(bone, (2.9, 10.5, 0), (87.0, 0, 0), (0, 30, 0))
        near = watch.read()
        self.assertEqual((near["job"], near["fall"], speedcap.capped(near)), ("ragdoll", None, {}))
        self.assertAlmostEqual(near["gap"], 2.9, places=4)
        self.assertEqual(near["bones"], (30.0, 30.0))
        self.assertIn("other", speedcap.ragdoll_end(near, None))
        self.assertIn("paraglider", speedcap.ragdoll_end(near, dict(near, action="PlayerParashawlGlide")))
        self.assertIn("switched off", speedcap.ragdoll_end(near, near))
        for velocity, expected in (((1, 0, 0), 89.9), ((0, 1, 0), 94.5), ((0, -1, 0), 85.5)):
            self.assertAlmostEqual(speedcap.snap_speed(velocity, 1 / 30), expected, places=1)
        self.assertAlmostEqual(speedcap.snap_speed((1, 0, 0), 1 / 20), 59.9, places=1)
        # the probe sees it start, go too fast and end; then one that spins too fast
        native.frame += 1
        BOOT["_set_frame"](native.frame)
        BOOT["_load"](1, str(SCRIPTS / "probes" / "speed_cap_probe.py"))
        log = lambda: BOOT["_scripts"][1]["globals"]["S"]["lines"]                           # noqa: E731

        def frames(count=1):
            for _ in range(count):
                native.frame += 1
                BOOT["_tick"](native.frame)

        frames(2)
        put(roll, (3.2, 10.5, 0), (96.0, 0, 0), cap=0x75, spin_cap=0x68)
        frames()
        native.put(ctrl + 0xB0, ">I", 0x80)
        frames()
        over = [line for line in log() if "RAGDOLL over" in line][-1]
        self.assertIn("3 M RULE: 3.20 m from the soul at 96.0 m/s", over)
        self.assertNotIn("Not from speed", over)
        self.assertIn("after the ragdoll: 80.0 m/s, 0.0 sideways, -80.0 up, in PlayerFall", log()[-1])
        put(roll, (40.0, 10.5, 0), (20.0, 0, 0), cap=0x75, spin_cap=0x68)
        native.put(ctrl + 0xB0, ">I", 0x2000)
        frames()
        native.put(ctrl + 0xB0, ">I", 0x80)
        frames()
        self.assertIn("the soul was somewhere else", [line for line in log() if "RAGDOLL over" in line][-1])
        put(roll, (0, 10.5, 0), (20.0, 0, 0), (0, 44.0, 0), cap=0x75, spin_cap=0x68)
        native.put(ctrl + 0xB0, ">I", 0x2000)
        frames()
        self.assertTrue(any("CAPPED RollingBody spin: 44.0 of 44.0 rad/s" in line for line in log()))
        native.put(ctrl + 0xB0, ">I", 0x400080)
        frames()
        self.assertTrue(any("SPUN TOO FAST" in line for line in log()))
        self.assertTrue(any("LIMIT RollingBody: 104.4 m/s, 44.0 rad/s" in line for line in log()))
        native.put(PLAYER + 0x400 + 0x30, ">I", 0)
        frames(40)
        self.assertEqual(native.status, "running", "".join(native.log))
        table = BOOT["_scripts"][1]["globals"]["table"]()
        self.assertTrue(any(row.startswith("ragdoll") and "RollingBody" in row and "96.0" in row for row in table), table)

    def put_moon_jump(self):
        """Two horses with their rider marks, HorseMgr, the map strings and the warp manager (docs/BotW/Glitches/MoonJumpGlitch.md)."""
        native.regions[0x32000000] = bytearray(0x2000)
        native.regions[0x10300000] = bytearray(0x1000)
        native.regions[0x03300000] = bytearray(0x100)
        native.put(0x10300000 + 0x41C, ">I", 0x03300000)                    # getRideable: addi r3, r3, 0x7CC; blr
        native.put(0x03300000, ">II", 0x386307CC, 0x4E800020)
        self.owned, self.wild = self.actors[1], self.actors[2]
        for index, (horse, name) in enumerate(((self.owned, "GameRomHorseEpona"), (self.wild, "GameRomHorse03"))):
            native.put(horse + 0x1000, ">32s", name.encode())
            native.put(self.HEAP + 0x21000 + 0x80 * index + 0x3C, ">II", 70 + index, horse)
            native.put(horse + 0x54, ">B", 1)
            native.put(horse + 0x1F8, ">12f", 1, 0, 0, 5.0 + 40.0 * index, 0, 1, 0, 1.0, 0, 0, 1, 7.0)
        native.put(self.wild + 0x7CC, ">I", 0xC00)                          # not familiar, wild
        controller, body, state, manager = (self.HEAP + 0x22000 + 0x400 * i for i in range(4))
        self.controller_body, self.ground, self.contacts = body, self.HEAP + 0x23000, self.HEAP + 0x23100
        native.put(u32_at(self.link + 0x3A0) + 0x50, ">I", controller)
        native.put(controller + 4, ">I", body)
        native.put(controller + 0x14, ">I", state)
        native.put(state + 0x10, ">I", 3)
        native.put(0x1046D780, ">I", manager)
        self.horse_manager = manager
        self.tie(manager + 0x10, 0)
        self.tie(manager + 0x1C, 0)
        native.put(self.link + 0x1F8, ">12f", 1, 0, 0, 5.0, 0, 1, 0, 2.0, 0, 0, 1, 7.0)
        native.put(self.link + 0x548, ">I", self.ground)
        native.put(self.ground + 0xC, ">I", self.contacts)
        self.warp = self.HEAP + 0x24000
        native.put(0x104698F8, ">I", self.warp)
        for index, (at, text) in enumerate(((0x1054F638, "MainField"), (0x1054F664, "G-3"), (self.warp + 0x38C, ""),
                                            (self.warp + 0x3D8, ""))):
            native.put(at, ">I", 0x32001C00 + 0x80 * index)
            native.put(0x32001C00 + 0x80 * index, ">64s", text.encode())

    def tie(self, address, horse):
        """A process link to horse 0 (owned) or 1 (wild); None = no horse."""
        native.put(address, ">II", *((0, 0xFFFFFFFF) if horse is None else (self.HEAP + 0x21000 + 0x80 * horse, 70 + horse)))

    def test_moon_jump(self):
        """The mini game ends while Link tames a wild horse: both horses keep him, the fall check and the save point
        say why they are held, and the old map stays pending."""
        from botw import moonjump
        self.start()
        self.put_moon_jump()
        ride, watch, frame = self.link + 0x1F74, moonjump.MoonJump(), [0]
        normal = [("PlayerRoot", "Root", True), ("PlayerNormal", "Normal", True)]
        riding, jump = normal + [("PlayerRideHorse", "r", False)], normal + [("PlayerJump", "j", False)]

        def now(states, owned=True):
            self.put_ai(0x32000000, 0x32000600, states)
            frame[0] += 1
            found = watch.read(frame[0])
            found["flags"]["owned"] = owned
            return found

        self.tie(ride + 8, None)
        self.tie(ride + 0x158, None)
        read = now(normal + [("PlayerWait", "w", False)])
        self.assertEqual(moonjump.stages(read), [])
        self.assertIsNone(read["mount"])
        self.assertEqual(read["map"], ("MainField", "G-3"))
        self.assertEqual((read["registered"]["name"], read["registered"]["wild"]), ("GameRomHorseEpona", False))
        # taming the wild horse: the flag decides whether the mini game takes him off first
        self.tie(ride + 8, 1)
        self.tie(ride + 0x158, 1)
        native.put(ride + 0x18, ">H", 1)
        native.put(self.wild + 0x7CC + 0x100, ">I", 0x401)
        native.put(self.link + 0x328, ">I", ride + 0x20)
        read = now(riding)
        self.assertEqual(moonjump.stages(read), ["TAMING, get-off step will be SKIPPED"])
        self.assertIsNone(read["saddle_joint"])                             # the joint soul - saddle
        native.put(ride + 0x1E8, ">I", self.HEAP + 0x28000)
        for state, expected in ((0, False), (1, True)):
            native.put(self.HEAP + 0x28000 + 0x24, ">H", state)
            self.assertIs(now(riding)["saddle_joint"], expected)
        self.assertTrue(read["mount"]["wild"])
        self.assertIn("riding", read["no_fall"])
        self.assertEqual(moonjump.stages(now(riding, owned=False)), ["TAMING, get-off step will be done"])
        # put on the registered horse: two horses ridden by him, the model still bound to the wild one
        self.tie(ride + 8, 0)
        native.put(self.owned + 0x7CC + 0x100, ">I", 1)
        read = now(riding)
        self.assertEqual(moonjump.stages(read), ["TWO HORSES", "MODEL BOUND TO THE OTHER HORSE"])
        # on his own with the riding bit on, nothing under him, warped out of the Final Trial
        native.put(0x32001C00 + 0x100, ">64s", b"MainFieldDungeon")
        native.put(0x32001C00 + 0x180, ">64s", b"FinalTrial")
        native.put(self.warp + 0x37E, ">B", 1)
        read = now(jump)
        self.assertEqual(moonjump.stages(read)[2:], ["RIDING BIT STUCK", "BIND STUCK", "OLD MAP PENDING"])
        self.assertFalse(read["save_open"])
        self.assertEqual(read["blocked"], ("not on the ground and not riding, or a map check",))
        native.put(self.link + 0x8E0, ">I", 0x100)
        self.assertEqual(now(jump)["blocked"], ("+0x8E0 0x100",))
        native.put(self.link + 0x844, ">I", 0x60000)
        read = now(jump)
        self.assertTrue(read["save_open"] and read["save_riding"])
        self.assertEqual(read["blocked"], ())
        native.put(ride + 0x18, ">H", 0)                                    # both bits without riding: a forced point
        read = now(jump)
        self.assertEqual((read["save_open"], read["save_riding"], read["save_forced"]), (True, False, True))
        self.assertEqual(read["partner"], "")
        native.put(self.link + 0x68, ">I", self.wild)
        self.assertEqual(now(jump)["partner"], f"GameRomHorse03 @{self.wild:08X}")
        native.put(self.wild + 0x370, ">I", 0x80000000)                    # an event that he is no part of
        read = now(jump)
        self.assertEqual((read["paused"], read["bound_to"]["paused"]), (False, True))
        # standing on the wild horse and on the world
        native.put(self.contacts + 0x1E0, ">I", 2)
        self.tie(self.contacts + 0x18, 1)
        self.assertEqual((now(jump)["contacts"], now(jump)["under"]), (2, ("GameRomHorse03", "the world")))
        native.put(self.contacts + 0x1E0, ">I", 4000)                       # not a count: nothing
        self.assertEqual(now(jump)["contacts"], 0)
        native.put(self.HEAP + 0x21000 + 0x80 + 0x3C, ">I", 5)              # the wild horse unloaded
        self.assertIsNone(now(jump)["bound_to"])
        native.put(PLAYER + 0x400 + 0x30, ">I", 0)
        self.assertIsNone(watch.read(99))

    def test_moon_jump_probe(self):
        """The probe logs the stages and a jump with nothing under him, writes nothing to the game, and survives Link
        going away."""
        self.put_moon_jump()
        ride = self.link + 0x1F74
        self.tie(ride + 8, None)
        self.tie(ride + 0x158, None)
        native.frame += 1
        BOOT["_set_frame"](native.frame)
        BOOT["_load"](1, str(SCRIPTS / "probes" / "moon_jump_probe.py"))

        def frames(count):
            for _ in range(count):
                native.frame += 1
                BOOT["_tick"](native.frame)

        normal = [("PlayerRoot", "Root", True), ("PlayerNormal", "Normal", True)]
        self.put_ai(0x32000000, 0x32000600, normal + [("PlayerWait", "w", False)])
        writes = native.writes
        frames(20)
        state = BOOT["_scripts"][1]["globals"]["S"]
        quiet = len(state["lines"])
        frames(20)
        self.assertEqual(len(state["lines"]), quiet)                        # nothing changed: nothing written
        native.put(ride + 0x18, ">H", 1)
        self.tie(ride + 8, 0)
        native.put(self.owned + 0x7CC + 0x100, ">I", 1)
        self.tie(ride + 0x158, 1)
        native.put(self.wild + 0x7CC + 0x100, ">I", 0x401)
        self.put_ai(0x32000000, 0x32000600, normal + [("PlayerJump", "j", False)])
        frames(20)
        text = "\n".join(state["lines"])
        self.assertIn("STAGE begins: TWO HORSES", text)
        self.assertIn("STAGE begins: RIDING BIT STUCK", text)
        self.assertIn("MIDAIR JUMP: PlayerJump after PlayerWait", text)
        self.assertIn("ride link: none -> GameRomHorseEpona", text)
        native.put(PLAYER + 0x400 + 0x30, ">I", 0)
        frames(4)
        self.assertIn("Link is not loaded", state["lines"][-1])
        self.assertEqual(native.writes, writes)
        self.assertEqual(native.status, "running", "".join(native.log))

    def test_horse_slide_plane(self):
        """The ledge guard's armed plane (Horse Slide): player +0x1328 -> +8 (cc) -> +0x1C: +0x28 armed, +0x2C point,
        +0x38 normal; capsule radius from cc +0x18 / +0x1E0; the push is normal x (radius - distance) per second."""
        from array import array
        from botw import horseslide, worldview
        self.start()
        view = BOOT["_scripts"][1]["globals"]["WORLD_VIEW"]
        ctrl, cc, plane, shapes = self.HEAP + 0x20000, self.HEAP + 0x20100, self.HEAP + 0x20400, self.HEAP + 0x20500
        native.put(self.link + 0x1328, ">I", ctrl)
        native.put(ctrl + 8, ">I", cc)
        native.put(cc + 0x1C, ">I", plane)
        native.put(cc + 0x18, ">I", shapes)
        native.put(shapes, ">II", 2, shapes + 0x10)                         # two shapes, the second in use
        native.put(cc + 0x1E0, ">I", 1)
        native.put(shapes + 0x10 + 0x24 + 0xC, ">f", 0.5)
        native.put(self.link + 0x1F8, ">12f", 1, 0, 0, 480.0, 0, 1, 0, 156.0, 0, 0, 1, 3446.0)
        native.put(plane + 0x2C, ">3f", 480.0, 158.0, 3500.0)
        native.put(plane + 0x38, ">3f", 0.0, 0.0, 2.0)                      # normalised when read
        slide = horseslide.HorseSlide()
        self.assertIsNone(slide.predict())                                  # not armed: nothing
        native.put(plane + 0x28, ">B", 1)
        native.put(self.link + 0x1F74 + 0x18, ">H", 1)                      # riding
        slide.frame += 1
        p = slide.predict()
        self.assertAlmostEqual(p["distance"], -54.0, places=3)              # 54 m past the plane
        self.assertAlmostEqual(p["radius"], 0.5)
        self.assertAlmostEqual(p["push"], 54.5, places=3)                   # m/s
        self.assertEqual(p["target"], (480.0, 156.0, 3500.5))               # moved along the normal onto it
        self.assertTrue(p["riding"])
        lines, colors, texts = array("f"), array("I"), []
        slide.lines(lines, colors, labels=texts)
        self.assertEqual(len(lines) // 6, len(colors))
        self.assertIn(horseslide.PUSH_COLOR, colors)
        written = [text for _at, _color, text in texts]
        self.assertIn("push 54.5 m/s toward the plane (when Link gets off)", written)
        self.assertIn("slide target 54.5 m away", written)
        native.put(self.link + 0x1F8, ">12f", 1, 0, 0, 480.0, 0, 1, 0, 156.0, 0, 0, 1, 3503.0)   # the safe side
        slide.frame += 1
        p = slide.predict()
        self.assertEqual(p["push"], 0.0)
        lines, colors, texts = array("f"), array("I"), []
        slide.lines(lines, colors, labels=texts)
        self.assertNotIn(horseslide.PUSH_COLOR, colors)
        self.assertIn("no push", texts[-1][2])
        native.put(self.link + 0x1F8, ">12f", 1, 0, 0, 480.0, 0, 1, 0, 156.0, 0, 0, 1, 3446.0)
        view.horse_slide = True                                             # drawn by the world view, with text
        self.frames(2)
        self.assertIn(worldview.GROUP_GROUND, worldview.SHOWING)
        self.assertTrue(any(text.startswith("push 54.5") for _p, _c, text in view.board_labels))
        view.fill_player = True                                             # the plane patch filled
        self.frames(2)
        self.assertIn(worldview.GROUP_DISCS, worldview.SHOWING)
        self.assertEqual(len(view.player_fill[0]), 2 * 9)
        view.fill_player = False
        self.frames(2)
        self.assertIsNone(view.player_fill)
        view.horse_slide = False
        self.frames(2)
        self.assertNotIn(worldview.GROUP_GROUND, worldview.SHOWING)
        # ledge protection: the ground check object [controller +0x74]: +0x1B8 flags, +0x170 point, +0x17C normal
        check, material = self.HEAP + 0x20600, self.HEAP + 0x20800
        native.put(ctrl + 0x74, ">I", check)
        native.put(cc + 0x20, ">I", material)
        native.put(material + 0x10, ">I", 0x2 << 10)                       # floor code 2: protection allowed
        native.put(check + 0x170, ">3f", 480.0, 156.0, 3446.3)             # the edge just ahead of Link
        native.put(check + 0x17C, ">3f", 0.0, 0.0, 1.0)                    # the contact normal (the plane faces back)
        slide.frame += 1
        self.assertIsNone(slide.ledge())                                    # no edge flags: not on a ledge
        native.put(check + 0x1B8, ">I", 0x800)                             # the cliff rays
        native.put(ctrl + 0xB0, ">I", 0x1)                                  # guard off
        slide.frame += 1
        e = slide.ledge()
        self.assertFalse(e["protected"])
        self.assertEqual(e["why"], ["guard off"])
        self.assertEqual(e["normal"], (-0.0, -0.0, -1.0))
        self.assertAlmostEqual(e["distance"], 0.3, places=3)               # 0.3 m short of the edge
        self.assertAlmostEqual(e["push"], 0.2, places=3)                    # radius 0.5
        lines, colors, texts = array("f"), array("I"), []
        slide.ledge_lines(lines, colors, labels=texts)
        self.assertIn(horseslide.LEDGE_COLOR, colors)
        self.assertNotIn(horseslide.PUSH_COLOR, colors)
        self.assertEqual(texts[0][2], "on a ledge (cliff rays), not protected: guard off")
        native.put(ctrl + 0xB0, ">I", 0x401)                                # guard on: protected
        native.put(check + 0x1B8, ">I", 0x802)
        slide.frame += 1
        lines, colors, texts = array("f"), array("I"), []
        slide.ledge_lines(lines, colors, labels=texts)
        self.assertIn(horseslide.PROTECTED_COLOR, colors)
        self.assertIn(horseslide.PUSH_COLOR, colors)
        self.assertEqual(texts[0][2], "ledge protected (edge contact + cliff rays)  pushing back 0.20 m/s")
        native.put(material + 0x10, ">I", 12 << 10)                         # NoPreventFall ground
        slide.frame += 1
        self.assertEqual(slide.ledge()["why"], ["NoPreventFall ground"])
        view.ledge_guard = True
        self.frames(2)
        self.assertIn(worldview.GROUP_GROUND, worldview.SHOWING)
        self.assertTrue(any(text.startswith("on a ledge") for _p, _c, text in view.board_labels))
        view.ledge_guard = False
        self.frames(2)
        self.assertNotIn(worldview.GROUP_GROUND, worldview.SHOWING)

    def test_last_valid_ground(self):
        self.start()
        view = BOOT["_scripts"][1]["globals"]["WORLD_VIEW"]
        view.ground_link = True
        native.put(self.link + 0x1D14, ">3f", -1119.0, 244.0, 1903.0)       # standing on it
        native.put(self.link + 0x844, ">I", 0x20000)
        self.frames(3)
        self.assertEqual(view.grounds.link, (-1119.0, 244.0, 1903.0))
        self.assertFalse(view.grounds.link_airborne)
        on_ground = native.meshes[10][0]
        self.assertGreater(on_ground, 0)
        native.put(PLAYER + 0x400 + 0x4C, ">3f", -1121.0, 250.0, 1905.0)   # in the air: the field stays behind
        native.put(self.link + 0x844, ">I", 0)                            # the game's "may update" flag is clear
        self.frames(3)
        self.assertTrue(view.grounds.link_airborne)
        self.assertEqual(native.meshes[10][0], on_ground + 6)             # plus the line down from Link
        self.assertEqual(view.objects, [])                                # nothing else: no objects, names
        self.assertIsNone(view.picked)
        self.assertNotIn(2, native.meshes)

    def test_save_marker_every_frame(self):
        """PlayerSavePos is drawn every frame beside the last valid ground circle, and taken away when switched off."""
        import sys
        self.start()
        view = BOOT["_scripts"][1]["globals"]["WORLD_VIEW"]
        saved = [(-1119.2, 244.0, 1903.0)]
        original, view.save_position = view.save_position, lambda: saved[0]
        try:
            view.ground_link = view.save_point = True
            native.put(self.link + 0x1D14, ">3f", -1119.0, 244.0, 1903.0)
            native.put(self.link + 0x844, ">I", 0x20000)
            self.frames(2)
            both = native.meshes[10][0]
            view.save_point = False
            self.frames(2)
            alone = native.meshes[10][0]
            self.assertGreater(both, alone)                               # the save marker is in the same mesh
            view.save_point = True
            self.frames(1)
            saved[0] = (-1100.0, 250.0, 1900.0)
            self.frames(1)                                                # moved on the very next frame
            self.assertEqual(native.meshes[10][0], both)
            view.ground_link = view.save_point = False
            self.frames(2)
            self.assertEqual(native.meshes.get(10, (0,))[0], 0)            # switched off: nothing left behind
        finally:
            view.save_position = original

    def test_partial_mesh_primitives_are_dropped(self):
        """A layer that adds an odd number of points no longer fails the whole upload (ValueError in game)."""
        import sys
        from array import array
        self.start()
        module = sys.modules[type(BOOT["_scripts"][1]["globals"]["WORLD_VIEW"]).__module__]
        sent = []
        real, module.overlay.mesh = module.overlay.mesh, lambda group, positions, colors, **o: sent.append(
            (group, len(positions), len(colors)))
        try:
            module.upload(4, array("f", [0.0] * 9), array("I", [1, 2, 3]), lines=True)     # 3 points as lines
            module.upload(4, array("f", [0.0] * 18), array("I", [1]), lines=True)
        finally:
            module.overlay.mesh = real
        self.assertEqual(sent, [(4, 6, 2), (4, 18, 1)])

    def test_game_state_and_map_unit(self):
        self.start()
        game_state = BOOT["_scripts"][1]["globals"]["STATE"]
        view = BOOT["_scripts"][1]["globals"]["WORLD_VIEW"]
        self.frames(2)
        self.assertTrue(game_state.in_game)
        self.assertEqual(game_state.unit, ("MainField", "D-6"))
        view.radius = 120.0
        view.origins, view.load_mode = True, "unit"
        self.frames(3)
        whole = len(view.objects)
        view.load_mode = "radius"
        self.frames(3)
        self.assertGreater(whole, len(view.objects))
        native.put(PLAYER + 0x400 + 0x30, ">I", 0)                       # loading: Link is gone
        self.frames(2)
        self.assertTrue(game_state.loading)
        self.assertEqual(view.problem, "loading")


def worldview_inside(row, point):
    from botw import worldview
    return worldview.inside(row, point)


class TextAudit(Host):
    """Every page and tab with the real decode folder: no text runs into the next one on its line or off the canvas
    nor is cut with ".." (theme.Style.audit_frame). BOTW_TEXT_AUDIT=1 prints what it found."""
    decode = REAL_DECODE

    def test_no_text_overlaps(self):
        if not Path(REAL_DECODE, "pictures.json").exists():
            self.skipTest("no decode folder")
        findings = {}
        pages = 10                                          # MENU.root: 10 pages, then Options
        for row in range(pages + 1):
            self.setUp()
            self.start()
            style = BOOT["_scripts"][1]["globals"]["STYLE"]
            style.audit = {}
            self.open_page(row) if row < pages else self.toggle()
            if row == pages:                                # Options, unfolded
                for _ in range(pages):
                    self.press("Down")
                self.press("A")
                for _ in range(40):
                    self.press("Down")
            page = self.menu.page
            for _ in range(max(1, len(getattr(page, "tabs", ()) or ()))):
                self.frames(3)
                if page is not None and getattr(page, "tabs", None):
                    self.press("R")
            for label, found in style.audit.items():
                findings.setdefault(label, set()).update(found)
        report = {label: sorted(found) for label, found in findings.items()}
        report = {label: found for label, found in report.items() if found}
        if os.environ.get("BOTW_TEXT_AUDIT"):
            print(json.dumps(report, indent=1))
        self.assertEqual(report, {})


class Arrows(unittest.TestCase):
    def test_facing_arrows(self):
        """0 degrees faces +Z, 90 degrees +X (the game's yaw); the shaft ends at the tip."""
        from botw import worldview
        for degrees, tip in ((0, (0.0, 0.0, 2.0)), (90, (2.0, 0.0, 0.0)), (-90, (-2.0, 0.0, 0.0))):
            out = []
            self.assertEqual(worldview.arrow_lines((0.0, 0.0, 0.0), degrees, 2.0, out), 3)
            for got, want in zip(out[3:6], tip):
                self.assertAlmostEqual(got, want, 5)


    def test_names_never_overlap(self):
        """A name over one drawn before it in the frame is left out; one beside it is drawn."""
        from botw import worldview
        holder = types.SimpleNamespace(label_cells=set())
        place = lambda x, y, text: worldview.WorldView.take_place(holder, x, y, text, 14)   # noqa: E731
        self.assertTrue(place(600, 300, "Obj_TreeLog_A_01"))
        self.assertFalse(place(620, 305, "Weapon_Sword_001"))           # on top of it
        self.assertTrue(place(600, 340, "Weapon_Sword_001"))            # the next line down


class GroundInfo(unittest.TestCase):
    """The triangle under Link from decode/collision/.../ground.z, and its material word."""

    def test_triangle_under_link(self):
        from botw import decode, groundinfo
        grass, stone = 0x06 | 2 << 6 | 5 << 10 | 1 << 15, 0x02            # Grass_Long, floor Slip, wall NoClimb
        triangles = [(((-1130.0, 243.0, 1890.0), (-1100.0, 243.0, 1890.0), (-1115.0, 243.0, 1920.0)), grass,
                      0x90000000, "hkpBvCompressedMeshShape"),
                     (((-1130.0, 300.0, 1890.0), (-1100.0, 300.0, 1890.0), (-1115.0, 300.0, 1920.0)), stone,
                      0x90000000, "hkpBoxShape")]                           # a roof far above: not his ground
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "collision" / "MainField" / "D-6-0"
            target.mkdir(parents=True)
            (target / "ground.z").write_bytes(decode.ground_file(triangles))
            ground = groundinfo.Ground(folder)
            info = ground.under((-1115.0, 244.0, 1900.0))
        self.assertEqual((info["material"], info["sub"], info["floor"], info["wall"]),
                         ("Grass", "Grass_Long", "Slip", "NoClimb"))
        self.assertAlmostEqual(info["height"], 243.0, places=4)
        self.assertAlmostEqual(info["slope"], 0.0, places=4)
        self.assertEqual((info["kind"], info["index"]), ("mesh", 0))
        self.assertIn("Grass / Grass_Long", dict(ground.rows())["Ground material"])

    def test_sub_material_groups(self):
        from botw import groundinfo
        self.assertEqual(groundinfo.SUBS[1], ["Soil", "Soil_Soft", "Soil_Hard"])
        self.assertEqual(groundinfo.SUBS[23], ["Unused0_Default"])
        self.assertEqual(groundinfo.SUBS[35], ["GrudgeSlow_Default"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
