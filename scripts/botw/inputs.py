"""Input display in the BotW menu's look (after ww/input_display.py): a GamePad drawing that lights up the
buttons, triggers and sticks being pressed, from the physical pad (so it keeps working while the menu or the free
camera holds the game's input)."""
from cemu import controller, overlay
from . import theme
from .theme import BLUE, DIM, GOLD, RULE_SOFT, TEXT

BUTTONS = controller.BUTTONS
WIDTH, HEIGHT = 150.0, 132.0
IDLE = 0x66101418


class InputDisplay:
    def __init__(self, style, origin=(1118.0, 560.0), scale=1.0):
        self.style, self.enabled, self.origin, self.scale = style, False, origin, scale

    def size(self):
        return WIDTH * self.scale, HEIGHT * self.scale

    def draw(self, state, highlight=False):
        if not self.enabled and not highlight:
            return
        state = state or {}
        buttons = int(state.get("buttons", 0))
        k, (x0, y0) = self.scale, self.origin

        def at(dx, dy):
            return x0 + dx * k, y0 + dy * k

        def held(name):
            return bool(buttons & BUTTONS.get(name, 0))

        width, height = self.size()
        theme.panel(x0, y0, x0 + width, y0 + height, theme.PANEL, 8 * k)
        if highlight:
            theme.outline(x0 - 4, y0 - 4, x0 + width + 4, y0 + height + 4, 10, BLUE, 2.0)
        for name, dx in (("ZL", 10), ("L", 43), ("R", 76), ("ZR", 109)):
            self.key(at(dx, 8), at(dx + 31, 21), name, held(name))
        for cx, cy, ax, ay, click in ((28, 48, "left_x", "left_y", "StickL"), (100, 98, "right_x", "right_y", "StickR")):
            x_value, y_value = float(state.get(ax, 0.0)), float(state.get(ay, 0.0))
            self.stick(at(cx, cy), 15 * k, x_value, y_value, held(click))
            label = f"{x_value:+.2f} {y_value:+.2f}"
            lx, ly = at(cx, cy + 17)
            self.style.text((lx, ly), DIM, label, 9 * k, align=0.5)
        for name, label, dy in (("Minus", "-", 36), ("Home", "H", 50), ("Plus", "+", 64)):
            self.round(at(62, dy), 5.5 * k, label, held(name))
        fx, fy = at(100, 48)
        gap = 12 * k
        for name, (ox, oy) in (("X", (0, -1)), ("Y", (-1, 0)), ("A", (1, 0)), ("B", (0, 1))):
            self.round((fx + ox * gap, fy + oy * gap), 6 * k, name, held(name))
        cx, cy = at(28, 100)
        arm, half = 8 * k, 4 * k
        for name, (ox, oy) in (("Up", (0, -1)), ("Down", (0, 1)), ("Left", (-1, 0)), ("Right", (1, 0))):
            bx, by = cx + ox * (arm + 1), cy + oy * (arm + 1)
            lit = held(name)
            overlay.rect_filled((bx - half, by - half), (bx + half, by + half), GOLD if lit else IDLE, 2)
            overlay.rect((bx - half, by - half), (bx + half, by + half), GOLD if lit else RULE_SOFT, 2, 1.0)
        if int(state.get("sources", 1)) == 0:
            nx, ny = at(75, 74)
            self.style.text((nx, ny), DIM, "no controller", 10 * k, align=0.5)

    def key(self, a, b, label, lit):
        theme.fill(a[0], a[1], b[0], b[1], 3, GOLD if lit else IDLE)
        theme.outline(a[0], a[1], b[0], b[1], 3, GOLD if lit else RULE_SOFT, 1.0)
        size = (b[1] - a[1]) * 0.85
        self.style.text(((a[0] + b[0]) / 2, a[1]), 0xFF101114 if lit else TEXT, label, size, align=0.5)

    def round(self, centre, radius, label, lit):
        overlay.circle_filled(centre, radius, GOLD if lit else IDLE)
        overlay.circle(centre, radius, GOLD if lit else RULE_SOFT, 1.0)
        size = radius * 1.6
        self.style.text((centre[0], centre[1] - size * 0.55), 0xFF101114 if lit else TEXT, label, size, align=0.5)

    @staticmethod
    def stick(centre, radius, x_value, y_value, clicked):
        cx, cy = centre
        overlay.circle_filled(centre, radius, IDLE)
        overlay.circle(centre, radius, GOLD if clicked else RULE_SOFT, 2.0 if clicked else 1.0)
        overlay.line((cx - radius, cy), (cx + radius, cy), 0x33FFFFFF, 1.0)
        overlay.line((cx, cy - radius), (cx, cy + radius), 0x33FFFFFF, 1.0)
        dot = (cx + max(-1.0, min(1.0, x_value)) * radius * 0.85, cy - max(-1.0, min(1.0, y_value)) * radius * 0.85)
        if abs(x_value) > 0.05 or abs(y_value) > 0.05:
            overlay.line(centre, dot, BLUE, 1.5)
        overlay.circle_filled(dot, radius * 0.28, GOLD if clicked else TEXT)
