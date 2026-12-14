"""The look of the BotW menu: translucent near-black panels with cut corners, thin warm off-white rules, a
glowing gold cursor and pale blue for what is active. Everything drawn here is plain abstract ornament; the
letters and button glyphs are the game's own fonts (decode/fonts) when botw.assets has them, else overlay.text.

    STYLE = Style(assets.Assets())
    MENU = Menu("Title", ROOT, STYLE)          # ww.menu.Menu with this look, and full-screen pages

A page is an object with opened(), handle(menu) and draw(menu). While one is shown the game's input is held
neutral, and it is given back once every button is released.
"""
import math

from cemu import overlay
from ww import menu as base
from ww.menu import BUTTONS, Action, Folder, Toggle

# 0xAARRGGBB
SHADE, PANEL, CELL = 0x84060709, 0xA40C0E11, 0x641A1C1F      # see-through: the game shows behind the menus
RULE, RULE_SOFT, RULE_FAINT = 0xB4DCD0B8, 0x60DCD0B8, 0x2CDCD0B8
TEXT, DIM, FAINT = 0xFFF8F2E6, 0xFFC9C1B1, 0xFF948E82
SHADOW = 0x90000000                   # text outlines (botw.assets) and the world labels' shadows
WHITE = 0xFFFFFFFF
BLUE, GOLD, LOCK, OK, BAD = 0xFF8CD6EE, 0xFFD6B872, 0xFFE8AE5C, 0xFFA5D6A0, 0xFFE57B67

# Marker colours: the world view's 3D markers and the menu rows and toggles that describe them use the same ones.
MARK_GROUND = 0xFF3DE36E          # Link's last valid ground while the game may move it (green)
MARK_GROUND_AIR = 0xFFFF8A1F      # ... while it may not: in the air, not allowed (orange)
MARK_SAVE = 0xFFFF4FD8            # PlayerSavePos (magenta)
MARK_HORSE_GROUND = 0xFFA68CFF    # a horse's last grounded point (violet)
MARK_HORSE = 0xFFD9A066           # Last_Ridden_Horse_Pos / Horse_Pos_For_Map (tan)
MARK_RESPAWN = 0xFF5CC8FF         # PlayerResetPosMgr's points (sky blue)
MARK_OVERRIDE = 0xFFFF4A4A        # the respawn override (red)
# The base class picks message colours from its own palette
MESSAGES = {base.C_TEXT: TEXT, base.C_DIM: DIM, base.C_OK: OK, base.C_ERR: BAD, base.C_LOCK: LOCK}
GLYPHS = {"A": 0xE040, "B": 0xE041, "X": 0xE042, "Y": 0xE043, "L": 0xE044, "R": 0xE045, "ZL": 0xE046, "ZR": 0xE047,
          "Pad": 0xE049, "Plus": 0xE04B, "Minus": 0xE04C}


def fade(color, factor):
    """color with its alpha multiplied by factor."""
    return int((color >> 24) * max(0.0, min(1.0, factor))) << 24 | color & 0xFFFFFF


def outline(x0, y0, x1, y1, cut, color, thickness=1.0):
    """A rectangle with cut corners."""
    points = ((x0 + cut, y0), (x1 - cut, y0), (x1, y0 + cut), (x1, y1 - cut),
              (x1 - cut, y1), (x0 + cut, y1), (x0, y1 - cut), (x0, y0 + cut))
    for index, point in enumerate(points):
        overlay.line(point, points[(index + 1) % 8], color, thickness)


def fill(x0, y0, x1, y1, cut, color):
    """A filled rectangle with cut corners."""
    overlay.rect_filled((x0, y0 + cut), (x1, y1 - cut), color)
    overlay.rect_filled((x0 + cut, y0), (x1 - cut, y0 + cut), color)
    overlay.rect_filled((x0 + cut, y1 - cut), (x1 - cut, y1), color)
    for x, edge, y, far in ((x0, x0 + cut, y0 + cut, y0), (x1, x1 - cut, y0 + cut, y0),
                            (x0, x0 + cut, y1 - cut, y1), (x1, x1 - cut, y1 - cut, y1)):
        overlay.triangle_filled((x, y), (edge, y), (edge, far), color)


def lozenge(x, y, r, color):
    overlay.triangle_filled((x, y - r), (x + r, y), (x - r, y), color)
    overlay.triangle_filled((x - r, y), (x + r, y), (x, y + r), color)


def rule(x0, x1, y, color=RULE_SOFT):
    """A thin rule with a lozenge in the middle."""
    middle = (x0 + x1) / 2
    overlay.line((x0, y), (middle - 10, y), color, 1.0)
    overlay.line((middle + 10, y), (x1, y), color, 1.0)
    lozenge(middle, y, 3.5, color)


def panel(x0, y0, x1, y1, color=PANEL, cut=10.0):
    """A see-through panel with cut corners and a slim double frame (the inner line 2 px in)."""
    cut = min(cut, 6.0)
    fill(x0, y0, x1, y1, cut, color)
    outline(x0, y0, x1, y1, cut, RULE_SOFT)
    outline(x0 + 2, y0 + 2, x1 - 2, y1 - 2, cut - 1, RULE_FAINT)


def glow(x0, y0, x1, y1, pulse, color=GOLD):
    """The cell cursor: a cut-corner frame in a soft halo. pulse: 0-1."""
    overlay.rect_filled((x0, y0), (x1, y1), fade(color, 0.10 + 0.08 * pulse))
    for ring in range(1, 6):
        overlay.rect((x0 - ring, y0 - ring), (x1 + ring, y1 + ring),
                     fade(color, (0.42 + 0.2 * pulse) * (1 - ring / 6) ** 2), 3.0 + ring, 1.5)
    outline(x0, y0, x1, y1, 6, color, 2.0)


def mark(x, y, r, color):
    """Stands in for a missing picture: a ring of four dots around an open lozenge."""
    for (ax, ay), (bx, by) in (((0, -1), (1, 0)), ((1, 0), (0, 1)), ((0, 1), (-1, 0)), ((-1, 0), (0, -1))):
        overlay.line((x + ax * r, y + ay * r), (x + bx * r, y + by * r), color, 1.5)
        overlay.circle_filled((x + (ax + bx) * r * 0.8, y + (ay + by) * r * 0.8), max(1.0, r * 0.09), color)


def bar(x0, y0, x1, y1, part, color=TEXT):
    overlay.rect_filled((x0, y0), (x1, y1), 0xB0000000)
    if part > 0:
        overlay.rect_filled((x0, y0), (x0 + (x1 - x0) * min(1.0, part), y1), color)


class Style:
    """Text in the game's fonts when they are there. Sizes are line heights in canvas pixels."""

    def __init__(self, assets):
        self.assets, self._fits = assets, {}
        self.audit = None                     # {label: findings} while the text audit runs (see audit_frame)
        self._drawn, self._cut = [], []

    def measure(self, text, size=18.0, font="Normal"):
        face = self.assets.font(font)
        return face.measure(text, size) if face.available else base.text_width(text, size)

    def text(self, pos, color, text, size=18.0, font="Normal", align=0.0, shadow=0):
        """Draw a line of text; align: 0 left, 0.5 centred, 1 right of pos; shadow: a colour drawn one step down
        and right first (SHADOW for text over the game). Returns its width."""
        text = str(text)
        width = self.measure(text, size, font)
        self.assets.font(font).draw((pos[0] - width * align, pos[1]), color, text, size, shadow)
        if self.audit is not None:
            left = pos[0] - width * align
            self._drawn.append((pos[1], left, left + width, size, text))
        return width

    def shrink(self, text, width, size, smallest=12.0, font="Normal"):
        """(text, size): the size lowered (down to `smallest`) until text fits in width, then cut if still too long."""
        text = str(text)
        while size > smallest and self.measure(text, size, font) > width:
            size -= 1.0
        return self.fit(text, width, size, font), size

    def pair(self, x0, x1, y, label, value, size, label_color, value_color, gap=16.0):
        """A label at x0 and a value right-aligned at x1 on one line. When both do not fit, the shorter one keeps
        its whole width and the other is cut; when both are long each gets half."""
        label, value = str(label), str(value)
        room = x1 - x0 - gap
        label_width, value_width = self.measure(label, size), self.measure(value, size)
        if label_width + value_width > room:
            if label_width <= room / 2:
                value_width = room - label_width
            elif value_width <= room / 2:
                label_width = room - value_width
            else:
                label_width = value_width = room / 2
        self.text((x0, y), label_color, self.fit(label, label_width + 0.5, size), size)
        if value:
            self.text((x1, y), value_color, self.fit(value, value_width + 0.5, size), size, align=1.0)

    def audit_frame(self, label):
        """Text audit: texts drawn this frame that run into the next one on their line, run off the canvas, or
        were cut with ".." by fit(), kept under `label` (the page and tab)."""
        found = self.audit.setdefault(label, set())
        rows = sorted(self._drawn)
        for index, (top, left, right, size, text) in enumerate(rows):
            if right > 1280 or left < 0:
                found.add(f"off the canvas: {text!r}")
            for other in rows[index + 1:]:
                if other[0] - top > size * 0.6:
                    break
                if left < other[1] < right - 2 and other[4] != text:
                    found.add(f"runs into the next text: {text!r} -> {other[4]!r}")
        for text in self._cut:
            found.add(f"cut: {text!r}")
        self._drawn, self._cut = [], []

    def fit(self, text, width, size=18.0, font="Normal"):
        """text, cut (with "..") to at most `width` pixels."""
        text = str(text)
        key = text, int(width), size, font, self.assets.font(font).available
        if key not in self._fits:
            if len(self._fits) > 2000:
                self._fits.clear()
            kept = text
            whole = self.measure(text, size, font)
            if whole > width:
                count = min(len(text), int(len(text) * width / whole) + 2)
                while count > 0:
                    kept = text[:count].rstrip() + ".."
                    if self.measure(kept, size, font) <= width:
                        break
                    count -= 1
                else:
                    kept = ""
            self._fits[key] = kept
        if self.audit is not None and self._fits[key] != text:
            self._cut.append(text)
        return self._fits[key]

    def wrap(self, text, width, size=18.0, font="Normal", lines=3):
        """text as at most `lines` lines of at most `width` pixels, broken at spaces."""
        rows, row = [], ""
        for word in str(text).split():
            longer = f"{row} {word}" if row else word
            if row and self.measure(longer, size, font) > width:
                rows.append(row)
                row = word
            else:
                row = longer
        rows.append(row)
        if len(rows) > lines:
            rows[lines - 1:] = [" ".join(rows[lines - 1:])]
        return [self.fit(row, width, size, font) for row in rows]

    def button(self, x, middle, name, size=24.0, color=TEXT):
        """A button glyph with its left edge at x, centred on the height `middle`. Returns its right edge."""
        face, code = self.assets.font("External"), GLYPHS.get(name)
        if face.available and code in face.glyphs:
            return x + face.draw((x, middle - size / 2), color, chr(code), size)
        letter = {"Minus": "-", "Plus": "+", "Pad": "D-pad", "StickL": "LS", "StickR": "RS"}.get(name, name)
        height = size * 0.62
        width = max(height, base.text_width(letter, height * 0.8) + 8)
        overlay.rect_filled((x, middle - height / 2), (x + width, middle + height / 2), color, height / 2)
        self.text((x + (width - base.text_width(letter, height * 0.8)) / 2, middle - height * 0.42), 0xFF101114,
                  letter, height * 0.8, "Caption")
        return x + width

    def prompts(self, x, middle, pairs, size=17.0, right=1280.0):
        """Button prompts [(button names, label)] from x on; what does not fit before `right` is left out."""
        for names, label in pairs:
            names = (names,) if isinstance(names, str) else names
            need = len(names) * size * 1.4 + 5 + self.measure(label, size)
            if x + need > right:
                break
            for name in names:
                x = self.button(x, middle, name, size * 1.4)
            x += 5
            x += self.text((x, middle - size * 0.5), TEXT, label, size) + 18
        return x


class Shoulder:
    """L and R on a page. A tap is a press and release with nothing else held in between, so holding L for
    the menu toggle (L + R + left stick click) is never one; holding a button alone for HOLD frames is reported once."""
    HOLD = 15

    def __init__(self):
        self.name, self.frames = None, 0

    def reset(self):
        self.name = None

    def update(self, pad):
        """("tap" or "hold", "L" or "R"), or (None, None)."""
        if self.name is None:
            for name in ("L", "R"):
                if pad.hit(name) and pad.held == BUTTONS[name]:
                    self.name, self.frames = name, 0
            return None, None
        name = self.name
        if pad.held == 0:
            self.name = None
            return ("tap", name)
        if pad.held != BUTTONS[name]:
            self.name = None
            return None, None
        self.frames += 1
        if self.frames >= self.HOLD:
            self.name = None
            return "hold", name
        return None, None


class Pad(base.Pad):
    """The pad without the stick direction bits (a tilted stick must not count as a held button), and without
    the base menu's Minus shortcut, which would close the menu: only the toggle and B do here."""
    # Base Menu.handle_input reads pad.pressed directly for the list; D-pad Down is masked there too (read()).
    MASK = sum(BUTTONS.values())

    def read(self, state=None):
        state = base.read_pad() if state is None else state
        super().read(dict(state, buttons=int(state.get("buttons", 0)) & self.MASK))
        self.raw_pressed = self.pressed                 # for button combinations, which may end with Down
        if self.held & BUTTONS["L"]:                   # L + Down + Plus is the menu combination
            self.pressed &= ~(BUTTONS["Down"] | BUTTONS["Plus"])
            self.age["Down"] = self.age["Plus"] = 0

    raw_pressed = 0

    def combo(self, names):
        return all(self.down(n) for n in names) and any(self.raw_pressed & BUTTONS[n] for n in names)

    def hit(self, name, repeat=False):
        """Minus never counts (the base menu would close on it), nor D-pad Down while L is held: L + Down is the
        start of the menu combination (D-pad Down + L + right stick click), so holding L first keeps the cursor."""
        if name == "Minus" or name in ("Down", "Plus", "StickL") and self.down("L"):
            return False
        return super().hit(name, repeat)


class Menu(base.Menu):
    """ww.menu.Menu in this style, with pages."""

    def __init__(self, title, root, style, size=19.0, rows=16, width=720.0, value_column=350.0, **options):
        super().__init__(title, root, size=size, rows=rows, width=width, value_column=value_column, **options)
        self.style, self.page, self.shoulder, self.edit_path = style, None, Shoulder(), ()
        self.pad = Pad()
        self.capture_request = lambda: self.open and self.page is not None

    # ---------------------------------------------------------------- pages and input
    def show(self, page):
        if self.page is not None and self.page is not page:
            closed = getattr(self.page, "closed", None)
            if callable(closed):
                closed()
        self.page, self.editor = page, None
        self.shoulder.reset()
        page.opened()

    def leave(self):
        if self.page is not None:
            closed = getattr(self.page, "closed", None)
            if callable(closed):
                closed()
        self.page = self.editor = None
        self.shoulder.reset()

    def open_folder(self, key):
        """Leave the page and show a top-level folder of the list, opened, with the cursor on it."""
        self.leave()
        self.expanded.add((key,))
        self.cache.pop((key,), None)
        self.cursor_path = (key,)

    def close(self):
        # Closing the menu while a page is open: pause that page's work (same as leave), keep page for reopen.
        if self.page is not None:
            closed = getattr(self.page, "closed", None)
            if callable(closed):
                closed()
        super().close()
        self.shoulder.reset()

    def set_capture(self, enabled):
        """Give the input back only when no button is held, so that the press which closed a page is not also
        a press in the game."""
        if enabled or not self.captured or not self.pad.held:
            super().set_capture(enabled)

    def stop(self):
        self.pad.held = 0
        super().stop()

    def handle_input(self, rows):
        if self.page is not None:
            self.page.handle(self)
            return
        # R is part of the menu toggle, so in the list it watches as a tap on release, not at once.
        if self.editor is None:
            if self.shoulder.update(self.pad) == ("tap", "R") and rows:
                _depth, node, path = rows[min(self.cursor, len(rows) - 1)]
                self.toggle_pin(node, path)
            self.pad.pressed &= ~BUTTONS["R"]
        super().handle_input(rows)

    def edit(self, node, path):
        """Edit (or explain why not) a node shown on a page; path is its path in the menu, for the lock."""
        self.edit_path = path
        node.activate(self)

    def handle_edit(self):
        """The base class's editor keys for a node that is not a row of the list."""
        cursor, self.cursor = self.cursor, 0
        try:
            super().handle_input([(0, self.editor.node, self.edit_path)])
        finally:
            self.cursor = cursor

    def copy(self, text):
        try:
            from cemu import gui
            gui.set_clipboard(text)
            self.toast(f"Copied {text}", OK, 60)
        except (ImportError, AttributeError, RuntimeError):
            self.toast(text, TEXT)

    # ---------------------------------------------------------------- drawing
    @property
    def pulse(self):
        return 0.5 + 0.5 * math.sin(self.frame * 0.12)

    def draw_closed(self):
        if self.frame < self.hint_until:
            x, y = self.origin
            panel(x - 8, y - 6, x + 92 * len(self.toggle) + self.style.measure(self.title, 20) + 40, y + 28, PANEL, 7)
            for index, name in enumerate(self.toggle):
                if index:
                    x += 4 + self.style.text((x + 2, y), TEXT, "+", 20, "NormalS")
                x = self.style.button(x, y + 10, name, 26) + 2
            self.style.text((x + 8, y), TEXT, self.title, 20, "NormalS")
        self.draw_toasts(self.origin[1] + 30)

    def toast(self, text, color=base.C_TEXT, frames=120):
        """As the base menu's, but a long message stays up longer (about 18 characters a second more)."""
        super().toast(text, color, max(frames, 60 + len(str(text)) * 3 // 2))

    def draw_toasts(self, y, x=None, newest=4):
        """The newest messages, each in full: wrapped onto up to four lines of at most 900 px (they used to be cut at
        560 px), stacked down from y while they fit on the screen."""
        x = self.origin[0] if x is None else x
        self.toasts = [toast for toast in self.toasts if toast[2] > self.frame]
        line, room = 22, min(1240.0 - x, 900.0) - 40
        top = y
        for text, color, _until in self.toasts[-newest:]:
            lines = self.style.wrap(text, room, 18, lines=4)
            height = 9 + line * len(lines)
            if top + height > 716:
                break
            width = max(self.style.measure(row, 18) for row in lines) + 40
            tint = MESSAGES.get(color, color)
            panel(x, top, x + width, top + height, PANEL, 7)
            lozenge(x + 15, top + 15.5, 3.5, tint)
            for index, row in enumerate(lines):
                self.style.text((x + 26, top + 6 + index * line), tint, row, 18, shadow=SHADOW)
            top += height + 5

    def value_color(self, node, value):
        if isinstance(node, Folder):
            return DIM
        if value == "ON":
            return BLUE
        if value in ("off", "n/a"):
            return DIM
        return TEXT if node.editable() or isinstance(node, (Toggle, Action)) else 0xFFCFC7B6

    def draw(self, rows):
        if self.page is not None:
            self.page.draw(self)
            return
        style, (x, y) = self.style, self.origin
        step = round(self.size * 1.4)
        self.scroll = min(self.scroll, self.cursor, max(0, len(rows) - self.rows))
        self.scroll = max(self.scroll, self.cursor - self.rows + 1, 0)
        shown = rows[self.scroll:self.scroll + self.rows]
        right, top = x + self.width, y + 78
        foot = top + step * len(shown) + 10
        bottom = foot + 36
        panel(x, y, right, bottom)
        if self.moving is not None and self.moving[0] == "Menu":
            outline(x - 5, y - 5, right + 5, bottom + 5, 12, BLUE, 2.0)
        # The title sits just above the rule; the row count and, inside a folder, the folder path are on the right.
        title = style.fit(self.title, self.width - 200, 30, "Special")
        title_width = style.text((x + 22, y + 30), TEXT, title, 30, "Special")
        count = f"{self.cursor + 1} / {len(rows)}" if rows else ""
        style.text((right - 20, y + 14), DIM, count, 17, align=1.0)
        trail = []
        if rows:
            path, lookup = rows[self.cursor][2], {row[2]: row[1] for row in rows}
            trail = [lookup[path[:i]].label for i in range(1, len(path)) if path[:i] in lookup]
        if trail:
            room = right - 20 - (x + 22 + title_width + 24)
            style.text((right - 20, y + 44), DIM, style.fit("  /  ".join(trail), room, 16), 16, align=1.0)
        rule(x + 14, right - 14, y + 70)
        for index, (depth, node, path) in enumerate(shown):
            self.draw_row(node, path, x, top + index * step, step, 16 + depth * 20,
                          self.scroll + index == self.cursor)
        if len(rows) > self.rows:
            self.scroll_bar(right - 9, top, foot - 10, self.scroll, self.rows, len(rows))
        overlay.line((x + 14, foot - 2), (right - 14, foot - 2), RULE_FAINT, 1.0)
        extra = ""
        if self.moving is not None:
            pairs = [("Pad", "Move"), ("Y", "Fast"), ("A", "Done"), ("B", "Cancel")]
        elif self.editor is not None:
            pairs, extra = EDIT_PROMPTS, self.editor.step_text()
        else:
            pairs = [("A", "Select"), ("B", "Back"), ("Y", "Lock"), ("R", "Watch"), ("X", "Copy"),
                     (("ZL", "ZR"), "Page"), (self.toggle, "Close")]
        end = style.prompts(x + 18, foot + 16, pairs, 16, right - 14)
        if extra:
            style.text((end + 6, foot + 8), DIM, style.fit(extra, right - 20 - end, 15), 15)
        self.draw_toasts(bottom + 10)

    def draw_row(self, node, path, x, y, step, indent, selected):
        style, size, right = self.style, self.size, x + self.width
        label_x, value_x, middle = x + indent + 16, x + self.value_column, y + step / 2
        editing = selected and self.editor is not None
        if selected:
            color = BLUE if editing else GOLD
            overlay.rect_filled((x + 12, y), (right - 18, y + step - 2), fade(color, 0.12 + 0.08 * self.pulse))
            outline(x + 12, y, right - 18, y + step - 2, 4, color, 1.5)
        text_y = y + (step - 2 - size) / 2
        if isinstance(node, Folder):
            cx = x + indent + 6
            if path in self.expanded:
                overlay.triangle_filled((cx - 5, middle - 4), (cx + 5, middle - 4), (cx, middle + 3), RULE)
            else:
                overlay.triangle_filled((cx - 3, middle - 6), (cx + 4, middle - 1), (cx - 3, middle + 4), RULE)
        label_color = TEXT if isinstance(node, (Folder, Toggle, Action)) or node.editable() else DIM
        style.text((label_x, text_y), GOLD if selected and not editing else label_color,
                   style.fit(node.label, value_x - label_x - 22, size), size)
        if editing:
            value, color = self.editor.display(node), BLUE
        else:
            try:
                value = node.value_text()
            except Exception as error:      # noqa: BLE001 - shown in the row, like the base class
                value = f"error: {error}"
            color = self.value_color(node, value)
        if path in self.locks:
            lozenge(value_x - 11, middle - 1, 4, LOCK)
            color = LOCK
        if any(pin[0] == path for pin in self.pins):
            overlay.circle_filled((right - 28, middle - 1), 3.5, BLUE)
        if value:
            style.text((value_x, text_y), color, style.fit(value, right - 40 - value_x, size), size)

    @staticmethod
    def scroll_bar(x, top, bottom, first, visible, count):
        overlay.rect_filled((x - 1, top), (x + 1, bottom), RULE_FAINT)
        knob = max(16.0, (bottom - top) * visible / count)
        at = top + (bottom - top - knob) * min(1.0, first / max(1, count - visible))
        overlay.rect_filled((x - 2, at), (x + 2, at + knob), RULE)

    def draw_pins(self):
        moving = self.moving is not None and self.moving[0] == "Watches"
        if not self.pins and not moving or self.open and self.page is not None:
            return
        rows = self.pinned_rows() or [("row", "(none)", "R on a row")]
        style, size, step = self.style, 16.0, 21
        x, y = self.watch_origin()
        right, bottom = x + self.pin_width, y + 16 + step * len(rows)
        panel(x, y, right, bottom, PANEL, 8)
        if moving:
            outline(x - 5, y - 5, right + 5, bottom + 5, 10, BLUE, 2.0)
        for index, (kind, label, value) in enumerate(rows):
            top, value_x = y + 9 + index * step, x + self.pin_width * 0.48
            left = x + (12 if kind == "head" else 24)
            style.text((left, top), GOLD if kind == "head" else TEXT,
                       style.fit(label, value_x - left - 8, size), size, shadow=SHADOW)
            color = BLUE if value == "ON" else DIM if kind == "head" or value in ("off", "n/a") else TEXT
            if value:
                style.text((value_x, top), color, style.fit(value, right - 14 - value_x, size), size, shadow=SHADOW)


EDIT_PROMPTS = [("Pad", "Change"), ("A", "Write"), ("Y", "Write + lock"), ("B", "Cancel")]
