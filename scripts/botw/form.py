"""Graphical editing inside the BotW menu pages: a form drawn in a page's details panel, an on-screen keyboard and a
picture picker, all driven by the pad.

Form controls (while a form is active)
  Up / Down        choose a field          Left / Right   change it (numbers: step; choices: previous / next)
  Hold Y           larger steps            A              toggle, press a button, type text, open a picker
  B                leave the form
Keyboard           D-pad moves over the keys, A types, B deletes, Plus or the OK key confirms, X cancels.
Picker             D-pad / ZL / ZR move over the pictures, A picks, B cancels.
"""
from cemu import overlay
from . import theme
from .theme import BAD, BLUE, DIM, GOLD, RULE_FAINT, RULE_SOFT, TEXT

KEYS = ("1234567890", "QWERTYUIOP", "ASDFGHJKL_", "ZXCVBNM-.@", "qwertyuiop", "asdfghjkl", "zxcvbnm")


class FieldBase:
    def __init__(self, label, get=None, note=""):
        self.label, self.get, self.note = label, get, note
        self.swatch = None                     # a colour: the 3D marker this field switches, shown beside the label

    def text(self):
        try:
            value = self.get() if self.get else ""
        except (RuntimeError, ValueError) as error:
            return f"n/a ({error})"
        return "" if value is None else str(value)

    def step(self, form, direction, fast):
        pass

    def press(self, form):
        pass


class Number(FieldBase):
    def __init__(self, label, get, set, lo, hi, step=1, fast=10, fmt=None, note=""):
        super().__init__(label, get, note)
        self.set, self.lo, self.hi, self.unit, self.fast, self.fmt = set, lo, hi, step, fast, fmt

    def text(self):
        value = self.get()
        if value is None:
            return "n/a"
        return self.fmt(value) if self.fmt else (f"{value:g}" if isinstance(value, float) else str(value))

    def step(self, form, direction, fast):
        value = self.get()
        if value is None:
            return
        value = max(self.lo, min(self.hi, value + direction * self.unit * (self.fast if fast else 1)))
        form.apply(lambda: self.set(value))

    def press(self, form):
        """A: type the number (the keyboard), kept within lo..hi."""
        value = self.get()
        if value is None:
            return

        def typed(text):
            def write():
                try:
                    number = float(text) if isinstance(self.unit, float) or isinstance(value, float) \
                        else int(text.strip(), 0)
                except ValueError:
                    raise RuntimeError(f"not a number: {text!r}") from None
                return self.set(max(self.lo, min(self.hi, number)))
            form.apply(write)
        shown = f"{value:g}" if isinstance(value, float) else str(value)
        form.open_keyboard(f"{self.label} ({self.lo:g} to {self.hi:g})", shown, 24, typed)


class Choice(FieldBase):
    def __init__(self, label, get, set, options, picker=None, note=""):
        super().__init__(label, get, note)
        self.set, self.options, self.picker = set, options, picker      # options: callable -> [value]

    def step(self, form, direction, fast):
        options = self.options()
        if not options:
            return
        current = self.get()
        index = options.index(current) if current in options else -1
        index = (index + direction * (10 if fast else 1)) % len(options)
        form.apply(lambda: self.set(options[index]))

    def press(self, form):
        if self.picker is not None:
            form.open_picker(self.picker(), lambda value: form.apply(lambda: self.set(value)))


class Toggle(FieldBase):
    def __init__(self, label, get, set, note=""):
        super().__init__(label, get, note)
        self.set = set

    def text(self):
        return "ON" if self.get() else "off"

    def step(self, form, direction, fast):
        self.press(form)

    def press(self, form):
        form.apply(lambda: self.set(not self.get()))


class TextField(FieldBase):
    def __init__(self, label, get, set, length=63, note=""):
        super().__init__(label, get, note)
        self.set, self.length = set, length

    def press(self, form):
        form.open_keyboard(self.label, self.get() or "", self.length, lambda text: form.apply(lambda: self.set(text)))


class Button(FieldBase):
    def __init__(self, label, action, note=""):
        super().__init__(label, None, note)
        self.action = action

    def text(self):
        return "[A]"

    def press(self, form):
        form.apply(self.action)


class Keyboard:
    """An on-screen keyboard over the page. finish(text or None) is called once."""

    def __init__(self, title, text, length, finish):
        self.title, self.text, self.length, self.finish = title, list(text)[:length], length, finish
        self.row, self.column = 1, 0

    def keys(self):
        return [list(row) for row in KEYS] + [["Space", "Back", "OK"]]

    def handle(self, pad, menu):
        keys = self.keys()
        if pad.hit("Up", True):
            self.row = (self.row - 1) % len(keys)
        if pad.hit("Down", True):
            self.row = (self.row + 1) % len(keys)
        row = keys[self.row]
        self.column = min(self.column, len(row) - 1)
        if pad.hit("Left", True):
            self.column = (self.column - 1) % len(row)
        if pad.hit("Right", True):
            self.column = (self.column + 1) % len(row)
        if pad.hit("B", True) and self.text:
            self.text.pop()
        if pad.hit("X"):
            self.finish(None)
            return True
        if pad.hit("Plus"):
            self.finish("".join(self.text))
            return True
        if pad.hit("A"):
            key = row[self.column]
            if key == "OK":
                self.finish("".join(self.text))
                return True
            if key == "Back":
                if self.text:
                    self.text.pop()
            elif len(self.text) < self.length:
                self.text.append(" " if key == "Space" else key)
        return False

    def draw(self, style, pulse):
        x0, y0, x1, y1 = 220, 70, 1060, 650
        overlay.rect_filled((0, 0), (1280, 720), 0x99000000)
        theme.panel(x0, y0, x1, y1)
        style.text((x0 + 24, y0 + 16), TEXT, self.title, 24)
        theme.outline(x0 + 24, y0 + 56, x1 - 24, y0 + 98, 6, BLUE, 1.5)
        shown = "".join(self.text)
        style.text((x0 + 38, y0 + 66), TEXT, style.fit(shown + ("|" if pulse > 0.5 else ""), x1 - x0 - 90, 22), 22)
        style.text((x1 - 36, y0 + 68), DIM, f"{len(self.text)}/{self.length}", 15, align=1.0)
        top = y0 + 120
        for r, row in enumerate(self.keys()):
            width = 64 if r < len(KEYS) else 160
            left = (x0 + x1) / 2 - len(row) * (width + 6) / 2
            for c, key in enumerate(row):
                a, b = (left + c * (width + 6), top + r * 46), (left + c * (width + 6) + width, top + r * 46 + 38)
                selected = r == self.row and c == self.column
                theme.fill(*a, *b, 5, theme.fade(GOLD, 0.25) if selected else theme.CELL)
                theme.outline(*a, *b, 5, GOLD if selected else RULE_FAINT, 1.5 if selected else 1.0)
                style.text(((a[0] + b[0]) / 2, a[1] + 8), GOLD if selected else TEXT, key, 20, align=0.5)
        style.prompts(x0 + 24, y1 - 26, [("A", "Type"), ("B", "Delete"), ("Plus", "OK"), ("X", "Cancel")], 16, x1)


class Picker:
    """A grid of pictures to pick one from: entries [(value, picture name, label)]; with tabs
    [(label, entries)] L / R switch between them (sub tabs)."""
    COLUMNS, ROWS, CELL, GAP = 10, 5, 84, 8

    def __init__(self, title, entries, finish, assets, kind="icons", tabs=None):
        self.title, self.entries, self.finish, self.assets, self.kind = title, entries, finish, assets, kind
        self.place, self.tabs, self.tab = 0, tabs, 0
        if tabs:
            self.entries = tabs[0][1]

    def show_tab(self, index, current=None):
        self.tab = index % len(self.tabs)
        self.entries = self.tabs[self.tab][1]
        self.place = next((i for i, entry in enumerate(self.entries) if entry[0] == current), 0)

    def handle(self, pad, menu):
        if self.tabs:
            for name, step in (("R", 1), ("L", -1)):
                if pad.hit(name):
                    self.show_tab(self.tab + step)
                    return True
        count, page = len(self.entries), self.COLUMNS * self.ROWS
        if not count or pad.hit("B"):
            self.finish(None)
            return True
        moves = {"Right": 1, "Left": -1, "Down": self.COLUMNS, "Up": -self.COLUMNS, "ZR": page, "ZL": -page}
        for name, step in moves.items():
            if pad.hit(name, True):
                self.place = max(0, min(count - 1, self.place + step))
        if pad.hit("A"):
            self.finish(self.entries[self.place][0])
            return True
        return False

    def draw(self, style, pulse):
        x0, y0 = 160, 110
        x1, y1 = x0 + self.COLUMNS * (self.CELL + self.GAP) + 24, y0 + self.ROWS * (self.CELL + self.GAP) + 120
        overlay.rect_filled((0, 0), (1280, 720), 0x99000000)
        theme.panel(x0, y0, x1, y1)
        page = self.COLUMNS * self.ROWS
        first = self.place // page * page
        style.text((x0 + 20, y0 + 12), TEXT, self.title, 24)
        if self.tabs:
            x = x0 + 40 + style.measure(self.title, 24)
            for index, (label, entries) in enumerate(self.tabs):
                active = index == self.tab
                width = style.text((x, y0 + 16), GOLD if active else (DIM if entries else RULE_SOFT), label, 16)
                if active:
                    overlay.line((x, y0 + 38), (x + width, y0 + 38), GOLD, 2.0)
                x += width + 16
        style.text((x1 - 20, y0 + 16), DIM, f"{self.place + 1} / {len(self.entries)}", 16, align=1.0)
        for index, (_value, picture, label) in enumerate(self.entries[first:first + page]):
            cx = x0 + 12 + index % self.COLUMNS * (self.CELL + self.GAP)
            cy = y0 + 50 + index // self.COLUMNS * (self.CELL + self.GAP)
            selected = first + index == self.place
            theme.fill(cx, cy, cx + self.CELL, cy + self.CELL, 6, theme.CELL)
            if not self.assets.draw(picture, (cx + 6, cy + 6), (cx + self.CELL - 6, cy + self.CELL - 6), kind=self.kind):
                theme.mark(cx + self.CELL / 2, cy + self.CELL / 2, 12, RULE_SOFT)
            theme.outline(cx, cy, cx + self.CELL, cy + self.CELL, 6, GOLD if selected else RULE_FAINT,
                          2.0 if selected else 1.0)
        if self.entries:
            style.text((x0 + 20, y1 - 62), GOLD, style.fit(self.entries[self.place][2], x1 - x0 - 40, 20), 20)
        prompts = [("Pad", "Move"), (("ZL", "ZR"), "Page"), ("A", "Pick"), ("B", "Cancel")]
        if self.tabs:
            prompts.insert(2, (("L", "R"), "Category"))
        style.prompts(x0 + 20, y1 - 24, prompts, 16, x1)


class Form:
    """Fields drawn in a page's details panel. A page calls handle() while active and draw() every frame.

    Locks (X on a number or toggle): the value at that moment is written again whenever the game changes it, every
    frame through apply_locks(), until X is pressed on the field again."""

    def __init__(self, menu, style, assets):
        self.menu, self.style, self.assets = menu, style, assets
        self.fields, self.index, self.active, self.overlay = [], 0, False, None
        self.locks = {}                         # label -> (field, value)
        self.watched = frozenset()              # labels the page marks as shown in the Watches panel

    def toggle_lock(self, field):
        if field.label in self.locks:
            del self.locks[field.label]
            self.menu.toast(f"Unlocked {field.label}", theme.DIM)
            if getattr(field, "on_lock", None) is not None:      # e.g. a game-side hold to release
                try:
                    field.on_lock(False)
                except (RuntimeError, ValueError) as error:
                    self.menu.toast(str(error), theme.BAD)
            return
        if not isinstance(field, (Number, Toggle)) or getattr(field, "lockable", True) is False:
            self.menu.toast(f"{field.label} cannot be locked", theme.BAD)
            return
        try:
            value = field.get()
        except (RuntimeError, ValueError) as error:
            self.menu.toast(str(error), theme.BAD)
            return
        if value is None:
            self.menu.toast(f"{field.label}: no value to lock", theme.BAD)
            return
        if getattr(field, "on_lock", None) is not None:          # a field that holds the value inside the game
            try:
                field.on_lock(True)
            except (RuntimeError, ValueError) as error:
                self.menu.toast(str(error), theme.BAD)
                return
        self.locks[field.label] = (field, value)
        self.menu.toast(f"Locked {field.label} at {value}", theme.LOCK)

    def apply_locks(self):
        """Write every locked value back if it changed (call every frame)."""
        for label, (field, value) in list(self.locks.items()):
            try:
                current = field.get()
                if current is None:
                    continue
                if isinstance(value, float) and isinstance(current, (int, float)):
                    if abs(current - value) <= max(1e-3, getattr(field, "tolerance", 0.0)):
                        continue
                elif current == value:
                    continue
                field.set(value)
            except (RuntimeError, ValueError, TypeError):
                pass

    def set_fields(self, fields):
        self.fields = fields
        self.index = min(self.index, max(0, len(fields) - 1))

    def apply(self, action):
        try:
            result = action()
        except (RuntimeError, ValueError, TypeError, KeyError) as error:
            self.menu.toast(str(error), theme.BAD)
            return
        if isinstance(result, str) and result:
            self.menu.toast(result, theme.OK)

    def open_keyboard(self, title, text, length, done):
        def finish(value):
            self.overlay = None
            if value is not None:
                done(value)
        self.overlay = Keyboard(title, text, length, finish)

    def open_picker(self, picker, done, current=None):
        title, entries, kind = picker[:3]
        current = picker[3] if len(picker) > 3 else current

        def finish(value):
            self.overlay = None
            if value is not None:
                done(value)
        tabs = picker[4] if len(picker) > 4 else None
        self.overlay = Picker(title, entries, finish, self.assets, kind, tabs)
        if tabs:
            start = next((i for i, (_label, group) in enumerate(tabs) if any(e[0] == current for e in group)), 0)
            self.overlay.show_tab(start, current)
        else:
            self.overlay.place = next((i for i, entry in enumerate(entries) if entry[0] == current), 0)

    def handle(self, pad):
        """True while the form (or its keyboard / picker) took the pad this frame."""
        if self.overlay is not None:
            self.overlay.handle(pad, self.menu)
            return True
        if not self.active:
            return False
        if pad.hit("B"):
            self.active = False
            return True
        if not self.fields:
            return True
        if pad.hit("Up", True):
            self.index = (self.index - 1) % len(self.fields)
        if pad.hit("Down", True):
            self.index = (self.index + 1) % len(self.fields)
        field = self.fields[self.index]
        fast = pad.down("Y")
        if pad.hit("Left", True):
            field.step(self, -1, fast)
        if pad.hit("Right", True):
            field.step(self, 1, fast)
        if pad.hit("A"):
            field.press(self)
        if pad.hit("X"):
            self.toggle_lock(field)
        return True

    def draw(self, x0, y0, x1, y1, title="", note_box=None):
        """The fields in (x0, y0)-(x1, y1); the chosen field's note in two lines under it, or as many lines as fit in
        note_box (x0, y0, x1, y1) when one is given."""
        style, step = self.style, 27
        if title:
            style.text((x0, y0), GOLD if self.active else DIM, title, 18)
            y0 += 30
        visible = max(1, int((y1 - y0) // step))
        first = max(0, min(self.index - visible // 2, len(self.fields) - visible))
        for row, field in enumerate(self.fields[first:first + visible]):
            y = y0 + row * step
            selected = self.active and first + row == self.index
            if selected:
                theme.fill(x0 - 8, y - 3, x1 + 8, y + step - 5, 4, theme.fade(GOLD, 0.16))
                theme.outline(x0 - 8, y - 3, x1 + 8, y + step - 5, 4, GOLD, 1.2)
            if field.label in self.watched:
                overlay.circle_filled((x0 - 13, y + 9), 3.5, BLUE)
            label_x = x0
            if field.swatch is not None:
                overlay.circle_filled((x0 + 6, y + 9), 5.0, field.swatch)
                label_x += 18
            value = field.text()
            color = BLUE if value == "ON" else BAD if value.startswith("n/a") else TEXT
            if field.label in self.locks:
                color, value = theme.LOCK, "[L] " + value
            style.pair(label_x, x1, y, field.label, value, 16, GOLD if selected else DIM, color)
            overlay.line((x0, y + step - 6), (x1, y + step - 6), RULE_FAINT, 1.0)
        if self.active and self.fields and self.fields[self.index].note and note_box is not None:
            self.draw_note(self.fields[self.index], note_box)
        elif self.active and self.fields and self.fields[self.index].note:
            note = self.fields[self.index].note
            for size in (14.0, 13.0, 12.0):                     # smaller letters before cutting the note
                if len(style.wrap(note, x1 - x0, size, lines=99)) <= 2:
                    break
            for i, line in enumerate(style.wrap(note, x1 - x0, size, lines=2)):
                style.text((x0, y1 + 4 + (size + 3) * i), DIM, line, size)

    def draw_note(self, field, box):
        """A field's note in its own box: the label, then the note in the largest letters that fit."""
        style = self.style
        bx0, by0, bx1, by1 = box
        theme.panel(bx0, by0, bx1, by1, theme.PANEL, 6)
        theme.outline(bx0, by0, bx1, by1, 6, RULE_SOFT, 1.0)
        style.text((bx0 + 12, by0 + 8), GOLD, style.fit(field.label.strip(), bx1 - bx0 - 24, 15), 15)
        width, room = bx1 - bx0 - 24, by1 - by0 - 36
        for size in (15.0, 14.0, 13.0, 12.0):
            lines = style.wrap(field.note, width, size, lines=99)
            if len(lines) * (size + 3) <= room:
                break
        most = max(1, int(room // (size + 3)))
        for i, line in enumerate(style.wrap(field.note, width, size, lines=most)):
            style.text((bx0 + 12, by0 + 30 + (size + 3) * i), TEXT, line, size)

    def draw_overlay(self, pulse):
        if self.overlay is not None:
            self.overlay.draw(self.style, pulse)
