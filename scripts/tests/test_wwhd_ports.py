#!/usr/bin/env python3
"""Host test for the WWHD scripts against a synthetic USA-v0 memory layout.

A stand-in `cemu` module provides big-endian guest RAM, frame events and an overlay
recorder. It checks the projection math, Link/chest identification and that the
overlay scripts draw what they should. It cannot validate the live game: the camera
globals and HD layouts still need checking in Cemu (run camera_probe.py).

    python3 scripts/tests/test_wwhd_ports.py
"""
import math
import os
from pathlib import Path
import runpy
import struct
import sys
import tempfile
import types

SCRIPTS = Path(__file__).resolve().parents[1]
RAM_BASE, RAM_SIZE = 0x10000000, 0x00600000
TITLE = dict(title_id=0x0005000010143500, version=0, rpx_hash=0xB1C033DD,
             base_rpx_hash=0xB1C033DD, name="Synthetic WWHD", running=True, executable_hash=None)

ram = bytearray(RAM_SIZE)
callbacks = []
drawn = []
frame = [0]
windows = {}
clipboard = []
meshes = {}
mesh_camera = []
occluders = []
mouse_state = [(0.0, 0.0, False, False, False)]
pointer_capture = []
pad_state = [dict(buttons=0, left_x=0.0, left_y=0.0, right_x=0.0, right_y=0.0)]
pad_overrides = []
pro_state = [None]          # a Wii U Pro Controller on WPAD channel 0 (None = not connected)
pro_blocks = []
patch_hooks = []
mesh_styles = {}


class StubWidget:
    def __init__(self, label="", checked=False, value=0.0, text=""):
        self.label, self.checked, self.value, self.text, self.visible = label, checked, value, text, True
        self.presses = 0

    @property
    def clicked(self):
        pressed, self.presses = self.presses > 0, 0
        return pressed

    def set(self, text):
        self.text = text


class StubCanvas:
    """Records committed primitives; tests queue clicks/wheel like the UI would."""
    def __init__(self, width, height):
        self.width, self.height = width, height
        self.pending, self.committed = [], []
        self.clicks, self.right_clicks, self.wheel = [], [], 0.0

    def clear(self):
        self.pending = []

    def commit(self):
        self.committed = list(self.pending)

    def __getattr__(self, kind):
        if kind in ("line", "rect", "rect_filled", "circle", "circle_filled", "triangle",
                    "triangle_filled", "text"):
            return lambda *args, **kwargs: self.pending.append((kind, args, kwargs))
        raise AttributeError(kind)

    def take_click(self):
        return self.clicks.pop(0) if self.clicks else None

    def take_right_click(self):
        return self.right_clicks.pop(0) if self.right_clicks else None

    def take_wheel(self):
        wheel, self.wheel = self.wheel, 0.0
        return wheel

    # Inline editor (canvas.begin_edit): the test plays the user with finish_edit().
    editor, edit_result, edit_seq = None, None, 0

    def begin_edit(self, x, y, width, height, text=""):
        StubCanvas.edit_seq += 1
        self.editor, self.edit_result = dict(seq=StubCanvas.edit_seq, rect=(x, y, width, height), text=text), None
        return self.editor["seq"]

    def cancel_edit(self):
        self.editor = None
        return True

    def take_edit(self):
        result, self.edit_result = self.edit_result, None
        return result

    def finish_edit(self, text, committed=True):
        assert self.editor is not None, "no inline editor is open"
        self.edit_result, self.editor = (self.editor["seq"], committed, text), None

    def texts(self):
        # Folder headers start with a folder arrow; tests match their titles without it.
        return [args[2][2:] if args[2][:2] in ("▾ ", "▸ ") else args[2]
                for kind, args, _ in self.committed if kind == "text"]

    def row_y(self, label):
        return next(args[0][1] for kind, args, _ in self.committed if kind == "text"
                    and (args[2] == label or args[2][2:] == label))


class StubWindow:
    def __init__(self, title):
        self.title, self.widgets, self.canvas_obj = title, {}, None

    def _add(self, label, widget):
        self.widgets[label] = widget
        return widget

    def canvas(self, width, height):
        self.canvas_obj = self.canvas_obj or StubCanvas(width, height)
        return self.canvas_obj

    def checkbox(self, label, checked=False, **kwargs):
        return self._add(label, StubWidget(label, checked=checked))

    def slider_float(self, label, min=0.0, max=1.0, **kwargs):
        return self._add(label, StubWidget(label, value=min))

    def input_text(self, label, initial="", **kwargs):
        widget = StubWidget(label)
        widget.value = initial
        return self._add(label, widget)

    def text(self, text="", **kwargs):
        return self._add("text:%d" % len(self.widgets), StubWidget(text=text))

    def button(self, label, **kwargs):
        return self._add(label, StubWidget(label))


def valid(address, size=1):
    return RAM_BASE <= address and address + size <= RAM_BASE + RAM_SIZE and size >= 0


def read_bytes(address, size):
    if not valid(address, size):
        raise ValueError(f"unmapped read 0x{address:08X}+{size}")
    offset = address - RAM_BASE
    return bytes(ram[offset:offset + size])


def write_bytes(address, data):
    data = bytes(data)
    if not valid(address, len(data)):
        raise ValueError(f"unmapped write 0x{address:08X}")
    offset = address - RAM_BASE
    ram[offset:offset + len(data)] = data


code_hooks, code_hooks_enabled = [], [False]


def fire_hooks():
    for hook in code_hooks:
        hook.data = b"".join(read_bytes(a, n) for a, n in hook.ranges)
        hook.hits += 1


def install_cemu():
    cemu = types.ModuleType("cemu")
    memory = types.ModuleType("cemu.memory")
    event = types.ModuleType("cemu.event")
    overlay = types.ModuleType("cemu.overlay")
    memory.read_bytes, memory.write_bytes, memory.is_valid_address = read_bytes, write_bytes, valid
    for suffix, code in dict(u8="B", s8="b", u16="H", s16="h", u32="I", s32="i",
                             u64="Q", s64="q", f32="f", f64="d").items():
        codec = struct.Struct(">" + code)
        setattr(memory, "read_" + suffix, lambda a, c=codec: c.unpack(read_bytes(a, c.size))[0])
        setattr(memory, "write_" + suffix, lambda a, v, c=codec: write_bytes(a, c.pack(v)))
    class StubCodeHook:
        """Stands in for memory.add_code_hook: fire_hooks() copies the ranges, like the game reaching it."""
        def __init__(self, address, ranges, expected_opcode=None):
            if not code_hooks_enabled[0]:
                raise RuntimeError("Code hooks are not available in this build")
            self.address, self.ranges, self.hits, self.data = address, list(ranges), 0, None
            code_hooks.append(self)

        def read(self):
            return self.hits, frame[0], self.data

        def remove(self):
            code_hooks.remove(self)
    memory.add_code_hook = memory.CodeHook = StubCodeHook

    class StubPatchHook:
        def __init__(self, address, register, expected_opcode=None):
            self.address, self.register, self.expected, self.patches = address, register, expected_opcode, {}
            patch_hooks.append(self)

        def set(self, obj, adds, absolute=False):
            self.absolute = absolute
            if absolute and adds and obj:  # the game reaching the hooked instruction writes them
                for entry in adds:         # (absolute offsets wrap around the address space)
                    if len(entry) == 3:
                        write_bytes((obj + entry[0]) & 0xFFFFFFFF, struct.pack(">H", entry[1] & 0xFFFF))
                    else:
                        write_bytes((obj + entry[0]) & 0xFFFFFFFF, struct.pack(">f", entry[1]))
            if adds is None:
                self.patches.pop(obj, None)
            else:
                self.patches[obj] = list(adds)

        def remove(self):
            patch_hooks.remove(self)
    memory.add_patch_hook = StubPatchHook
    event.on_frameadvance = lambda function: callbacks.append(function) or function
    event.get_frame_count = lambda: frame[0]
    event.on_stop = event.on_unload = lambda function: function

    def record(kind):
        return lambda *args, **kwargs: drawn.append((kind, args, kwargs))
    for kind in ("line", "rect", "rect_filled", "circle", "circle_filled", "triangle",
                 "triangle_filled"):
        setattr(overlay, kind, record(kind))

    def text(pos, color, value, size=16.0, bold=False):
        drawn.append(("text", (pos, color, value, size), dict(bold=bold)))
    overlay.text = text
    overlay.clear = drawn.clear
    overlay.WIDTH, overlay.HEIGHT = 1280.0, 720.0

    def mesh(group, positions, colors, lines=False, on_top=False, thickness=0.0, opacity=-1.0):
        per = 2 if lines else 3
        assert 0 <= group < 12 and len(positions) % (3 * per) == 0
        assert len(colors) in (1, len(positions) // (3 * per)), (len(colors), len(positions))
        meshes[group] = (list(positions), list(colors), lines)
        mesh_styles[group] = (thickness, opacity)
    overlay.mesh = mesh
    def stub_mesh_camera(view, proj, *, background=0, occlude=False, **kwargs):
        mesh_camera.append((list(view), list(proj), dict(kwargs, background=background, occlude=occlude)))
    overlay.mesh_camera = stub_mesh_camera

    def stub_mesh_occluder(positions):
        assert len(positions) % 9 == 0
        occluders.append(list(positions))
    overlay.mesh_occluder = stub_mesh_occluder
    overlay.mouse = lambda: mouse_state[0]
    overlay.capture_mouse = pointer_capture.append
    controller = types.ModuleType("cemu.controller")
    controller.BUTTONS = {"A": 0x8000, "B": 0x4000, "X": 0x2000, "Y": 0x1000, "Left": 0x0800, "Right": 0x0400,
                          "Up": 0x0200, "Down": 0x0100, "ZL": 0x0080, "ZR": 0x0040, "L": 0x0020, "R": 0x0010,
                          "Plus": 0x0008, "Minus": 0x0004, "Home": 0x0002,
                          "StickR": 0x00020000, "StickL": 0x00040000}
    controller.get_state = lambda port=0: dict(pad_state[0])
    controller.get_physical_state = lambda port=0: dict(pad_state[0])
    controller.get_pro_state = lambda channel=0: dict(pro_state[0]) if channel == 0 and pro_state[0] else None
    controller.block_pro = pro_blocks.append
    controller.set_state = lambda port=0, state=None, **fields: pad_overrides.append(dict(state or {}, **fields))
    controller.clear_state = lambda port=0: pad_overrides.append(None)
    cemu.controller = controller
    sys.modules["cemu.controller"] = controller
    overlay.clear_mesh = meshes.clear
    gui = types.ModuleType("cemu.gui")
    gui.window = lambda title, **kwargs: windows.setdefault(title, StubWindow(title))
    gui.set_clipboard = clipboard.append
    cemu.memory, cemu.event, cemu.overlay, cemu.gui = memory, event, overlay, gui
    cemu.get_game_info = lambda: dict(TITLE)
    sys.modules.update({"cemu": cemu, "cemu.memory": memory, "cemu.event": event,
                        "cemu.overlay": overlay, "cemu.gui": gui})


def f32(address, *values):
    write_bytes(address, struct.pack(">%df" % len(values), *values))


def u32(address, value):
    write_bytes(address, struct.pack(">I", value))


def look_at(eye, target):
    """GC/J3D-style view matrix: the camera looks down its -Z axis."""
    forward = [t - e for t, e in zip(target, eye)]
    length = math.sqrt(sum(v * v for v in forward))
    back = [-v / length for v in forward]                       # +Z points behind the camera
    up = (0.0, 1.0, 0.0)
    right = [up[1] * back[2] - up[2] * back[1], up[2] * back[0] - up[0] * back[2], up[0] * back[1] - up[1] * back[0]]
    length = math.sqrt(sum(v * v for v in right))
    right = [v / length for v in right]
    true_up = [back[1] * right[2] - back[2] * right[1], back[2] * right[0] - back[0] * right[2],
               back[0] * right[1] - back[1] * right[0]]
    rows = []
    for axis in (right, true_up, back):
        rows += [*axis, -sum(a * e for a, e in zip(axis, eye))]
    return rows


def perspective(fovy_deg=60.0, aspect=16 / 9, near=1.0, far=100000.0):
    f = 1.0 / math.tan(math.radians(fovy_deg) / 2)
    return [f / aspect, 0, 0, 0,
            0, f, 0, 0,
            0, 0, (far + near) / (near - far), 2 * far * near / (near - far),
            0, 0, -1, 0]


def build_world(profile, transposed=False):
    ram[:] = bytes(RAM_SIZE)
    names = [("kusax1", 0x01B3), ("takara", 0x0126), ("takara2", 0x0126), ("Bk", 0x00F1),
             ("ScnChg", 0x0029), ("TagEv", 0x0199)]
    for index, (name, pid) in enumerate(names):
        write_bytes(profile.actor_names + index * 12, name.encode().ljust(8, b"\0") + struct.pack(">HbB", pid, -1, 0))
    actors = {"link": (0x10400000, 0x0000, (0.0, 0.0, 0.0)),
              "chest": (0x10410000, 0x0126, (300.0, 0.0, -200.0)),
              "moblin": (0x10420000, 0x00F1, (-250.0, 0.0, 100.0)),
              "behind": (0x10430000, 0x01B3, (0.0, 0.0, 2000.0))}
    nodes = 0x10500000
    u32(profile.actor_queue, nodes)
    u32(profile.actor_queue + 8, len(actors))
    for index, (base, pid, position) in enumerate(actors.values()):
        node = nodes + index * 0x20
        u32(node + 8, node + 0x20 if index + 1 < len(actors) else 0)
        u32(node + 12, base)
        write_bytes(base + profile.actor_type, struct.pack(">H", pid))
        write_bytes(base + profile.actor_subtype, b"\xff")
        f32(base + profile.actor_position, *position)
    link = actors["link"][0]
    u32(profile.player_pointer, link)
    f32(link + profile.player_speed, 17.5)
    save = 0x10550000
    u32(profile.save_pointer, save)
    write_bytes(save + 0x20, struct.pack(">HHH", 12, 9, 250))
    write_bytes(save + profile.save_event + 2, b"\x80")  # +0x02 0x80: Forest of Fairies intro
    write_bytes(profile.next_stage, b"sea\0\0\0\0\0" + struct.pack(">HbbBB", 0, 44, -1, 0, 0))
    write_bytes(profile.stay_room, b"\x2c")
    write_bytes(profile.current_stage, b"sea\0\0\0\0\0" + struct.pack(">Hbb", 0, 44, 0))
    restart = save + profile.save_restart
    write_bytes(restart, b"\x2c")
    write_bytes(restart + 0x16, struct.pack(">h3f", 0x4000, 100.0, 200.0, -300.0))
    turn = save + profile.save_turn_restart
    write_bytes(turn, struct.pack(">3fIhb", 1.0, 2.0, 3.0, 7, -0x8000, 11))
    # Process layers: one layer, list 0 = Link -> chest (leaf actors), list 1 = a scene node.
    for address, value in ((profile.type_leaf, 11), (profile.type_node, 12), (profile.type_actor, 13),
                           (profile.type_kankyo, 14), (profile.type_msg, 15)):
        u32(address, value)
    layer, lists, scene, prof = 0x105A0000, 0x105A0100, 0x105B0000, 0x105A0200
    u32(profile.layer_list, layer)
    write_bytes(layer + 0xC, struct.pack(">3I", 7, lists, 2))
    link_base, chest_base = actors["link"][0], actors["chest"][0]
    write_bytes(lists, struct.pack(">3I", link_base + 0x18, chest_base + 0x18, 2))
    u32(lists + 0xC, scene + 0x18)
    u32(link_base + 0x18 + 8, chest_base + 0x18)
    u32(prof + 0x10, 0x6A30)
    for base, pid, kind in ((link_base, 1, 13), (chest_base, 2, 13), (scene, 3, None)):
        u32(base + 4, pid)
        u32(base + 0xB8, 11 if kind else 12)
        if kind:
            u32(base + 0xC4, kind)
    u32(link_base + 0x10, prof)
    # HD proc ids (base_process_class::mProcName) and the profile list: PLAYER = 168, TBOX = 292.
    write_bytes(link_base + 8, struct.pack(">h", 168))
    write_bytes(chest_base + 8, struct.pack(">h", 292))
    u32(0x101F3EE0 + 168 * 4, prof)
    u32(prof + 0x24, 0x105A0300)                                        # actor_method_class
    write_bytes(0x105A0300, struct.pack(">5I", 0x02100000, 0x02100010, 0x02100020, 0x02100030, 0x02100040))
    write_bytes(scene + 0x0C, b"\x01\x00\x00\x07")
    u32(scene + 0xCC, 9)
    # FILI for rooms 44 and 3, an RTBL with two groups and an EVNT table with two entries.
    stride = profile.room_status_stride
    u32(profile.room_status + 44 * stride + 0x18, 0x105C0000)
    write_bytes(0x105C0000, struct.pack(">If", 0x40080005, 2.0))
    u32(profile.room_status + 3 * stride + 0x18, 0x105C0010)
    write_bytes(0x105C0010, struct.pack(">If", 0, 0.0))
    u32(profile.stage_data + 0x10, 0x105C0080)
    write_bytes(0x105C0080, struct.pack(">iI", 2, 0x105C0090))
    write_bytes(0x105C0090, struct.pack(">II", 0x105C0100, 0x105C0110))
    write_bytes(0x105C0100, struct.pack(">BBBBI", 2, 0x10, 1, 0, 0x105C0120))
    write_bytes(0x105C0110, struct.pack(">BBBBI", 1, 0, 0, 0, 0x105C0124))
    write_bytes(0x105C0120, bytes([0, 0x80 | 44, 0, 0, 3]))
    u32(profile.stage_data + 0x64, 0x105C0200)
    write_bytes(0x105C0200, struct.pack(">iI", 2, 0x105C0300))
    write_bytes(0x105C0300, b"\x01OPENING".ljust(16, b"\0") + bytes([0, 0, 0xFF, 0xFF, 0xFF, 0, 0, 0]))
    write_bytes(0x105C0318, b"\xffDEFAULT_START".ljust(16, b"\0") + bytes([0, 0, 0xFF, 5, 0, 0, 0, 0]))
    # event_list.dat: three events; OPENING (state 2, two staff) is used by EVNT 0x00.
    # Pointers {header, events, staff, cuts, properties, floats, ints, strings}; header counts at slot*8-4.
    manager = profile.game_info + 0x52C4
    write_bytes(manager, struct.pack(">8I", 0x105D0000, 0x105D0100, 0x105D0400, 0x105D0600, 0x105D0900,
                                     0x105D0A00, 0x105D0A40, 0x105D0A80))
    write_bytes(0x105D0000, struct.pack(">14i", 0, 3, 0, 4, 0, 5, 0, 2, 0, 4, 0, 2, 0, 16))
    for index, (name, state, staff) in enumerate((("NORMAL", 0, 0), ("OPENING", 2, 2), ("DEFAULT_START", 0, 1))):
        record = 0x105D0100 + index * 0xB0
        write_bytes(record, name.encode().ljust(32, b"\0"))
        write_bytes(record + 0x2C, struct.pack(">2i", 0, 1))
        write_bytes(record + 0x7C, struct.pack(">i", staff))
        write_bytes(record + 0x80, struct.pack(">5i", 7, -1, -1, -1, -1))
        write_bytes(record + 0xA4, struct.pack(">i", state))
    for index, (name, first, current) in enumerate((("Link", 0, 1), ("camera", -1, -1), ("x", -1, -1), ("y", -1, -1))):
        record = 0x105D0400 + index * 0x50
        write_bytes(record, name.encode().ljust(32, b"\0"))
        write_bytes(record + 0x2C, struct.pack(">3i", 2 if index == 1 else 0, first, -1))
        write_bytes(record + 0x38, struct.pack(">ih", current, 0) + struct.pack(">h", 17))
    for index in range(5):                                             # cut 0 -> cut 1; cut 0 has two properties
        record = 0x105D0600 + index * 0x50
        name, prop, nxt = (("WAIT", 0, 1), ("MOVE", -1, -1))[index] if index < 2 else ("NONE", -1, -1)
        write_bytes(record, name.encode().ljust(32, b"\0"))
        write_bytes(record + 0x28, struct.pack(">6i", -1, -1, -1, 5 if index == 1 else -1, prop, nxt))
    write_bytes(0x105D0900, b"Timer".ljust(32, b"\0") + struct.pack(">5i", 0, 3, 0, 1, 1))
    write_bytes(0x105D0940, b"Pos".ljust(32, b"\0") + struct.pack(">5i", 1, 1, 0, 1, -1))
    write_bytes(0x105D0A00, struct.pack(">3f", 1.0, 2.0, 3.0))
    write_bytes(0x105D0A40, struct.pack(">i", 30))
    u32(profile.game_info + 0x5300, 1 << 7)                           # event flag 7 set, 5 clear
    # The playing STB (HD demo statics): one JACT track "Link": WAIT 30, an animation-frame paragraph, END.
    track = (struct.pack(">I4sHH4s", 0x24, b"JACT", 0, 4, b"Link") + struct.pack(">I", 0x0200001E)
             + struct.pack(">I", 0x80000008) + struct.pack(">HHf", 4, (59 << 5) | 2, 12.5) + struct.pack(">I", 0))
    write_bytes(0x105D1000, b"STB\0\xfe\xff\x00\x03" + struct.pack(">II", 0x44, 1) + b"jstudio\0".ljust(16, b"\0") + track)
    write_bytes(0x101D6004, struct.pack(">4i", 0x105D1000, 42, 40, 1))
    write_bytes(0x1047E6B8, b"Demo04\0")
    # ZeldaHeap (sead::ExpHeap): a used block holding Link's actor, another used block, one free block.
    heap, start = 0x105E0000, 0x103FF000
    u32(0x1048CF34, heap)
    u32(heap + 0x10, heap + 0x200)
    write_bytes(heap + 0x200, b"ZeldaHeap\0")
    write_bytes(heap + 0x1C, struct.pack(">3I", start, 0x2000, 0))
    blocks = {"used_a": (start, 0x80, 0), "used_link": (0x103FFFF0, 0x900, 0), "free": (0x10400910, 0x6E0, 0)}
    for address, size, pad in blocks.values():
        write_bytes(address + 8, struct.pack(">2I", size, pad))
    # free list: head <-> free;  use list: head -> used_a -> used_link -> head
    write_bytes(heap + 0x98, struct.pack(">2I2i", 0x10400910, 0x10400910, 1, 0))
    write_bytes(0x10400910, struct.pack(">2I", heap + 0x98, heap + 0x98))
    write_bytes(heap + 0xA8, struct.pack(">2I2i", 0x103FFFF0, start, 2, 0))
    write_bytes(start, struct.pack(">2I", heap + 0xA8, 0x103FFFF0))
    write_bytes(0x103FFFF0, struct.pack(">2I", start, heap + 0xA8))
    # SCLS: stage table with two exits, room 44 table with one.
    scls = 0x10590000
    u32(profile.stage_data + profile.stage_scls, scls)
    write_bytes(scls, struct.pack(">iI", 2, scls + 0x20))
    write_bytes(scls + 0x20, b"Adanmae\0" + bytes([2, 0, 0x13, 0]) + b"M_NewD2\0" + bytes([0, 0xFF, 0x01, 0]))
    room_info = scls + 0x100
    u32(profile.room_status + 44 * profile.room_status_stride + profile.room_scls, room_info)
    write_bytes(room_info, struct.pack(">iI", 1, room_info + 0x10))
    write_bytes(room_info + 0x10, b"sea\0\0\0\0\0" + bytes([5, 11, 0x0A, 0]))
    # Background collision: a static mesh (ground, slope, vertical wall) and a movable one.
    manager = profile.game_info + profile.bgs_offset
    def add_mesh(slot, bgw, cbgw_flags, verts, tris, ti_words, actor=0):
        dzb, vtx, tri, ti = bgw + 0x100, bgw + 0x200, bgw + 0x400, bgw + 0x600
        write_bytes(manager + slot * 0x14, struct.pack(">4I", bgw, 1, 0xFFFFFFFF, actor))
        write_bytes(bgw + 0x6C, bytes([cbgw_flags]))
        u32(bgw + 0x90, vtx)
        u32(bgw + 0x94, dzb)
        for i, v in enumerate(verts):
            f32(vtx + i * 12, *v)
        for i, t in enumerate(tris):
            write_bytes(tri + i * 10, struct.pack(">5H", *t, 0))
        for i, w in enumerate(ti_words):
            write_bytes(ti + i * 16, struct.pack(">4I", *w))
        write_bytes(dzb, struct.pack(">iIiI", len(verts), vtx, len(tris), tri))
        write_bytes(dzb + 0x28, struct.pack(">iI", len(ti_words), ti))
    add_mesh(0, 0x10560000, 0x20, [(0, 0, 0), (100, 0, 0), (0, 0, 100), (0, 100, 0)],
             [(0, 2, 1, 0), (0, 3, 1, 0), (0, 2, 1, 1)], [(0x3F << 13, 0, 0, 0), (2 << 13, 0x1000, 0, 0)])
    write_bytes(0x10560100 + 0x20, struct.pack(">iI", 1, 0x10560800))              # one DZB group
    write_bytes(0x10560800, bytes(0x24) + struct.pack(">6HI", 0xFFFF, 0xFFFF, 0xFFFF, 44, 0, 0, 0x100))
    add_mesh(1, 0x10570000, 0x01, [(-300, 0, 0), (-200, 0, 0), (-300, 0, 100)], [(0, 2, 1, 0)],
             [(0x3F << 13, 0, 0, 0)], actor=actors["moblin"][0])
    # Colliders in the cCcS registry: a sword cylinder (AT+CO, Bk), a target sphere (TG, Link),
    # a push capsule (CO, ownerless) and one record with an unknown vtable.
    ccs = profile.game_info + 0x26A4
    def add_collider(address, obj_vt, shape_vt, shape, at=0, tg=0, co=0, at_type=0, tg_type=0, owner=0):
        write_bytes(address, bytes(0x150))
        write_bytes(address, struct.pack(">I", 1 if at else 0))
        write_bytes(address + 0x10, struct.pack(">IB", at_type, 2))
        write_bytes(address + 0x18, struct.pack(">I", 1 if tg else 0))
        write_bytes(address + 0x28, struct.pack(">II", tg_type, 0x7F if co else 0))
        u32(address + 0x3C, obj_vt)
        u32(address + 0x114, shape_vt)
        f32(address + 0x118, *shape)
        if owner:
            u32(address + 0x44, address + 0x140 - 0x0C)   # a tiny cCcD_Stts whose +0xC is the owner
            u32(address + 0x140, owner)
    add_collider(0x10580000, 0x1004B108, 0x1004B160, (0, 0, -100, 30, 80), at=1, co=1, at_type=0x2,
                 owner=actors["moblin"][0])
    add_collider(0x10580200, 0x1004B200, 0x1004B258, (0, 50, 0, 40), tg=1, tg_type=0xFFFFFFBF,
                 owner=actors["link"][0])
    add_collider(0x10580400, 0x1004AF18, 0x1004AF70, (0, 0, 0, 0, 100, 0, 0, 20),   # start, end, +0x130, radius
                 co=1)
    add_collider(0x10580600, 0x12345678, 0x12345678, (0, 0, 0), at=1)
    write_bytes(ccs, struct.pack(">2I", 0x10580000, 0x10580600))
    u32(ccs + 0x400, 0x10580200)
    write_bytes(ccs + 0x1000, struct.pack(">2I", 0x10580000, 0x10580400))
    write_bytes(ccs + 0x2800, struct.pack(">4I", 2, 1, 2, 4))
    f32(profile.view_matrix, *look_at((0.0, 0.0, 500.0), (0.0, 0.0, 0.0)))
    proj = perspective()
    if transposed:
        proj = [proj[column * 4 + row] for row in range(4) for column in range(4)]
    f32(profile.projection_matrix, *proj)
    return actors


def save_base():
    from ww.profile import USA
    return struct.unpack(">I", read_bytes(USA.save_pointer, 4))[0]


def run_script(name):
    callbacks.clear()
    drawn.clear()
    windows.clear()
    meshes.clear()
    runpy.run_path(str(SCRIPTS / name), run_name="__main__")
    return step()


def step(frames=1):
    for _ in range(frames):
        frame[0] += 1
        for callback in callbacks:
            callback()
    return list(drawn)


def texts(commands):
    return [args[2] for kind, args, _ in commands if kind == "text"]


def main():
    os.environ["CEMU_WW_DATA_DIR"] = tempfile.mkdtemp(prefix="wwhd-test-")    # pins, control files
    install_cemu()
    sys.path.insert(0, str(SCRIPTS))
    from ww.profile import USA
    from ww.camera import Projector
    from ww.actors import Player, TBox
    from ww.actor import iter_actors, proc_id

    for transposed in (False, True):
        actors = build_world(USA, transposed)
        camera = Projector()
        assert camera.valid, camera.problem
        assert camera.transposed == transposed
        eye = camera.camera_position()
        assert all(abs(a - b) < 1e-3 for a, b in zip(eye, (0.0, 0.0, 500.0))), eye
        centre = camera.project(0.0, 0.0, 0.0)
        assert abs(centre[0] - 640) < 1e-3 and abs(centre[1] - 360) < 1e-3 and abs(centre[2] - 500) < 1e-3
        right, up = camera.project(100.0, 0.0, 0.0), camera.project(0.0, 100.0, 0.0)
        assert right[0] > 640 and abs(right[1] - 360) < 1e-3, right   # +X is screen right
        assert up[1] < 360 and abs(up[0] - 640) < 1e-3, up            # +Y is screen up
        assert Projector(flip_y=True).project(0.0, 100.0, 0.0)[1] > 360
        assert camera.project(0.0, 0.0, 2000.0) is None               # behind the eye

    actors = build_world(USA)
    f32(USA.view_matrix, *([0.0] * 12))
    assert not Projector().valid and Projector().project(0, 0, 0) is None
    actors = build_world(USA)

    link = Player()
    assert link.label == "Link" and link.base == actors["link"][0] and link.true_speed() == 17.5
    labels = [actor.label for actor in iter_actors()]
    assert labels == ["Link", "takara", "Bk", "kusax1"], labels
    assert proc_id("takara") == 0x0126 and proc_id("nothing") is None
    assert [a.base for a in iter_actors("Link")] == [actors["link"][0]]
    TBox(actors["chest"][0])
    try:
        TBox(actors["moblin"][0])
    except ValueError:
        pass
    else:
        raise AssertionError("a non-chest actor was accepted as a chest")

    probe = run_script("probes/camera_probe.py")
    assert any("Link (0, 0, 0)" in text for text in texts(probe)), texts(probe)

    # Controller menu: L + Minus opens it; the game keeps its input; values edit in place.
    def press(*names, frames=1, pro=False):
        from cemu import controller as pad
        mask = sum(pad.BUTTONS[n] for n in names)
        held = dict(buttons=mask, left_x=0.0, left_y=0.0, right_x=0.0, right_y=0.0)
        if pro:
            pro_state[0] = held
        else:
            pad_state[0] = held
        step(frames)
        pad_state[0] = dict(buttons=0, left_x=0.0, left_y=0.0, right_x=0.0, right_y=0.0)
        if pro_state[0] is not None:
            pro_state[0] = dict(buttons=0, left_x=0.0, left_y=0.0, right_x=0.0, right_y=0.0)
        return texts(step())

    def joined(commands):
        return " | ".join(commands)

    pad_overrides.clear()
    callbacks.clear(), drawn.clear(), windows.clear(), meshes.clear()
    first_ns = runpy.run_path(str(SCRIPTS / "wwhd_menu.py"), run_name="__main__")
    closed = texts(step())
    assert "WWHD Menu" in closed and "L" in closed and "-" in closed, closed      # [L] + [-] WWHD Menu hint
    # Built-in defaults: every view mode off, game input blocked while open, both watchers on.
    assert not any(first_ns["world"].get(k) for k in ("collision", "colliders", "culling", "freecam"))
    assert first_ns["watcher"].enabled and first_ns["actors_watch"].enabled
    shown = press("L", "Minus")
    assert "WWHD Menu" in shown and "View" in shown and "Player" in shown and "Actor Processes" in shown, shown
    assert pad_overrides and pad_overrides[-1]["buttons"] == 0, pad_overrides      # the game sees a neutral pad
    assert any("game input: blocked" in text for text in shown), shown
    first_ns["menu"].block_game = False                                             # from here: the game keeps
    first_ns["watcher"].enabled = first_ns["actors_watch"].enabled = False          # its input; no watcher text
    pad_overrides.clear()
    step()
    assert pad_overrides == [None], pad_overrides                                  # the pad is handed back once
    pad_overrides.clear()
    shown = texts(step())
    assert not pad_overrides, pad_overrides
    assert any("game input: on" in text for text in shown), shown
    for axes in (dict(left_y=-1.0), dict(left_y=1.0), dict(left_x=1.0), dict(right_y=-1.0)):   # sticks: no menu input
        pad_state[0] = dict(dict(buttons=0, left_x=0.0, left_y=0.0, right_x=0.0, right_y=0.0), **axes)
        shown = texts(step(20))
        assert any(t.startswith("1 / ") for t in shown), (axes, shown)           # cursor still on View
    pad_state[0] = dict(buttons=0, left_x=0.0, left_y=0.0, right_x=0.0, right_y=0.0)
    press("Down")                                                                    # Player
    shown = press("A")                                                               # open Player
    assert "Status" in shown and "Inventory" in shown and "Position slots" in shown, shown
    press("Down"), press("Down"), press("Down")                                     # Move Link, Link, Status
    shown = press("A")                                                               # open Status
    assert any("(2.25 hearts)" in text for text in shown), shown
    press("Down")                                                                    # Health
    press("A"), press("Up")
    shown = press("A")                                                               # write 9 + 1
    save = save_base()
    assert struct.unpack(">H", read_bytes(save + 0x22, 2))[0] == 10, joined(shown)
    press("Y")                                                                       # lock health at 10
    write_bytes(save + 0x22, struct.pack(">H", 3))
    step()
    assert struct.unpack(">H", read_bytes(save + 0x22, 2))[0] == 10
    press("Y")                                                                       # unlock
    shown = press("R")                                                               # pin Health
    assert "Watches" not in shown and "Watching Health" in shown and "Health" in shown, shown   # no title plate
    write_bytes(save + 0x22, struct.pack(">H", 9))
    step()
    assert struct.unpack(">H", read_bytes(save + 0x22, 2))[0] == 9
    for _ in range(7):
        press("Down")
    shown = press("A", pro=True)                                                     # Pro Controller: open Inventory
    assert "Items" in shown and "Equipment" in shown, shown
    press("Down", pro=True)
    shown = press("A", pro=True)                                                     # open Items
    assert " 0 Telescope" in shown and " 1 Sail" in shown, shown
    write_bytes(save + 0x20 + 0x3C, b"\xFF")
    press("Down")
    press("A"), press("Up")
    shown = press("A")                                                               # (none) -> Telescope
    assert read_bytes(save + 0x20 + 0x3C, 1) == b"\x20", joined(shown)
    assert any("Telescope  [20]" in text for text in shown), shown
    # View: B back to the top, open View, turn collision and the free cam on.
    for _ in range(3):                                                               # Items, Inventory, Player
        press("B")
    shown = press("Up")                                                              # View
    shown = press("A")
    assert "Collision" in shown and "Free cam" in shown and "Colliders" in shown and "Culling" in shown, shown
    assert "Triggers" in shown, shown
    assert any("Draw radius (0 = all)" in t for t in shown), shown                 # in View itself
    press("Down")
    meshes.clear()
    press("A")                                                                       # Collision on
    step(4)
    assert meshes and any(len(positions) for positions, _colors, _lines in meshes.values()), meshes.keys()
    press("Down"), press("Down"), press("Down"), press("Down")                        # Colliders, Triggers, Culling, Free cam
    press("A")                                                                       # Free cam on
    shown = press("L", "Minus", pro=True)                                            # close with the Pro
    assert "Player" not in shown and any(text.startswith("FREE CAM") for text in shown), shown
    assert pad_overrides and pad_overrides[-1]["buttons"] == 0 and pro_blocks[-1] is True   # cam drives, Link holds
    pro_state[0] = dict(buttons=0, left_x=0.0, left_y=1.0, right_x=0.0, right_y=0.0)       # push forward
    before = next(text for text in texts(step()) if text.startswith("FREE CAM"))
    after = next(text for text in texts(step(3)) if text.startswith("FREE CAM"))
    assert before != after, (before, after)
    pro_state[0] = None
    press("L", "Minus")                                                              # menu open: pad back to the game
    assert pad_overrides[-1] is None and pro_blocks[-1] is False
    press("L", "Minus")
    # Menu Flags section: the flag-code tool and the named story-flag bits, through the node API.
    callbacks.clear()
    menu_ns = runpy.run_path(str(SCRIPTS / "wwhd_menu.py"), run_name="__main__")
    callbacks.clear()
    from ww import flags as menu_flags
    menu = menu_ns["menu"]
    flag_root = next(node for node in menu.root if node.label == "Flags")
    by_label = {node.label: node for node in flag_root.children}
    code_folder, story = by_label["Flag code"], by_label["Story Flags"]
    code_value, name, toggle = code_folder.children[:3]
    code_value.commit(0x0280)
    assert name.value_text() == "Forest of Fairies Intro Cutscene", name.value_text()
    was = menu_flags.is_event_bit(0x0280)
    toggle.activate(menu)
    assert menu_flags.is_event_bit(0x0280) is not was and toggle.value_text() == ("off" if was else "ON")
    toggle.activate(menu)
    group = menu.children(story, ("Flags", "Story Flags"))[0]
    byte = next(node for node in group.children if node.label.startswith("+0x02"))
    cell = byte.children[0]
    assert cell.label.startswith("0280 Forest of Fairies"), cell.label
    cell.activate(menu)
    assert menu_flags.is_event_bit(0x0280) is not was
    cell.activate(menu)
    assert menu_flags.is_event_bit(0x0280) is was and byte.value_text().endswith("set")
    scene = menu.children(by_label["Scene Flags"], ("Flags", "Scene Flags"))
    assert scene[0].label == "Stage bank" and any(node.label.startswith("Switches 0-127") for node in scene), \
        [node.label for node in scene]

    # Flag watcher: a set story flag is reported by code and name; a stage load is not a flood.
    watcher = menu_ns["watcher"]
    watcher.enabled, watcher.show_cleared = True, False
    watcher.log.clear()
    watcher.update(1000)                                                          # baseline
    event_base = save_base() + 0x644
    byte2 = read_bytes(event_base + 2, 1)[0]
    write_bytes(event_base + 2, bytes([byte2 ^ 0x80]))                            # flip 0x0280
    watcher.update(1001)
    now_set = bool((byte2 ^ 0x80) & 0x80)
    assert [e["text"] for e in watcher.log] == (["Story 0x0280 Forest of Fairies Intro Cutscene"] if now_set else []), \
        watcher.log
    write_bytes(event_base + 2, bytes([byte2]))
    watcher.show_cleared = True
    watcher.update(1002)
    assert watcher.log[-1]["text"] == "Story 0x0280 Forest of Fairies Intro Cutscene"
    info = save_base() + 0x20
    scene_byte = read_bytes(info + 0x778 + 0x07, 1)[0]
    write_bytes(info + 0x778 + 0x07, bytes([scene_byte | 0x01]))                  # switch 0
    if not scene_byte & 0x01:
        watcher.update(1003)
        assert watcher.log[-1]["text"] == "Scene Switch 0" and watcher.log[-1]["set"], watcher.log[-1]
    write_bytes(info + 0x79C, bytes([read_bytes(info + 0x79C, 1)[0] ^ 0x01]))      # stage changes
    write_bytes(info + 0x778 + 0x00, b"\xFF\xFF\xFF\xFF")                       # ... and its bank loads
    count = len(watcher.log)
    watcher.update(1004)
    assert len(watcher.log) == count                                              # re-baselined, silent
    drawn.clear()
    menu_ns["draw_watcher"](1004)
    assert any("Forest of Fairies" in text for text in texts(drawn)), texts(drawn)
    watcher.enabled = False

    # Sail: the item, its got bit, button 5 and the live button item, like the game's item-get.
    from ww import inventory as inv
    inv.set_item(inv.SAIL_SLOT, 0x77)                                             # Swift Sail
    assert read_bytes(info + 0x3C + 1, 1) == b"\x77"
    assert read_bytes(info + 0x51 + 1, 1)[0] & 0x03 == 0x03                       # got bits 1:0 and 1:1
    assert read_bytes(info + 0x09 + 4, 1) == b"\x01"                              # button 5 -> slot 1
    assert read_bytes(USA.game_info + 0x12A0 + 0x491B + 4, 1) == b"\x77"          # mSelectItem[4]
    assert inv.ITEM_NAMES[0x77] == "Swift Sail" and 0x77 in inv.ITEM_SLOTS[1][1]

    # Move Link: the sticks move / turn Link while the tool is on and the menu is closed.
    link_base = 0x10400000
    start = struct.unpack(">3f", read_bytes(link_base + 0x314, 12))
    start_angle = struct.unpack(">H", read_bytes(link_base + 0x322, 2))[0]
    menu_ns["set_mover"](True)
    assert menu.capture_request() is True                                          # game input held
    menu_ns["move_player"](dict(buttons=0, left_x=0.0, left_y=1.0, right_x=0.5, right_y=0.0), False)
    moved = struct.unpack(">3f", read_bytes(link_base + 0x314, 12))
    assert abs(math.dist(moved, start) - menu_ns["mover"]["speed"]) < 1e-3, (start, moved)
    assert any(h.address == 0x023FDA70 and h.register == 3 and h.absolute for h in patch_hooks)  # posMove hook
    posmove = next(h for h in patch_hooks if h.address == 0x023FDA70)
    assert {e[0] for e in posmove.patches[link_base] if len(e) == 3} == {0x322, 0x32A}   # angles by the hook
    assert read_bytes(link_base + 0x300, 12) == read_bytes(link_base + 0x314, 12)  # old = current
    angle = struct.unpack(">H", read_bytes(link_base + 0x322, 2))[0]
    assert angle != start_angle and read_bytes(link_base + 0x32A, 2) == read_bytes(link_base + 0x322, 2)
    menu_ns["move_player"](dict(buttons=0x40, left_x=0.0, left_y=0.0, right_x=0.0, right_y=0.0), False)  # ZR
    up = struct.unpack(">3f", read_bytes(link_base + 0x314, 12))
    assert abs(up[1] - moved[1] - menu_ns["mover"]["speed"]) < 1e-3, (moved, up)
    write_bytes(link_base + 0x314, struct.pack(">3f", 0.0, -500.0, 0.0))             # the game drops him
    menu_ns["move_player"](dict(buttons=0, left_x=0.0, left_y=1.0, right_x=0.0, right_y=0.0), True)  # menu open
    assert struct.unpack(">3f", read_bytes(link_base + 0x314, 12)) == up            # held, not driven
    menu_ns["set_mover"](False)
    assert menu.capture_request() is False
    assert not any(h.address == 0x023FDA70 for h in patch_hooks)                  # hook removed
    write_bytes(link_base + 0x314, struct.pack(">3f", *start))
    write_bytes(link_base + 0x322, struct.pack(">H", start_angle))

    # Pins: a pinned folder lists its rows in the panel, and pins are saved for the next run.
    menu.pin_file = Path(os.environ["CEMU_WW_DATA_DIR"]) / "pins-test.json"
    menu.pins = []
    link_folder = menu.resolve(("Player", "Link"))
    menu.toggle_pin(link_folder, ("Player", "Link"))
    rows = menu.pinned_rows()
    assert rows[0][:2] == ("head", "Link") and any(r[1] == "Position X" for r in rows), rows
    drawn.clear()
    menu.draw_pins()
    assert "Position X" in texts(drawn) and "Watches" not in texts(drawn), texts(drawn)
    again = type(menu)("again", menu.root)
    again.pin_file = menu.pin_file
    again.load_pins()
    assert [path for path, _node in again.pins] == [("Player", "Link")], again.pins
    assert again.pinned_rows()[0][1] == "Link"                                     # found again by path

    # Editing: D-pad Left makes the step smaller, Right makes it larger.
    from ww import menu as menu_module
    B = menu_module.BUTTONS

    def held(*names, **axes):
        return dict(dict(buttons=sum(B[n] for n in names), left_x=0.0, left_y=0.0, right_x=0.0, right_y=0.0,
                         sources=1), **axes)
    stepper = menu_module.Pad()
    editor = menu_module.Editor(None, dict(kind="int", value=5, lo=0, hi=100000))
    for names, want in ((("Right",), 10), ((), 10), (("Right",), 100), ((), 100), (("Left",), 10),
                        ((), 10), (("Left",), 1), ((), 1), (("Left",), 1)):
        stepper.read(held(*names))
        editor.handle(stepper)
        assert editor.step() == want, (names, editor.step(), want)
    assert "smaller / larger" in editor.step_text()
    stepper.read(held())                                                          # release Left first
    editor = menu_module.Editor(None, dict(kind="float", value=1.5))
    for names, want in ((("Left",), 0.1), ((), 0.1), (("Left",), 0.01), ((), 0.01), (("Right",), 0.1)):
        stepper.read(held(*names))
        editor.handle(stepper)
        assert abs(editor.step() - want) < 1e-12, (names, editor.step(), want)

    # Moving panels: the D-pad moves the Watches panel / menu / input display; A keeps it, B puts it back.
    assert set(menu.movers) >= {"Menu", "Watches", "Input display"}
    menu.pin_origin = None
    start = menu.watch_origin()
    assert start == (1280.0 - menu.pin_width - 8, 8.0)
    assert menu.start_move("Watches").startswith("Moving Watches")
    for _ in range(4):
        menu.pad.read(held("Left", "Down"))
        menu.handle_move()
    menu.pad.read(held("Left", "Y"))                                              # Y: four times as fast
    menu.handle_move()
    assert menu.watch_origin() == (start[0] - 20.0, start[1] + 10.0), menu.watch_origin()
    drawn.clear()
    saved_pins, menu.pins = menu.pins, []
    menu.draw_pins()                                                              # shown while moving, even empty
    assert "(none)" in texts(drawn) and "R on a row" in texts(drawn), texts(drawn)
    menu.pins = saved_pins
    menu.pad.read(held())
    menu.pad.read(held("A"))
    menu.handle_move()
    assert menu.moving is None and menu.pin_origin == (start[0] - 20.0, start[1] + 10.0)
    menu_before = menu.origin
    menu.start_move("Menu")
    menu.pad.read(held("Right"))
    menu.handle_move()
    assert menu.origin == (menu_before[0] + 2.5, menu_before[1])
    menu.pad.read(held())
    menu.pad.read(held("B"))
    menu.handle_move()
    assert menu.moving is None and menu.origin == menu_before                    # cancelled: back where it was
    menu.pin_origin = None

    # Input display: lit buttons in their colours, stick dots and values; nothing while it is off.
    inputs = menu_ns["inputs"]
    inputs.enabled, inputs.origin = True, (100.0, 400.0)
    drawn.clear()
    inputs.draw(held("A", "ZR", "StickL", "Up", left_x=1.0, left_y=0.5, right_y=-1.0))
    shown = texts(drawn)
    assert "Input" not in shown and "+1.00 +0.50" in shown and "+0.00 -1.00" in shown, shown   # no title plate
    width, height = inputs.size()
    assert (width, height) == (146.0, 128.0)
    shoulders = {args[2]: args[0] for kind, args, _ in drawn if kind == "text" and args[2] in ("ZL", "L", "R", "ZR")}
    assert sorted(shoulders, key=lambda n: shoulders[n][0]) == ["ZL", "L", "R", "ZR"]   # one row, left to right
    assert len({round(p[1]) for p in shoulders.values()}) == 1
    assert all(100.0 <= args[0][0] <= 100.0 + width and 400.0 <= args[0][1] <= 400.0 + height
               for kind, args, _ in drawn if kind == "text")                      # everything inside the panel
    from ww.input_display import InputDisplay as _InputDisplay
    assert _InputDisplay().enabled is True                                        # on by default
    fills = [args[2] for kind, args, _ in drawn if kind in ("circle_filled", "rect_filled")]
    assert menu_module.BUTTON_COLORS["A"] in fills and menu_module.BUTTON_COLORS["B"] not in fills
    assert menu_module.BUTTON_COLORS["ZR"] in fills
    assert all(x >= 100.0 - 20 for kind, args, _ in drawn if kind == "text" for x in [args[0][0]])
    drawn.clear()
    inputs.enabled = False
    inputs.draw(held("A"))
    assert not drawn
    drawn.clear()
    inputs.draw(held("A"), highlight=True)                                         # shown while being moved
    assert "A" in texts(drawn)

    # Button combos: ZR + L + Up toggles the free cam, ZR + L + Down Move Link, only while the menu is closed;
    # a new combo is recorded by holding buttons and letting go.
    world_ns, combos_ns = menu_ns["world"], menu_ns["combos"]
    assert combos_ns == dict(freecam=("ZR", "L", "Up"), move_link=("ZR", "L", "Down"))
    run_combos = menu_ns["run_combos"]
    world_ns.set("freecam", False)
    run_combos(held(), False)
    run_combos(held("ZR", "L", "Up"), False)
    assert world_ns.get("freecam") is True
    run_combos(held(), False)
    run_combos(held("ZR", "L", "Up"), True)                                        # menu open: ignored
    assert world_ns.get("freecam") is True
    run_combos(held(), False)
    run_combos(held("ZR", "L", "Up"), False)
    assert world_ns.get("freecam") is False
    world_ns.stop()
    run_combos(held(), False)
    run_combos(held("ZR", "L", "Down"), False)
    assert menu_ns["mover"]["active"] is True
    run_combos(held(), False)
    run_combos(held("ZR", "L", "Down"), False)
    assert menu_ns["mover"]["active"] is False
    assert "Hold the new Free cam combo" in menu_ns["start_capture"]("freecam")
    hook = menu.input_hook
    for names in (("A",), (), ("X",), ("X", "R"), ("R",), ()):                     # A let go, then X + R
        menu.pad.read(held(*names))
        hook(menu.pad)
    assert combos_ns["freecam"] == ("R", "X") and menu.input_hook is None, combos_ns
    menu_ns["start_capture"]("freecam")
    for names in ((), ("B",), ()):                                                 # B alone: unchanged
        menu.pad.read(held(*names))
        menu.input_hook(menu.pad)
    assert combos_ns["freecam"] == ("R", "X") and menu.input_hook is None
    rows = {r.label: r for r in menu_ns["combo_rows"]("freecam")}
    assert rows["Free cam combo"].value_text() == "R + X"
    rows["Default combo (ZR + L + Up)"].activate(menu)
    assert combos_ns["freecam"] == ("ZR", "L", "Up")
    # ... and through the Menu section's own rows (every row reads; the toggle and size reach the display)
    menu_rows = {node.label: node for node in next(n for n in menu.root if n.label == "Menu").children}
    for node in menu_rows.values():
        if not isinstance(node, menu_module.Folder):
            node.value_text()
    assert menu_rows["Input display"].value_text() == "off"
    menu_rows["Input display"].activate(menu)
    assert inputs.enabled is True and menu_rows["Input display"].value_text() == "ON"
    menu_rows["Input display size"].commit(1.25)
    assert inputs.scale == 1.25
    menu_rows["Move input display"].activate(menu)
    assert menu.moving and menu.moving[0] == "Input display"
    menu.moving = None
    menu_rows["Input display"].activate(menu)
    inputs.scale = 1.0
    assert inputs.enabled is False

    # Settings: built-in defaults load at start; save / reset round-trip through the data directory.
    import json as _json
    defaults = _json.loads((SCRIPTS / "ww" / "data" / "menu_defaults.json").read_text())
    fresh = runpy.run_path(str(SCRIPTS / "wwhd_menu.py"), run_name="__main__")
    callbacks.clear()
    fm = fresh["menu"]
    assert fm.rows == defaults["menu"]["rows"] and fm.width == defaults["menu"]["width"], (fm.rows, fm.width)
    assert fresh["world"].settings["colliders"] == defaults["view"]["colliders"]
    assert fresh["watcher"].enabled == defaults["watcher"]["enabled"]
    fm.rows = 9
    fresh["world"].settings["radius"] = 1234.0
    fm.pin_origin = (700.0, 44.0)
    fresh["inputs"].enabled, fresh["inputs"].origin, fresh["inputs"].scale = True, (50.0, 60.0), 1.5
    assert fresh["save_settings"]() == "Settings saved as default"
    saved = _json.loads(fresh["settings_file"]().read_text())
    assert saved["menu"]["rows"] == 9 and saved["view"]["radius"] == 1234.0
    assert saved["menu"]["pin_origin"] == [700.0, 44.0]
    assert saved["input_display"] == dict(enabled=True, origin=[50.0, 60.0], scale=1.5)
    assert saved["combos"] == dict(freecam=["ZR", "L", "Up"], move_link=["ZR", "L", "Down"])
    again_ns = runpy.run_path(str(SCRIPTS / "wwhd_menu.py"), run_name="__main__")
    callbacks.clear()
    assert again_ns["menu"].rows == 9 and again_ns["world"].settings["radius"] == 1234.0   # loaded at start
    assert again_ns["menu"].pin_origin == (700.0, 44.0)
    assert (again_ns["inputs"].enabled, again_ns["inputs"].origin, again_ns["inputs"].scale) == (True, (50.0, 60.0), 1.5)
    assert again_ns["reset_settings"]() == "Built-in defaults restored"
    assert again_ns["menu"].rows == defaults["menu"]["rows"] and not again_ns["settings_file"]().exists()
    assert again_ns["menu"].pin_origin is None and again_ns["inputs"].enabled is True   # on by default

    # Heaps: reserve a block like the game's backward allocation, release it like ExpHeap::free.
    from ww import heap as heapmod
    zelda_before = heapmod.heap_by_label("ZeldaHeap")
    heap_snapshot = read_bytes(0x105E0000 + 0x98, 0x20) + read_bytes(0x10400910, 0x10)
    record = heapmod.reserve("ZeldaHeap", 0x101)                                  # rounded up to 0x104
    assert record["size"] == 0x104 and record["data"] == record["block"] + 0x10
    zelda = heapmod.heap_by_label("ZeldaHeap")
    assert zelda["used_count"] == 3 and len(zelda["used"]) == 3 and zelda["used"][-1]["address"] == record["block"]
    assert zelda["free"][0]["size"] == 0x6E0 - 0x104 - 0x10                         # the free block shrank
    assert record["block"] == 0x10400910 + 0x10 + zelda["free"][0]["size"]         # carved from its top
    assert zelda["free"][0]["address"] + 0x10 + zelda["free"][0]["size"] == record["block"]
    assert heapmod.is_reserved(record)
    monitor = heapmod.HeapMonitor()
    monitor.sample(1)
    heapmod.release(record)
    monitor.sample(2)
    assert any(e["sign"] == "-" and e["data"] == record["data"] and e["size"] == 0x104 for e in monitor.log), monitor.log
    zelda = heapmod.heap_by_label("ZeldaHeap")
    assert zelda["used_count"] == 2 and zelda["free_count"] == 1 and zelda["free"][0]["size"] == 0x6E0  # merged back
    assert read_bytes(0x105E0000 + 0x98, 0x20) + read_bytes(0x10400910, 0x10) == heap_snapshot   # lists as before
    assert not heapmod.is_reserved(record)
    try:
        heapmod.reserve("ZeldaHeap", 0x6E0)
    except RuntimeError:
        pass
    else:
        raise AssertionError("reserved more than the free block holds")
    assert heapmod.sparkline([0.0, 0.5, 1.0]) == " +@"

    # Actor watcher: a new actor is reported by name, room and position; a burst is summarised.
    aw = menu_ns["actors_watch"]
    aw.enabled, aw.show_deleted = True, False
    aw.log.clear()
    aw.update(2000)                                                               # baseline
    assert aw.log == []
    new_actor, new_node, last_node = 0x10440000, 0x10500080, 0x10500060
    write_bytes(new_actor + USA.actor_type, struct.pack(">H", 0x00F1))            # "Bk"
    write_bytes(new_actor + USA.actor_subtype, b"\xff")
    write_bytes(new_actor + 0x04, struct.pack(">I", 777))                        # bsPcId
    write_bytes(new_actor + USA.actor_room, b"\x2c")
    f32(new_actor + USA.actor_position, 10.0, 20.0, 30.0)
    u32(new_node + 8, 0)
    u32(new_node + 12, new_actor)
    u32(last_node + 8, new_node)                                                  # the game creates it
    aw.update(2001)
    assert [e["text"] for e in aw.log] == ["Bk  room 44  (10, 20, 30)"], aw.log
    assert aw.log[-1]["created"] and aw.log[-1]["address"] == new_actor and aw.alive(aw.log[-1])
    drawn.clear()
    menu_ns["draw_actor_watch"](2001)
    assert any("Bk  room 44" in text for text in texts(drawn)), texts(drawn)
    u32(last_node + 8, 0)                                                         # ... and deletes it
    aw.update(2002)
    assert len(aw.log) == 1 and not aw.alive(aw.log[-1])                         # deletions hidden by default
    aw.show_deleted = True
    u32(last_node + 8, new_node)
    write_bytes(new_actor + 0x04, struct.pack(">I", 778))                        # new actor, same memory
    aw.update(2003)
    u32(last_node + 8, 0)
    aw.update(2004)
    assert [e["created"] for e in aw.log] == [True, True, False], aw.log
    aw.burst = 0                                                                  # every creation is a burst
    u32(last_node + 8, new_node)
    aw.update(2005)
    assert aw.log[-1]["text"] == "1 actors created (room / stage load)"
    u32(last_node + 8, 0)
    aw.enabled = False

    # Pedestal items: the Fountain Idol's model data root joint mMtxCalc, OK while its BCK's actor
    # lives, STALE once that actor is gone (HD: BCK pointer at +0x3C0, MtxCalc = BCK + 0x10).
    from ww import stand_items as si
    idol, idol_node, bck = 0x10450000, 0x100005A0, 0x10451000
    model, model_data, joints = 0x10452000, 0x10453000, 0x10454000
    write_bytes(idol + 8, struct.pack(">h", si.STANDITEM_PROC))
    write_bytes(idol + si.ITEM, b"\x95")
    u32(idol + si.MODEL, model)
    u32(idol + si.BCK, bck)
    u32(model + si.MODEL_DATA, model_data)
    write_bytes(model_data + si.JOINT_COUNT, struct.pack(">I", 2))
    u32(model_data + si.JOINT_TREE, joints)
    u32(bck + si.MTX_CALC_IN_BCK, 0x1004CAFE)                                     # the MtxCalc's vtable
    u32(joints + si.JOINT_MTX_CALC, bck + si.MTX_CALC_IN_BCK)                     # mBckAnm.entry ran
    u32(idol_node + 8, 0)
    u32(idol_node + 12, idol)
    u32(0x10500060 + 8, idol_node)                                                # the idol exists
    watch = si.StandItemWatch()
    live = watch.refresh()
    assert [(x["name"], x["mtx_calc"]) for x in live] == [("Fountain Idol", bck + 0x10)], live
    assert watch.status(0x95, 0) == ("ok", f"OK: live Fountain Idol 0x{idol:08X}")
    u32(0x10500060 + 8, 0)                                                        # the idol is deleted ...
    watch.refresh()
    state, text = watch.status(0x95, 0)
    assert state == "stale" and text.startswith("STALE") and "vtable OK" in text, text   # ... joint still points
    u32(bck + 0x10, 0xDEADBEEF)                                                   # something reuses the memory
    u32(bck + 0x40, 0x12345678)
    assert "vtable 0xDEADBEEF != 0x1004CAFE" in watch.status(0x95, 0)[1], watch.status(0x95, 0)
    u32(bck + 0x10, 0x1004CAFE)
    u32(bck + 0x40, 0)
    u32(joints + si.JOINT_MTX_CALC, 0)
    assert watch.status(0x95, 0)[0] == "null"
    assert si.StandItemWatch().status(0x95, 0)[0] == "none"
    u32(joints + si.JOINT_MTX_CALC, bck + si.MTX_CALC_IN_BCK)
    menu_ns["stand_watch"].model_data[0x95] = model_data
    menu_ns["stand_watch"].vtables[0x95] = 0x1004CAFE
    rows = {row.label: row for row in menu_ns["_model_data_rows"](0x95)}
    mtx_row, vtable_row, fn_row = rows["Root joint mMtxCalc"], rows["Vtable word (*mMtxCalc)"], \
        rows["Called function (vtable + 0x24)"]
    assert mtx_row.address() == joints + 0x14 and mtx_row.read() == bck + 0x10   # pinnable Field
    assert vtable_row.address() == bck + 0x10 and vtable_row.value_text() == "0x1004CAFE  OK", vtable_row.value_text()
    assert fn_row.address() == 0x1004CAFE + 0x24
    assert rows["Status"].value_text().startswith("STALE"), rows["Status"].value_text()
    u32(bck + 0x10, 0)                                                           # the vtable is overwritten
    assert vtable_row.value_text() == "0x00000000  OVERWRITTEN (expected 0x1004CAFE)", vtable_row.value_text()
    assert fn_row.value_text() == "n/a"                                          # calc would jump to *(0x24)
    u32(bck + 0x10, 0x1004CAFE)
    u32(joints + si.JOINT_MTX_CALC, 0)

    # The vtable word as an item_func_ptr index: calc calls *(vtable + 0x24), so 0x101E3A74 + 4*N calls
    # item N's get function; the menu's Calls row names it.
    heart = 0x101E3A74 + 4 * 0x08
    u32(si.ITEM_FUNC_TABLE + 4 * 0x08, 0x0254DC1C)                                # item_func_utuwa_heart
    u32(si.ITEM_FUNC_TABLE + 4 * 0x13, si.ITEM_FUNC_EMPTY)
    assert si.describe_vtable(heart) == "item_func[0x08] (Heart Container) at 0x0254DC1C"
    assert si.describe_vtable(0x101E3A74 + 4 * 0x13).endswith("empty stub, does nothing")
    assert si.describe_vtable(si.ITEM_GETCHECK_TABLE - 0x24 + 4 * 0x0B).startswith("item_getcheck_func[0x0B] (5 Bombs)")
    assert si.describe_vtable(0x1004CAFE, 0x1004CAFE).startswith("the real")
    assert "jumps to 0 - crash" in si.describe_vtable(0x10300000)
    assert "unmapped - crash" in si.describe_vtable(0)
    u32(joints + si.JOINT_MTX_CALC, bck + si.MTX_CALC_IN_BCK)
    u32(bck + 0x10, heart)
    rows = {row.label: row for row in menu_ns["_model_data_rows"](0x95)}
    assert rows["Calls"].value_text().startswith("item_func[0x08] (Heart Container)"), rows["Calls"].value_text()
    assert "Overwrite log" not in rows and "Last overwrite event" not in rows
    u32(bck + 0x10, 0x1004CAFE)
    u32(joints + si.JOINT_MTX_CALC, 0)
    rows = {row.label: row for row in menu_ns["_model_data_rows"](0x95)}
    assert rows["Calls"].value_text() == "n/a (no mMtxCalc)"
    assert not list(Path(os.environ["CEMU_WW_DATA_DIR"]).rglob("fountain_idol*.log"))   # nothing is logged

    # Heap block owners: an actor's solid heap (FrameHeap at the block start, actor +0xF4) or its name.
    from ww import heap as heapmod2
    bomb, solid, name = 0x10460000, 0x10461010, 0x10462000
    write_bytes(name, b"BOMB\0")
    u32(solid + 0x10, name)                                                       # heap name = proc name
    block = dict(data=solid, size=0x3B88)
    assert heapmod2.block_owner(block, {}, {}) == "heap 'BOMB' (its actor is gone)"
    assert heapmod2.block_owner(block, {}, {solid: (bomb, "Bomb")}) == "Bomb's heap (actor 0x10460000)"
    assert heapmod2.block_owner(block, {solid: "Bomb"}, {}) == "Bomb"
    write_bytes(name, b"\x01\x02\0")
    assert heapmod2.block_owner(block, {}, {}) == ""                              # not a name: unknown

    viewer = run_script("wwhd_actor_viewer.py")
    labels = texts(viewer)
    assert "Link" in labels and "takara" in labels and "Bk" in labels, labels
    assert "kusax1" not in labels                       # behind the camera
    assert any("Actors loaded 4, shown 3" in text for text in labels), labels

    # Collision: verified HD offsets, GameCube classification, cached static meshes.
    from ww import collision, flags
    snapshot = collision.read_collision()
    assert sorted(snapshot["meshes"]) == [0, 1], snapshot["meshes"].keys()
    static, moving = snapshot["meshes"][0], snapshot["meshes"][1]
    assert [collision.surface_class(static, i) for i in range(3)] == ["ground", "wall", "slope"]
    assert not static["is_movebg"] and moving["is_movebg"] and moving["actor"] == actors["moblin"][0]
    assert collision.read_collision(snapshot)["meshes"][0] is static     # reused, not re-read
    f32(0x10570000 + 0x200, -310, 0, 0)                                    # the movable mesh moves
    moved = collision.read_collision(snapshot)
    assert moved["meshes"][0] is static and moved["meshes"][1]["verts"][0][0] == -310
    f32(0x10570000 + 0x200, -300, 0, 0)

    # Colliders: registry roles, shapes, owners and the original's type names.
    from ww import colliders
    found = colliders.read_colliders()
    assert found["counts"] == {"at": 2, "tg": 1, "co": 2, "all": 4} and found["unknown"] == 1
    sword, target, push = (found["colliders"][a] for a in (0x10580000, 0x10580200, 0x10580400))
    assert sword["kind"] == "cylinder" and sword["roles"] == {"at", "co"} and sword["owner"] == actors["moblin"][0]
    assert sword["shape"]["radius"] == 30 and colliders.attack_type_names(sword["at_type"]) == ["SWORD"]
    assert target["kind"] == "sphere" and target["owner"] == actors["link"][0]
    assert colliders.target_type_name(target["tg_type"]).startswith("ALL ~BOOMERANG")
    assert push["kind"] == "capsule" and push["owner"] == 0 and push["shape"]["radius"] == 20
    assert colliders.physical_collision_name(0x7F) == "All groups; contacts any group; horizontal push"
    assert len(colliders.wire_segments(sword)) == 36 and len(colliders.wire_segments(target)) == 48

    # Story flags: HD event bits at *save + 0x644; names from the zsr.gg sheet.
    assert flags.is_event_bit(0x0280) and not flags.is_event_bit(0x0240)
    assert flags.catalog()[2]["cells"][0]["label"] == "Forest of Fairies Intro Cutscene"
    assert flags.toggle(2, 1) is True and flags.is_event_bit(0x0240)
    assert flags.toggle(2, 1) is False and read_bytes(save_base() + 0x644 + 2, 1) == b"\x80"

    # Event registers, Scene Flags (live dSv_memory_c + mDanBit, saved banks) and Zone Flags.
    # dSv_info_c = *save + 0x20; GameCube offsets inside it.
    info = save_base() + 0x20
    write_bytes(info + 0x624 + 0x7A, b"\x02")                        # Rock Spire letter: 2 = stock
    regs = flags.sheet("registers")
    letter = next(r for r in regs["rows"] if r["address"] == info + 0x624 + 0x7A)
    cell = next(c for c in letter["cells"] if c["span"] == 2)
    assert cell["column"] == 6 and flags.cell_value(letter["value"], 6, 2) == 2, letter
    assert regs["rows"][0]["label"] == "+0x70" and len(regs["rows"]) == 0x90
    write_bytes(info + 0x79C, b"\x03")                                  # mDanBit.mStageNo: DRC bank
    write_bytes(info + 0x778 + 0x07, b"\x20")                           # switch 5
    write_bytes(info + 0x778 + 0x20, b"\x02\x01")                       # 2 small keys, map
    write_bytes(info + 0x79C + 0x04 + 3, b"\x01")                       # dungeon switch 128
    write_bytes(info + 0x380 + 2 * 0x24 + 0x21, b"\x04")                # Forsaken Fortress bank: boss key
    scene = flags.sheet("scene")
    assert scene["live"] and "Dragon Roost Cavern" in scene["title"] and "live" in scene["title"], scene["title"]
    by_address = {r["address"]: r for r in scene["rows"] if "cells" in r}
    switches = by_address[info + 0x778 + 0x07]
    assert switches["value"] == 0x20 and any(c["label"] == "Switch 5" or c["column"] == 2 for c in switches["cells"])
    assert [c["label"] for c in switches["cells"] if c["column"] == 7] in (["Switch 0"], [c["label"] for c in
            switches["cells"] if c["column"] == 7])
    keys = by_address[info + 0x778 + 0x20]
    assert keys["cells"][0]["span"] == 8 and keys["value"] == 2, keys
    dungeon = by_address[info + 0x778 + 0x21]
    assert next(c for c in dungeon["cells"] if c["column"] == 7)["label"] == "Obtain the Map", dungeon
    dan = by_address[info + 0x79C + 0x04 + 3]
    assert dan["value"] == 1 and dan["cells"][7]["label"] == "Switch 128", dan
    assert any(r.get("header", "").startswith("Stage switches 128-191") for r in scene["rows"])
    bank = flags.sheet("scene", 2)
    assert not bank["live"] and "Forsaken Fortress" in bank["title"] and "read-only" in bank["title"]
    assert all(not c["writable"] for r in bank["rows"] if "cells" in r for c in r["cells"])
    assert not any(r.get("header", "").startswith("Stage switches") for r in bank["rows"])
    zone_base = info + 0x7A8
    for zone in range(32):
        write_bytes(zone_base + zone * 0x4C, b"\xFF")                    # initZone: room -1
    write_bytes(zone_base, b"\x2C")                                      # zone 0 = room 44 (Link's)
    write_bytes(zone_base + 2, b"\x00\x01")                               # switch 192
    write_bytes(zone_base + 8, b"\x80\x00")                               # item 0x4F
    write_bytes(zone_base + 5 * 0x4C, b"\x03")                           # zone 5 = room 3
    write_bytes(USA.room_status + 44 * USA.room_status_stride + 0x21F, b"\x00")
    write_bytes(USA.room_status + 3 * USA.room_status_stride + 0x21F, b"\x05")
    zones = flags.sheet("zone")
    heads = [r["header"] for r in zones["rows"] if "header" in r and r["level"] == 0]
    assert heads == ["Zone 0: room 44  (Link's room)", "Zone 5: room 3"], heads
    zone_rows = {r["address"]: r for r in zones["rows"] if "cells" in r}
    sw = zone_rows[zone_base + 3]
    assert sw["value"] == 1 and sw["cells"][7]["label"] == "Switch 192" and sw["cells"][0]["label"] == "Switch 199"
    assert zone_rows[zone_base + 2]["cells"][0]["label"] == "Switch 207"
    item = zone_rows[zone_base + 8]
    assert item["value"] == 0x80 and item["cells"][0]["label"] == "Item 0x4F"
    actor = zone_rows[zone_base + 0x0C]
    assert actor["cells"][0]["label"] == "Actor 31" and zone_rows[zone_base + 0x0F]["cells"][7]["label"] == "Actor 0"
    assert next(r for r in zones["rows"] if r.get("folder") == "zone-0-actor")["default_closed"]
    flags.write_cell(zone_base + 3, 6, 1, 1)                             # switch 193
    assert read_bytes(zone_base + 2, 2) == b"\x00\x03"
    try:
        flags.write_cell(zone_base + 3, 6, 2, 4)
    except ValueError as error:
        assert "0-3" in str(error)
    else:
        raise AssertionError("an out-of-range flag value was written")
    write_bytes(zone_base + 2, b"\x00\x01")

    # Collision viewer: classes go to separate mesh groups with the original palette.
    run_script("collision_viewer.py")
    viewer = windows["TWW Collision Viewer"].widgets
    # The defaults are the user's saved setup; these checks start from the original's plain setup.
    defaults = {"Roofs": True, "Filled": False, "Collision wireframe": True, "Actor Names": True,
                "Movable BG owner names": True, "Link floor ray (engine result)": True, "Culling overlay": True,
                "Filled cull volumes": True, "Filled triggers": True, "On Top Triggers": True,
                "Other Triggers": False, "Trigger names": True, "Filled colliders": True, "Push Names": True}
    assert all(viewer[name].checked == value for name, value in defaults.items()), \
        {name: viewer[name].checked for name in defaults}
    assert viewer["Draw radius (0 = all)"].value == 2500.0 and viewer["Collider fill opacity"].value == 0.1
    for name, value in {"Roofs": False, "Filled": True, "Collision wireframe": False, "Actor Names": False,
                        "Movable BG owner names": False, "Link floor ray (engine result)": False,
                        "Culling overlay": False, "Filled cull volumes": False, "Filled triggers": False,
                        "On Top Triggers": False, "Other Triggers": True, "Trigger names": False,
                        "Filled colliders": False, "Push Names": False,
                        "Wireframe coloured by surface (ground/slope/wall/roof)": False}.items():
        viewer[name].checked = value
    for name, value in {"Draw radius (0 = all)": 0.0, "Cull fill opacity": 0.25, "Trigger opacity": 0.54,
                        "Collider fill opacity": 0.25}.items():
        viewer[name].value = value
    step(4)
    ground, wall, roof, move = (meshes.get(g, ([], [], False)) for g in (0, 1, 2, 3))
    assert ground[1] == [0xFF6B6F76, 0xFFFF4D4D], ground[1]                # ground grey, slope red
    assert wall[1] == [0xFF1E6B36] and len(roof[0]) == 0                   # vertical wall; roofs off
    assert move[1] == [0xFFC77DFF] and len(move[0]) == 9                    # movable BG purple
    view, proj, options = mesh_camera[-1]
    assert len(view) == 12 and len(proj) == 16 and options["enabled"] and options["fill_opacity"] == 0.45
    assert any("2 meshes (1 movable), 4 triangles" in w.text for w in viewer.values())
    viewer["Walls"].checked = False
    viewer["Collision wireframe"].checked = True
    viewer["Collision wireframe thickness"].value = 2.5
    step(4)
    assert len(meshes[1][0]) == 0 and len(meshes[5][0]) == 2 * 3 * 3 * 2    # 2 tris x 3 edges x 2 verts
    assert mesh_styles[5] == (2.5, 0.8), mesh_styles[5]                      # wireframe's own thickness
    assert set(meshes[5][1]) == {0xFFFFFFFF}                                 # plain white wireframe
    viewer["Wireframe coloured by surface (ground/slope/wall/roof)"].checked = True
    step(4)
    assert meshes[5][1] == [0xFF6B6F76] * 3 + [0xFFFF4D4D] * 3, meshes[5][1]  # ground grey, slope red
    assert set(meshes[6][1]) == {0xFFC77DFF}, meshes[6][1]                   # movable BG purple
    viewer["Wireframe coloured by surface (ground/slope/wall/roof)"].checked = False
    step(4)
    assert any(kind == "circle_filled" for kind, _, _ in drawn)              # coordinate dot on Link
    collider_lines = meshes[9]
    assert collider_lines[2] and 0xFFFFA347 in collider_lines[1] and 0xFF5CA8FF in collider_lines[1]
    assert 0xFF65E6C3 in collider_lines[1]                                   # ownerless push capsule
    assert mesh_styles[9] == (1.5, 1.0), mesh_styles[9]                      # colliders' own thickness
    from ww import draw as draw_module
    draw_module.GROUP_STYLE = False                                          # older Cemu: groups 0-8 only
    step()
    assert 0xFFFFA347 in meshes[7][1] and 0xFF5CA8FF in meshes[7][1]
    draw_module.GROUP_STYLE = True
    overlay_text = texts(drawn)
    assert "SWORD  DMG 2" in overlay_text and "Bk" in overlay_text and "Link" in overlay_text, overlay_text
    assert all(kwargs.get("bold") for kind, args, kwargs in drawn if kind == "text" and args[2] == "SWORD  DMG 2")
    assert any("AT 2/256, TG 1/768, CO 2/256" in w.text and "live registry" in w.text for w in viewer.values())
    assert meshes[10][1] == [0]                                              # not filled by default
    viewer["Filled colliders"].checked = True
    viewer["Collider fill opacity"].value = 0.4
    step()
    fill_positions, fill_colors, fill_lines = meshes[10]
    assert not fill_lines and 0xFFFFA347 in fill_colors and 0xFF5CA8FF in fill_colors and 0xFF65E6C3 in fill_colors
    assert len(fill_positions) == 9 * len(fill_colors) and mesh_styles[10] == (0.0, 0.4), mesh_styles[10]
    # Older Cemu (mesh groups 0-8, no bold text): fills join the trigger fill group with the opacity
    # baked in, collider lines join the on-top group, labels are bolded from plain text commands.
    draw_module.GROUP_STYLE = draw_module.BOLD = False
    viewer["Collider wireframe opacity"].value = 0.4                          # 0.4 / 0.8 collision wire
    step()
    legacy_fill = meshes[4]
    assert legacy_fill[2] is False and 0xFFFFA347 & 0xFFFFFF in {c & 0xFFFFFF for c in legacy_fill[1]}
    assert {c >> 24 for c in legacy_fill[1] if c & 0xFFFFFF == 0xFFA347} == {227}       # 0.4 / 0.45 -> 0.89
    assert any(c == 0x80FFA347 for c in meshes[7][1]), {hex(c) for c in meshes[7][1]}   # half alpha
    assert mesh_camera[-1][2]["line_thickness"] == 1.5                       # collider thickness shared
    sword = [args for kind, args, _ in drawn if kind == "text" and args[2] == "SWORD  DMG 2"]
    assert len(sword) == 10 and sum(1 for a in sword if a[1] >> 24 == 0xE6) == 8, sword
    draw_module.GROUP_STYLE = draw_module.BOLD = True
    viewer["Collider wireframe opacity"].value = 1.0
    viewer["Filled colliders"].checked = False
    step()
    assert meshes[10][1] == [0]
    viewer["Collider wireframes"].checked = False                            # collision wireframe stays
    step(4)
    assert meshes[9][1] == [0] and "SWORD  DMG 2" not in texts(drawn) and len(meshes[5][0]) == 36
    viewer["Collider wireframes"].checked = True
    viewer["Collision wireframe"].checked = False                            # colliders stay
    step(4)
    assert len(meshes[5][0]) == 0 and 0xFFFFA347 in meshes[9][1]

    # Registration timing: the game zeroes the counts after its checks. With a code-hook snapshot
    # taken before the clear the full lists come back; without one, the uncleared arrays are scanned.
    ccs_counts = USA.game_info + 0x26A4 + 0x2800
    saved_counts = read_bytes(ccs_counts, 16)
    code_hooks_enabled[0] = True
    from ww import colliders as colliders_module
    colliders_module.release_snapshot()
    step()                                       # arms the hook; no snapshot yet -> live (counts still set)
    assert len(code_hooks) == 1 and code_hooks[0].address == 0x0200E580
    fire_hooks()                                 # the game reaches cCcS::Move's clear ...
    write_bytes(ccs_counts, bytes(16))           # ... and zeroes the counts
    step()
    assert any("AT 2/256, TG 1/768, CO 2/256" in w.text and "frame snapshot" in w.text for w in viewer.values())
    assert 0xFFFFA347 in meshes[9][1] and 0xFF5CA8FF in meshes[9][1]
    colliders_module.release_snapshot()
    code_hooks_enabled[0] = False
    step()                                       # no hooks: scan the arrays for enabled records
    assert any("AT 2/256, TG 1/768, CO 2/256" in w.text and "uncleared arrays" in w.text
               for w in viewer.values()), [w.text for w in viewer.values()]
    write_bytes(ccs_counts, saved_counts)

    # Paused mid-slash: nothing registers, so the last colliders stay listed (fields read live).
    ccs = USA.game_info + 0x26A4
    saved_arrays = read_bytes(ccs, 0x1400)
    write_bytes(ccs, bytes(0x1400))
    write_bytes(ccs_counts, bytes(16))
    step()
    assert any("HELD (none registered now)" in w.text for w in viewer.values()), [w.text for w in viewer.values()]
    assert 0xFFFFA347 in meshes[9][1] and "SWORD  DMG 2" in texts(drawn)
    viewer["Keep last colliders while none register (pause)"].checked = False
    step()
    assert 0xFFFFA347 not in meshes[9][1] and "SWORD  DMG 2" not in texts(drawn)
    viewer["Keep last colliders while none register (pause)"].checked = True
    # Freeze: the list stays even after the game registers something else.
    write_bytes(ccs, saved_arrays)
    write_bytes(ccs_counts, saved_counts)
    step()
    viewer["Freeze collider list"].checked = True
    step()
    write_bytes(ccs, bytes(0x1400))
    write_bytes(ccs_counts, struct.pack(">4I", 0, 0, 0, 0))
    viewer["Keep last colliders while none register (pause)"].checked = False
    step()
    assert any("FROZEN list" in w.text for w in viewer.values()) and 0xFFFFA347 in meshes[9][1]
    viewer["Freeze collider list"].checked = False
    step()
    assert 0xFFFFA347 not in meshes[9][1]
    viewer["Keep last colliders while none register (pause)"].checked = True
    write_bytes(ccs, saved_arrays)
    write_bytes(ccs_counts, saved_counts)
    step()

    # Enemy HP bars: s8 max / health at actor +0x3A0 over the owners of target colliders.
    sphere_owner = 0x10580200 + 0x140
    u32(sphere_owner, actors["moblin"][0])                                   # the TG sphere belongs to Bk
    write_bytes(actors["moblin"][0] + 0x3A0, bytes([4, 3]))
    viewer["Enemy HP bars"].checked = True
    step()
    assert "3/4" in texts(drawn) and sum(1 for k, a, _ in drawn if k == "rect_filled") == 2, texts(drawn)
    viewer["Enemy HP bars"].checked = False
    u32(sphere_owner, actors["link"][0])
    write_bytes(actors["moblin"][0] + 0x3A0, bytes(2))

    # Collider Selector: click a collider's centre to select it and list its variables; drag it to
    # offset it through the cCcS::Set patch hook (translated shape + AABB, never the actor).
    game_cam = Projector()
    def screen(point):
        p = game_cam.project(*point)
        return p[0], p[1]
    viewer["Collider Selector"].checked = True
    step()
    assert pointer_capture[-1] is True                                       # clicks no longer touch the GamePad
    sx, sy = screen((0.0, 0.0, -100.0))                                      # the Bk sword cylinder
    mouse_state[0] = (sx, sy, True, True, False)
    step()
    shown = " | ".join(texts(drawn))
    assert "Collider 0x10580000  cylinder  owner Bk  roles AT/CO" in shown and "DMG 2" in shown, shown
    assert 0xFFFFFFFF in meshes[9][1] or 0xFFFFFFFF in meshes[7][1]         # highlighted outline
    from ww import freecam as freecam_module
    depth = freecam_module.view_depth(game_cam, (0.0, 0.0, -100.0))
    target = game_cam.project(50.0, 0.0, -100.0)
    target_at_depth = freecam_module.point_at_depth(game_cam, target[0], target[1], depth)
    mouse_state[0] = (target[0], target[1], True, True, False)
    step()
    hook = patch_hooks[-1]
    assert hook.address == 0x0200E240 and hook.register == 4 and hook.expected == 0x80040000
    adds = dict(hook.patches[0x10580000])
    assert abs(adds[0x118] - target_at_depth[0]) < 0.01 and abs(adds[0x11C]) < 0.01, adds   # centre x moved
    assert 0xF8 in adds and 0x104 in adds                                    # AABB moves with it
    mouse_state[0] = (target[0], target[1], True, False, False)              # release
    step()
    viewer["Reset selected collider offset"].presses = 1
    step()
    assert 0x10580000 not in hook.patches
    viewer["Collider Selector"].checked = False
    step()
    assert pointer_capture[-1] is False

    # Actor Selector: click Bk (at -250, 0, 100) and drag it; Lock / Link-to-actor buttons.
    viewer["Actor Selector"].checked = True
    sx, sy = screen((-250.0, 0.0, 100.0))
    mouse_state[0] = (sx, sy, True, True, False)
    step()
    assert any(t.startswith("Actor Bk  0x10420000") for t in texts(drawn)), texts(drawn)
    depth = freecam_module.view_depth(game_cam, (-250.0, 0.0, 100.0))
    target = game_cam.project(-200.0, 0.0, 100.0)
    want = freecam_module.point_at_depth(game_cam, target[0], target[1], depth)
    mouse_state[0] = (target[0], target[1], True, True, False)
    step()
    moved = struct.unpack(">3f", read_bytes(actors["moblin"][0] + USA.actor_position, 12))
    assert all(abs(moved[i] - want[i]) < 0.01 for i in range(3)), (moved, want)
    assert struct.unpack(">3f", read_bytes(actors["moblin"][0] + 0x300, 12)) == moved
    mouse_state[0] = (target[0], target[1], True, False, False)
    step()
    viewer["Lock / unlock selected actor position"].presses = 1
    step()
    f32(actors["moblin"][0] + USA.actor_position, 0.0, 0.0, 0.0)            # the game moves it ...
    step()
    assert struct.unpack(">3f", read_bytes(actors["moblin"][0] + USA.actor_position, 12)) == moved   # ... locked
    viewer["Actor Selector"].checked = False
    step()
    f32(actors["moblin"][0] + USA.actor_position, -250.0, 0.0, 100.0)
    mouse_state[0] = (0.0, 0.0, False, False, False)

    # Free cam: starts at the game camera, hides the game picture, gamepad moves it (Link held still).
    assert mesh_camera[-1][2]["background"] == 0                            # game picture shown by default
    viewer["Hide game picture"].checked = True                               # global: also without free cam
    step()
    assert mesh_camera[-1][2]["background"] == 0xFF15181D
    viewer["Free cam"].checked = True
    step()
    view0, _proj, options = mesh_camera[-1]
    assert options["background"] == 0xFF15181D
    assert all(abs(a - b) < 1e-3 for a, b in zip(view0, [v for row in game_cam.view for v in row])), view0
    assert pad_overrides[-1] == dict(buttons=0, left_x=0.0, left_y=0.0, right_x=0.0, right_y=0.0)
    pad_state[0] = dict(buttons=0, left_x=0.0, left_y=1.0, right_x=0.0, right_y=0.0)
    step()
    pad_state[0] = dict(buttons=0, left_x=0.0, left_y=0.0, right_x=0.0, right_y=0.0)
    view1 = mesh_camera[-1][0]
    assert abs(view1[11] - (view0[11] + 40.0)) < 1e-3, (view0[11], view1[11])   # moved 40 units forward
    mouse_state[0] = (640.0, 360.0, True, False, True)                       # right-drag looks
    step()
    mouse_state[0] = (700.0, 360.0, True, False, True)
    step()
    assert mesh_camera[-1][0][0] != view1[0]
    mouse_state[0] = (0.0, 0.0, False, False, False)
    viewer["Free cam"].checked = False
    step()
    assert pad_overrides[-1] is None and mesh_camera[-1][2]["background"] == 0xFF15181D   # pad released
    viewer["Hide game picture"].checked = False
    step()
    assert mesh_camera[-1][2]["background"] == 0

    # Triggers: a ScnChg box (scale * 100) and a TagEv cylinder, in the original colours.
    behind, moblin = actors["behind"][0], actors["moblin"][0]
    write_bytes(behind + USA.actor_type, struct.pack(">H", 0x0029))
    f32(behind + USA.actor_scale, 1.0, 2.0, 3.0)
    write_bytes(moblin + USA.actor_type, struct.pack(">H", 0x0199))
    f32(moblin + USA.actor_scale, 5.0, 1.0, 0.0)
    viewer["Filled triggers"].checked = True
    viewer["Trigger names"].checked = True
    step(6)
    positions, colors, lines = meshes[8]
    # ScnChg box 12 edges + exit floor (one triangle: 3 outer edges x 3 segments)
    assert lines and colors.count(0xFFFF4DFF) == 12 + 9 and colors.count(0xFFFFD33D) == 16 * 2 + 8, colors
    assert min(positions[1::3]) == -200.0 and max(positions[1::3]) == 400.0      # box +/- 200, exit floor 0..400
    fill_positions, fill_colors, fill_lines = meshes[4]
    assert not fill_lines and len(fill_colors) == 12 + 16 * 4 + 2 + 6, len(fill_colors)
    assert set(fill_colors) == {0xFFFF4DFF, 0xFFFFD33D}, set(fill_colors)       # 0.54 / 0.45 clamps to 1
    viewer["Trigger opacity"].value = 0.225                                      # half the 0.45 fill
    step()
    assert {c >> 24 for c in meshes[4][1]} == {128}, {c >> 24 for c in meshes[4][1]}
    assert any("1 event, 1 load, 1 load floor" == w.text for w in viewer.values()), [w.text for w in viewer.values()]
    assert "load: ScnChg" in texts(drawn) or "event: TagEv" in texts(drawn), texts(drawn)
    assert "load: exit 2 (BG 0)" in texts(drawn), texts(drawn)
    viewer["Load zone floors (collision exits)"].checked = False
    step(6)
    assert meshes[8][1].count(0xFFFF4DFF) == 12 and any("1 event, 1 load" == w.text for w in viewer.values())
    viewer["Load zone floors (collision exits)"].checked = True
    viewer["Load zones"].checked = False
    step(6)
    assert meshes[8][1].count(0xFFFF4DFF) == 0 and any("1 event" == w.text for w in viewer.values())
    viewer["Load zones"].checked = True
    # The controller menu's View > Triggers draws the same volumes (fills group 4, lines group 8).
    from ww import viewer as trigger_view
    menu_triggers = trigger_view.WorldView()
    menu_triggers.set("triggers", True)
    meshes.clear()
    trigger_texts = []
    real_text = trigger_view.draw.text
    trigger_view.draw.text = lambda pos, color, text, *a, **k: trigger_texts.append(text)
    try:
        menu_triggers.update(frame[0])
    finally:
        trigger_view.draw.text = real_text
    positions, colors, lines = meshes[8]
    assert lines and colors.count(0xFFFF4DFF) == 12 + 9 and colors.count(0xFFFFD33D) == 16 * 2 + 8, colors
    assert len(meshes[4][1]) == 12 + 16 * 4 + 2 + 6 and set(meshes[4][1]) == {0xFFFF4DFF, 0xFFFFD33D}
    assert menu_triggers.trigger_info == "1 event, 1 load, 1 load floor", menu_triggers.trigger_info
    assert "load: exit 2 (BG 0)" in trigger_texts and any(t.startswith(("load: ", "event: ")) for t in trigger_texts)
    menu_triggers.set("trigger_load_floors", False)
    menu_triggers.set("trigger_fill", False)
    menu_triggers.update(frame[0] + 6)
    assert meshes[8][1].count(0xFFFF4DFF) == 12, (meshes[8][1].count(0xFFFF4DFF), len(meshes[4][1]), list(meshes[4][1])[:3])
    assert list(meshes[4][1]) in ([], [0]), list(meshes[4][1])[:4]
    assert menu_triggers.trigger_info == "1 event, 1 load"
    menu_triggers.set("trigger_event", False)
    menu_triggers.update(frame[0] + 12)
    assert meshes[8][1].count(0xFFFFD33D) == 0 and menu_triggers.trigger_info == "1 load"
    menu_triggers.set("triggers", False)
    menu_triggers.update(frame[0] + 18)
    assert not menu_triggers.active
    write_bytes(behind + USA.actor_type, struct.pack(">H", 0x01B3))
    write_bytes(moblin + USA.actor_type, struct.pack(">H", 0x00F1))

    # Link floor ray: the engine's saved ground query in Link's dBgS_Acch (+0x80C).
    acch = actors["link"][0] + 0x80C
    u32(acch + 0x28, 0)
    f32(acch + 0x94, 0.0)
    write_bytes(acch + 0xE8, struct.pack(">HH", 0, 0))
    f32(acch + 0xF8, 10.0, 80.0, 10.0)
    viewer["Link floor ray (engine result)"].checked = True
    step()
    assert meshes[7][1].count(0xFF33E6FF) == 4, meshes[7][1]                 # ray + floor triangle
    assert any(t.startswith("Floor query | BG 0 / triangle 0 | Y 0.000") for t in texts(drawn)), texts(drawn)
    write_bytes(acch + 0xE8, struct.pack(">HH", 0xFFFF, 0))
    step()
    assert meshes[7][1].count(0xFF33E6FF) == 16 and "no accepted floor" in " ".join(texts(drawn))
    u32(acch + 0x28, 2)
    step()
    assert "Floor query unavailable" in texts(drawn)
    viewer["Link floor ray (engine result)"].checked = False

    # Triangle Inspector: Link's floor triangle is outlined and its Ti properties listed.
    viewer["Triangle Inspector"].checked = True
    u32(acch + 0x28, 0)
    write_bytes(acch + 0xE8, struct.pack(">HH", 2, 0))                      # BG 0 / triangle 2
    step()
    assert meshes[7][1].count(0xFFFF9F1C) == 3, meshes[7][1]
    shown = " | ".join(texts(drawn))
    assert "BG 0 / triangle 2  ground  ny 1.000" in shown and "special_code 1" in shown and "Ti 1" in shown, shown
    write_bytes(acch + 0xE8, struct.pack(">HH", 9, 0))
    step()
    assert "Triangle Inspector: BG 0 has no triangle 9" in texts(drawn), texts(drawn)
    write_bytes(acch + 0xE8, struct.pack(">HH", 0xFFFF, 0))
    step()
    assert "Triangle Inspector: Link has no accepted floor" in texts(drawn)
    viewer["Triangle Inspector"].checked = False

    # Culling overlay: a table box (type 0, drawn) and a custom sphere (type 0x17, not drawn).
    f32(0x101F30F0, -40.0, 0.0, -40.0, 40.0, 125.0, 40.0)
    chest, moblin = actors["chest"][0], actors["moblin"][0]
    u32(chest + 0x2E0, 0x100)
    write_bytes(chest + 0x2DB, b"\x00")
    u32(moblin + 0x2E0, 0x100)
    u32(moblin + 0x2E4, 0x4)
    write_bytes(moblin + 0x2DB, b"\x17")
    f32(moblin + 0x34C, -250.0, 50.0, 100.0, 60.0)
    viewer["Culling overlay"].checked = True
    viewer["Cull box names"].checked = True
    step()
    line_colors = meshes[7][1]
    assert line_colors.count(0xFF37DD6A) == 12 and line_colors.count(0x99FF5A5A) == 48, line_colors
    assert any("2 cull-checked actors: 1 drawn, 1 not drawn; 2 outlined" == w.text for w in viewer.values())
    assert "takara" in texts(drawn) and "Bk" in texts(drawn)
    viewer["Filled cull volumes"].checked = True
    step()
    cull_fill = meshes[11][1]
    assert cull_fill.count(0xFF37DD6A) == 12 and cull_fill.count(0xFFFF5A5A) == 168, (len(cull_fill), set(cull_fill))
    assert mesh_styles[11] == (0.0, 0.25)
    viewer["Culled boxes (red)"].checked = False
    step()
    assert meshes[7][1].count(0x99FF5A5A) == 0 and meshes[11][1].count(0xFFFF5A5A) == 0
    viewer["Filled cull volumes"].checked = False
    viewer["Culling overlay"].checked = False
    # The controller menu's View > Culling draws the same volumes (lines group 7, fills group 11).
    from ww import viewer as worldview
    menu_world = worldview.WorldView()
    menu_world.set("culling", True)
    meshes.clear()
    menu_world.update(frame[0])
    yellow, magenta = worldview.C_CULL_VISIBLE, worldview.C_CULL_HIDDEN             # yellow / magenta
    assert (yellow, magenta) == (0xFF5FFFA0, 0xCCFF7A9C)             # mint / rose
    assert meshes[7][1].count(yellow) == 12 and meshes[7][1].count(magenta) == 48, meshes[7][1]
    assert meshes[11][1].count(yellow) == 12 and meshes[11][1].count(magenta | 0xFF000000) == 168
    assert not {yellow, magenta} & {worldview.C_WALL, worldview.C_WALL_VERTICAL, worldview.C_SLOPE}
    assert menu_world.cull_info == "2 checked: 1 drawn, 1 not drawn", menu_world.cull_info
    # Culling names follow the draw radius (distance from the drawing camera; 0 = no limit).
    menu_world.set("cull_names", True)
    drawn_texts = []
    real_text = worldview.draw.text
    worldview.draw.text = lambda pos, color, text, size=13, *a, **k: drawn_texts.append(text)
    try:
        menu_world.set("radius", 0.0)
        menu_world.update(frame[0] + 1)
        names_all = list(drawn_texts)
        drawn_texts.clear()
        menu_world.set("radius", 1.0)
        menu_world.update(frame[0] + 2)
        names_near = list(drawn_texts)
    finally:
        worldview.draw.text = real_text
    assert "takara" in names_all and "Bk" in names_all and not {"takara", "Bk"} & set(names_near), (names_all, names_near)
    menu_world.set("radius", 2500.0)
    menu_world.set("cull_names", False)

    class At:
        def __init__(self, eye):
            self.eye = eye

        def camera_position(self):
            return self.eye
    menu_world.set("radius", 100.0)
    assert menu_world._in_radius(At((0.0, 0.0, 0.0)), (60.0, 0.0, 80.0))      # exactly 100 away
    assert not menu_world._in_radius(At((0.0, 0.0, 0.0)), (60.0, 0.0, 81.0))
    menu_world.set("radius", 0.0)
    assert menu_world._in_radius(At((0.0, 0.0, 0.0)), (1e6, 0.0, 0.0))
    menu_world.set("radius", 2500.0)
    # Render through collision off: the collision triangles become the occluder (even with the collision
    # view off) and the camera occludes; back on, the occluder is removed.
    occluders.clear()
    menu_world.set("render_through", False)
    menu_world.update(frame[0] + 1)
    assert mesh_camera[-1][2]["occlude"] is True and occluders and len(occluders[-1]) > 0
    assert len(occluders[-1]) % 9 == 0
    uploads = len(occluders)
    menu_world.update(frame[0] + 2)
    assert len(occluders) == uploads                                             # unchanged: not re-sent
    menu_world.set("render_through", True)
    menu_world.update(frame[0] + 3)
    assert mesh_camera[-1][2]["occlude"] is False and occluders[-1] == []
    menu_world.set("cull_hidden", False)
    menu_world.update(frame[0] + 3)
    assert meshes[7][1].count(magenta) == 0 and meshes[11][1].count(magenta | 0xFF000000) == 0
    menu_world.set("culling", False)
    menu_world.update(frame[0] + 6)
    assert not menu_world.active and menu_world.cull_info == ""

    # Menu collider labels, as in the Collision Viewer: attack info (damage type + DMG) and owner names
    # are separate toggles.
    from ww import colliders as collider_module
    sword = next(r for r in collider_module.read_colliders()["colliders"].values() if r["address"] == 0x10580000)
    damage_type = "/".join(collider_module.attack_type_names(sword["at_type"])) or "NONE"
    owner = collider_module.owner_label(sword)
    label_world = worldview.WorldView()
    assert label_world._collider_labels(sword) == [(worldview.T_ATTACK_INFO, f"{damage_type}  DMG 2"),
                                                   (worldview.T_ATTACK, owner)], label_world._collider_labels(sword)
    label_world.set("attack_names", False)
    assert label_world._collider_labels(sword) == [(worldview.T_ATTACK_INFO, f"{damage_type}  DMG 2")]
    label_world.set("attack_info", False)
    assert label_world._collider_labels(sword) == [(worldview.T_PUSH, owner)]   # only its push role is left
    label_world.set("push_names", False)
    assert label_world._collider_labels(sword) == []
    label_world.set("attack_names", True)
    assert label_world._collider_labels(sword) == [(worldview.T_ATTACK, owner)]

    # Free cam culling at the game camera: entering the cull check puts the game camera's view in
    # j3dSys and zeroes the shadow cascade count; every exit puts the free camera's view and the count back.
    cam, renderer, buffer, layer = 0x10530000, 0x10537000, 0x10537100, 0x10538000
    f32(cam + worldview.BODY_EYE, 0.0, 100.0, 500.0)
    f32(cam + worldview.SHAKE_EYE, 0.0, 0.0, 0.0)
    f32(cam + worldview.BODY_CENTER, 0.0, 100.0, 0.0)
    f32(cam + worldview.SHAKE_CENTER, 0.0, 0.0, 0.0)
    f32(cam + worldview.BODY_UP, 0.0, 1.0, 0.0)
    u32(worldview.RENDERER, renderer)
    u32(renderer + worldview.LAYER_BUFFER, buffer)
    u32(buffer, layer)
    cascades = layer + worldview.DEPTH_SHADOW + worldview.CASCADES
    u32(cascades, 3)
    frustum = worldview.CullFrustum()
    assert frustum.available(), frustum.error
    assert frustum.enter.address == 0x025D6D18 and frustum.enter.register == 3 and frustum.enter.expected == 0x40820020
    assert len(frustum.exits) == 8 and all(h.register == 25 and h.expected == 0xBB2100BC for h in frustum.exits)
    free_eye, free_center = (1000.0, 300.0, 0.0), (0.0, 300.0, 0.0)
    assert frustum.apply(cam, free_eye, free_center)
    enter = frustum.enter.patches[worldview.J3D_VIEW]
    game_view = worldview.look_at((0.0, 100.0, 500.0), (0.0, 100.0, 0.0), (0.0, 1.0, 0.0))
    assert [v for o, v in enter[:12]] == game_view and [o for o, v in enter[:12]] == list(range(0, 48, 4))
    assert game_view[3] == 0.0 and abs(game_view[11] + 500.0) < 1e-6     # eye 500 in front, looking -z
    assert enter[12] == ((cascades + 2 - worldview.J3D_VIEW) & 0xFFFFFFFF, 0, 2)
    leave = frustum.exits[0].patches[worldview.CLIPPER]
    free_view = worldview.look_at(free_eye, free_center)
    assert [v for o, v in leave[:12]] == free_view
    assert [(worldview.CLIPPER + o) & 0xFFFFFFFF for o, v in leave[:12]] == list(range(worldview.J3D_VIEW, worldview.J3D_VIEW + 48, 4))
    assert leave[12] == ((cascades + 2 - worldview.CLIPPER) & 0xFFFFFFFF, 3, 2)
    assert all(h.patches[worldview.CLIPPER] == leave for h in frustum.exits)
    # (the stub applies each set at once; apply sets the exits first, so the entry's writes are in memory)
    assert struct.unpack(">12f", read_bytes(worldview.J3D_VIEW, 48)) == struct.unpack(">12f", struct.pack(">12f", *game_view))
    assert struct.unpack(">I", read_bytes(cascades, 4))[0] == 0               # inside the cull check
    frustum.exits[3].set(worldview.CLIPPER, leave, absolute=True)             # ... and leaving it
    assert struct.unpack(">12f", read_bytes(worldview.J3D_VIEW, 48)) == struct.unpack(">12f", struct.pack(">12f", *free_view))
    assert struct.unpack(">I", read_bytes(cascades, 4))[0] == 3
    f32(cam + worldview.BODY_EYE, float("nan"), 0.0, 0.0)                    # unreadable: keeps the last view
    assert frustum.apply(cam, free_eye, free_center) and frustum.game[0] == (0.0, 100.0, 500.0)
    frustum.clear()
    assert worldview.J3D_VIEW not in frustum.enter.patches and frustum.exits[0].patches   # exits drain
    for _ in range(10):
        frustum.clear()
    assert not any(h.patches for h in frustum.exits)
    frustum.release()
    assert not any(h.address in (0x025D6D18,) + worldview.CULL_EXITS for h in patch_hooks)
    world_cull = worldview.WorldView()
    world_cull.set("freecam", True)
    assert world_cull.cull_status() == "waiting for the game camera"
    world_cull.set("freecam_game_cull", False)
    assert world_cull.cull_status() == "follows the free cam"
    world_cull.stop()
    for base in (chest, moblin):
        u32(base + 0x2E0, 0)
        u32(base + 0x2E4, 0)

    # Actor viewer settings window: filters apply on the next frame.
    run_script("wwhd_actor_viewer.py")
    viewer_window = windows["WWHD Actor Viewer"].widgets
    assert viewer_window["Max distance"].value == 6000.0
    viewer_window["Chests only"].checked = True
    assert any("shown 1" in text for text in texts(step())), texts(drawn)
    viewer_window["Show names"].checked = False
    assert "takara" not in texts(step())

    # Inspector: tabbed row/column canvas, sorting, selection, copy and Apply value.
    run_script("tww_inspector.py")
    window = windows["WWHD Inspector"]
    canvas, widgets = window.canvas_obj, window.widgets
    step(3)

    def edit_cell(label, text, value_x=0.30 * canvas.width + 20, expect=None, committed=True):
        """Click a value cell (opens the inline editor), check its text, then type and press Enter."""
        canvas.clicks.append((value_x, canvas.row_y(label) - 8))
        step()
        assert canvas.editor is not None, f"no editor opened for {label}: {canvas.texts()[-1]}"
        if expect is not None:
            assert canvas.editor["text"] == expect, canvas.editor
        canvas.finish_edit(text, committed)
        step()

    def find_row(label, limit=80):
        """Scroll from the top until `label` is on screen; returns the visible labels."""
        canvas.wheel = 200.0
        step()
        for _ in range(limit):
            labels = canvas.texts()
            if label in labels:
                return labels
            canvas.wheel = -3.0
            step()
        raise AssertionError(f"{label!r} never scrolled into view")

    labels = canvas.texts()
    # Tabs: Processes (sub-tabs Processes / Player), Flags, Colliders, BG, Stage, Heaps (Heaps / MSG).
    assert {"Processes", "Player", "Flags", "Colliders", "BG", "Stage", "Heaps"} <= set(labels), labels
    assert "Actors" not in labels and "MSG" not in labels and "PID ▼" in labels, labels
    for gone in ("Copy selected address", "Current room actors only", "Print snapshot", "Warp to selected SCLS exit",
                 "Scene Flags stage bank (0-15; empty = current stage)"):
        assert gone not in widgets, list(widgets)
    assert "Runtime" in labels, labels
    canvas.clicks.append((8 + 96 + 20, 46))                       # the Player sub-tab
    step()
    labels = canvas.texts()
    assert any(text.startswith("Position X") for text in labels) and "Facing and input" in labels, labels
    assert "Address (R-click)" in labels, labels
    canvas.clicks.append((8 + 2 * 98 + 20, 15))                  # the Flags tab
    step()
    labels = canvas.texts()
    assert any(t.startswith("Forest of") for t in labels) and "SET" in labels and "0x80" in labels, labels[:40]
    assert {"Story Flags", "Event Registers", "Scene Flags", "Zone Flags"} <= set(labels), labels
    first_row_y = 30 + 4 + 24 + 24 + 2 * 66                         # rows +0x00, +0x01, then +0x02
    cell_w = (canvas.width - 72) / 8
    canvas.clicks.append((64 + 1.5 * cell_w, first_row_y + 30))     # +0x02 / 0x40
    step()
    assert flags.is_event_bit(0x0240), "clicking a flag cell toggles it"
    flags.toggle(2, 1)
    info = save_base() + 0x20
    # Event Registers: a two-bit register cell opens the inline editor with its value.
    canvas.clicks.append((8 + 103 + 20, 46))
    step()
    assert any(t.startswith("Event Registers (dSv_event_c") for t in canvas.texts()), canvas.texts()[-3:]
    canvas.wheel = -10.0                                             # down to byte 0x7A
    step()
    letter_top = canvas.row_y("+0x7A") - 16
    canvas.clicks.append((64 + 6.5 * cell_w, letter_top + 30))
    step()
    assert canvas.editor is not None and canvas.editor["text"] == "2", canvas.editor
    canvas.finish_edit("3")
    step()
    assert read_bytes(info + 0x624 + 0x7A, 1) == b"\x03"
    canvas.clicks.append((64 + 6.5 * cell_w, letter_top + 30))
    step()
    canvas.finish_edit("4")                                          # two bits: refused
    step()
    assert read_bytes(info + 0x624 + 0x7A, 1) == b"\x03"
    assert any("Value must be 0-3" in t for t in canvas.texts()), canvas.texts()[-2:]
    write_bytes(info + 0x624 + 0x7A, b"\x00")
    # Scene Flags: the live stage; section headers fold; a saved bank is read-only.
    canvas.clicks.append((8 + 103 + 132 + 20, 46))
    step()
    labels = canvas.texts()
    assert "Opened chests (mTbox, chests 0-31)" in labels and "Open Map Chest" not in labels, labels
    assert any(t.startswith("Scene Flags: Dragon Roost Cavern") for t in labels), labels[-3:]
    canvas.clicks.append((40, canvas.row_y("Opened chests (mTbox, chests 0-31)") - 8))
    step()
    assert "Opened chests (mTbox, chests 0-31)   (4 rows)" in canvas.texts(), canvas.texts()
    switch_top = canvas.row_y("+0x07") - 16
    canvas.clicks.append((64 + 2.5 * cell_w, switch_top + 30))     # switch 5: clear it
    step()
    assert read_bytes(info + 0x778 + 0x07, 1) == b"\x00"
    # The stage-bank drop-down in the sub-tab strip: open it, pick bank 0x02 (read-only).
    labels = canvas.texts()
    assert "Stage bank: 0x03 Dragon Roost Cavern (current)  ▾" in labels, labels[:12]
    box_left = max(8 + 103 + 132 + 103 + 103 + 8, canvas.width - 440)
    canvas.clicks.append((box_left + 30, 46))
    step()
    assert "0x0F Test (read-only)" in canvas.texts() and "0x03 Dragon Roost Cavern (current)" in canvas.texts()
    canvas.clicks.append((box_left + 30, 60 + 3 * 20 + 10))         # [current, 0x00, 0x01, 0x02, ...]
    step()
    labels = canvas.texts()
    assert any("Forsaken Fortress" in t and "read-only" in t for t in labels), labels[-3:]
    assert "0x0F Test (read-only)" not in labels, "the list closes after a pick"
    canvas.clicks.append((64 + 2.5 * cell_w, canvas.row_y("+0x07") - 16 + 30))
    step()
    assert any("read-only" in t for t in canvas.texts()[-2:]), canvas.texts()[-2:]
    canvas.clicks.append((box_left + 30, 46))                        # back to the current stage
    step()
    canvas.clicks.append((box_left + 30, 60 + 10))
    step()
    assert "Stage bank: 0x03 Dragon Roost Cavern (current)  ▾" in canvas.texts(), canvas.texts()[:12]
    # Zone Flags: loaded zones, Link's first; actor setIDs start folded.
    canvas.clicks.append((8 + 103 + 132 + 103 + 20, 46))
    step()
    labels = canvas.texts()
    assert "Zone 0: room 44  (Link's room)" in labels and "Switch 192" in labels, labels
    canvas.clicks.append((64 + 6.5 * cell_w, canvas.row_y("+0x03") - 16 + 30))   # switch 193
    step()
    assert read_bytes(info + 0x7A8 + 2, 2) == b"\x00\x03"
    canvas.right_clicks.append((20, canvas.row_y("+0x03") - 4))
    step()
    assert clipboard[-1] == "0x%08X" % (info + 0x7A8 + 3), clipboard[-1]
    canvas.wheel = -11.0                                             # to zone 0's actor header
    step()
    labels = canvas.texts()
    assert any(t.startswith("Actor setIDs 0-511") and t.endswith("(64 rows)") for t in labels), labels
    assert "Zone 5: room 3" in labels, labels
    canvas.clicks.append((8 + 20, 46))                               # back to Story Flags
    step()
    canvas.clicks.append((8 + 3 * 98 + 20, 15))                  # the Colliders tab
    step()
    labels = canvas.texts()
    assert any(t.startswith("AT — Attack (2/256") for t in labels), labels
    assert "▶ SWORD (power 2)" in labels and "(ownerless)" in labels and "AT/CO" in labels, labels
    # Expanding a collider shows its fields in folders; values edit inline.
    canvas.clicks.append((40, canvas.row_y("▶ SWORD (power 2)") - 8))
    step()
    labels = canvas.texts()
    assert "▼ SWORD (power 2)" in labels and "      ▾ Attack (AT)" in labels and "        AT power" in labels, labels
    edit_cell("        AT power", "9", value_x=0.36 * canvas.width + 20, expect="2")
    for folder in ("Attack (AT)", "Target (TG)", "Push (CO)"):     # field folders collapse too
        canvas.clicks.append((60, canvas.row_y("      ▾ " + folder) - 8))
        step()
    labels = canvas.texts()
    assert "      ▸ Attack (AT)   (5 rows)" in labels and "        AT power" not in labels, labels
    assert "      ▾ Shape (cylinder)" in labels and "        Radius" in labels, labels
    assert read_bytes(0x10580014, 1) == b"\x09"
    edit_cell("        Radius", "45.5", value_x=0.36 * canvas.width + 20)
    assert struct.unpack(">f", read_bytes(0x10580124, 4))[0] == 45.5
    assert "▼ SWORD (power 9)" in canvas.texts(), canvas.texts()
    canvas.clicks.append((40, canvas.row_y("▼ SWORD (power 9)") - 8))     # collapse it again
    step()
    assert "        AT power" not in canvas.texts()
    write_bytes(0x10580014, b"\x02")
    write_bytes(0x10580124, struct.pack(">f", 30.0))
    # Section headers are folders: collapsing AT hides its rows.
    canvas.clicks.append((40, canvas.row_y("AT — Attack (2/256 registered; 0 ownerless)") - 8))
    step()
    labels = canvas.texts()
    assert "▶ SWORD (power 2)" not in labels and any(t.endswith("ownerless)   (1 row)") for t in labels), labels
    canvas.clicks.append((40, canvas.row_y(next(t for t in labels if t.endswith("(1 row)"))) - 8))
    step()
    assert "▶ SWORD (power 2)" in canvas.texts()
    # Hold options: paused mid-slash the last colliders stay listed and expandable; freeze pins them.
    labels = canvas.texts()
    assert "☐ Freeze collider list" in labels and "☑ Keep last when paused" in labels, labels
    ccs = USA.game_info + 0x26A4
    saved_registry = read_bytes(ccs, 0x2810)
    write_bytes(ccs, bytes(0x2810))                              # paused: nothing registered
    step(30)
    labels = canvas.texts()
    assert any(t.startswith("HELD: nothing registered now") for t in labels) and "▶ SWORD (power 2)" in labels, labels
    canvas.clicks.append((40, canvas.row_y("▶ SWORD (power 2)") - 8))
    step()
    assert "▼ SWORD (power 2)" in canvas.texts() and "        Radius" in canvas.texts()   # fields, read live
    canvas.clicks.append((40, canvas.row_y("▼ SWORD (power 2)") - 8))
    step()
    canvas.clicks.append((40, canvas.row_y("☐ Freeze collider list") - 8))
    step()
    labels = canvas.texts()
    assert "☑ Freeze collider list" in labels and any(t.startswith("FROZEN:") for t in labels), labels
    canvas.clicks.append((40, canvas.row_y("☑ Freeze collider list") - 8))
    step()
    write_bytes(ccs, saved_registry)
    step(30)
    assert "☐ Freeze collider list" in canvas.texts() and not any(t.startswith("HELD") for t in canvas.texts())
    canvas.clicks.append((8 + 4 * 98 + 20, 15))                  # the BG tab
    step()
    labels = canvas.texts()
    assert "MoveBG" in labels and "Bk" in labels and "0x10560000" in labels, labels
    canvas.clicks.append((8 + 20, 15))                            # Processes tab: back on Player
    step()
    labels = canvas.texts()
    assert "Position" in labels and "Velocity and speed" in labels and "Rupees" not in labels, labels
    # Folders: collapse "Velocity and speed" and "Facing and input" to bring the save rows up.
    for folder in ("Velocity and speed", "Facing and input"):
        canvas.clicks.append((20, canvas.row_y(folder) - 8))
        step()
    labels = canvas.texts()
    assert "Velocity and speed   (5 rows)" in labels and "Velocity X" not in labels, labels
    assert "Facing and input   (4 rows)" in labels and "Rupees" in labels, labels

    canvas.clicks.append((20, canvas.row_y("Rupees") - 8))        # clicking the label only selects
    step()
    assert canvas.editor is None
    edit_cell("Rupees", "321", expect="250")
    save = struct.unpack(">I", read_bytes(USA.save_pointer, 4))[0]
    assert struct.unpack(">H", read_bytes(save + 0x24, 2))[0] == 321
    edit_cell("Rupees", "70000")                                  # out of u16 range: refused
    assert struct.unpack(">H", read_bytes(save + 0x24, 2))[0] == 321
    assert any("u16 values must be" in text for text in canvas.texts())
    edit_cell("Rupees", "5", committed=False)                     # Escape: nothing written
    assert struct.unpack(">H", read_bytes(save + 0x24, 2))[0] == 321

    # Stage tab: Transition table (current/next stage, dSv_restart_c, dSv_turnRestart_c) is editable.
    canvas.clicks.append((8 + 5 * 98 + 20, 15))                  # the Stage tab
    step()
    labels = canvas.texts()
    assert "sea / room 44 / point 0" in labels and "Saved restart room" in labels, labels
    assert "100.0000" in labels and "-300.0000" in labels and "16384" in labels, labels
    next_stage = USA.next_stage
    saved_next = read_bytes(next_stage, 8)
    edit_cell("Next stage", "M_NewD2")
    assert read_bytes(next_stage, 8) == b"M_NewD2\0", read_bytes(next_stage, 8)
    assert "M_NewD2" in canvas.texts()
    edit_cell("Next stage", "TooLong8", expect="M_NewD2")                    # 8 characters: refused
    assert read_bytes(next_stage, 8) == b"M_NewD2\0" and "at most 7" in " ".join(canvas.texts())
    write_bytes(next_stage, saved_next)
    step()
    canvas.wheel = -6.0                                           # scroll down 18 rows
    step()
    labels = canvas.texts()
    assert any(t.startswith("Turn / day-night") for t in labels) and "Turn room" in labels, labels
    edit_cell("Turn room", "3", expect="11")
    assert read_bytes(save + USA.save_turn_restart + 0x12, 1) == b"\x03"
    def stage_subtab(index):
        canvas.clicks.append((8 + index * 96 + 20, 30 + 4 + 12))
        step()
        return canvas.texts()
    labels = stage_subtab(1)                                      # SCLS: trees, every field editable
    assert "▼ Stage exits (dStage_stageDt_c)" in labels and "▼ Room 44 exits (current)" in labels, labels
    assert "  ▶ #1  -> M_NewD2" in labels and "point 0, room -1, wipe 1" in labels, labels
    canvas.clicks.append((40, canvas.row_y("  ▶ #0  -> Adanmae") - 8))
    step()
    from ww import stage_info as stage_info_module                # the warp is no longer an Inspector button
    exit0 = next(e for e in stage_info_module.stage_scls() if e["stage"] == "Adanmae")["address"]
    edit_cell("      Stage name", "Asoko", expect="Adanmae")
    assert read_bytes(exit0, 8) == b"Asoko\0\0\0", read_bytes(exit0, 8)
    edit_cell("      Room", "5", expect="0")
    assert read_bytes(exit0 + 9, 1) == b"\x05"
    edit_cell("      Wipe", "7", expect="3")
    assert read_bytes(exit0 + 0xA, 1) == bytes([(read_bytes(exit0 + 0xA, 1)[0] & 0xF0) | 7])
    edit_cell("      Stage name", "TooLongName", expect="Asoko")
    assert any("at most 8" in t for t in canvas.texts()), canvas.texts()[-1]
    entry = next(e for e in stage_info_module.stage_scls() if e["stage"] == "Asoko")
    stage_info_module.warp_to_exit(entry)
    assert read_bytes(USA.next_stage, 14)[:8] == b"Asoko\0\0\0"
    try:
        stage_info_module.warp_to_exit(entry)
    except RuntimeError as error:                                 # already pending: refused
        assert "already pending" in str(error)
    else:
        raise AssertionError("a second warp was accepted")
    write_bytes(USA.next_stage + 12, b"\0")
    labels = stage_subtab(2)                                      # FILI: room 44 first and open; every bit
    assert labels[20] == "▼ Room 44 (current)" and "1074266117  (0x40080005)" in labels and "2.0000" in labels, labels
    assert "▶ Room 3" in find_row("▶ Room 3")
    canvas.wheel = 200.0
    step()
    labels = canvas.texts()
    assert labels[labels.index("    Global wind level") + 1] == "2  strength 0.9", labels
    edit_cell("    Global wind level", "1", expect="2")
    assert struct.unpack(">I", read_bytes(0x105C0000, 4))[0] == 0x40040005
    edit_cell("    Block Song of Passing", "0", expect="1")
    assert struct.unpack(">I", read_bytes(0x105C0000, 4))[0] == 0x00040005
    edit_cell("    Global wind level", "4")
    assert any("must be from 0 to 3" in t for t in canvas.texts()), canvas.texts()[-1]
    labels = stage_subtab(3)                                      # RTBL: groups, decoded bytes, each room
    assert "▶ Group 0: rooms 0, 44*" in labels and "▶ Group 1: rooms 3" in labels, labels
    canvas.clicks.append((40, canvas.row_y("▶ Group 0: rooms 0, 44*") - 8))
    step()
    edit_cell("    Reverb", "0x21", expect="16")
    assert read_bytes(0x105C0101, 1) == b"\x21"
    canvas.clicks.append((40, canvas.row_y("  ▶ [1] room 44 (background)") - 8))
    step()
    edit_cell("      Background flag", "0", expect="1")
    assert read_bytes(0x105C0121, 1) == bytes([44])
    labels = stage_subtab(4)                                      # EVNT: selectors resolve to events
    assert "▶ 0x00  OPENING" in labels and "event #1" in labels and "▶ 0x01  DEFAULT_START" in labels, labels
    canvas.clicks.append((40, canvas.row_y("▶ 0x00  OPENING") - 8))
    step()
    edit_cell("    Spawn-played switch (+13)", "9", expect="255")
    assert read_bytes(0x105C0313, 1) == b"\x09"
    labels = stage_subtab(5)                                      # Events: event -> staff -> cut -> property
    assert any(t.startswith("3 events, 4 staff, 5 cuts, 2 properties") for t in labels), labels
    assert "▼ Running staff" in labels and "  ▶ Staff #0 Link" in labels, labels
    assert "▶ #1 OPENING  [EVNT 0x00]" in labels and "PLAY, 2 staff" in labels, labels
    canvas.clicks.append((40, canvas.row_y("▶ #1 OPENING  [EVNT 0x00]") - 8))
    step()
    labels = canvas.texts()
    assert "  ▶ Staff #0 Link" in labels and "  ▶ Staff #1 camera" in labels and "  ▶ Live flags" in labels, labels
    edit_cell("    Script state", "4", expect="2")
    assert read_bytes(0x105D0100 + 0xB0 + 0xA4, 4) == struct.pack(">i", 4)
    canvas.clicks.append((40, canvas.row_y("  ▶ Live flags") - 8))
    step()
    edit_cell("      Live flag #7", "0", expect="1")
    assert read_bytes(USA.game_info + 0x5300, 4) == bytes(4)
    labels = find_row("  ▶ Staff #0 Link")
    canvas.clicks.append((40, canvas.row_y("  ▶ Staff #0 Link") - 8))
    step()
    labels = canvas.texts()
    assert "    ▶ Cut #0 WAIT" in labels and "    ▶ Cut #1 MOVE" in labels and "CURRENT; next #-1" in labels, labels
    canvas.clicks.append((40, canvas.row_y("    ▶ Cut #0 WAIT") - 8))
    step()
    labels = canvas.texts()
    assert "      ▶ Property #0 Timer" in labels and "int x1" in labels and "      ▶ Property #1 Pos" in labels, labels
    canvas.clicks.append((40, canvas.row_y("      ▶ Property #0 Timer") - 8))
    step()
    edit_cell("          Value [0]", "45", expect="30")
    assert read_bytes(0x105D0A40, 4) == struct.pack(">i", 45)
    canvas.clicks.append((40, canvas.row_y("      ▶ Property #1 Pos") - 8))
    step()
    assert find_row("          Vector [0].Z")[find_row("          Vector [0].Z").index("          Vector [0].Z") + 1] == "3.0000"
    labels = stage_subtab(6)                                      # Loaded: shared tables in pages
    assert "▶ All loaded staffs" in labels and "4 records" in labels and "▶ All loaded properties" in labels, labels
    labels = stage_subtab(7)                                      # STB: playback and the playing file
    assert "▼ Playback (dDemo_manager_c)" in labels and "playing, frame 42" in labels, labels
    assert "▼ Current STB  (Demo04)" in labels and "  ▶ #0 JACT / Link" in labels, labels
    edit_cell("    Frame", "100", expect="42")
    assert read_bytes(0x101D6008, 4) == struct.pack(">i", 100)
    canvas.clicks.append((40, canvas.row_y("  ▶ #0 JACT / Link") - 8))
    step()
    def open_row(label):
        find_row(label)
        canvas.clicks.append((40, canvas.row_y(label) - 8))
        step()
    open_row("    ▶ Sequence commands")
    labels = find_row("      ▶ #1 PARAGRAPHS")
    assert "      ▶ #0 WAIT" in labels and "30" in labels, labels
    open_row("      ▶ #1 PARAGRAPHS")
    open_row("        ▶ Animation frame")
    find_row("            Animation frame")
    edit_cell("            Animation frame", "20.25", expect="12.5")
    assert struct.unpack(">f", read_bytes(0x105D1000 + 0x20 + 0x18 + 4, 4))[0] == 20.25
    labels = stage_subtab(8)
    assert "Current room (stay)" in labels and "Script frame" in labels, labels

    # BG tab sub-tabs: Ti records expand into editable bit fields; the Triangle Inspector shows one.
    canvas.clicks.append((8 + 4 * 98 + 20, 15))
    step()
    canvas.clicks.append((8 + 1 * 96 + 20, 30 + 4 + 12))          # Ti Record
    step()
    labels = canvas.texts()
    assert "▶ BG #0 / Ti 1  (1 triangles)  at 0x10560610" in labels, labels
    ti_y = next(args[0][1] for kind, args, _ in canvas.committed
                if kind == "text" and args[2] == "▶ BG #0 / Ti 1  (1 triangles)  at 0x10560610")
    canvas.clicks.append((20, ti_y - 8))
    step()
    labels = canvas.texts()
    assert "▼ BG #0 / Ti 1  (1 triangles)  at 0x10560610" in labels and "    special_code" in labels, labels
    edit_cell("    special_code", "3", expect="1")
    assert struct.unpack(">I", read_bytes(0x10560614, 4))[0] == 0x3000
    edit_cell("    special_code", "16")
    assert struct.unpack(">I", read_bytes(0x10560614, 4))[0] == 0x3000      # 4-bit field: refused
    canvas.clicks.append((8 + 2 * 96 + 20, 30 + 4 + 12))          # DZB group
    step()
    labels = canvas.texts()
    assert "▶ BG #0 / Group 0  room 44  water  at 0x10560800" in labels, labels
    widgets["Search (name, PID or address)"].value = "0:2"
    canvas.clicks.append((8 + 3 * 96 + 20, 30 + 4 + 12))          # Triangle
    step(3)
    labels = canvas.texts()
    assert "BG #0 / triangle 2 - typed in the search box" in labels, labels
    assert labels[labels.index("    special_code") + 1] == "3", labels
    widgets["Search (name, PID or address)"].value = ""
    write_bytes(0x10560614, struct.pack(">I", 0x1000))

    # Processes > Actor State: last frame's execute/draw per actor, plus queued creations and deletions.
    link_a, chest_a, moblin_a, behind_a = (actors[k][0] for k in ("link", "chest", "moblin", "behind"))
    for base, pid in ((moblin_a, 7), (behind_a, 9)):
        u32(base + 4, pid)
    u32(chest_a + 0x2E4, 0x4)
    u32(chest_a + 0x2E0, 0x100)                                   # cull-checked draw, skipped: culled
    write_bytes(moblin_a + 0x0C, b"\x03")                          # deleting: init state 3, delete tag queued
    write_bytes(moblin_a + 0x4C + 8, struct.pack(">I", 0) + struct.pack(">I", moblin_a) + bytes(4)
                + struct.pack(">I", 0) + struct.pack(">h", 2))
    write_bytes(0x101F3A1C, struct.pack(">IIi", moblin_a + 0x4C, moblin_a + 0x4C, 1))
    request, bare = 0x105D2000, 0x105D2100                        # two create requests; one has no process yet
    write_bytes(request, struct.pack(">3I", 0, 0, bare) + struct.pack(">I", request))
    write_bytes(request + 0x3C, struct.pack(">3I", 9, behind_a, 0))
    write_bytes(bare, struct.pack(">3I", 0, 0, 0) + struct.pack(">I", bare))
    write_bytes(bare + 0x3C, struct.pack(">3I", 12, 0, 0))
    write_bytes(0x101F39A4, struct.pack(">IIi", request, bare, 2))
    canvas.clicks.append((8 + 20, 15))                            # Processes tab
    step()
    canvas.clicks.append((8 + 20, 46))                            # the Processes sub-tab
    step()
    labels = canvas.texts()
    assert "Execute" in labels and "Draw" in labels and "Lifecycle" in labels and "Actor State" not in labels, labels
    row_of = lambda name: labels[labels.index(name) - 1:labels.index(name) + 8]   # kind, name, exec, draw, life, ...
    assert row_of("Link")[2:5] == ["running", "drawn", "active"], row_of("Link")
    assert row_of("takara")[2:5] == ["running", "culled", "active"], row_of("takara")
    assert row_of("Bk")[2:5] == ["deleting"] * 3 and row_of("kusax1")[2:5] == ["creating"] * 3, labels
    scene = labels[labels.index("▶ scene/node"):labels.index("▶ scene/node") + 9]
    assert scene[2:5] == ["running", "-", "active"], scene                    # scenes do not draw
    assert "  request #12" in labels and "(no process yet)" in labels, labels
    assert any(t.startswith("5 processes (4 actor, 1 scene/node): 3 executing, 1 drawn, 2 creating, 1 deleting")
               for t in labels), labels[-1]
    canvas.clicks.append((20, canvas.row_y("takara") - 8))       # expand: fields, execute/draw bits, class tree
    step()
    labels = find_row("    Draw skipped")
    assert "    Cull-checked" in find_row("    Cull-checked"), labels
    find_row("    Draw skipped")
    edit_cell("    Draw skipped", "0", value_x=0.22 * canvas.width + 20, expect="1")
    assert read_bytes(chest_a + 0x2E4, 4) == bytes(4)
    canvas.wheel = 200.0
    step(3)
    labels = canvas.texts()
    assert row_of("takara")[3] == "drawn", row_of("takara")
    edit_cell("    Pause flag", "1", value_x=0.22 * canvas.width + 20, expect="0")
    step(3)
    labels = canvas.texts()
    assert row_of("takara")[2] == "paused", row_of("takara")
    canvas.clicks.append((20, canvas.row_y("takara") - 8))       # collapse
    step()
    write_bytes(chest_a + 0xB, b"\0")
    write_bytes(0x101F39A4, bytes(12))
    write_bytes(0x101F3A1C, bytes(12))
    write_bytes(moblin_a + 0x0C, b"\x00")
    for base in (moblin_a, behind_a):
        u32(base + 4, 0)
    canvas.clicks.append((8 + 96 + 20, 46))                       # back to the Player sub-tab
    step()

    # Processes tab: layer walk, kinds, bsPCID sort (newest first), expand, edit a field.
    canvas.clicks.append((8 + 20, 15))                            # Processes tab (still on Player)
    step()
    assert "Position X" in canvas.texts()
    canvas.clicks.append((8 + 20, 46))                            # the Processes sub-tab
    step()
    labels = canvas.texts()
    kinds = [t for t in labels if t.startswith("▶ ")]
    assert kinds.count("▶ scene/node") == 1 and kinds.count("▶ actor") == 4, kinds     # + 2 actors only in the actor queue
    assert "OVERLAP1" in labels and "takara" in labels and "Link" in labels, labels
    link_y = next(args[0][1] for kind, args, _ in canvas.committed if kind == "text" and args[2] == "Link")
    canvas.clicks.append((20, link_y - 8))
    step()
    labels = canvas.texts()
    assert "▼ actor" in labels and "    bsPcId" in labels and "    Method table" in labels, labels
    assert labels[labels.index("    Instance size") + 1] == "0x6A30 bytes", labels
    canvas.wheel = -4.0
    step()
    labels = canvas.texts()
    assert "    Subtype +C4" in labels and "    Position Y" in labels and "    Room" in labels, labels
    edit_cell("    Position X", "12.5", value_x=0.22 * canvas.width + 20, expect="0.0")
    assert struct.unpack(">f", read_bytes(actors["link"][0] + USA.actor_position, 4))[0] == 12.5

    # The process's class tree: decomp layout at HD offsets (daPy_lk_c: HD size differs -> GC?).
    link = actors["link"][0]
    labels = find_row("    ▼ class daPy_lk_c")
    i = labels.index("    ▼ class daPy_lk_c")
    assert labels[i + 1].startswith("{daPy_lk_c}") and labels[i + 3] == "HD GC?", labels[i:i + 9]
    labels = find_row("      ▶ mPhase")
    assert "0x%08X" % (link + 0x320 + 0x11C) in labels, labels      # GameCube 0x320 + 0x11C
    labels = find_row("      ▶ <daPy_py_c>")
    canvas.clicks.append((40, canvas.row_y("      ▶ <daPy_py_c>") - 8))
    step()
    labels = find_row("        ▶ <fopAc_ac_c>")
    canvas.clicks.append((40, canvas.row_y("        ▶ <fopAc_ac_c>") - 8))
    step()
    labels = find_row("          ▶ current")
    i = labels.index("          ▶ current")
    assert labels[i + 8] == "0x%08X" % (link + 0x314) and labels[i + 3] == "HD ✓", labels[i:i + 9]
    labels = find_row("          ▶ tevStr")
    i = labels.index("          ▶ tevStr")
    assert labels[i + 8] == "0x%08X" % (link + 0x110) and labels[i + 3] == "HD GC?", labels[i:i + 9]
    labels = find_row("      GameCube match: matched by object name, HD 0x8284 / GC 0x4C28")
    canvas.wheel = 200.0
    step()
    widgets["Search (name, PID or address)"].value = "scene"
    step(3)
    assert [t for t in canvas.texts() if t[:2] in ("▶ ", "▼ ")] == ["▶ scene/node"], canvas.texts()
    canvas.right_clicks.append((50, 30 + 4 + 24 + 24 + 5))        # first row: copy its address
    step()
    scene_address = next(t for t in canvas.texts() if t.startswith("0x") and len(t) == 10)
    assert clipboard[-1] == scene_address, (clipboard, scene_address)
    widgets["Search (name, PID or address)"].value = ""
    # Sorting: the Name header sorts A-Z.
    canvas.clicks.append((0.22 * canvas.width + 20, 30 + 4 + 24 + 12))
    step()
    assert "Name / value ▲" in canvas.texts(), canvas.texts()
    canvas.clicks.append((0.22 * canvas.width + 20, 30 + 4 + 24 + 12))
    step()
    canvas.clicks.append((0.66 * canvas.width + 20, 30 + 4 + 24 + 12))     # back to bsPCID
    step()
    canvas.clicks.append((0.66 * canvas.width + 20, 30 + 4 + 24 + 12))     # newest first again
    step()
    f32(actors["link"][0] + USA.actor_position, 0.0, 0.0, 0.0)

    # Heaps tab: usage bar, totals, expanded blocks with their owning process.
    canvas.clicks.append((8 + 6 * 98 + 20, 15))
    step()
    labels = canvas.texts()
    head = next(t for t in labels if t.startswith("▶ ZeldaHeap"))
    assert "size 0x2000" in head and "used 0x9A0 (2)" in head and "free 0x6E0 (1)" in head, head
    bars = [args for kind, args, _ in canvas.committed if kind == "rect_filled" and args[2] == 0xFFFFD866]
    assert len(bars) == 1, bars                                    # Link's block is gold
    heap_y = next(args[0][1] for kind, args, _ in canvas.committed if kind == "text" and args[2] == head)
    canvas.clicks.append((20, heap_y - 8))
    step()
    labels = canvas.texts()
    assert "actor Link #1" in labels and "(free)" in labels and "0x10400000" in labels, labels

    # MSG tab: play-struct message status, MsgMgr's current message, message processes.
    write_bytes(USA.game_info + 0x5BB2, b"\x06")
    u32(0x101F4B5C, 0x105F0000)
    u32(0x105F0000 + 0x938, 0x0C9A)
    u32(0x105F0000 + 0x94C, 1)
    u32(0x105F0000 + 0x240, 0x105F1001)                           # the open message's INF1 entry (unaligned)
    write_bytes(0x105F1001, bytes([0x0F, 0x02, 0x01, 0, 0, 0x2E, 0, 0, 0xFF, 0, 0, 0x07, 0, 0, 0x03, 0]))
    write_bytes(0x105F0000 + 0x140, b"03226\0")
    u32(0x105F0000 + 0x954, 0x105F2000)
    # The default text box window: MenuStateChanger holder -> StateID_Open, message id, one TextBox pane.
    u32(0x105F2000 + 0x18 + 8, 0x105F2400)
    u32(0x105F2400 + 8, 0x105F2500)
    u32(0x105F2500 + 4, 0x105F2510)
    write_bytes(0x105F2510, b"::StateID_Open\0")
    u32(0x105F2000 + 0x5C, 0x0C9A)
    u32(0x105F2000 + 0x68, 0x105F3000)
    u32(0x105F3000 + 8, 0x1010BE80)
    write_bytes(0x105F3000 + 0x80, b"T_Msg_00\0")
    text = ("\x0e\x03\x09\x00" + "Watchtower\n   Forest of Fairies " + "\x0e\x03\x0a\x00").encode("utf-16-be")
    u32(0x105F3000 + 0xA4, 0x105F3200)
    write_bytes(0x105F3000 + 0xCC, (64).to_bytes(2, "big") + (len(text) // 2).to_bytes(2, "big"))
    write_bytes(0x105F3200, text)
    assert "MSG" not in canvas.texts()                            # Heaps has no MSG sub-tab any more
    canvas.clicks.append((8 + 20, 15))                            # Processes tab
    step()
    canvas.clicks.append((8 + 2 * 96 + 40, 46))                   # Message Manager sub-tab
    step()
    labels = canvas.texts()
    assert "Message Manager" in labels and "Message status: Typing (0x06)" in labels, labels
    assert "6  Typing (0x06)" in labels, labels
    assert "Message boxes: 1 open of 1 (Default text box)" in labels, labels
    assert "OPEN  Open" in labels and "3226  (0xC9A)  message 03226" in labels, labels
    assert "←Watchtower" in labels and "Forest of Fairies →" in labels, labels
    assert "    T_Msg_00" in labels and "0x105F3200" in labels and "40/64 ch" in labels, labels
    labels = find_row("Box handler")
    assert "3226  (0xC9A)  message 03226" in labels and "1  (0x1)  default text box" in labels, labels
    assert "'03226'" in find_row("Id text (\"%05d\")"), labels
    labels = find_row("Windows")
    assert labels[labels.index("Default text box (h1)") + 1] == "0x105F2000  live", labels
    labels = find_row("Box type (+1)")
    assert labels[labels.index("Box type (+1)") + 1] == "2  picks the window", labels
    edit_cell("Box type (+1)", "6", expect="2")
    assert read_bytes(0x105F1002, 1) == b"\x06"
    labels = find_row("0 message processes (HD draws dialogue through MsgMgr, not processes)")
    canvas.clicks.append((8 + 20, 46))                            # back to Processes > Processes
    step()

    # Runtime tab: g_dComIfG_gameInfo as a tree with HD placement marks; Globals sub-tab.
    canvas.clicks.append((8 + 1 * 98 + 20, 15))
    step()
    labels = canvas.texts()
    assert {"Game Info", "Actor Globals", "Game Globals", "HD"} <= set(labels) and "▶ save" in labels and "▶ play" in labels, labels
    play = USA.game_info + 0x12A0
    assert "0x%08X" % play in labels and "dComIfG_play_c" in labels and "✓" in labels, labels
    canvas.clicks.append((40, canvas.row_y("▶ play") - 8))
    step()
    labels = canvas.texts()
    assert "  ▶ mBgS" in labels and "  ▶ mCcS" in labels and "0x%08X" % (play + 0x1404) in labels, labels
    widgets["Search (name, PID or address)"].value = "mesgstatus"
    step(3)
    labels = canvas.texts()
    assert "    mMesgStatus" in labels and "0x%08X" % (USA.game_info + 0x5BB2) in labels, labels
    assert labels[labels.index("    mMesgStatus") + 1] == "6  (0x6)", labels
    edit_cell("    mMesgStatus", "3", value_x=0.34 * canvas.width + 20, expect="6")
    assert read_bytes(USA.game_info + 0x5BB2, 1) == b"\x03"
    widgets["Search (name, PID or address)"].value = "mpplayerptr"
    step(3)
    labels = canvas.texts()
    assert "  ▶ mpPlayerPtr" in labels and "0x%08X" % USA.player_pointer in labels, labels
    widgets["Search (name, PID or address)"].value = "ikadalinkpos"
    step(3)
    assert "0x%08X" % (play + 0x4A78) in canvas.texts(), canvas.texts()
    widgets["Search (name, PID or address)"].value = "mevtmanager"
    step(3)
    labels = canvas.texts()
    assert "0x%08X" % (play + 0x4024) in labels and "dEvent_manager_c" in labels, labels
    canvas.clicks.append((40, canvas.row_y("  ▶ mEvtManager") - 8))
    step()
    assert "GC?" in canvas.texts(), "children of a class whose HD size differs are marked GC?"
    widgets["Search (name, PID or address)"].value = "save.mdan"
    step(3)
    assert "0x%08X" % (save_base() + 0x20 + 0x79C) in canvas.texts(), canvas.texts()
    widgets["Search (name, PID or address)"].value = ""
    # Actor Globals: every HD actor profile; search keeps a matching profile's whole subtree.
    canvas.clicks.append((8 + 96 + 20, 46))
    step()
    labels = canvas.texts()
    assert "Actor Globals" in labels and "Game Globals" in labels and "Globals" not in labels, labels
    assert any("HD actor profiles" in t for t in labels), labels[-2:]
    widgets["Search (name, PID or address)"].value = "player"
    step(3)
    labels = canvas.texts()
    assert "▼ PLAYER  (daPy_lk_c)" in labels and "proc 168, 1 live" in labels, labels
    assert "  ▶ g_profile" in labels and "  ▶ method table" in labels and "  ▶ instances (1)" in labels, labels
    assert any(t.startswith("matched by object name") for t in labels), labels
    canvas.clicks.append((40, canvas.row_y("  ▶ method table") - 8))
    step()
    labels = canvas.texts()
    assert labels[labels.index("      create") + 1] == "0x02100000", labels
    widgets["Search (name, PID or address)"].value = ""
    # Game Globals: libraries open by default; the profile list follows its pointers.
    canvas.clicks.append((8 + 96 + 117 + 20, 46))
    step()
    labels = canvas.texts()
    assert "▼ f_pc (process framework)" in labels and "  ▶ g_fpcPf_ProfileList" in labels, labels
    assert "0x101F3EE0" in labels, labels
    canvas.clicks.append((40, canvas.row_y("  ▶ g_fpcPf_ProfileList") - 8))
    step()
    labels = find_row("    ▶ [168] PLAYER")
    assert "0x%08X" % 0x105A0200 in labels, labels
    find_row("▼ f_pc (process framework)")
    canvas.clicks.append((40, canvas.row_y("▼ f_pc (process framework)") - 8))     # fold the library
    step()
    assert "▶ f_pc (process framework)" in canvas.texts(), canvas.texts()

    chest_lighting = actors["chest"][0] + USA.chest_lighting
    other_lighting = actors["moblin"][0] + USA.chest_lighting
    run_script("disable_chest_darkness.py")
    assert struct.unpack(">f", read_bytes(chest_lighting, 4))[0] == 0.5
    assert read_bytes(other_lighting, 4) == bytes(4)

    TITLE["rpx_hash"] = 0x12345678
    try:
        Player()
    except RuntimeError as error:
        assert "No memory was written" in str(error)
    else:
        raise AssertionError("another executable was accepted")
    print("WWHD script tests passed (synthetic memory, no live game).")


if __name__ == "__main__":
    main()
