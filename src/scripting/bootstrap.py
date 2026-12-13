"""Embedded Cemu Python API and frame scheduler (compiled into CemuScripting).

The API shape follows the Dolphin scripting fork; Wii U addresses and controller
fields deliberately retain their native meanings. There is no dolphin alias.
"""
import ast as _ast
import inspect as _inspect
import math as _math
import os as _os
import struct as _struct
import sys as _sys
import traceback as _traceback
import types as _types

import _cemu_native as _native

_scripts = {}
_current = None
_frame = 0
_overlay_dirty = False
_OVERLAY_LIMIT = 50000


class _Output:
    encoding = "utf-8"

    def write(self, text):
        text = str(text)
        if text:
            _native._log(text)
        return len(text)

    def flush(self):
        pass

    def isatty(self):
        return False


_sys.stdout = _Output()
_sys.stderr = _Output()


def _module(name):
    result = _types.ModuleType(name)
    _sys.modules[name] = result
    return result


cemu = _module("cemu")
cemu.__path__ = []
cemu.__version__ = "1.0"
cemu.get_game_info = _native.get_game_info
cemu.log = print
memory = cemu.memory = _module("cemu.memory")
event = cemu.event = _module("cemu.event")
controller = cemu.controller = _module("cemu.controller")
overlay = cemu.overlay = _module("cemu.overlay")
gui = cemu.gui = _module("cemu.gui")
files = cemu.files = _module("cemu.files")
# The running title's files as the game sees them (base, update, DLC), e.g. files.read("/vol/content/Pack/Bootup.pack")
# -> bytes or None; files.listdir("/vol/content/Pack") -> [(name, is a folder)] or None. Safe from background threads.
files.read = getattr(_native, "game_file_read", lambda path: None)
files.listdir = getattr(_native, "game_file_list", lambda path: None)
files.available = lambda: hasattr(_native, "game_file_read")

memory.read_bytes = _native.read_bytes
if hasattr(_native, "read_many"):       # one call for many reads: [bytes or None] / [int, 0 where unreadable]
    memory.read_many = _native.read_many
    memory.read_u32_many = _native.read_u32_many
fast = cemu.fast = _module("cemu.fast")
# Time-critical helpers in C++ (src/scripting/ScriptFast.cpp); scripts check fast.available() and keep a Python way.
fast.available = lambda: hasattr(_native, "fast_shape_geometry")
for _name in ("shape_geometry", "tris_new", "tris_set", "tris_drop", "tris_count", "tris_hits", "mesh_triangles",
              "botw_actors", "havok_shape"):
    if hasattr(_native, "fast_" + _name):
        setattr(fast, _name, getattr(_native, "fast_" + _name))
memory.write_bytes = _native.write_bytes
memory.is_valid_address = _native.is_valid_address
memory.get_regions = _native.get_regions


def _make_reader(format_code):
    codec = _struct.Struct(">" + format_code)

    def read(address):
        return codec.unpack(memory.read_bytes(address, codec.size))[0]

    return read


def _make_writer(format_code):
    codec = _struct.Struct(">" + format_code)

    def write(address, value):
        memory.write_bytes(address, codec.pack(value))

    return write


for _suffix, _format in {
    "u8": "B", "s8": "b", "u16": "H", "s16": "h", "u32": "I",
    "s32": "i", "u64": "Q", "s64": "q", "f32": "f", "f64": "d",
}.items():
    setattr(memory, "read_" + _suffix, _make_reader(_format))
    setattr(memory, "write_" + _suffix, _make_writer(_format))
memory.read_float = memory.read_f32
memory.write_float = memory.write_f32
memory.read_double = memory.read_f64
memory.write_double = memory.write_f64


def _read_string(address, length=256, encoding="utf-8"):
    return memory.read_bytes(address, length).split(b"\0", 1)[0].decode(encoding)


memory.read_string = _read_string


class CodeHook:
    """Copies guest memory ranges every time the game executes one instruction.

    memory.add_code_hook(address, [(start, size), ...], expected_opcode=None) arms a
    log-and-continue breakpoint at `address` (refused if the instruction there is not
    `expected_opcode`). read() returns (hits, frame, data): `data` is the ranges'
    bytes concatenated, as they were the last time the instruction ran (None before
    the first hit), and `frame` is the script frame of that copy. The hook is removed
    with remove() or when the script stops.
    """

    def __init__(self, address, ranges, expected_opcode=None):
        self.address = address
        self.ranges = tuple((int(start), int(size)) for start, size in ranges)
        expected = -1 if expected_opcode is None else int(expected_opcode)
        self._id = _native._hook_add(address, self.ranges, expected)

    def read(self):
        return _native._hook_read(self._id)

    def remove(self):
        if self._id is not None:
            _native._hook_remove(self._id)
            self._id = None


memory.CodeHook = CodeHook
memory.add_code_hook = CodeHook


class PatchHook:
    """Adds float offsets to an object's fields whenever the game executes one instruction with
    that object in a register, e.g. a collider at cCcS::Set (before the collision checks).

    memory.add_patch_hook(address, register, expected_opcode=None); set(object, [(offset, delta),
    ...]) starts (or replaces) an object's offsets and set(object, None) takes them out. Fields
    that still hold what the hook wrote last time are left alone, so offsets never compound, and
    every offset is taken back out when the hook is removed or the script stops.
    """

    def __init__(self, address, register, expected_opcode=None):
        expected = -1 if expected_opcode is None else int(expected_opcode)
        self.address, self.register = address, int(register)
        self._id = _native._patch_hook_add(address, self.register, expected)

    def set(self, obj, adds, absolute=False):
        """absolute=True writes each (offset, value) as given every time the instruction runs (no
        compounding check and nothing to take out), e.g. to place a camera. With absolute=True an
        entry (offset, value, 2) writes a 16-bit value instead of a float (e.g. an s16 angle)."""
        _native._patch_hook_set(self._id, int(obj), None if adds is None else
                                [(int(a[0]), int(a[1]) & 0xFFFF, 2) if len(a) == 3 else (int(a[0]), float(a[1]))
                                 for a in adds], bool(absolute))

    def read(self):
        return _native._hook_read(self._id)

    def remove(self):
        if self._id is not None:
            _native._hook_remove(self._id)
            self._id = None


memory.PatchHook = PatchHook


class GuestCall:
    """A queued call of a game function: memory.call(address, ints=(), floats=(), expected_opcode=None).

    Cemu runs it on the game's CPU thread right after this frame's scripts (the game function may block or switch
    threads, so it never runs inside a script). Read the outcome on a later frame: `done`, then `result()` ->
    (r3, f1), which raises RuntimeError if the call failed. Integer arguments go to r3-r10, floats to f1-f8.
    Only addresses in the game's code are accepted, and expected_opcode (the first instruction) guards against
    calling into the wrong executable. Calls still waiting are dropped when the script stops."""

    def __init__(self, address, ints=(), floats=(), expected_opcode=None):
        self.address = int(address)
        self._id = _native._call_queue(self.address, tuple(int(v) & 0xFFFFFFFF for v in ints),
                                       tuple(float(v) for v in floats),
                                       -1 if expected_opcode is None else int(expected_opcode))
        self._result = None

    @property
    def done(self):
        if self._result is None:
            try:
                value = _native._call_result(self._id)
            except RuntimeError as error:
                self._result = error
                return True
            if value is None:
                return False
            self._result = value
        return True

    def result(self):
        if not self.done:
            raise RuntimeError("The call has not run yet; check .done on a later frame")
        if isinstance(self._result, Exception):
            raise RuntimeError(str(self._result))
        return self._result


memory.GuestCall = GuestCall
memory.call = GuestCall
# memory.scratch(size) -> guest address of zeroed memory for call arguments; freed when the script stops.
memory.scratch = _native._scratch_alloc
memory.add_patch_hook = PatchHook


class _FrameAdvance:
    def __init__(self, frames):
        if not isinstance(frames, int) or isinstance(frames, bool) or frames < 1:
            raise ValueError("frameadvance requires a positive integer frame count")
        self.frames = frames

    def __await__(self):
        frame = yield ("cemu.frameadvance", self.frames)
        return frame


def _context():
    if _current is None or _current not in _scripts:
        raise RuntimeError("Event registration is only available while a Cemu script is executing")
    return _scripts[_current]


def _register(callback, key):
    if not callable(callback):
        raise TypeError("Event callback must be callable")
    _context()[key].append(callback)
    return callback


def _on_frameadvance(callback):
    return _register(callback, "callbacks")


def _on_unload(callback):
    return _register(callback, "cleanup")


def _set_frameadvance(callback):
    _context()["callbacks"].clear()
    if callback is not None:
        _on_frameadvance(callback)


event.frameadvance = lambda frames=1: _FrameAdvance(frames)
event.on_frameadvance = _on_frameadvance
event.on_unload = _on_unload
event.on_stop = _on_unload
event.set_frameadvance_callback = _set_frameadvance
event.get_frame_count = _native.get_frame_count


def _set_state(port=0, state=None, **fields):
    values = dict(state or {})
    values.update(fields)
    unknown = set(values) - {"buttons", "left_x", "left_y", "right_x", "right_y"}
    if unknown:
        raise ValueError("Unknown controller fields: " + ", ".join(sorted(unknown)))
    current = controller.get_state(port)
    current.update(values)
    _native.set_controller_state(port, current["buttons"], current["left_x"],
                                 current["left_y"], current["right_x"], current["right_y"])


controller.get_state = _native.get_controller_state
# The device's own state, before any script override (an override makes get_state return it).
controller.get_physical_state = _native.get_physical_controller_state
# A Wii U Pro / Classic controller on WPAD channel 0-6 with the same button masks, or None.
controller.get_pro_state = _native.get_pro_controller_state
# block_pro(True) holds Pro / Classic controllers neutral for the game until block_pro(False) / stop.
controller.block_pro = _native.block_pro_controller
controller.set_state = _set_state
controller.clear_state = _native.clear_controller_state
controller.BUTTONS = {
    "A": 0x8000, "B": 0x4000, "X": 0x2000, "Y": 0x1000,
    "Left": 0x0800, "Right": 0x0400, "Up": 0x0200, "Down": 0x0100,
    "ZL": 0x0080, "ZR": 0x0040, "L": 0x0020, "R": 0x0010,
    "Plus": 0x0008, "Minus": 0x0004, "Home": 0x0002,
    "StickR": 0x00020000, "StickL": 0x00040000,
}


# Overlay drawing. Each script keeps a retained command list on a 1280x720 canvas
# that Cemu letterboxes into the main window; call overlay.clear() before redrawing.
# Method names and argument order follow the Dolphin fork's HUD recorder.
_KIND_LINE, _KIND_RECT, _KIND_RECT_FILLED, _KIND_CIRCLE, _KIND_CIRCLE_FILLED, \
    _KIND_TRIANGLE, _KIND_TRIANGLE_FILLED, _KIND_TEXT, _KIND_IMAGE = range(9)
_FLOAT_MAX = 3.4028234663852886e38  # commands are stored as 32-bit floats


def _point(value):
    try:
        x, y = value
    except (TypeError, ValueError):
        raise TypeError("Overlay points must be (x, y) pairs") from None
    return float(x), float(y)


def _draw(kind, values, color, thickness=1.0, text=None, target="overlay", image=None):
    global _overlay_dirty
    commands = _context()[target]
    if len(commands) >= _OVERLAY_LIMIT:
        raise RuntimeError("Overlay limit of 50,000 commands reached; call overlay.clear() before redrawing")
    if not isinstance(color, int) or isinstance(color, bool) or not 0 <= color <= 0xFFFFFFFF:
        raise ValueError("Overlay colors are 0xAARRGGBB integers")
    thickness = float(thickness)
    if not 0.0 < thickness <= 64.0:
        raise ValueError("Overlay thickness must be greater than 0 and at most 64")
    values = [float(value) for value in values]
    values += [0.0] * (6 - len(values))
    if not all(-_FLOAT_MAX <= value <= _FLOAT_MAX for value in values):
        raise ValueError("Overlay coordinates must be finite")
    if text is not None:
        text = str(text)
        if len(text.encode("utf-8")) > 1024:
            raise ValueError("Overlay text is limited to 1024 UTF-8 bytes per call")
    if image is None:
        commands.append((kind, *values, color, thickness, text))
    else:
        commands.append((kind, *values[:6], color, thickness, None, *values[6:], image))
    _overlay_dirty = True


def _overlay_clear():
    global _overlay_dirty
    script = _context()
    if script["overlay"]:
        script["overlay"].clear()
        _overlay_dirty = True


def _line(a, b, color=0xFFFFFFFF, thickness=1.0):
    _draw(_KIND_LINE, (*_point(a), *_point(b)), color, thickness)


def _rect(a, b, color=0xFFFFFFFF, rounding=0.0, thickness=1.0):
    _draw(_KIND_RECT, (*_point(a), *_point(b), rounding), color, thickness)


def _rect_filled(a, b, color=0xFFFFFFFF, rounding=0.0):
    _draw(_KIND_RECT_FILLED, (*_point(a), *_point(b), rounding), color)


def _circle(center, radius, color=0xFFFFFFFF, thickness=1.0):
    _draw(_KIND_CIRCLE, (*_point(center), radius), color, thickness)


def _circle_filled(center, radius, color=0xFFFFFFFF):
    _draw(_KIND_CIRCLE_FILLED, (*_point(center), radius), color)


def _triangle(a, b, c, color=0xFFFFFFFF, thickness=1.0):
    _draw(_KIND_TRIANGLE, (*_point(a), *_point(b), *_point(c)), color, thickness)


def _triangle_filled(a, b, c, color=0xFFFFFFFF):
    _draw(_KIND_TRIANGLE_FILLED, (*_point(a), *_point(b), *_point(c)), color)


def _text(pos, color, text, size=16.0, bold=False):
    """bold=True draws the text double-struck over a dark outline (readable over any background)."""
    size = float(size)
    if not 4.0 <= size <= 128.0:
        raise ValueError("Overlay text size must be from 4 to 128")
    _draw(_KIND_TEXT, (*_point(pos), size, 1.0 if bold else 0.0), color, 1.0, text)


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _load_image(width, height, rgba):
    """Copies width*height*4 bytes of straight-alpha RGBA (row 0 at the top) and returns the image's
    id. Load an image once and keep the id: it stays valid until free_image() or the script stops."""
    script = _context()
    if not _is_int(width) or not _is_int(height):
        raise TypeError("Overlay image sizes must be integers")
    if not 1 <= width <= 2048 or not 1 <= height <= 2048:
        raise ValueError("Overlay images must be from 1 to 2048 pixels on each side")
    image = _native._overlay_image_load(width, height, rgba)
    script["images"].add(image)
    return image


def _own_images(id):
    images = _context()["images"]
    if not _is_int(id):
        raise TypeError("Overlay image ids are the integers returned by load_image()")
    if id not in images:
        raise ValueError("Unknown overlay image (already freed, or loaded by another script)")
    return images


def _free_image(id):
    """Drawn commands that still name the image are left out from now on."""
    global _overlay_dirty
    images = _own_images(id)
    _native._overlay_image_free(id)
    images.discard(id)
    _overlay_dirty = True  # republish, so the last drawing does not keep the pixels alive


def _image(id, a, b, uv0=(0.0, 0.0), uv1=(1.0, 1.0), color=0xFFFFFFFF):
    """Draws the part uv0-uv1 of an image over the rectangle a-b; color is an ARGB tint."""
    _own_images(id)
    _draw(_KIND_IMAGE, (*_point(a), *_point(b), *_point(uv0), *_point(uv1)), color, image=id)


def _publish_overlay():
    global _overlay_dirty
    if not _overlay_dirty:
        return
    _overlay_dirty = False
    commands = []
    for script in _scripts.values():
        commands.extend(script["overlay"])
        commands.extend(script["immediate"])
    _native._overlay_publish(commands[:_OVERLAY_LIMIT])


overlay.WIDTH = 1280.0
overlay.HEIGHT = 720.0
overlay.clear = _overlay_clear
overlay.line = _line
overlay.rect = _rect
overlay.rect_filled = _rect_filled
overlay.circle = _circle
overlay.circle_filled = _circle_filled
overlay.triangle = _triangle
overlay.triangle_filled = _triangle_filled
overlay.text = _text
# Images: load_image(width, height, rgba) -> id, free_image(id), and image(id, a, b, uv0, uv1, color).
overlay.load_image = _load_image
overlay.free_image = _free_image
overlay.image = _image
overlay.command_count = lambda: len(_context()["overlay"])


# World meshes drawn over the game with the game camera (see MeshProjector). Groups
# 0-15 hold triangles or lines; upload them when they change, then call
# mesh_camera() every frame. positions: array('f') of x,y,z; colors: array('I') ARGB,
# one per triangle/line (or per vertex, or a single colour).
def _mesh(group, positions, colors, lines=False, on_top=False, thickness=0.0, opacity=-1.0, max_distance=0.0):
    """thickness/opacity/max_distance override the camera's line_thickness, fill/line opacity and
    max_distance (draw distance in front of the camera) for this group (0 / negative = use the camera's)."""
    _context()
    _native.mesh_set(int(group), positions, colors, bool(lines), bool(on_top), float(thickness), float(opacity),
                     float(max_distance))


def _mesh_set_distance(group, max_distance=0.0):
    """Change a group's draw distance without re-uploading its geometry (0 = the camera's)."""
    _context()
    _native.mesh_set_distance(int(group), float(max_distance))


def _mesh_camera(view, proj, *, flip_y=False, fill_opacity=1.0, line_opacity=1.0,
                 max_distance=0.0, line_thickness=1.0, max_triangles=20000, enabled=True, background=0,
                 occlude=False, occluder_distance=0.0):
    """background: 0xAARRGGBB painted over the game image under the mesh (e.g. for a free camera).
    occlude: hide every primitive that is behind the triangles given to mesh_occluder().
    occluder_distance: only occluder triangles within this distance in front of the camera are used
    (0 = up to the farthest group's draw distance)."""
    _context()
    _native.mesh_camera(tuple(view), tuple(proj), bool(flip_y), float(fill_opacity), float(line_opacity),
                        float(max_distance), float(line_thickness), int(max_triangles), bool(enabled),
                        int(background) & 0xFFFFFFFF, bool(occlude), float(occluder_distance))


def _mesh_occluder(positions):
    """Triangles (array('f') x,y,z) that hide what is behind them while mesh_camera(occlude=True);
    never drawn themselves. An empty array removes them."""
    _context()
    _native.mesh_occluder(positions)


overlay.mesh = _mesh
overlay.mesh_set_distance = _mesh_set_distance if hasattr(_native, "mesh_set_distance") else None
overlay.mesh_camera = _mesh_camera
overlay.mesh_occluder = _mesh_occluder
overlay.clear_mesh = _native.mesh_clear
if hasattr(_native, "mesh_stats"):
    overlay.mesh_stats = _native.mesh_stats
# overlay.mouse() -> (x, y, inside, left_down, right_down): the pointer over the main window in
# overlay coordinates (1280x720 over the game image), as of the last rendered frame.
overlay.mouse = _native._overlay_mouse
# overlay.capture_mouse(True): main-window clicks are for this script (e.g. selecting things in the
# overlay) instead of GamePad touches; released with capture_mouse(False) or when the script stops.
overlay.capture_mouse = _native._overlay_capture_mouse


# ---- cemu.gui: the Dolphin fork's retained widgets and freeform canvas ----
# gui.window() opens a native Cemu window holding form widgets and, optionally, a
# canvas that scripts redraw and commit(). QSS style= arguments are accepted for
# source compatibility but ignored; text_color/bg_color are honoured.
_W_BUTTON, _W_SLIDER, _W_TEXT, _W_CHECKBOX, _W_INPUT = 1, 2, 3, 4, 5
_P_LINE, _P_RECT, _P_RECT_FILLED, _P_CIRCLE, _P_CIRCLE_FILLED, _P_TRIANGLE, \
    _P_TRIANGLE_FILLED, _P_TEXT = range(8)
_CANVAS_LIMIT = 100000
_NO_HARDWARE = ("Hardware canvases are not available in Cemu. Draw with the 2D canvas, "
                "or project world positions with ww.camera and draw on cemu.overlay.")


class _Widget:
    __slots__ = ("_id",)

    def __init__(self, widget_id):
        self._id = widget_id

    @property
    def visible(self):
        return _native.gui_get(self._id, "visible")

    @visible.setter
    def visible(self, value):
        _native.gui_set(self._id, "visible", bool(value))


class Button(_Widget):
    __slots__ = ()

    @property
    def clicked(self):
        """True once per click; reading consumes it."""
        return _native.gui_take_clicked(self._id)


class SliderFloat(_Widget):
    __slots__ = ()

    @property
    def value(self):
        return _native.gui_get(self._id, "value")

    @value.setter
    def value(self, value):
        _native.gui_set(self._id, "value", float(value))

    def set_range(self, minimum, maximum):
        _native.gui_set_range(self._id, float(minimum), float(maximum))


class Text(_Widget):
    __slots__ = ()

    def set(self, text):
        _native.gui_set(self._id, "text", str(text))

    @property
    def text(self):
        return _native.gui_get(self._id, "text")


class Checkbox(_Widget):
    __slots__ = ()

    @property
    def checked(self):
        return _native.gui_get(self._id, "checked")

    @checked.setter
    def checked(self, value):
        _native.gui_set(self._id, "checked", bool(value))


class InputText(_Widget):
    __slots__ = ()

    @property
    def value(self):
        return _native.gui_get(self._id, "text")

    @value.setter
    def value(self, text):
        _native.gui_set(self._id, "text", str(text))


def _color(value):
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 0xFFFFFFFF:
        raise ValueError("Colors are 0xAARRGGBB integers")
    return value


def _xy(point):
    try:
        x, y = point
        x, y = float(x), float(y)
    except (TypeError, ValueError):
        raise TypeError("Canvas points must be (x, y) pairs of numbers") from None
    if not (_math.isfinite(x) and _math.isfinite(y)):
        raise ValueError("Canvas coordinates must be finite")
    return x, y


class Canvas:
    """Freeform drawing surface. Draw, then commit() to replace what is shown.
    Pending primitives stay until clear(), so the usual pattern is clear/draw/commit.
    Coordinates are canvas pixels with a top-left origin; text is placed at its
    baseline, as in the Dolphin fork's Qt canvas."""

    def __init__(self, window_id):
        self._window = window_id
        self._prims = []

    @property
    def width(self):
        return _native.gui_canvas_size(self._window)[0]

    @property
    def height(self):
        return _native.gui_canvas_size(self._window)[1]

    def _add(self, kind, points, color, radius=0.0, thickness=1.0, rounding=0.0,
             text=None, size=13.0, font=None, bold=False):
        if len(self._prims) >= _CANVAS_LIMIT:
            raise RuntimeError("Canvas limit of 100,000 primitives reached; call clear() before redrawing")
        values = [coordinate for point in points for coordinate in _xy(point)]
        values += [0.0] * (6 - len(values))
        self._prims.append((kind, *values, float(radius), float(thickness), float(rounding),
                            _color(color), text, float(size), font, bool(bold)))

    def clear(self):
        self._prims.clear()

    def commit(self):
        _native.gui_canvas_commit(self._window, self._prims)

    def line(self, a, b, color, thickness=1):
        self._add(_P_LINE, (a, b), color, thickness=thickness)

    def rect(self, a, b, color, rounding=0, thickness=1):
        self._add(_P_RECT, (a, b), color, thickness=thickness, rounding=rounding)

    def rect_filled(self, a, b, color, rounding=0):
        self._add(_P_RECT_FILLED, (a, b), color, rounding=rounding)

    def circle(self, center, radius, color, thickness=1):
        self._add(_P_CIRCLE, (center,), color, radius=radius, thickness=thickness)

    def circle_filled(self, center, radius, color):
        self._add(_P_CIRCLE_FILLED, (center,), color, radius=radius)

    def triangle(self, a, b, c, color, thickness=1):
        self._add(_P_TRIANGLE, (a, b, c), color, thickness=thickness)

    def triangle_filled(self, a, b, c, color):
        self._add(_P_TRIANGLE_FILLED, (a, b, c), color)

    def depth_triangle_filled(self, a, b, c, depths, color):
        """Drawn without depth testing: later primitives cover earlier ones."""
        self.triangle_filled(a, b, c, color)

    def depth_triangle_wire(self, a, b, c, depths, color, thickness=1):
        self.triangle(a, b, c, color, thickness)

    def text(self, pos, color, text, *, size=13.0, font=None, bold=False):
        text = str(text).replace("\0", r"\0")
        size = float(size)
        if not 1.0 <= size <= 256.0:
            raise ValueError("Canvas text size must be from 1 to 256")
        self._add(_P_TEXT, (pos,), color, text=text, size=size,
                  font=None if font is None else str(font), bold=bold)

    def image(self, *args, **kwargs):
        raise NotImplementedError("Canvas images are not supported in Cemu yet")

    def mouse_pos(self):
        x, y, inside = _native.gui_canvas_input(self._window)[:3]
        return x, y, inside

    def take_click(self):
        return _native.gui_canvas_take_click(self._window, False)

    def take_right_click(self):
        return _native.gui_canvas_take_click(self._window, True)

    def left_down(self):
        return _native.gui_canvas_input(self._window)[3]

    def right_down(self):
        return _native.gui_canvas_input(self._window)[4]

    def key_mask(self):
        return _native.gui_canvas_input(self._window)[5]

    def take_wheel(self):
        return _native.gui_canvas_take_wheel(self._window)

    def begin_edit(self, x, y, width, height, text=""):
        """Open a native text box over the canvas at (x, y, width, height) for inline cell editing.

        Enter (or clicking elsewhere) commits, Escape cancels; collect the outcome with
        take_edit(). Returns the edit's sequence number."""
        return _native.gui_canvas_edit(self._window, float(x), float(y), float(width), float(height), str(text))

    def cancel_edit(self):
        return _native.gui_canvas_edit_cancel(self._window)

    def take_edit(self):
        """None while nothing finished, else (seq, committed, text)."""
        return _native.gui_canvas_take_edit(self._window)

    def take_capture_toggle(self):
        return False

    def hardware_mesh(self, *args, **kwargs):
        raise NotImplementedError(_NO_HARDWARE)

    hardware_state = hardware_hud = hardware_overlay = hud = hardware_mesh


class Window:
    """Native Cemu window for a script: form widgets plus an optional canvas above them."""

    def __init__(self, window_id, title):
        self._id = window_id
        self.title = title
        self._canvas = None

    def _add(self, kind, label, text_color, bg_color, group, minimum=0.0, maximum=1.0,
             checked=False, text=""):
        return _native.gui_add(self._id, kind, str(label), text_color, bg_color, str(group or ""),
                               float(minimum), float(maximum), bool(checked), str(text))

    def canvas(self, width, height):
        if self._canvas is None:
            _native.gui_enable_canvas(self._id, int(width), int(height))
            self._canvas = Canvas(self._id)
        return self._canvas

    def enable_hardware_canvas(self):
        raise NotImplementedError(_NO_HARDWARE)

    def button(self, label, *, style=None, text_color=None, bg_color=None, group=None):
        return Button(self._add(_W_BUTTON, label, text_color, bg_color, group))

    def slider_float(self, label, min=0.0, max=1.0, *, style=None, text_color=None, bg_color=None,
                     group=None):
        return SliderFloat(self._add(_W_SLIDER, label, text_color, bg_color, group, min, max))

    def text(self, text="", *, style=None, text_color=None, bg_color=None, group=None):
        return Text(self._add(_W_TEXT, "", text_color, bg_color, group, text=text))

    def checkbox(self, label, checked=False, *, style=None, text_color=None, bg_color=None, group=None):
        return Checkbox(self._add(_W_CHECKBOX, label, text_color, bg_color, group, checked=checked))

    def input_text(self, label, initial="", *, style=None, text_color=None, bg_color=None, group=None):
        return InputText(self._add(_W_INPUT, label, text_color, bg_color, group, text=initial))


Overlay = Window


def _window(title, *, style=None, bg_color=None, text_color=None):
    title = str(title)
    return Window(_native.gui_window(title, bg_color, text_color), title)


def _overlay_window(title, *, bg_color=None, text_color=None):
    """Dolphin draws these inside the game view; Cemu opens a native window instead."""
    return _window(title, bg_color=bg_color, text_color=text_color)


def _canvas(title, width, height, *, embedded=False, overlay=False):
    return _window(title).canvas(width, height)


# Immediate-mode drawing on the game view, like Dolphin's gui.draw_*: these use the
# 1280x720 overlay canvas and only last until the script's next frame.
def _immediate(kind, values, color, thickness=1.0, text=None):
    _draw(kind, values, color, thickness, text, target="immediate")


def _draw_line(a, b, color, thickness=1):
    _immediate(_KIND_LINE, (*_point(a), *_point(b)), color, thickness)


def _draw_rect(a, b, color, rounding=0, thickness=1):
    _immediate(_KIND_RECT, (*_point(a), *_point(b), rounding), color, thickness)


def _draw_rect_filled(a, b, color, rounding=0):
    _immediate(_KIND_RECT_FILLED, (*_point(a), *_point(b), rounding), color)


def _draw_triangle(a, b, c, color, thickness=1):
    _immediate(_KIND_TRIANGLE, (*_point(a), *_point(b), *_point(c)), color, thickness)


def _draw_triangle_filled(a, b, c, color):
    _immediate(_KIND_TRIANGLE_FILLED, (*_point(a), *_point(b), *_point(c)), color)


def _draw_quad(a, b, c, d, color, thickness=1):
    _draw_polyline((a, b, c, d), color, True, thickness)


def _draw_quad_filled(a, b, c, d, color):
    _draw_triangle_filled(a, b, c, color)
    _draw_triangle_filled(a, c, d, color)


def _draw_circle(center, radius, color, num_segments=None, thickness=1):
    _immediate(_KIND_CIRCLE, (*_point(center), radius), color, thickness)


def _draw_circle_filled(center, radius, color, num_segments=None):
    _immediate(_KIND_CIRCLE_FILLED, (*_point(center), radius), color)


def _draw_text(pos, color, text):
    _immediate(_KIND_TEXT, (*_point(pos), 14.0), color, 1.0, str(text))


def _draw_polyline(points, color, closed=False, thickness=1):
    points = list(points)
    pairs = list(zip(points, points[1:]))
    if closed and len(points) > 2:
        pairs.append((points[-1], points[0]))
    for a, b in pairs:
        _draw_line(a, b, color, thickness)


def _draw_convex_poly_filled(points, color):
    points = list(points)
    for index in range(1, len(points) - 1):
        _draw_triangle_filled(points[0], points[index], points[index + 1], color)


def _add_osd_message(message, duration_ms=2000, color_argb=0xFFFFFF30):
    _native.gui_osd(str(message), int(duration_ms), _color(color_argb))


gui.Window, gui.Overlay, gui.Canvas = Window, Overlay, Canvas
gui.Button, gui.SliderFloat, gui.Text, gui.Checkbox, gui.InputText = \
    Button, SliderFloat, Text, Checkbox, InputText
gui.window = _window
gui.overlay = _overlay_window
gui.canvas = _canvas
gui.draw_line, gui.draw_rect, gui.draw_rect_filled = _draw_line, _draw_rect, _draw_rect_filled
gui.draw_triangle, gui.draw_triangle_filled = _draw_triangle, _draw_triangle_filled
gui.draw_quad, gui.draw_quad_filled = _draw_quad, _draw_quad_filled
gui.draw_circle, gui.draw_circle_filled = _draw_circle, _draw_circle_filled
gui.draw_text, gui.draw_polyline = _draw_text, _draw_polyline
gui.draw_convex_poly_filled = _draw_convex_poly_filled
gui.get_display_size = lambda: (1280.0, 720.0)
gui.add_osd_message = _add_osd_message
gui.clear_osd_messages = _native.gui_osd_clear
gui.set_clipboard = lambda text: _native.gui_clipboard(str(text))


def _run(script, function, *args, cleanup=False):
    global _current
    previous = _current
    _current = script["id"]
    try:
        _native._begin_execution(script["id"], cleanup)
        return True, function(*args)
    except _native.Cancelled:
        script["cancelled"] = True
        return False, None
    except BaseException:
        detail = _traceback.format_exc()
        script["error"] = detail
        _native._set_status(script["id"], "error", detail)
        _native._log(detail)
        return False, None
    finally:
        _native._end_execution()
        _current = previous


def _resume(script, coroutine, first=False):
    def advance():
        try:
            return False, coroutine.send(None if first else _frame)
        except StopIteration:
            return True, None

    ok, result = _run(script, advance)
    if not ok:
        # Closing releases finally blocks, including files opened by the script.
        _run(script, coroutine.close, cleanup=True)
        return
    done, wait = result
    if done:
        return
    if (not isinstance(wait, tuple) or len(wait) != 2 or
            wait[0] != "cemu.frameadvance" or not isinstance(wait[1], int) or wait[1] < 1):
        script["error"] = "Scripts may await only cemu.event.frameadvance()"
        _native._set_status(script["id"], "error", script["error"])
        _run(script, coroutine.close, cleanup=True)
        return
    script["tasks"].append((_frame + wait[1], coroutine))


_module_mtimes = {}


def _folder_modules(directory):
    """(name, file) of every cached module whose file lives under `directory`."""
    root = _os.path.join(directory, "")
    for name, module in list(_sys.modules.items()):
        filename = getattr(module, "__file__", None)
        if filename and _os.path.abspath(filename).startswith(root):
            yield name, _os.path.abspath(filename)


def _mtime(filename):
    try:
        return _os.stat(filename).st_mtime_ns
    except OSError:
        return None


def _remember_module_mtimes(directory):
    for _name, filename in _folder_modules(directory):
        _module_mtimes.setdefault(filename, _mtime(filename))


def _purge_stale_modules(directory):
    """Scripts share one interpreter, so helper modules imported from a script folder stay
    cached across script restarts. When any of them changed on disk, drop every cached module
    from that folder (whole packages, so `from pkg import mod` cannot return the old submodule)
    and let the starting script import fresh copies. Running scripts keep the modules they hold."""
    members = list(_folder_modules(directory))
    if not any(filename in _module_mtimes and _mtime(filename) != _module_mtimes[filename]
               for _name, filename in members):
        return
    for name, filename in members:
        _sys.modules.pop(name, None)
        _module_mtimes.pop(filename, None)


def _load(script_id, path):
    path = _os.path.abspath(path)
    script = {"id": script_id, "path": path, "callbacks": [], "cleanup": [],
              "tasks": [], "error": "", "cancelled": False, "born": _frame,
              "overlay": [], "immediate": [], "images": set()}
    _scripts[script_id] = script

    def execute():
        directory = _os.path.dirname(path)
        if directory not in _sys.path:
            _sys.path.insert(0, directory)
        _purge_stale_modules(directory)
        namespace = {"__name__": "__main__", "__file__": path,
                     "__package__": None, "__builtins__": __builtins__}
        script["globals"] = namespace
        with open(path, "rb") as source_file:
            source = source_file.read()
        code = compile(source, path, "exec", flags=_ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
        return eval(code, namespace, namespace)

    ok, result = _run(script, execute)
    _remember_module_mtimes(_os.path.dirname(path))
    if ok and _inspect.iscoroutine(result):
        _resume(script, result, first=True)
    if script["cancelled"]:
        _stop(script_id)
    elif script["error"]:
        _stop(script_id, "error")
    elif not script["callbacks"] and not script["tasks"]:
        _stop(script_id, "finished")
    else:
        _native._set_status(script_id, "running", "")
    _publish_overlay()


def _stop(script_id, state="stopped"):
    global _overlay_dirty
    script = _scripts.get(script_id)
    if script is None:
        return
    # Swap first: callbacks may register events while closing, but never run again.
    tasks, script["tasks"] = script["tasks"], []
    for _, coroutine in tasks:
        _run(script, coroutine.close, cleanup=True)
    cleanup, script["cleanup"] = script["cleanup"], []
    for callback in cleanup:
        _run(script, callback, cleanup=True)
    _native._clear_script_controller(script_id)
    _native._gui_remove_owner(script_id)
    _native._mesh_remove_owner(script_id)
    _native._overlay_images_remove_owner(script_id)
    _native._hook_remove_owner(script_id)
    _native._call_remove_owner(script_id)
    _scripts.pop(script_id, None)
    if script["overlay"] or script["immediate"]:
        _overlay_dirty = True
    _native._set_status(script_id, "error" if script["error"] else state, script["error"])


def _stop_all():
    for script_id in tuple(_scripts):
        _stop(script_id)
    _publish_overlay()


def _tick(frame):
    global _frame, _overlay_dirty
    _frame = frame
    for script in tuple(_scripts.values()):
        if script["born"] == frame:
            continue
        if script["immediate"]:
            # gui.draw_* output lasts one frame, as in Dolphin.
            script["immediate"].clear()
            _overlay_dirty = True
        tasks, script["tasks"] = script["tasks"], []
        for index, (target_frame, coroutine) in enumerate(tasks):
            if target_frame <= frame:
                _resume(script, coroutine)
            else:
                script["tasks"].append((target_frame, coroutine))
            if script["error"] or script["cancelled"]:
                # Preserve unvisited coroutines so _stop can close all of them.
                script["tasks"].extend(tasks[index + 1:])
                break
        if not script["error"] and not script["cancelled"]:
            for callback in tuple(script["callbacks"]):
                ok, result = _run(script, callback)
                if ok and _inspect.iscoroutine(result):
                    _resume(script, result, first=True)
                if script["error"] or script["cancelled"]:
                    break
        if script["cancelled"]:
            _stop(script["id"])
        elif script["error"]:
            _stop(script["id"], "error")
        elif not script["tasks"] and not script["callbacks"]:
            _stop(script["id"], "finished")
    _publish_overlay()


def _set_frame(frame):
    global _frame
    _frame = frame
