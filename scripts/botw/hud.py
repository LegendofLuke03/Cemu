"""On-screen ground panel of the BotW menu: what Link stands on and where a save would put him, drawn over the game
(also while the menu is closed) and placed with Menu > Move ground panel.

Scene: the current map name and type are the SafeStrings at 0x1054F638 / 0x1054F664 (returned by 0x0338C620 /
0x0338C614; FUN_02D633B8 copies them into PlayerSavePosMapName / PlayerSavePosMapType with the save position).
"""
from cemu import memory
from . import game, theme
from .theme import BLUE, DIM, GOLD, TEXT

MAP_NAME, MAP_TYPE = 0x1054F638, 0x1054F664


def safe_string(address):
    text = game.pointer(address)
    if not text:
        return ""
    return memory.read_bytes(text, 64).split(b"\0", 1)[0].decode("ascii", "replace")


# Fields that changed with the surface in the probe log (not confirmed: most of the walk was on stone). Chains from
# Link's actor: offsets, each step but the last read as a pointer.
CONTACT_CANDIDATES = (("Contact A [+4D4]+3D8", (0x4D4, 0x3D8)), ("Contact B [+114]+254", (0x114, 0x254)))


def follow(base, chain):
    at = base
    for offset in chain[:-1]:
        at = game.pointer(at + offset)
        if not at:
            return None
    address = at + chain[-1]
    return memory.read_u32(address) if memory.is_valid_address(address, 4) else None


def contact_rows():
    from .groundinfo import describe
    info = game.pointer(game.PLAYER_INFO)
    link = info and game.pointer(info + 0x30)
    rows = []
    for label, chain in CONTACT_CANDIDATES:
        word = follow(link, chain) if link else None
        if word is None:
            rows.append((label, "n/a", DIM))
        else:
            names = describe(word)
            rows.append((label, f"0x{word:08X}  {names['material']} / {names['sub']}  floor {names['floor']}", DIM))
    return rows


class GroundPanel:
    WIDTH = 430.0

    def __init__(self, style, view, contact=None):
        self.style, self.view, self.contact = style, view, contact
        self.enabled, self.origin = False, (16.0, 300.0)
        self.candidates = True                 # the unconfirmed live contact fields (see CONTACT_CANDIDATES)

    def rows(self):
        view, rows = self.view, []
        rows.append(("Scene", f"{safe_string(MAP_TYPE) or '?'} / {safe_string(MAP_NAME) or '?'}", TEXT))
        position = game.player_position()
        grounds = view.grounds
        if grounds is not None:
            grounds.update(view.frames)
            point = grounds.link
            rows.append(("Last valid ground", "  ".join(f"{v:.2f}" for v in point) if point else "n/a",
                         theme.MARK_GROUND_AIR if grounds.link_airborne else theme.MARK_GROUND))
            rows.append(("  updating", "no (in the air / not allowed)" if grounds.link_airborne else "yes", DIM))
            if grounds.link_yaw is not None:
                rows.append(("  facing", f"{grounds.link_yaw:.1f} deg", theme.MARK_GROUND))
        found = game.flag_address("PlayerSavePos", "vector3f")
        if found:
            rows.append(("PlayerSavePos", "  ".join(f"{v:.2f}" for v in game.floats(found[0], 3)), theme.MARK_SAVE))
            from .world import save_angle
            angle = save_angle()
            if angle is not None:
                rows.append(("  facing (AngleYDegree)", f"{angle:.1f} deg", theme.MARK_SAVE))
        if self.contact is not None:
            rows += [(name, value, BLUE) for name, value in self.contact.rows()]
        if self.candidates:
            rows += contact_rows()
        if view.ground_info is not None and position:
            # request=True: this panel is the only UI that may start the offline collision builder.
            view.ground_info.under(position, scene=view.scene(), request=True)
            rows += [(name.replace("Ground ", "Static "), value, GOLD if index == 0 else TEXT)
                     for index, (name, value) in enumerate(view.ground_info.rows())]
        return rows

    def draw(self, highlight=False):
        if not self.enabled and not highlight:
            return
        rows = self.rows()
        style, (x, y) = self.style, self.origin
        height = 34 + 19 * len(rows)
        theme.panel(x, y, x + self.WIDTH, y + height, theme.PANEL, 8)
        if highlight:
            theme.outline(x - 5, y - 5, x + self.WIDTH + 5, y + height + 5, 10, BLUE, 2.0)
        style.text((x + 14, y + 8), GOLD, "Ground", 17, shadow=theme.SHADOW)
        for index, (name, value, color) in enumerate(rows):
            top = y + 30 + 19 * index
            style.text((x + 14, top), DIM, style.fit(name, 140, 14), 14, shadow=theme.SHADOW)
            style.text((x + 160, top), color, style.fit(value, self.WIDTH - 174, 14), 14, shadow=theme.SHADOW)
