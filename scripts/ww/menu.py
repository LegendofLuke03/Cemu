"""Controller-driven overlay menu: expandable folders of live values that can be edited in place,
drawn in the style of Wind Waker's menus, compacted: navy panels with a slim double gold frame, the
title on a gold name plate inside the top edge, tight side margins, a bobbing gold cursor and coloured
button prompts.

Input: the GamePad (Cemu's controller.get_physical_state, the device before any script override)
merged with any Wii U Pro / Classic controller (controller.get_pro_state). By default the game keeps
receiving the pad while the menu is open; Menu.block_game holds the GamePad (set_state) and Pro /
Classic controllers (block_pro) neutral instead.

Nodes
  Folder(label, children)     children: a list, or a callable returning one (re-run every `ttl` frames
                              while the folder is open)
  Text(label, get)            read-only row; get() returns the value text
  Field(label, address, kind) a typed big-endian memory value (u8/s8/u16/s16/u32/s32/f32); address may be
                              a callable, re-resolved every frame (None = unavailable)
  Bit(label, address, mask)   one flag bit, A toggles it (read-modify-write)
  BitField(label, address, shift, width)   an n-bit field inside a u8/u16/u32 word
  Value(label, get, set)      a Python-side value (int/float/text/enum)
  Toggle(label, get, set)     a bool, A flips it
  Action(label, fn)           A runs fn(); its return text is shown as a message

Controls (menu open)
  D-pad Up/Down               move            ZL / ZR        page up / down
  (the control sticks never move the menu; they stay with the game)
  A                           open folder, edit value, toggle, run action
  B                           close folder / back (closes the menu at the top level)
  Right / Left                expand / collapse a folder
  Y                           lock (re-write every frame) / unlock the value under the cursor
  X                           copy the row's address to the clipboard
  R                           watch / unwatch the row (a folder watches all its rows): watched rows stay
                              on screen in the Watches panel, also while the menu is closed
Editing
  Up/Down                     change the value by the step (enum: next/previous named value)
  Left / Right                smaller / larger step (enum: raw value -/+ 1; text: move the cursor)
  A confirm   B cancel   Y confirm and lock
Moving a panel (Menu.start_move: the menu, the Watches panel, or anything registered in Menu.movers)
  D-pad                       move it (hold Y: faster)
  A done   B cancel (back to where it was)
"""
import json
import math
import struct

from cemu import controller, event, overlay
from . import draw, memory

BUTTONS = controller.BUTTONS
UP, DOWN, LEFT, RIGHT = "Up", "Down", "Left", "Right"
AXES = ("left_x", "left_y", "right_x", "right_y")
PRO_CHANNELS = 4

# Wind Waker palette (0xAARRGGBB): navy panels, gold trim, cream text, the GameCube button colours.
C_PANEL, C_PANEL_BAND = 0xE80E2242, 0x382F5F94
C_GOLD, C_GOLD_SOFT, C_GOLD_DIM = 0xFFE2BC4E, 0x99F3E3A6, 0x66D4AF4A
C_PLATE, C_PLATE_EDGE = 0xF0563A12, 0xFFF2CF63
C_TITLE, C_SECTION, C_CRUMB = 0xFFFFF4D6, 0xFFFFD45A, 0xFF9CC3EE
C_TEXT, C_DIM, C_FOLDER = 0xFFF7EED6, 0xFF7F9BC4, 0xFFFFF4D6
C_EDIT_VAL, C_RO_VAL, C_LOCK = 0xFFFFFFFF, 0xFFA9C4E6, 0xFFFFB040
C_ON, C_OFF = 0xFF8CEB7A, 0xFF7F9BC4
C_CURSOR_FILL, C_CURSOR_EDGE, C_EDITING = 0x0058B4F0, 0xFFFFD45A, 0xFFFF8040
C_ERR, C_OK = 0xFFFF6B5A, 0xFF8CEB7A
C_BOX, C_BOX_EDGE = 0xD8000000, 0x66FFFFFF
BUTTON_COLORS = {"A": 0xFF2DB34A, "B": 0xFFE0453A, "X": 0xFFB8C2CC, "Y": 0xFFB8C2CC,
                 "ZL": 0xFF8B6BD8, "ZR": 0xFF8B6BD8, "L": 0xFFB8C2CC, "R": 0xFFB8C2CC,
                 "+": 0xFFB8C2CC, "-": 0xFFB8C2CC, "Pad": 0xFFB8C2CC}

KINDS = {"u8": (1, 0, 0xFF), "s8": (1, -0x80, 0x7F), "u16": (2, 0, 0xFFFF), "s16": (2, -0x8000, 0x7FFF),
         "u32": (4, 0, 0xFFFFFFFF), "s32": (4, -0x80000000, 0x7FFFFFFF), "f32": (4, None, None)}
TEXT_CHARS = list("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_") + [""]


def _s(value):
    return value() if callable(value) else value


def _resolve(address):
    try:
        address = _s(address)
    except (RuntimeError, ValueError):
        return None
    return address if address and memory.is_valid_address(address, 1) else None


# ---------------------------------------------------------------------------------------- nodes
class Node:
    lockable = False

    def __init__(self, label, key=None, note=""):
        self._label = label
        self.key = key if key is not None else (label if isinstance(label, str) else id(self))
        self.note = note

    @property
    def label(self):
        return str(_s(self._label))

    def value_text(self):
        return ""

    def editable(self):
        return False

    def activate(self, menu):
        if self.note:
            menu.toast(self.note, C_DIM)

    def address(self):
        return None


class Folder(Node):
    def __init__(self, label, children, key=None, ttl=15, summary=None, note=""):
        super().__init__(label, key, note)
        self.children = children
        self.ttl = ttl
        self.summary = summary

    def value_text(self):
        return str(self.summary()) if self.summary else ""


class Text(Node):
    def __init__(self, label, get="", key=None, note=""):
        super().__init__(label, key, note)
        self.get = get

    def value_text(self):
        return str(_s(self.get))


class Field(Node):
    """A typed memory value. options: {value: name} makes it an enum; fmt(value) adds a suffix."""
    lockable = True

    def __init__(self, label, address, kind, options=None, hex=False, readonly=False, fmt=None, key=None,
                 note="", lo=None, hi=None):
        super().__init__(label, key, note)
        if kind not in KINDS:
            raise ValueError(f"Unsupported field kind {kind}")
        self._address, self.kind, self.options = address, kind, options
        self.hex, self.readonly, self.fmt = hex, readonly, fmt
        size, type_lo, type_hi = KINDS[kind]
        self.size = size
        self.lo = type_lo if lo is None else lo
        self.hi = type_hi if hi is None else hi

    def address(self):
        return _resolve(self._address)

    def read(self):
        address = self.address()
        if address is None or not memory.is_valid_address(address, self.size):
            return None
        return getattr(memory, "read_" + self.kind)(address)

    def write(self, value):
        address = self.address()
        if address is None:
            raise RuntimeError("unavailable")
        if self.kind == "f32":
            value = float(value)
            if not math.isfinite(value):
                raise ValueError("value must be finite")
        else:
            value = max(self.lo, min(self.hi, int(value)))
        getattr(memory, "write_" + self.kind)(address, value)

    def format(self, value):
        if value is None:
            return "n/a"
        if self.kind == "f32":
            text = f"{value:.3f}" if abs(value) < 1e7 else f"{value:.4g}"
        elif self.options is not None:
            text = f"{self.options.get(value, '?')}  [{value:02X}]"
        elif self.hex:
            text = f"0x{value & ((1 << 8 * self.size) - 1):0{2 * self.size}X}"
        else:
            text = str(value)
        if self.fmt is not None:
            try:
                text += "  " + self.fmt(value)
            except (ArithmeticError, ValueError, TypeError, RuntimeError):
                pass
        return text

    def value_text(self):
        return self.format(self.read())

    def editable(self):
        return not self.readonly

    def edit_spec(self):
        value = self.read()
        if value is None:
            return None
        if self.kind == "f32":
            return dict(kind="float", value=value)
        if self.options is not None:
            return dict(kind="enum", value=value, lo=self.lo, hi=self.hi, options=sorted(self.options))
        return dict(kind="int", value=value, lo=self.lo, hi=self.hi, hex=self.hex)

    def commit(self, value):
        self.write(value)

    def activate(self, menu):
        if self.readonly:
            menu.toast(self.note or "Read-only", C_DIM)
        else:
            menu.begin_edit(self)


class BitField(Field):
    """width bits at shift inside a u8/u16/u32 word; writes are read-modify-write."""

    def __init__(self, label, address, shift, width, kind="u32", options=None, readonly=False, key=None, note=""):
        super().__init__(label, address, kind, options=options, readonly=readonly, key=key, note=note,
                         lo=0, hi=(1 << width) - 1)
        self.shift, self.width = shift, width

    def read(self):
        word = super().read()
        return None if word is None else (word >> self.shift) & ((1 << self.width) - 1)

    def write(self, value):
        address = self.address()
        if address is None:
            raise RuntimeError("unavailable")
        mask = ((1 << self.width) - 1) << self.shift
        word = getattr(memory, "read_" + self.kind)(address)
        word = (word & ~mask) | ((int(value) << self.shift) & mask)
        getattr(memory, "write_" + self.kind)(address, word)

    def format(self, value):
        if value is None:
            return "n/a"
        if self.options is not None:
            return f"{self.options.get(value, '?')}  [{value}]"
        return str(value)


class Bit(Field):
    """One flag bit; A toggles it."""

    def __init__(self, label, address, mask, kind="u8", readonly=False, key=None, note="", on="ON", off="off"):
        super().__init__(label, address, kind, readonly=readonly, key=key, note=note, lo=0, hi=1)
        self.mask, self.on, self.off = mask, on, off

    def read(self):
        word = super().read()
        return None if word is None else int(bool(word & self.mask))

    def write(self, value):
        address = self.address()
        if address is None:
            raise RuntimeError("unavailable")
        word = getattr(memory, "read_" + self.kind)(address)
        word = (word | self.mask) if value else (word & ~self.mask)
        getattr(memory, "write_" + self.kind)(address, word)

    def format(self, value):
        return "n/a" if value is None else (self.on if value else self.off)

    def activate(self, menu):
        if self.readonly:
            menu.toast(self.note or "Read-only", C_DIM)
            return
        value = self.read()
        if value is None:
            menu.toast("Unavailable", C_ERR)
            return
        self.write(0 if value else 1)


class Value(Node):
    """A Python-side value: kind int / float / enum / text."""
    lockable = True

    def __init__(self, label, get, set=None, kind="int", lo=-2 ** 31, hi=2 ** 31 - 1, options=None, length=7,
                 fmt=None, key=None, note="", hex=False):
        super().__init__(label, key, note)
        self.get, self.set, self.kind, self.hex = get, set, kind, hex
        self.lo, self.hi, self.options, self.length, self.fmt = lo, hi, options, length, fmt

    def read(self):
        return self.get()

    def write(self, value):
        self.set(value)

    def value_text(self):
        value = self.get()
        if value is None:
            return "n/a"
        if self.fmt:
            return self.fmt(value)
        if self.kind == "enum" and self.options:
            return f"{self.options.get(value, '?')}"
        if self.kind == "float":
            return f"{value:.3f}"
        if self.hex:
            return f"0x{value:04X}"
        return str(value)

    def editable(self):
        return self.set is not None

    def edit_spec(self):
        value = self.get()
        if value is None:
            return None
        spec = dict(kind=self.kind, value=value, lo=self.lo, hi=self.hi, hex=self.hex, length=self.length)
        if self.kind == "enum":
            spec["options"] = sorted(self.options)
        return spec

    def commit(self, value):
        self.set(value)

    def activate(self, menu):
        if self.set is None:
            menu.toast(self.note or "Read-only", C_DIM)
        else:
            menu.begin_edit(self)


class Toggle(Node):
    def __init__(self, label, get, set, key=None, note=""):
        super().__init__(label, key, note)
        self.get, self.set = get, set

    def value_text(self):
        return "ON" if self.get() else "off"

    def activate(self, menu):
        self.set(not self.get())


class Action(Node):
    def __init__(self, label, fn, key=None, note=""):
        super().__init__(label, key, note)
        self.fn = fn

    def value_text(self):
        return "[A]"

    def activate(self, menu):
        result = self.fn()
        menu.toast(str(result) if result else f"{self.label}: done", C_OK)


# ---------------------------------------------------------------------------------------- input
def read_pad():
    """The GamePad merged with every connected Pro / Classic controller: buttons OR'ed, each stick
    axis from whichever controller pushes it furthest. Physical state, before script overrides."""
    states = []
    get = getattr(controller, "get_physical_state", None) or controller.get_state
    try:
        states.append(get(0))
    except (RuntimeError, ValueError):
        pass
    pro = getattr(controller, "get_pro_state", None)
    if pro is not None:
        for channel in range(PRO_CHANNELS):
            try:
                state = pro(channel)
            except (RuntimeError, ValueError):
                state = None
            if state:
                states.append(state)
    merged = dict(buttons=0, left_x=0.0, left_y=0.0, right_x=0.0, right_y=0.0, sources=len(states))
    for state in states:
        merged["buttons"] |= int(state.get("buttons", 0))
        for axis in AXES:
            value = float(state.get(axis, 0.0))
            if abs(value) > abs(merged[axis]):
                merged[axis] = value
    return merged


class Pad:
    """Edge/repeat detection on the merged pad's buttons. The sticks never drive the menu: they stay
    with the game (and the free camera) while the menu is open."""
    DELAY, RATE = 9, 3

    def __init__(self):
        self.physical = hasattr(controller, "get_physical_state")
        self.pro = hasattr(controller, "get_pro_state")
        self.held = 0
        self.pressed = 0
        self.age = {}

    def read(self, state=None):
        state = read_pad() if state is None else state
        buttons = int(state.get("buttons", 0))
        self.pressed = buttons & ~self.held
        self.held = buttons
        for name, mask in BUTTONS.items():
            self.age[name] = self.age.get(name, 0) + 1 if buttons & mask else 0

    def down(self, name):
        return bool(self.held & BUTTONS[name])

    def hit(self, name, repeat=False):
        """Pressed this frame, or (repeat) held long enough to auto-repeat."""
        if self.pressed & BUTTONS[name]:
            return True
        age = self.age.get(name, 0)
        return repeat and age > self.DELAY and (age - self.DELAY) % self.RATE == 0

    def combo(self, names):
        return all(self.down(n) for n in names) and any(self.pressed & BUTTONS[n] for n in names)


# ---------------------------------------------------------------------------------------- editor
class Editor:
    def __init__(self, node, spec):
        self.node, self.kind = node, spec["kind"]
        self.value = spec["value"]
        self.lo, self.hi = spec.get("lo"), spec.get("hi")
        self.hex = spec.get("hex", False)
        self.options = spec.get("options") or []
        if self.kind == "float":
            self.digit = 0 if abs(self.value) >= 1 else -1
        elif self.kind == "int":
            self.digit = 0
        elif self.kind == "text":
            self.buffer = list(str(self.value))[:spec.get("length", 7)]
            self.length = spec.get("length", 7)
            self.digit = 0

    def max_digit(self):
        if self.kind == "float":
            return 5
        span = max(abs(self.lo), abs(self.hi))
        return max(0, (len(f"{span:X}") if self.hex else len(str(span))) - 1)

    def step(self):
        if self.kind == "float":
            return 10.0 ** self.digit
        return (16 if self.hex else 10) ** self.digit

    def step_text(self):
        if self.kind == "float":
            return f"step {self.step():g}  (Left / Right: smaller / larger)"
        if self.kind == "int":
            return f"step {('0x%X' % self.step()) if self.hex else self.step()}  (Left / Right: smaller / larger)"
        if self.kind == "enum":
            return "Up/Down: named values  Left/Right: raw -/+1"
        return f"char {self.digit + 1}/{self.length}"

    def handle(self, pad):
        up, down = pad.hit(UP, True), pad.hit(DOWN, True)
        left, right = pad.hit(LEFT, True), pad.hit(RIGHT, True)
        if self.kind == "float":
            if up or down:
                self.value += self.step() if up else -self.step()
                self.value = round(self.value, 4)
            if left:                                   # smaller step
                self.digit = max(-3, self.digit - 1)
            if right:                                  # larger step
                self.digit = min(self.max_digit(), self.digit + 1)
        elif self.kind == "int":
            if up or down:
                self.value = max(self.lo, min(self.hi, self.value + (self.step() if up else -self.step())))
            if left:                                   # smaller step
                self.digit = max(0, self.digit - 1)
            if right:                                  # larger step
                self.digit = min(self.max_digit(), self.digit + 1)
        elif self.kind == "enum":
            if (up or down) and self.options:
                if self.value in self.options:
                    index = self.options.index(self.value) + (1 if up else -1)
                else:
                    index = next((i for i, v in enumerate(self.options) if v > self.value), len(self.options))
                    index = index if up else index - 1
                self.value = self.options[index % len(self.options)]
            if left or right:
                self.value = max(self.lo, min(self.hi, self.value + (1 if right else -1)))
        elif self.kind == "text":
            pos = self.digit
            if up or down:
                if pos >= len(self.buffer):
                    self.buffer.append(TEXT_CHARS[0] if up else TEXT_CHARS[-2])
                else:
                    current = self.buffer[pos]
                    index = TEXT_CHARS.index(current) if current in TEXT_CHARS else 0
                    char = TEXT_CHARS[(index + (1 if up else -1)) % len(TEXT_CHARS)]
                    if char == "":
                        del self.buffer[pos:]
                    else:
                        self.buffer[pos] = char
            if left:
                self.digit = max(0, pos - 1)
            if right:
                self.digit = min(min(len(self.buffer), self.length - 1), pos + 1)

    def result(self):
        if self.kind == "text":
            return "".join(self.buffer)
        return self.value

    def display(self, node):
        if self.kind == "text":
            chars = self.buffer + ([""] if self.digit >= len(self.buffer) else [])
            return "".join(f"[{c or ' '}]" if i == self.digit else c for i, c in enumerate(chars))
        if isinstance(node, Field):
            return "> " + node.format(self.value) + " <"
        if self.kind == "enum":
            return f"> {node.options.get(self.value, '?')} <"
        if self.kind == "float":
            return f"> {self.value:.3f} <"
        return f"> 0x{self.value:04X} <" if self.hex else f"> {self.value} <"


# ---------------------------------------------------------------------------------------- drawing
def text_width(text, size):
    """Rough width of overlay text (Cemu's proportional UI font averages about 0.52 em a glyph)."""
    return len(text) * size * 0.52


def button_icon(x, y, name, size=14.0):
    """A GameCube-coloured button glyph like Wind Waker's prompts; returns its right edge."""
    label = {"Minus": "-", "Plus": "+"}.get(name, name)
    color = BUTTON_COLORS.get(label, 0xFFB8C2CC)
    radius = size * 0.62
    width = max(radius * 2, text_width(label, size * 0.8) + size * 0.7)
    cy = y + size * 0.55
    if width <= radius * 2 + 0.5:
        overlay.circle_filled((x + radius, cy), radius, color)
        overlay.circle((x + radius, cy), radius, 0xC0000000, 1.0)
    else:
        overlay.rect_filled((x, cy - radius), (x + width, cy + radius), color, radius)
        overlay.rect((x, cy - radius), (x + width, cy + radius), 0xC0000000, radius, 1.0)
    overlay.text((x + (width - text_width(label, size * 0.8)) / 2, cy - size * 0.45), 0xFF101010, label,
                 size * 0.8)
    return x + width


def fit(text, width, size):
    """Text cut to fit `width` pixels (".." marks a cut)."""
    limit = max(4, int(width / (size * 0.45)))
    return text if len(text) <= limit else text[:limit - 2] + ".."


def diamond(cx, cy, r, color):
    overlay.triangle_filled((cx, cy - r), (cx + r, cy), (cx - r, cy), color)
    overlay.triangle_filled((cx - r, cy), (cx + r, cy), (cx, cy + r), color)


def ornament(cx, cy, sx, sy):
    """Corner flourish: a gold diamond with a wind curl, mirrored by (sx, sy)."""
    diamond(cx, cy, 4, C_GOLD)
    overlay.line((cx + 6 * sx, cy), (cx + 20 * sx, cy), C_GOLD_SOFT, 1.0)
    overlay.line((cx, cy + 6 * sy), (cx, cy + 20 * sy), C_GOLD_SOFT, 1.0)
    overlay.circle((cx + 24 * sx, cy), 2.0, C_GOLD_SOFT, 1.0)
    overlay.circle((cx, cy + 24 * sy), 2.0, C_GOLD_SOFT, 1.0)


def header_height(size):
    """Height of a panel's title plate (drawn inside the panel's top edge)."""
    return size * 1.35


def panel(x0, y0, x1, y1, title=None, size=16.0):
    """A compact Wind Waker menu panel: navy body, double gold frame, gold corner diamonds and, when
    titled, a gold-edged name plate inside the top edge (header_height(size) tall, 4 px down)."""
    overlay.rect_filled((x0, y0), (x1, y1), C_PANEL, 10)
    overlay.rect((x0, y0), (x1, y1), C_GOLD, 10, 2.0)
    overlay.rect((x0 + 3, y0 + 3), (x1 - 3, y1 - 3), C_GOLD_SOFT, 8, 1.0)
    for cx, cy in ((x0 + 7, y0 + 7), (x1 - 7, y0 + 7), (x0 + 7, y1 - 7), (x1 - 7, y1 - 7)):
        diamond(cx, cy, 2.5, C_GOLD)
    if title:
        height = header_height(size)
        top = y0 + 4
        overlay.rect_filled((x0 + 12, top), (x1 - 12, top + height), C_PANEL_BAND, 6)
        width = text_width(title, size) + 34
        cx = (x0 + x1) / 2
        overlay.rect_filled((cx - width / 2, top), (cx + width / 2, top + height), C_PLATE, 6)
        overlay.rect((cx - width / 2, top), (cx + width / 2, top + height), C_PLATE_EDGE, 6, 1.5)
        diamond(cx - width / 2 + 8, top + height / 2, 3, C_PLATE_EDGE)
        diamond(cx + width / 2 - 8, top + height / 2, 3, C_PLATE_EDGE)
        draw.text((cx - text_width(title, size) / 2, top + (height - size) / 2 - 1), C_TITLE, title, size)


def text_box(x, y, text, color, size=15.0, frame=0):
    """A Wind Waker dialogue box: black, rounded, white text, a bobbing red 'next' arrow."""
    width = text_width(text, size) + 44
    overlay.rect_filled((x, y), (x + width, y + size * 1.9), C_BOX, 10)
    overlay.rect((x, y), (x + width, y + size * 1.9), C_BOX_EDGE, 10, 1.0)
    overlay.text((x + 14, y + size * 0.42), color, text, size)
    bob = 2.0 * math.sin(frame * 0.2)
    ax, ay = x + width - 18, y + size * 0.75 + bob
    overlay.triangle_filled((ax - 5, ay), (ax + 5, ay), (ax, ay + 6), 0xFFE0453A)


# ---------------------------------------------------------------------------------------- menu
class Menu:
    def __init__(self, title, root, toggle=("L", "Minus"), origin=(24.0, 40.0), size=16.0, rows=20,
                 width=760.0, value_column=340.0):
        self.title, self.root, self.toggle = title, root, tuple(toggle)
        self.origin, self.size, self.rows = origin, size, rows
        self.width, self.value_column = width, value_column
        self.open = False
        self.block_game = False                # hold the game's input neutral while the menu is open
        self.capture_request = lambda: False   # another reason to hold it (e.g. a free camera)
        self.underlay = None                   # callable(pad_state, menu_open), drawn under the menu
        self.expanded = set()
        self.cursor_path = None
        self.cursor = 0
        self.scroll = 0
        self.editor = None
        self.locks = {}
        self.cache = {}
        self.toasts = []
        self.pad = Pad()
        self.state = None
        self.captured = False
        self.hint_until = 300
        self.errors = 0
        self.pins = []                         # watched rows: [(path, node or None while not resolvable)]
        self.pin_file = None                   # pathlib.Path: watched paths survive script restarts
        self.pins_while_open = True
        self.pin_width = 400.0
        self.pin_rows = 24
        self.pin_origin = None                 # (x, y) of the Watches panel; None: top right
        # Panels the move mode can place: name -> (get position, set position)
        self.movers = {"Menu": (lambda: self.origin, lambda value: setattr(self, "origin", value)),
                       "Watches": (self.watch_origin, lambda value: setattr(self, "pin_origin", value))}
        self.moving = None                     # (name, position before the move) while moving a panel
        self.input_hook = None                 # callable(pad) that takes the pad instead of the menu (e.g. combo capture)

    # ---------------------------------------------------------------- helpers
    @property
    def frame(self):
        return event.get_frame_count()

    def toast(self, text, color=C_TEXT, frames=120):
        self.toasts = [t for t in self.toasts if t[0] != text][-3:]
        self.toasts.append((text, color, self.frame + frames))

    def children(self, folder, path):
        if not callable(folder.children):
            return folder.children
        entry = self.cache.get(path)
        if entry is not None and self.frame - entry[0] < folder.ttl:
            return entry[1]
        try:
            nodes = list(folder.children())
        except Exception as error:      # noqa: BLE001 - shown in the menu instead of stopping it
            nodes = [Text("Unavailable", str(error)[:80], key="__error__")]
        self.cache[path] = (self.frame, nodes)
        return nodes

    def flatten(self, limit=4000):
        rows = []

        def walk(nodes, path, depth):
            for node in nodes:
                if len(rows) >= limit:
                    return
                key = path + (node.key,)
                rows.append((depth, node, key))
                if isinstance(node, Folder) and key in self.expanded:
                    walk(self.children(node, key), key, depth + 1)

        walk(self.root, (), 0)
        return rows

    # ---------------------------------------------------------------- locks
    def toggle_lock(self, node, path, value=None):
        if path in self.locks and value is None:
            del self.locks[path]
            self.toast(f"Unlocked {node.label}", C_DIM)
            return
        if value is None:
            value = node.read()
        if value is None:
            self.toast("Unavailable", C_ERR)
            return
        self.locks[path] = (node, value)
        self.toast(f"Locked {node.label}", C_LOCK)

    def apply_locks(self):
        for node, value in list(self.locks.values()):
            try:
                node.write(value)
            except (RuntimeError, ValueError):
                pass                       # target not loaded right now (stage change, title screen)

    # ---------------------------------------------------------------- input
    def set_capture(self, enabled):
        """Hold the game's input neutral (GamePad override + Pro / Classic block) or give it back.
        Only with the physical-pad API: otherwise the menu would read its own neutral override."""
        enabled = bool(enabled) and self.pad.physical
        if enabled == self.captured:
            return
        if enabled:
            controller.set_state(0, buttons=0, left_x=0.0, left_y=0.0, right_x=0.0, right_y=0.0)
        else:
            controller.clear_state(0)
        if hasattr(controller, "block_pro"):
            controller.block_pro(enabled)
        self.captured = enabled

    def begin_edit(self, node):
        spec = node.edit_spec()
        if spec is None:
            self.toast("Unavailable", C_ERR)
            return
        self.editor = Editor(node, spec)

    def handle_input(self, rows):
        pad = self.pad
        if self.editor is not None:
            editor = self.editor
            if pad.hit("B"):
                self.editor = None
                return
            if pad.hit("A") or pad.hit("Y"):
                try:
                    editor.node.commit(editor.result())
                    if pad.hit("Y") and editor.node.lockable:
                        self.toggle_lock(editor.node, rows[self.cursor][2], editor.result())
                    else:
                        self.toast(f"Wrote {editor.node.label}", C_OK, 60)
                except (RuntimeError, ValueError, TypeError) as error:
                    self.toast(f"Write failed: {error}", C_ERR)
                self.editor = None
                return
            editor.handle(pad)
            return
        if not rows:
            return
        count = len(rows)
        if pad.hit(UP, True):
            self.cursor = (self.cursor - 1) % count
        if pad.hit(DOWN, True):
            self.cursor = (self.cursor + 1) % count
        if pad.hit("ZL", True):
            self.cursor = max(0, self.cursor - self.rows // 2)
        if pad.hit("ZR", True):
            self.cursor = min(count - 1, self.cursor + self.rows // 2)
        depth, node, path = rows[self.cursor]
        self.cursor_path = path
        if isinstance(node, Folder):
            if pad.hit("A") or (pad.hit(RIGHT) and path not in self.expanded):
                if path in self.expanded:
                    self.collapse(path)
                else:
                    self.expanded.add(path)
                    self.cache.pop(path, None)       # fresh contents on open
                return
            if pad.hit(LEFT) and path in self.expanded:
                self.collapse(path)
                return
        elif pad.hit("A"):
            try:
                node.activate(self)
            except Exception as error:      # noqa: BLE001
                self.toast(f"{node.label}: {error}", C_ERR)
            return
        if pad.hit("B") or (pad.hit(LEFT) and not isinstance(node, Folder)) or (
                pad.hit(LEFT) and isinstance(node, Folder) and path not in self.expanded):
            if len(path) > 1:
                self.collapse(path[:-1])
                self.cursor_path = path[:-1]
            elif pad.hit("B"):
                self.close()
            return
        if pad.hit("R"):
            self.toggle_pin(node, path)
        if pad.hit("Y") and node.lockable:
            self.toggle_lock(node, path)
        if pad.hit("X"):
            address = node.address()
            if address is not None:
                try:
                    from cemu import gui
                    gui.set_clipboard(f"0x{address:08X}")
                    self.toast(f"Copied 0x{address:08X}", C_OK, 60)
                except (ImportError, AttributeError, RuntimeError):
                    self.toast(f"Address 0x{address:08X}", C_TEXT)

    def collapse(self, path):
        self.expanded = {p for p in self.expanded if p[:len(path)] != path}

    def close(self):
        self.open = False
        self.editor = None

    # ---------------------------------------------------------------- moving panels
    def watch_origin(self):
        if self.pin_origin is not None:
            return self.pin_origin
        return (1280.0 - self.pin_width - 8, 8.0)

    def start_move(self, name):
        """Move a registered panel with the D-pad until A (done) or B (cancel)."""
        get, _put = self.movers[name]
        self.moving = (name, tuple(get()))
        self.editor = None
        return f"Moving {name}: D-pad moves (hold Y: fast), A done, B cancel"

    def handle_move(self):
        name, before = self.moving
        get, put = self.movers[name]
        pad = self.pad
        if pad.hit("A"):
            self.moving = None
            x, y = get()
            self.toast(f"{name} placed at ({x:.0f}, {y:.0f})", C_OK, 90)
            return
        if pad.hit("B"):
            put(before)
            self.moving = None
            self.toast(f"{name} move cancelled", C_DIM, 60)
            return
        speed = 10.0 if pad.down("Y") else 2.5
        dx = (pad.down(RIGHT) - pad.down(LEFT)) * speed
        dy = (pad.down(DOWN) - pad.down(UP)) * speed
        if dx or dy:
            x, y = get()
            put((max(0.0, min(1260.0, x + dx)), max(0.0, min(700.0, y + dy))))

    # ---------------------------------------------------------------- frame
    def update(self):
        self.state = read_pad()
        self.pad.read(self.state)
        if self.pad.combo(self.toggle) or (self.open and self.editor is None and self.pad.hit("Minus")
                                           and "Minus" not in self.toggle):
            if self.open:
                self.close()
            else:
                self.open = True
                self.hint_until = 0
        if not self.open:
            self.moving = None
            self.input_hook = None
        self.set_capture((self.open and self.block_game) or self.capture_request())
        self.apply_locks()
        overlay.clear()
        if self.underlay is not None:
            self.underlay(self.state, self.open)
        if not self.open or self.pins_while_open or (self.moving and self.moving[0] == "Watches"):
            self.draw_pins()
        if not self.open:
            self.draw_closed()
            return
        rows = self.flatten()
        if self.cursor_path is not None:
            index = next((i for i, row in enumerate(rows) if row[2] == self.cursor_path), None)
            if index is None:     # row vanished: fall back to its closest surviving ancestor
                prefix = self.cursor_path
                while index is None and len(prefix) > 1:
                    prefix = prefix[:-1]
                    index = next((i for i, row in enumerate(rows) if row[2] == prefix), None)
            if index is not None:
                self.cursor = index
        self.cursor = max(0, min(self.cursor, len(rows) - 1))
        if self.input_hook is not None:
            self.input_hook(self.pad)
        elif self.moving is not None:
            self.handle_move()
        else:
            self.handle_input(rows)
        if not self.open:
            self.draw_closed()
            return
        rows = self.flatten()
        moved = next((i for i, row in enumerate(rows) if row[2] == self.cursor_path), None)
        if moved is not None:                    # B / Left moved the cursor to a folder by path
            self.cursor = moved
        self.cursor = max(0, min(self.cursor, len(rows) - 1))
        if rows:
            self.cursor_path = rows[self.cursor][2]
        self.draw(rows)

    def draw_closed(self):
        if self.frame < self.hint_until:
            x, y = self.origin[0], self.origin[1]
            end = x + 4
            for index, name in enumerate(self.toggle):
                if index:
                    overlay.text((end + 3, y + 1), C_TEXT, "+", 14)
                    end += 14
                end = button_icon(end + 2, y, name, 15) + 2
            overlay.text((end + 6, y + 1), C_TEXT, f"{self.title}", 15)
        self.draw_toasts(self.origin[1] + 24)

    def _value_color(self, node, value):
        if isinstance(node, Folder):
            return C_DIM
        if value == "ON":
            return C_ON
        if value in ("off", "n/a"):
            return C_OFF
        if node.editable() or isinstance(node, (Toggle, Action)):
            return C_EDIT_VAL
        return C_RO_VAL

    def draw(self, rows):
        x, y = self.origin                      # the panel's top left corner
        size, step = self.size, self.size * 1.3
        frame = self.frame
        if self.cursor < self.scroll:
            self.scroll = self.cursor
        if self.cursor >= self.scroll + self.rows:
            self.scroll = self.cursor - self.rows + 1
        self.scroll = max(0, min(self.scroll, max(0, len(rows) - self.rows)))
        shown = rows[self.scroll:self.scroll + self.rows]
        crumb_y = y + 4 + header_height(size) + 3
        top = crumb_y + size * 1.25
        foot_y = top + step * len(shown) + 3
        bottom = foot_y + size * 1.55
        x0, x1 = x, x + self.width
        panel(x0, y, x1, bottom, self.title, size)
        if self.moving is not None and self.moving[0] == "Menu":
            overlay.rect((x0 - 4, y - 4), (x1 + 4, bottom + 4), C_EDITING, 14, 2.0)
        # breadcrumb of the cursor's folders and the row count
        crumbs = []
        if rows:
            _depth, _node, path = rows[self.cursor]
            lookup = {row[2]: row[1] for row in rows}
            crumbs = [lookup[path[:i]].label for i in range(1, len(path)) if path[:i] in lookup]
        overlay.text((x + 12, crumb_y), C_CRUMB, (" > ".join(crumbs) or "Main")[:70], size * 0.85)
        right = f"{self.cursor + 1} / {len(rows)}"
        overlay.text((x1 - 12 - text_width(right, size * 0.8), crumb_y), C_DIM, right, size * 0.8)
        pulse = 0.5 + 0.5 * math.sin(frame * 0.18)
        for index, (depth, node, path) in enumerate(shown):
            row_y = top + index * step
            selected = self.scroll + index == self.cursor
            indent = x + 16 + depth * size * 1.1
            if selected:
                editing = self.editor is not None
                alpha = int(0x48 + 0x38 * pulse)
                fill = (alpha << 24) | ((C_EDITING if editing else C_CURSOR_FILL) & 0xFFFFFF)
                overlay.rect_filled((x + 6, row_y - 2), (x1 - 12, row_y + step - 3), fill, 6)
                overlay.rect((x + 6, row_y - 2), (x1 - 12, row_y + step - 3),
                             C_EDITING if editing else C_CURSOR_EDGE, 6, 1.5)
                bob = 1.5 * math.sin(frame * 0.25)
                ay = row_y + step * 0.38
                ax = x + 6 + bob
                overlay.triangle_filled((ax - 1, ay - 6), (ax + 8, ay), (ax - 1, ay + 6), 0xC0000000)
                overlay.triangle_filled((ax, ay - 5), (ax + 7, ay), (ax, ay + 5), C_SECTION)
            if isinstance(node, Folder):
                open_ = path in self.expanded
                cx, cy = indent + 4, row_y + size * 0.55
                if open_:
                    overlay.triangle_filled((cx - 5, cy - 3), (cx + 5, cy - 3), (cx, cy + 4), C_GOLD)
                else:
                    overlay.triangle_filled((cx - 3, cy - 5), (cx + 4, cy), (cx - 3, cy + 5), C_GOLD)
                color = C_SECTION if depth == 0 else C_FOLDER
                room = x + self.value_column - (indent + 14) - 10
                draw.text((indent + 14, row_y), color, fit(node.label, room, size), size, bold=depth == 0 or selected)
            else:
                label_color = C_TEXT if node.editable() or isinstance(node, (Toggle, Action)) else C_DIM
                room = x + self.value_column - (indent + 14) - 10
                overlay.text((indent + 14, row_y), label_color, fit(node.label, room, size), size)
            if selected and self.editor is not None:
                value, value_color = self.editor.display(node), C_EDITING
            else:
                try:
                    value = node.value_text()
                except Exception as error:   # noqa: BLE001
                    value = f"error: {error}"[:60]
                value_color = self._value_color(node, value)
            if any(pin[0] == path for pin in self.pins):
                px, py = x1 - 20, row_y + size * 0.5
                overlay.line((px, py), (px, py + 7), C_GOLD, 1.5)
                overlay.circle_filled((px, py - 1), 3.5, 0xFFE0453A)
            if path in self.locks:
                diamond(x + self.value_column - 10, row_y + size * 0.55, 4, C_LOCK)
                value_color = C_LOCK
            if value:
                overlay.text((x + self.value_column, row_y), value_color, value[:52], size)
            if depth == 0 and not selected and index + 1 < len(shown):
                overlay.line((x + 8, row_y + step - 3), (x1 - 12, row_y + step - 3), C_GOLD_DIM, 1.0)
        if len(rows) > self.rows:                    # scroll bar
            bar_top, bar_h = top, step * self.rows
            knob = max(14.0, bar_h * self.rows / len(rows))
            pos = bar_top + (bar_h - knob) * self.scroll / max(1, len(rows) - self.rows)
            overlay.rect_filled((x1 - 8, bar_top), (x1 - 6, bar_top + bar_h), 0x40FFFFFF, 1)
            overlay.rect_filled((x1 - 9, pos), (x1 - 5, pos + knob), C_GOLD, 2)
        overlay.line((x + 6, foot_y - 2), (x1 - 6, foot_y - 2), C_GOLD_DIM, 1.0)
        if self.moving is not None:
            name = self.moving[0]
            mx, my = self.movers[name][0]()
            prompts = [("Pad", "Move"), ("Y", "Fast"), ("A", "Done"), ("B", "Cancel")]
            extra = f"moving {name} ({mx:.0f}, {my:.0f})"
        elif self.editor is not None:
            prompts = [("Pad", "Change"), ("A", "Write"), ("Y", "Write + lock"), ("B", "Cancel")]
            extra = self.editor.step_text()
        else:
            prompts = [("A", "Select"), ("B", "Back"), ("Y", "Lock"), ("R", "Watch"), ("X", "Copy"),
                       ("ZL", "Page"), (self.toggle[-1], "Close")]
            extra = "game input: " + ("blocked" if self.captured else "on")
        px = x + 12
        for name, label in prompts:
            px = button_icon(px, foot_y + 1, name, size * 0.85) + 4
            overlay.text((px, foot_y + 2), C_TEXT, label, size * 0.8)
            px += text_width(label, size * 0.8) + 11
        overlay.text((max(px + 6, x1 - 12 - text_width(extra, size * 0.75)), foot_y + 3), C_DIM, extra, size * 0.75)
        self.draw_toasts(bottom + 8)

    def draw_toasts(self, y):
        now = self.frame
        self.toasts = [t for t in self.toasts if t[2] > now]
        for index, (text, color, _until) in enumerate(self.toasts):
            text_box(self.origin[0], y + index * 34, text[:100], color, 15, now)

    # ---------------------------------------------------------------- watches (pinned rows)
    def toggle_pin(self, node, path):
        if any(pin[0] == path for pin in self.pins):
            self.pins = [pin for pin in self.pins if pin[0] != path]
            self.toast(f"Unwatched {node.label}", C_DIM, 60)
        else:
            self.pins.append((path, node))
            self.toast(f"Watching {node.label}", C_OK, 60)
        self.save_pins()

    def clear_pins(self):
        self.pins = []
        self.save_pins()
        return "Watches cleared"

    def save_pins(self):
        if self.pin_file is None:
            return
        try:
            self.pin_file.write_text(json.dumps([list(path) for path, _node in self.pins]), encoding="utf-8")
        except (OSError, TypeError, ValueError):
            pass                                   # pins still work for this run

    def load_pins(self):
        """Watched paths from the last run; their nodes are found again when the game has them."""
        if self.pin_file is None or not self.pin_file.exists():
            return
        def tup(value):
            return tuple(tup(v) for v in value) if isinstance(value, list) else value
        try:
            paths = json.loads(self.pin_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        self.pins = [(tuple(tup(key) for key in path), None) for path in paths if isinstance(path, list) and path]

    def resolve(self, path):
        """The node at a path of keys, opening (computing) the folders on the way, or None. Paths that start with a
        key of self.resolvers (pages outside the folder tree) are found by that function."""
        resolver = getattr(self, "resolvers", {}).get(path[0]) if path else None
        if resolver is not None:
            return resolver(path)
        nodes, node = self.root, None
        for depth, key in enumerate(path):
            node = next((n for n in nodes if n.key == key), None)
            if node is None:
                return None
            if depth + 1 < len(path):
                if not isinstance(node, Folder):
                    return None
                nodes = self.children(node, path[:depth + 1])
        return node

    def pinned_rows(self):
        """(kind, label, value) rows for the Watches panel; nodes are re-found every 30 frames."""
        rows = []
        if self.frame % 30 == 0:
            self.pins = [(path, self.resolve(path) or node) for path, node in self.pins]
        for path, node in self.pins:
            if node is None:
                node = self.resolve(path)
            if node is None:
                rows.append(("head", str(path[-1]), "not loaded"))
                continue
            if isinstance(node, Folder):
                rows.append(("head", node.label, self._value(node)))
                for child in [c for c in self.children(node, path) if not isinstance(c, Action)][:16]:
                    rows.append(("row", child.label, self._value(child)))
            else:
                rows.append(("row", node.label, self._value(node)))
        return rows[:self.pin_rows]

    @staticmethod
    def _value(node):
        try:
            value = node.value_text()
        except Exception as error:          # noqa: BLE001 - a loading screen, a freed actor
            value = "n/a" if isinstance(error, (RuntimeError, ValueError)) else f"error: {error}"
        return "" if isinstance(node, Action) else value

    def draw_pins(self):
        moving = self.moving is not None and self.moving[0] == "Watches"
        if not self.pins and not moving:
            return
        rows = self.pinned_rows() or [("row", "(none)", "R on a row")]
        size = 14.0
        step = size * 1.3
        width = self.pin_width
        x0, y0 = self.watch_origin()
        head = 8                                   # no title plate: rows start near the top
        y1 = y0 + head + step * len(rows) + 4
        panel(x0, y0, x0 + width, y1, None, size)
        if moving:
            overlay.rect((x0 - 4, y0 - 4), (x0 + width + 4, y1 + 4), C_EDITING, 14, 2.0)
        y = y0 + head
        label_x, value_x = x0 + 10, x0 + width * 0.48
        for kind, label, value in rows:
            if kind == "head":
                draw.text((label_x, y), C_SECTION, fit(label, value_x - label_x, size), size, bold=True)
                color = C_DIM
            else:
                overlay.text((label_x + 10, y), C_TEXT, fit(label, value_x - label_x - 14, size), size)
                color = self._value_color_text(value)
            if value:
                overlay.text((value_x, y), color, fit(value, x0 + width - 10 - value_x, size), size)
            y += step

    @staticmethod
    def _value_color_text(value):
        return C_ON if value == "ON" else C_OFF if value in ("off", "n/a") else C_EDIT_VAL

    def stop(self):
        self.set_capture(False)
        self.locks.clear()
