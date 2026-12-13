"""Input Display: a GamePad / Pro Controller drawing that lights up the buttons, triggers and sticks
being pressed, with each stick's x / y values.

It shows the physical input (ww.menu.read_pad: the GamePad merged with any Pro / Classic controller,
before script overrides), so it keeps showing what you press while the menu or the free camera holds
the game's input neutral. Laid out like the Wii U GamePad: shoulders on top, left stick above the
D-pad, face buttons above the right stick, - / Home / + in the middle.
"""
from cemu import controller, overlay
from . import draw
from .menu import BUTTON_COLORS, C_DIM, C_GOLD, C_TEXT, panel, text_width

BUTTONS = controller.BUTTONS
WIDTH, HEIGHT = 146.0, 128.0
C_IDLE_FILL, C_IDLE_EDGE = 0x55101A30, 0x99B8C2CC
C_LIT = 0xFFFFD45A
C_STICK_RING, C_STICK_DOT = 0xAAB8C2CC, 0xFFF7EED6


class InputDisplay:
    def __init__(self, origin=(1126.0, 400.0), scale=1.0):   # right side, under the Watches panel
        self.enabled = True
        self.origin = origin              # top left of the panel, in overlay coordinates (1280 x 720)
        self.scale = scale

    def size(self):
        return WIDTH * self.scale, HEIGHT * self.scale

    def draw(self, state, highlight=False):
        """Draw it for one merged pad state: dict(buttons, left_x, left_y, right_x, right_y, sources)."""
        if not self.enabled and not highlight:
            return
        state = state or {}
        buttons = int(state.get("buttons", 0))
        k = self.scale
        x0, y0 = self.origin

        def at(dx, dy):
            return x0 + dx * k, y0 + dy * k

        def held(name):
            return bool(buttons & BUTTONS[name])

        width, height = self.size()
        panel(x0, y0, x0 + width, y0 + height, None, 12.0 * k)
        if highlight:
            overlay.rect((x0 - 4, y0 - 4), (x0 + width + 4, y0 + height + 4), 0xFFFF8040, 14, 2.0)

        # Shoulders in one row: ZL L R ZR
        for name, dx in (("ZL", 8), ("L", 41), ("R", 74), ("ZR", 107)):
            self._key(at(dx, 7), at(dx + 31, 19), name, held(name), BUTTON_COLORS.get(name, C_LIT))

        # Left stick, - Home + beside it, face buttons, then D-pad and right stick below
        sticks = ((26, 45, "left_x", "left_y", "StickL"), (96, 95, "right_x", "right_y", "StickR"))
        for cx, cy, ax, ay, click in sticks:
            x_value, y_value = float(state.get(ax, 0.0)), float(state.get(ay, 0.0))
            self._stick(at(cx, cy), 15 * k, x_value, y_value, held(click))
            label = f"{x_value:+.2f} {y_value:+.2f}"
            lx, ly = at(cx, cy + 17)
            overlay.text((lx - text_width(label, 8.5 * k) / 2, ly), C_TEXT, label, 8.5 * k)

        for name, label, dy in (("Minus", "-", 32), ("Home", "H", 46), ("Plus", "+", 60)):
            self._round(at(55, dy), 5.5 * k, label, held(name), C_LIT)

        fx, fy = at(96, 45)
        gap = 12 * k
        for name, (ox, oy) in (("X", (0, -1)), ("Y", (-1, 0)), ("A", (1, 0)), ("B", (0, 1))):
            self._round((fx + ox * gap, fy + oy * gap), 6 * k, name, held(name), BUTTON_COLORS.get(name, C_LIT))

        cx, cy = at(26, 98)
        arm, half = 8 * k, 4 * k
        for name, (ox, oy) in (("Up", (0, -1)), ("Down", (0, 1)), ("Left", (-1, 0)), ("Right", (1, 0))):
            bx, by = cx + ox * (arm + 1), cy + oy * (arm + 1)
            lit = held(name)
            overlay.rect_filled((bx - half, by - half), (bx + half, by + half), C_LIT if lit else C_IDLE_FILL, 2)
            overlay.rect((bx - half, by - half), (bx + half, by + half), C_LIT if lit else C_IDLE_EDGE, 2, 1.0)
        overlay.rect_filled((cx - half, cy - half), (cx + half, cy + half), C_IDLE_FILL, 1)

        if int(state.get("sources", 1)) == 0:
            note = "no controller"
            nx, ny = at(73, 70)
            overlay.text((nx - text_width(note, 9 * k) / 2, ny), C_DIM, note, 9 * k)

    @staticmethod
    def _key(top_left, bottom_right, label, lit, color):
        fill = color if lit else C_IDLE_FILL
        overlay.rect_filled(top_left, bottom_right, fill, 6)
        overlay.rect(top_left, bottom_right, C_GOLD if lit else C_IDLE_EDGE, 6, 1.5 if lit else 1.0)
        size = (bottom_right[1] - top_left[1]) * 0.8
        width = bottom_right[0] - top_left[0]
        draw.text((top_left[0] + (width - text_width(label, size)) / 2, top_left[1] + size * 0.05),
                  0xFF101010 if lit else C_TEXT, label, size)

    @staticmethod
    def _round(center, radius, label, lit, color):
        overlay.circle_filled(center, radius, color if lit else C_IDLE_FILL)
        overlay.circle(center, radius, C_GOLD if lit else C_IDLE_EDGE, 1.5 if lit else 1.0)
        size = radius * 1.25
        overlay.text((center[0] - text_width(label, size) / 2, center[1] - size * 0.55),
                     0xFF101010 if lit else C_TEXT, label, size)

    @staticmethod
    def _stick(center, radius, x_value, y_value, clicked):
        cx, cy = center
        overlay.circle_filled(center, radius, C_IDLE_FILL)
        overlay.circle(center, radius, C_GOLD if clicked else C_STICK_RING, 2.0 if clicked else 1.0)
        overlay.line((cx - radius, cy), (cx + radius, cy), 0x33FFFFFF, 1.0)
        overlay.line((cx, cy - radius), (cx, cy + radius), 0x33FFFFFF, 1.0)
        dot = (cx + max(-1.0, min(1.0, x_value)) * radius * 0.85, cy - max(-1.0, min(1.0, y_value)) * radius * 0.85)
        if abs(x_value) > 0.05 or abs(y_value) > 0.05:
            overlay.line(center, dot, C_LIT, 1.5)
        overlay.circle_filled(dot, radius * 0.28, C_LIT if clicked else C_STICK_DOT)
