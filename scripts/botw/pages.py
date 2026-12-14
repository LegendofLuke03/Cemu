"""Full-screen pages of the BotW menu (see botw.theme.Menu): the inventory as an icon grid and the compendium.

Both show the pictures decoded from the user's own dump (botw.assets) and draw a plain placeholder without them.
Only the visible cells are drawn. Names are made from the actor names: the game's own item names are not decoded.
"""
import math
import re

from cemu import overlay
from ww import menu as base
from ww.menu import Action, Field, Text
from . import calls, editor, form as forms, game, theme
from .theme import BAD, BLUE, CELL, DIM, FAINT, GOLD, LOCK, OK, RULE, RULE_FAINT, RULE_SOFT, TEXT

AGE = 6                                                 # frames an inventory reading is shown for
LEFT, RIGHT, TOP, BOTTOM = 36.0, 1244.0, 118.0, 642.0   # the page's panels
SPLIT = 884.0                                           # between the grid and the details
INVENTORY = "Inventory list"                            # key of the folder that lists the same items
TABS = (("Weapons", (game.SWORD,)), ("Bows", (game.BOW,)), ("Shields", (game.SHIELD,)), ("Arrows", (game.ARROW,)),
        ("Armor", game.ARMOR), ("Materials", (game.MATERIAL,)), ("Food", (game.FOOD,)),
        ("Key items", (game.KEY_ITEM,)))
KIND_TAB = {kind: label for label, kinds in TABS for kind in kinds}
# The Sheikah Slate tab: what the game checks to give the slate's map and its runes (IsGet_ bool flags; their
# pause-menu icons are item icons in decode/icons, those without one get a badge)
SLATE = (("Map", "IsGet_PortableUnit", None, "MAP"), ("Paraglider", "IsGet_PlayerStole2", "PlayerStole2", ""),
         ("Remote Bomb", "IsGet_Obj_RemoteBomb", "Obj_RemoteBombBall", ""),
         ("Remote Bomb +", "IsGet_Obj_RemoteBombLv2", "Obj_RemoteBombBall2", ""),
         ("Round bomb", "IsGet_Obj_RemoteBombBall", "Obj_RemoteBombBall", ""),
         ("Square bomb", "IsGet_Obj_RemoteBombCube", "Obj_RemoteBombCube", ""),
         ("Round bomb +", "IsGet_Obj_RemoteBombBall2", "Obj_RemoteBombBall2", ""),
         ("Square bomb +", "IsGet_Obj_RemoteBombCube2", "Obj_RemoteBombCube2", ""),
         ("Magnesis", "IsGet_Obj_Magnetglove", "Obj_Magnetglove", ""),
         ("Stasis", "IsGet_Obj_StopTimer", "Obj_StopTimer", ""),
         ("Stasis +", "IsGet_Obj_StopTimerLv2", "Obj_StopTimerLv2", ""),
         ("Cryonis", "IsGet_Obj_IceMaker", "Obj_IceMaker", ""), ("Camera", "IsGet_Obj_Camera", "Obj_Camera", ""),
         ("Sheikah Sensor", "IsGet_Obj_SheikSensor", None, "SENSOR"),
         ("Sheikah Sensor +", "IsGet_Obj_SheikSensorLv2", None, "SENSOR+"),
         ("Hyrule Compendium", "IsGet_Obj_PictureBook", None, "BOOK"), ("Album", "IsGet_Obj_Album", None, "ALBUM"),
         ("amiibo", "IsGet_Obj_AmiiboItem", "Obj_AmiiboItem", ""),
         ("Slate upgrade", "IsGet_Obj_SheikPadLv2", None, "SLATE+"),
         ("Master Cycle Zero", "IsGet_Obj_Motorcycle", "Obj_Motorcycle", ""),
         ("Travel Medallion", "IsGet_Obj_WarpDLC", None, "WARP"))


class SlateEntry:
    """One Sheikah Slate ability: its IsGet_ flag (a bool: the byte at the flag +7, game.FLAG_KINDS)."""

    def __init__(self, label, flag, icon, badge):
        self.label, self.flag, self.icon, self.badge = label, flag, icon, badge

    def address(self):
        found = game.flag_address(self.flag, "bool")
        return found[0] if found else None

    def get(self):
        """True / False, or None when the flag is not loaded."""
        from cemu import memory
        at = self.address()
        return None if at is None else bool(memory.read_u8(at))

    def set(self, on):
        """Through the game's flag setter, so the save keeps it (game.set_flag)."""
        message = game.set_flag("bool", 1 if on else 0, name=self.flag)
        return f"{self.label}: {'on' if on else 'off'} ({self.flag})" + (
            "  (not saved)" if "not saved" in message else "")


SLATE_ENTRIES = [SlateEntry(*row) for row in SLATE]
# Weapon modifier bits as documented by the BotW decompilation project; not checked in this build
MODIFIERS = ((0x1, "Attack up"), (0x2, "Durability up"), (0x4, "Critical hit"), (0x8, "Long throw"),
             (0x10, "Multi shot"), (0x20, "Zoom"), (0x40, "Quick shot"), (0x80, "Shield surf"), (0x100, "Guard up"))
CATEGORIES = ("Creatures", "Monsters", "Materials", "Equipment", "Treasure")
MONSTERS = {"Enemy", "EnemySwarm", "GelEnemy", "GiantEnemy", "LastBoss", "Sandworm", "SiteBoss", "Guardian", "Dragon"}


def label(name):
    """A readable form of an actor name: Animal_LittleBird_A -> Little Bird A."""
    family, _line, rest = name.partition("_")
    if rest and family in ("Weapon", "Item", "Enemy", "Animal", "Obj", "Npc"):
        name = rest
    name = re.sub(r"^GameRom|Get(?=_|$)", "", name) or name
    return re.sub(r"_|(?<=[a-z])(?=[A-Z0-9])", " ", name)


def category(name, profile):
    """The compendium category of an actor, from its name, else its profile."""
    if name.startswith("Weapon_") or profile.startswith("Weapon") or name.endswith(("Arrow", "Arrow_A")):
        return "Equipment"
    if name.startswith(("TBox_", "Obj_Mineral_")):
        return "Treasure"
    if name.startswith(("Animal_", "GameRomHorse", "Item_FishGet_", "Item_InsectGet_", "Npc_")):
        return "Creatures"
    if name.startswith(("Item_", "BeeHome")):
        return "Materials"
    if name.startswith("Enemy_") or profile in MONSTERS:
        return "Monsters"
    return "Creatures" if profile in ("Prey", "Horse", "NPC", "CapturedActor") else "Materials"


def modifier(item):
    names = [text for bit, text in MODIFIERS if item.modifier & bit]
    if not item.modifier:
        return "none"
    plus = "+" if item.modifier & 0x80000000 else ""
    return f"{' '.join(names) or hex(item.modifier)}{plus}  {item.modifier_value}"


class ItemField(Field):
    """The value of one inventory record. Reads come from the last reading of the whole inventory; writes check
    the list and the record again, and are refused for anything that does not look right (game.Pouch.write)."""

    def __init__(self, pouch, item, life):
        super().__init__(item.name, item.address, "s32", lo=0, hi=item.value_max, key=f"{item.slot}:{item.name}")
        self.pouch, self.slot, self.name, self.life = pouch, item.slot, item.name, life
        self.weapon = item.type in game.WEAPONS
        self.fmt = self.durability if self.weapon else None

    @property
    def label(self):
        item = self.item()
        return ("* " if item and item.equipped else "") + self.name

    def durability(self, value):
        return f"({value / 100:g} / {self.life})" if self.life else f"({value / 100:g})"

    def item(self, max_age=AGE):
        return self.pouch.find(self.slot, self.name, max_age)

    def problem(self):
        item = self.item()
        return self.pouch.refusal(item) if item else self.pouch.problem or "the item is no longer there"

    @property
    def lockable(self):
        return not self.problem()

    def editable(self):
        return not self.problem()

    def address(self):
        item = self.item()
        return item.address if item else None

    def read(self):
        item = self.item()
        return item.value if item else None

    def write(self, value):
        self.pouch.write(self.slot, self.name, value)
        try:                                     # the game copies the inventory into its save flags (PorchItem_*)
            calls.update_pouch()
        except RuntimeError:
            pass                                 # no guest calls: the value is in memory only

    def activate(self, menu):
        problem = self.problem()
        if problem:
            menu.toast(f"Read only: {problem}", base.C_ERR)
        else:
            self.pouch.refresh()
            menu.begin_edit(self)


def in_tab(kinds, kind):
    """Records with an impossible type are shown (read only) under the key items."""
    return kind in kinds or game.KEY_ITEM in kinds and kind not in KIND_TAB


def item_rows(pouch, actors, kinds):
    """The same items as list rows; their keys are those the grid uses for locks and watches."""
    rows = [ItemField(pouch, item, actors.get(item.name, {}).get("generalLife"))
            for item in pouch.refresh(AGE) if in_tab(kinds, item.type)]
    return rows or [Text(pouch.problem or "Empty")]


class Open(Action):
    """A menu row that opens a page."""

    def __init__(self, label, page, text):
        super().__init__(label, None)
        self.page, self.text = page, text

    def value_text(self):
        return self.text

    def activate(self, menu):
        menu.show(self.page)


class Grid:
    """What the pages share: tabs, a cell cursor that remembers its place per tab, and the frame around them."""
    title, columns, rows, tabs = "", 1, 1, ()

    def __init__(self, style, assets):
        self.style, self.assets, self.tab = style, assets, 0
        self.places = [0] * len(self.tabs)

    def opened(self):
        pass

    def entries(self):
        return []

    @property
    def place(self):
        return max(0, min(self.places[self.tab], len(self.entries()) - 1))

    def first(self):
        """Index of the first visible entry: whole pages."""
        page = self.columns * self.rows
        return self.place // page * page

    def selected(self):
        entries = self.entries()
        return entries[self.place] if entries else None

    def turn(self, step):
        self.tab = (self.tab + step) % len(self.tabs)

    def move(self, pad):
        count, across, page = len(self.entries()), self.columns, self.columns * self.rows
        if not count:
            return
        place = self.place
        if pad.hit("Right", True):
            place = (place + 1) % count
        if pad.hit("Left", True):
            place = (place - 1) % count
        if pad.hit("Down", True):
            if place // across == (count - 1) // across:
                place %= across                                          # the last row: to the first one
            else:
                place = min(count - 1, place + across)
        if pad.hit("Up", True):
            place = place - across if place >= across else min(count - 1, (count - 1) // across * across + place)
        if pad.hit("ZR", True):
            place = min(count - 1, place + page)
        if pad.hit("ZL", True):
            place = max(0, place - page)
        self.places[self.tab] = place

    # -------------------------------------------------------------------------------- drawing
    def frame(self, menu, status, prompts, warning=""):
        style = self.style
        overlay.rect_filled((0, 0), (1280, 720), theme.SHADE)
        width = style.text((LEFT + 6, 16), TEXT, self.title, 36, "Special")
        shown = style.fit(status, RIGHT - LEFT - width - 70, 18)            # the status takes what the title leaves
        status_width = style.measure(shown, 18)
        overlay.line((LEFT + width + 26, 38), (RIGHT - max(250, status_width + 20), 38), RULE_FAINT, 1.0)
        style.text((RIGHT - 6, 26), DIM, shown, 18, align=1.0)
        self.draw_tabs()
        split = getattr(self, "split", SPLIT)
        theme.panel(LEFT, TOP, split - 8, BOTTOM)
        theme.panel(split + 4, TOP, RIGHT, BOTTOM)
        end = style.prompts(LEFT + 6, 672, prompts, 17, RIGHT)
        if warning and end < RIGHT - 120:
            style.text((RIGHT - 6, 663), BAD, style.fit(warning, RIGHT - end - 20, 16), 16, align=1.0)

    def finish(self, menu):
        """The newest message, over the header."""
        menu.draw_toasts(20, 400, 1)

    def draw_tabs(self):
        style, size, middle = self.style, 19, 90
        names = [tab[0] if isinstance(tab, tuple) else tab for tab in self.tabs]
        x = style.button(LEFT + 4, middle, "L", 30, RULE) + 12
        end = RIGHT - 46
        style.button(end + 6, middle, "R", 30, RULE)
        widths = [style.measure(name, size) for name in names]
        gap = max(8.0, min(44.0, (end - x - sum(widths)) / max(1, len(names))))
        for index, (name, width) in enumerate(zip(names, widths)):
            active = index == self.tab
            left = x + gap / 2
            style.text((left, middle - 10), GOLD if active else DIM, name, size)
            if active:
                overlay.line((left - 4, middle + 15), (left + width + 4, middle + 15), GOLD, 1.5)
                theme.lozenge(left + width / 2, middle + 15, 4, GOLD)
            x += width + gap

    def draw_note(self, lines):
        middle = (LEFT + SPLIT) / 2
        theme.mark(middle, 330, 26, RULE_SOFT)
        for index, line in enumerate(lines):
            self.style.text((middle, 376 + 26 * index), DIM, line, 20, align=0.5)

    def placeholder(self, name, x0, y0, x1, y1, waiting):
        """A cell without its picture: the actor's name, or just a mark while the picture is still loading."""
        middle = (x0 + x1) / 2
        if waiting:
            theme.mark(middle, (y0 + y1) / 2, 11, FAINT)
            return
        for index, line in enumerate(self.style.wrap(label(name), x1 - x0 - 2, 13, lines=2)):
            self.style.text((middle, y0 + 15 + 13 * index), DIM, line, 13, align=0.5)

    def draw_rows(self, rows, y, bottom):
        """(label, value, colour) rows of the details panel; returns the y below them."""
        style, left, right = self.style, SPLIT + 24, RIGHT - 20
        for name, value, color in rows:
            if y + 24 > bottom:
                break
            style.pair(left, right, y, name, value, 17, DIM, color)
            overlay.line((left, y + 23), (right, y + 23), RULE_FAINT, 1.0)
            y += 27
        return y

    def draw_name(self, name, y):
        style, middle, width = self.style, (SPLIT + 4 + RIGHT) / 2, RIGHT - SPLIT - 40
        style.text((middle, y), TEXT, style.fit(label(name), width, 25), 25, align=0.5)
        style.text((middle, y + 30), DIM, style.fit(name, width, 16), 16, align=0.5)
        theme.rule(SPLIT + 22, RIGHT - 18, y + 60)


POUCH_WATCH = "Pouch Flags"


class InventoryPage(Grid):
    """The live inventory as icons. A opens the item editor, Y locks the value, R held watches it."""
    title, columns, rows, tabs = "Inventory", 10, 6, TABS + (("Sheikah Slate", ()), ("Pouch Flags", ()))
    CELL_SIZE, STEP, X0, Y0 = 74, 82, LEFT + 14, TOP + 18

    # Pouch Flags: (label, flag, item type, the flag's own range in gamedata: what the game starts with, its maximum)
    SLOTS = (("Weapon slots", "WeaponPorchStockNum", game.SWORD, 8, 20),
             ("Bow slots", "BowPorchStockNum", game.BOW, 5, 14),
             ("Shield slots", "ShieldPorchStockNum", game.SHIELD, 4, 20))
    SORTS = (("Weapons", "SortTypeWeaponPouch"), ("Bows", "SortTypeBowPouch"), ("Shields", "SortTypeShieldPouch"),
             ("Armor", "SortTypeArmorPouch"))
    # Counts: (label, flag, the flag's maximum in gamedata, step, what to know). The game writes the two marked ones
    # from the item's own count when that item is added (uiPauseMenuDataMgr: addToPouch), and clears them when the pouch is set up.
    ITEM_COUNT = "The game copies it from the item's own amount when you get one: edit the item to keep a change"
    COUNTS = (("Rupees", "CurrentRupee", 999999, 10, "Saved"), ("Mons", "CurrentMamo", 999999, 10, "Saved"),
              ("Korok seeds", "KorokNutsNum", 999, 1, ITEM_COUNT),
              ("Koroks found", "HiddenKorok_Number", 900, 1, "Saved"),
              ("Spirit Orbs", "DungeonClearSealNum", 124, 1, ITEM_COUNT))
    # What the game forbids for a while (all unsaved): (label, flag, True when a stage load turns it off). X holds one
    # on or off. Saving and warping each need every one of their flags off (gdtSpecialFlags: isSaveProhibited, ...)
    PROHIBITIONS = (("Hold", "CarryProhibition", True), ("Trash", "TrashProhibition", True),
                    ("Eat", "EatProhibition", True), ("Use", "UseProhibition", True),
                    ("Change equipment", "ChangeEquipProhibition", True),
                    ("Champion abilities", "HeroSoulProhibition", True),
                    ("Save", "SaveProhibition", False), ("Save (area)", "SaveProhibitionArea", True),
                    ("Warp", "WarpProhibition", False), ("Warp (area)", "WarpProhibitionArea", True),
                    ("Warp (Vah Rudania)", "WarpProhibitionArea_Fire_Relic", True))

    def on_slate(self):
        return self.tab == len(TABS)

    def on_flags(self):
        return self.tab == len(TABS) + 1

    def __init__(self, pouch, style, assets, actors):
        super().__init__(style, assets)
        self.pouch, self.actors, self.serial = pouch, actors, -1
        self.groups = [[] for _tab in TABS]
        self.session = None                                  # botw.editor.Session: Plus opens the item editor
        self.form = self.flags_form = None
        self.flags_left, self.flags_cursor = False, 0        # Pouch Flags: on the live rows (ZL), and which one

    def opened(self):
        self.pouch.refresh()

    def entries(self):
        if self.on_slate():
            return SLATE_ENTRIES
        if self.on_flags():
            return []
        if self.serial != self.pouch.serial:
            self.serial = self.pouch.serial
            self.groups = [[item for item in self.pouch.items if in_tab(kinds, item.type)] for _label, kinds in TABS]
        return self.groups[self.tab]

    def life(self, item):
        return self.actors.get(item.name, {}).get("generalLife")

    def field(self, item):
        return ItemField(self.pouch, item, self.life(item))

    def path(self, item):
        return INVENTORY, TABS[self.tab][0], f"{item.slot}:{item.name}"

    def editor_fields(self, item):
        """The item editor: every field writes through the session, which then lets the game rebuild and save."""
        session, pouch = self.session, self.pouch
        current = lambda: pouch.find(item.slot, session.target[1], AGE) or item       # noqa: E731
        weapon, life = item.type in game.WEAPONS, self.life(item) or 0
        fields = [forms.Number("Value" if not weapon else "Durability x100", lambda: current().value,
                               lambda v: (pouch.write(item.slot, session.target[1], v), session.changed("Value written")),
                               0, item.value_max, 100 if weapon else 1, 10,
                               fmt=(lambda v: f"{v}  ({v / 100:g} / {life})") if weapon else None)]
        same = session.change_names(item.type) or [item.name]
        fields.append(forms.Choice(
            "Change to", lambda: session.target[1], session.change, lambda: same,
            picker=lambda: ("Change to", [], "icons", session.target[1],
                            [(tab, [(n, n, label(n)) for n in names]) for tab, names in session.change_lists()]),
            note="Left / Right: the next item of its tab. A: the pictures, L / R: the other categories (the "
                 "item moves to that tab)"))
        fields.append(forms.TextField("Name", lambda: session.target[1], session.rename,
                                      note="Any actor name in ActorInfo (A: keyboard)"))
        if weapon:
            for bit, text in game.MODIFIER_BITS:
                fields.append(forms.Toggle(text, lambda bit=bit: bool(current().modifier & bit),
                                           lambda on, bit=bit: session.set_bit(bit, on)))
            fields.append(forms.Number("Modifier value", lambda: current().modifier_value,
                                       session.set_modifier_value, 0, game.S32_MAX, 1, 10,
                                       note="Hold Y for steps of 10; A types a number (up to 2147483647)"))
        place = lambda: self.place_in_group(current())                                  # noqa: E731

        def tab_text(value):
            choices = pouch.tab_choices(current())
            index = int(value) - 1
            label = choices[index]["label"] if 0 <= index < len(choices) else "?"
            return f"{value} / {len(choices)}  ({label})"
        fields += [forms.Number("Place in category", lambda: place() + 1, lambda v: session.move(v - 1 - place()),
                                1, 420, 1, 5),
                   forms.Number("Tab", lambda: pouch.choice_of(current()) + 1, lambda v: session.move_to_tab(v - 1),
                                1, 60, 1, 1, fmt=tab_text,
                                note="Any tab of the game's tab bar, or a category with no tab yet. Another "
                                     "category holds it until the game sorts (a pickup, Sort)."),
                   forms.Toggle("Allow names not in ActorInfo", lambda: session.allow_unknown,
                                lambda on: setattr(session, "allow_unknown", on)),
                   forms.Toggle("Switch to any category", lambda: session.any_category,
                                lambda on: setattr(session, "any_category", on),
                                note="On: Left / Right on Change to go to any category; the type follows the "
                                     "new actor. Unequip first"),
                   forms.Button("Rebuild tabs and save (game)", lambda: session.changed("Rebuilding") or "")]
        return fields

    @staticmethod
    def flag_value(name, kind):
        found = game.flag_address(name, kind)
        if found is None:
            return None
        from cemu import memory
        return bool(memory.read_u8(found[0])) if kind == "bool" else memory.read_s32(found[0])

    def set_slots(self, place):
        """Every slot count to what the game starts with (place 3) or to its maximum (place 4)."""
        return ", ".join(game.set_flag("s32", row[place], name=row[1]) for row in self.SLOTS)

    def flag_fields(self):
        """The Pouch Flags tab: slot counts, rupees and other counts, the list counts, discovered tabs, sort
        order, what the game prohibits and a few loose flags."""
        pouch = self.pouch
        fields = [forms.Number(text, lambda n=name: self.flag_value(n, "s32"),
                               lambda v, n=name: game.set_flag("s32", v, name=n), low, high, 1, 5,
                               note=f"{name}, {low} to {high} (the flag's own range). Hestu keeps track of his "
                                    f"upgrades in other flags")
                  for text, name, _kind, low, high in self.SLOTS]
        fields += [forms.Button("Maximum slots (20 / 14 / 20)", lambda: self.set_slots(4)),
                   forms.Button("Starting slots (8 / 5 / 4)", lambda: self.set_slots(3))]
        fields += [forms.Number(text, lambda n=name: self.flag_value(n, "s32"),
                                lambda v, n=name: game.set_flag("s32", v, name=n), 0, high, step, 10,
                                note=f"{name}, 0 to {high}. {note}")
                   for text, name, high, step, note in self.COUNTS]
        fields += [forms.Number("mCount0 (items, +0x54)", lambda: pouch.count("mCount0"),
                                lambda v: pouch.set_count("mCount0", v),
                                -1000, 1000, 1, 10, note="The item list's count. The game trusts it: set by hand "
                                                         "for inventory glitch research (no rebuild)"),
                   forms.Number("mCount1 (free, +0x64)", lambda: pouch.count("mCount1"),
                                lambda v: pouch.set_count("mCount1", v),
                                -1000, 1000, 1, 10, note="The free records list's count (written as given)")]
        fields += [forms.Toggle(f"Tab found: {text}", lambda i=i: game.get_bool_array("IsOpenItemCategory", i),
                                lambda on, i=i: game.set_bool_array("IsOpenItemCategory", i, on),
                                note=f"IsOpenItemCategory[{i}]: the game turns it on with the first item of the "
                                     f"category; off hides the tab")
                   for i, text in enumerate(game.CATEGORY_NAMES)]
        fields += [forms.Toggle(f"Sort type: {text}", lambda n=name: self.flag_value(n, "bool"),
                                lambda on, n=name: game.set_flag("bool", int(on), name=n),
                                note=f"{name}: which of its two orders the next Sort uses (the game flips it)")
                   for text, name in self.SORTS]
        fields += [forms.Toggle(f"Prohibit: {text}", lambda n=name: self.flag_value(n, "bool"),
                                lambda on, n=name: game.set_flag("bool", int(on), name=n),
                                note=f"{name}. Not saved; " + ("turned off whenever a stage loads" if resets else
                                                               "stays until an event changes it")
                                + ". X locks it on or off")
                   for text, name, resets in self.PROHIBITIONS]
        for text, name, note in (
                ("Temporary bow slot", "IsTempAddBowPouch", "Saved. Known by its name only: not tested"),
                ("Pouch full: swapping", "InterchangeGetItemFullPouch", "Not saved. Known by its name only: not tested"),
                ("Holding guide seen", "Guide_PouchCarringMode", "Saved. Known by its name only: not tested")):
            fields.append(forms.Toggle(text, lambda n=name: self.flag_value(n, "bool"),
                                       lambda on, n=name: game.set_flag("bool", int(on), name=n),
                                       note=f"{name}. {note}"))
        for field in fields:                                    # a flag that is not loaded reads n/a, not off
            if isinstance(field, forms.Toggle):
                field.text = lambda f=field: {None: "n/a", True: "ON", False: "off"}[f.get()]
        return fields

    def flag_rows(self):
        """The left panel of the Pouch Flags tab: what is carried against the slots, and the list counts."""
        pouch, rows = self.pouch, []
        pouch.refresh(AGE)                                  # a watched row is read with the menu closed too
        for text, name, kind, _low, _high in self.SLOTS:
            held, slots = sum(item.type == kind and item.owned for item in pouch.items), self.flag_value(name, "s32")
            rows.append((f"{text} used", f"{held} / {slots if slots is not None else 'n/a'}",
                         BAD if slots is not None and held > slots else TEXT))
        used, free = pouch.count("mCount0"), pouch.count("mCount1")
        show = lambda value: "n/a" if value is None else str(value)                     # noqa: E731
        rows += [("Records in the item list", str(len(pouch.items)), TEXT),
                 ("mCount0", show(used), BAD if used is not None and used != len(pouch.items) else TEXT),
                 ("mCount1", show(free), TEXT)]
        if used is not None and free is not None:
            rows.append(("mCount0 + mCount1", f"{used + free} / {game.POUCH_MAX}",
                         TEXT if used + free == game.POUCH_MAX else BAD))
        return rows

    def ready_flags_form(self, menu):
        if self.flags_form is None:
            self.flags_form = forms.Form(menu, self.style, self.assets)
        self.flags_form.active = not self.flags_left
        self.flags_form.set_fields(self.flag_fields())
        self.flags_form.watched = {pin[0][2] for pin in menu.pins if tuple(pin[0][:2]) == (POUCH_WATCH, "field")}
        return self.flags_form

    def watch_node(self, part, label):
        """A Watches-panel row for a live row (part "info") or a field (part "field") of the Pouch Flags tab."""
        if part == "info":
            return base.Text(label, lambda: next((row[1] for row in self.flag_rows() if row[0] == label), "n/a"),
                             key=label)
        field = next((f for f in self.flag_fields() if f.label == label), None)
        return base.Text(label, field.text if field is not None else lambda: "not shown now", key=label)

    def resolve(self, path):
        """Watches of the Pouch Flags tab, also from the last run: (POUCH_WATCH, "info" / "field", label)."""
        if len(path) == 3 and path[0] == POUCH_WATCH and path[1] in ("info", "field"):
            return self.watch_node(path[1], path[2])
        return None

    def watch_flag_row(self, menu, part, label):
        menu.toggle_pin(self.watch_node(part, label), (POUCH_WATCH, part, label))

    def handle_flags(self, menu):
        form = self.ready_flags_form(menu)
        if form.overlay is None:
            kind, name = menu.shoulder.update(menu.pad)
            if menu.pad.hit("B"):
                menu.leave()
                return
            if kind == "tap":
                self.turn(1 if name == "R" else -1)
                return
            if menu.pad.hit("ZL"):
                self.flags_left = not self.flags_left
                return
            watch = kind == "hold" and name == "R"
            if self.flags_left:
                rows = self.flag_rows()
                step = (1 if menu.pad.hit("Down", True) else 0) - (1 if menu.pad.hit("Up", True) else 0)
                self.flags_cursor = (min(self.flags_cursor, len(rows) - 1) + step) % len(rows)
                if watch:
                    self.watch_flag_row(menu, "info", rows[self.flags_cursor][0])
                return
            if watch:
                field = form.fields[form.index]
                if isinstance(field, forms.Button):
                    menu.toast(f"{field.label}: nothing to watch", theme.BAD)
                else:
                    self.watch_flag_row(menu, "field", field.label)
                return
        form.handle(menu.pad)

    def draw_flags(self, menu):
        prompts = ([("Pad", "Row"), ("R held", "Watch"), ("ZL", "Change column")] if self.flags_left else
                   [("Pad", "Field / change"), ("A", "Toggle / type"), ("X", "Lock"), ("R held", "Watch"),
                    ("ZL", "Live column")])
        self.frame(menu, "live", prompts + [(("L", "R"), "Category"), ("B", "Back")], self.pouch.warning)
        left, right, y = LEFT + 22, SPLIT - 30, TOP + 18
        watched = {tuple(pin[0]) for pin in menu.pins}
        for index, (name, value, color) in enumerate(self.flag_rows()):
            if self.flags_left and index == self.flags_cursor:
                theme.fill(left - 8, y - 3, right + 8, y + 25, 4, theme.fade(GOLD, 0.14 + 0.06 * menu.pulse))
                theme.outline(left - 8, y - 3, right + 8, y + 25, 4, GOLD, 1.2)
            if (POUCH_WATCH, "info", name) in watched:
                overlay.circle_filled((left - 14, y + 10), 3.5, BLUE)
            self.style.text((left, y), DIM, name, 18)
            self.style.text((right, y), color, value, 18, align=1.0)
            overlay.line((left, y + 25), (right, y + 25), RULE_FAINT, 1.0)
            y += 29
        form = self.ready_flags_form(menu)
        form.draw(SPLIT + 24, TOP + 18, RIGHT - 20, BOTTOM - 44, "Pouch flags")
        form.draw_overlay(menu.pulse)
        self.finish(menu)

    def apply_locks(self):
        """The Pouch Flags tab's locks (X), every frame and with the page closed too."""
        if self.flags_form is not None:
            self.flags_form.apply_locks()

    def edited(self):
        target = self.session.target if self.session is not None else None
        return self.pouch.find(*target, max_age=AGE) if target else None

    def follow(self, item):
        """Show the tab and cell of the edited item (it moves when it becomes another kind of item)."""
        for index, (_label, kinds) in enumerate(TABS):
            if in_tab(kinds, item.type):
                self.tab = index
                group = self.entries()
                self.places[index] = next((i for i, entry in enumerate(group) if entry.slot == item.slot),
                                          self.places[index])
                return

    def place_in_group(self, item):
        group = [entry for entry in self.pouch.items
                 if game.KIND_GROUP.get(entry.type) == game.KIND_GROUP.get(item.type)]
        return next((i for i, entry in enumerate(group) if entry.slot == item.slot), 0)

    def handle(self, menu):
        pad = menu.pad
        self.pouch.refresh(AGE)
        if self.form is None:
            self.form = forms.Form(menu, self.style, self.assets)
        if menu.editor is not None:
            menu.handle_edit()
            return
        if self.on_flags():
            self.handle_flags(menu)
            return
        if self.form.active or self.form.overlay is not None:
            item = self.edited()
            if item is None or self.pouch.refusal(item):
                self.form.active, self.form.overlay = False, None
                menu.toast("The edited item is gone", base.C_ERR)
            else:
                self.follow(item)
                self.form.set_fields(self.editor_fields(item))
                self.form.handle(pad)
                return
        kind, name = menu.shoulder.update(pad)
        if pad.hit("B"):
            menu.leave()
            return
        if kind == "tap":
            self.turn(1 if name == "R" else -1)
        self.move(pad)
        item = self.selected()
        if item is None:
            return
        if self.on_slate():
            if pad.hit("A"):
                state = item.get()
                try:
                    menu.toast(item.set(not state), base.C_OK) if state is not None else \
                        menu.toast(f"{item.flag} is not loaded", base.C_ERR)
                except RuntimeError as error:
                    menu.toast(str(error), base.C_ERR)
            elif pad.hit("X") and item.address() is not None:
                menu.copy(f"0x{item.address():08X}")
            return
        if kind == "hold" and name == "R":
            menu.toggle_pin(self.field(item), self.path(item))
        if (pad.hit("A") or pad.hit("Plus")) and self.session is not None:
            refused = self.pouch.refusal(item)
            if refused:
                menu.toast(f"Read only: {refused}", base.C_ERR)
            else:
                self.session.edit(item)
                self.form.set_fields(self.editor_fields(item))
                self.form.active, self.form.index = True, 0
        elif pad.hit("Y"):
            field = self.field(item)
            problem = field.problem()
            if problem and self.path(item) not in menu.locks:
                menu.toast(f"Read only: {problem}", base.C_ERR)
            else:
                menu.toggle_lock(field, self.path(item))
        elif pad.hit("X"):
            menu.copy(f"0x{item.address:08X}")

    def draw(self, menu):
        if self.on_flags():
            self.draw_flags(menu)
            return
        entries = self.entries()
        item, first, page = self.selected(), self.first(), self.columns * self.rows
        status = f"{self.place + 1} / {len(entries)}" if entries else "0"
        if len(entries) > page:
            status += f"   page {first // page + 1} / {(len(entries) - 1) // page + 1}"
        if self.on_slate():
            prompts = [("A", "On / off"), ("X", "Copy address"), (("L", "R"), "Category"), ("B", "Back")]
        elif menu.editor is not None:
            prompts = theme.EDIT_PROMPTS
        elif self.form is not None and self.form.active:
            prompts = [("Pad", "Field / change"), ("Y", "Hold: bigger steps"), ("A", "Toggle / type / pick"),
                       ("B", "Done")]
        else:
            prompts = [("A", "Item editor"), ("Y", "Lock"), ("X", "Copy address"), ("R", "Hold: watch"),
                       (("L", "R"), "Category"), (("ZL", "ZR"), "Page"), ("B", "Back")]
        self.frame(menu, status, prompts, "Read only" if self.pouch.problem else self.pouch.warning)
        if not entries:
            self.draw_note(self.style.wrap(self.pouch.problem or "Nothing here", 700, 20))
        for index, entry in enumerate(entries[first:first + page]):
            x = self.X0 + index % self.columns * self.STEP
            y = self.Y0 + index // self.columns * (self.STEP + 2)
            self.draw_cell(menu, entry, x, y, entry is item)
        if len(entries) > page:
            menu.scroll_bar(SPLIT - 15, self.Y0, BOTTOM - 18, first, page, len(entries))
        editing = self.form is not None and (self.form.active or self.form.overlay is not None)
        if self.on_slate():
            if item is not None:
                self.draw_slate_details(item)
        elif editing and self.edited() is not None:
            self.draw_editor(menu, self.edited())
        elif item is not None:
            self.draw_details(menu, item)
        if self.form is not None:
            self.form.draw_overlay(menu.pulse)
        self.finish(menu)

    def draw_editor(self, menu, item):
        middle = (SPLIT + 4 + RIGHT) / 2
        if not self.assets.draw_icon(self.session.target[1], (middle - 34, TOP + 14), (middle + 34, TOP + 82)):
            theme.mark(middle, TOP + 48, 18, RULE_SOFT)
        self.draw_name(self.session.target[1], TOP + 88)
        self.form.set_fields(self.editor_fields(item))
        self.form.draw(SPLIT + 24, TOP + 160, RIGHT - 20, BOTTOM - 44, "Item editor")

    def draw_slate_icon(self, entry, x0, y0, x1, y1, tint=theme.WHITE):
        if entry.icon:
            if not self.assets.draw_icon(entry.icon, (x0, y0), (x1, y1), tint):
                theme.mark((x0 + x1) / 2, (y0 + y1) / 2, 11, FAINT)        # still loading
            return
        middle, height = (x0 + x1) / 2, y1 - y0                        # no item icon: a Sheikah-blue badge
        theme.fill(x0 + 4, y0 + height * 0.25, x1 - 4, y1 - height * 0.25, 6, theme.fade(BLUE, 0.22))
        theme.outline(x0 + 4, y0 + height * 0.25, x1 - 4, y1 - height * 0.25, 6, BLUE, 1.2)
        shown, size = self.style.shrink(entry.badge or entry.label, x1 - x0 - 14, height * 0.22, 10)
        color = BLUE if tint == theme.WHITE else theme.fade(BLUE, 0.5)
        self.style.text((middle, (y0 + y1) / 2 - size / 2), color, shown, size, align=0.5)

    def draw_slate_cell(self, menu, entry, x, y, selected):
        side = self.CELL_SIZE
        right, bottom, state = x + side, y + side, entry.get()
        overlay.rect_filled((x, y), (right, bottom), CELL)
        if selected:
            theme.glow(x, y, right, bottom, menu.pulse, GOLD)
        else:
            overlay.rect((x, y), (right, bottom), theme.fade(BLUE, 0.7) if state else RULE_FAINT, 0, 1.0)
        self.draw_slate_icon(entry, x + 5, y + 2, right - 5, bottom - 8, theme.WHITE if state else 0x60FFFFFF)
        if state:
            theme.fill(x + 3, y + 3, x + 17, y + 17, 4, 0xD0101418)
            theme.lozenge(x + 10, y + 10, 5, OK)
        elif state is None:
            overlay.triangle_filled((right - 15, y + 4), (right - 4, y + 4), (right - 4, y + 15), BAD)

    def draw_slate_details(self, entry):
        middle, state = (SPLIT + 4 + RIGHT) / 2, entry.get()
        self.draw_slate_icon(entry, middle - 48, TOP + 18, middle + 48, TOP + 114)
        for side in (-1, 1):
            overlay.line((middle + side * 70, TOP + 66), (middle + side * 130, TOP + 66), RULE_FAINT, 1.0)
            theme.lozenge(middle + side * 64, TOP + 66, 3, RULE_SOFT)
        shown, size = self.style.shrink(entry.label, RIGHT - SPLIT - 50, 25, 16)
        self.style.text((middle, TOP + 122 + (25 - size) / 2), TEXT, shown, size, align=0.5)
        rows = [("State", "not loaded" if state is None else "ON" if state else "off",
                 BAD if state is None else OK if state else DIM),
                ("Flag", entry.flag, TEXT)]
        if entry.address() is not None:
            rows.append(("Address", f"0x{entry.address():08X}", DIM))
        y = self.draw_rows(rows, TOP + 170, BOTTOM - 80)
        for index, line in enumerate(self.style.wrap(
                "A switches what the game checks before it gives the slate this; the game reads it when it is "
                "next used (a rune, the map). Off takes it away.", RIGHT - SPLIT - 50, 15, lines=4)):
            self.style.text((SPLIT + 24, y + 10 + 19 * index), DIM, line, 15)

    def draw_cell(self, menu, item, x, y, selected):
        if isinstance(item, SlateEntry):
            self.draw_slate_cell(menu, item, x, y, selected)
            return
        style, side = self.style, self.CELL_SIZE
        right, bottom, weapon = x + side, y + side, item.type in game.WEAPONS
        overlay.rect_filled((x, y), (right, bottom), CELL)
        if selected:
            theme.glow(x, y, right, bottom, menu.pulse, BLUE if menu.editor is not None else GOLD)
        else:
            overlay.rect((x, y), (right, bottom), theme.fade(BLUE, 0.7) if item.equipped else RULE_FAINT, 0, 1.0)
        dye = item.value if item.type in game.ARMOR and 0 < item.value < 16 else 0
        tint = theme.WHITE if item.owned else 0x70FFFFFF
        if not self.assets.draw_icon(item.name, (x + 5, y + 2), (right - 5, bottom - 8), tint, dye):
            self.placeholder(item.name, x + 2, y, right - 2, bottom - 8, self.assets.has(item.name, dye=dye))
        if item.equipped:
            theme.fill(x + 3, y + 3, x + 17, y + 17, 4, 0xD0101418)
            theme.lozenge(x + 10, y + 10, 5, BLUE)
        path = self.path(item)
        if path in menu.locks:
            theme.lozenge(right - 10, y + 10, 5, LOCK)
        elif item.problem:
            overlay.triangle_filled((right - 15, y + 4), (right - 4, y + 4), (right - 4, y + 15), BAD)
        if any(pin[0] == path for pin in menu.pins):
            overlay.circle_filled((right - 10, y + 24), 3.5, BLUE)
        if weapon:
            life = self.life(item)
            number, part = f"{item.value / 100:.0f}", item.value / (life * 100) if life else 1.0
            theme.bar(x + 4, bottom - 6, right - 4, bottom - 3, part,
                      BAD if part <= 0.25 else BLUE if item.equipped else RULE)
        else:
            number = "" if item.type in game.ARMOR else f"x{item.value}"
        if number:
            style.text((right - 4, bottom - (29 if weapon else 23)), TEXT, style.fit(number, side - 10, 20, "NormalS"),
                       20, "NormalS", 1.0)

    def draw_details(self, menu, item):
        left, right, middle = SPLIT + 24, RIGHT - 20, (SPLIT + 4 + RIGHT) / 2
        actor, weapon = self.actors.get(item.name, {}), item.type in game.WEAPONS
        dye = item.value if item.type in game.ARMOR and 0 < item.value < 16 else 0
        box = middle - 48, TOP + 18, middle + 48, TOP + 114
        if not self.assets.draw_icon(item.name, box[:2], box[2:], dye=dye):
            theme.mark(middle, TOP + 66, 24, RULE_SOFT)
        for side in (-1, 1):
            overlay.line((middle + side * 70, TOP + 66), (middle + side * 130, TOP + 66), RULE_FAINT, 1.0)
            theme.lozenge(middle + side * 64, TOP + 66, 3, RULE_SOFT)
        self.draw_name(item.name, TOP + 122)
        kind = game.TYPES[item.type] if 0 <= item.type < len(game.TYPES) else str(item.type)
        rows, y, last = [("Type", kind, TEXT)], TOP + 194, BOTTOM - 122
        if weapon:
            life = actor.get("generalLife")
            for title, key in (("Attack", "attackPower"), ("Guard", "weaponCommonGuardPower")):
                if actor.get(key):
                    rows.append((title, str(actor[key]), TEXT))
            rows.append(("Durability", f"{item.value / 100:g} / {life or '?'}", TEXT))
            y = self.draw_rows(rows, y, last)
            if life:
                theme.bar(left, y - 5, right, y + 1, item.value / (life * 100), BLUE)
                y += 8
            rows = [("Modifier", modifier(item), BLUE if item.modifier else DIM)]
        elif item.type in game.ARMOR:
            rows.append(("Dye", str(item.value) if item.value else "none", TEXT))
        else:
            rows.append(("Quantity", str(item.value), TEXT))
        if not item.owned:
            state = "not in inventory"
        else:
            state = "equipped" if item.equipped else "in inventory"
        rows.append(("State", state, BLUE if item.equipped and item.owned else TEXT))
        for title, key in (("Price", "itemSellingPrice"), ("Model", "mainModel")):
            if actor.get(key, 0) not in (0, -1):
                rows.append((title, str(actor[key]), TEXT))
        self.draw_rows(rows, y, last)
        self.draw_watches(menu, item)

    def draw_watches(self, menu, item):
        """The watched values (R held on a cell, or any other watch) at the bottom of the details."""
        style, left, right, top = self.style, SPLIT + 24, RIGHT - 20, BOTTOM - 116
        theme.outline(left - 6, top, right + 6, BOTTOM - 14, 6, RULE_SOFT, 1.0)
        refused = self.pouch.refusal(item)
        title = f"Read only: {refused}" if refused else f"Watches ({len(menu.pins)})   R held: watch this item"
        style.text((left, top + 6), BAD if refused else GOLD, style.fit(title, right - left, 15), 15)
        rows = [row for row in menu.pinned_rows() if row[0] == "row"][:4] if menu.pins else []
        if not rows:
            style.text((left, top + 30), DIM, "none", 15)
        for index, (_kind, label_text, value) in enumerate(rows):
            y = top + 28 + 19 * index
            style.pair(left, right, y, label_text, value, 15, TEXT, BLUE)

    def draw_value(self, menu, item):
        """The editable value at the bottom of the details, or why it cannot be edited."""
        style, left, right = self.style, SPLIT + 24, RIGHT - 20
        field, path, editing = self.field(item), self.path(item), menu.editor is not None
        refused = self.pouch.refusal(item)
        top = BOTTOM - 112
        theme.outline(left, top, right, top + 40, 6, BLUE if editing else LOCK if path in menu.locks else RULE_SOFT,
                      1.5 if editing else 1.0)
        if editing:
            field, text, color = menu.editor.node, menu.editor.display(menu.editor.node), BLUE
        else:
            text, color = field.value_text(), LOCK if path in menu.locks else DIM if refused else TEXT
        style.text((left + 12, top + 10), DIM, "Value", 18)
        style.text((right - 12, top + 10), color, style.fit(text, right - left - 90, 18), 18, align=1.0)
        if editing:
            lines, color = [menu.editor.step_text()], BLUE
        elif refused:
            lines, color = style.wrap(f"Read only: {refused}", right - left, 15, lines=2), BAD
        else:
            locked = "   locked" if path in menu.locks else ""
            lines, color = [f"slot {item.slot}   0x{item.address:08X}{locked}"], DIM
        for index, line in enumerate(lines):
            style.text((left, top + 50 + 19 * index), color, style.fit(line, right - left, 15), 15)


class CompendiumPage(Grid):
    """The decoded compendium pictures. A spawns the selected actor in front of Link (botw.editor.Session)."""
    title, columns, rows, tabs = "Compendium", 5, 3, CATEGORIES
    WIDTH, HEIGHT, GAP, X0, Y0 = 154, 160, 10, LEFT + 13, TOP + 12
    SPAWN = "Spawning is not available yet"

    def __init__(self, style, assets, actors):
        super().__init__(style, assets)
        self.actors, self.groups = actors, None
        self.session = None
        self.form = None

    def entries(self):
        if self.groups is None:
            found = {name: [] for name in CATEGORIES}
            for name in self.assets.names("compendium"):
                actor = self.actors.get(name, {})
                found[category(name, actor.get("profile", ""))].append((actor.get("sortKey", 0), name))
            self.groups = [[name for _key, name in sorted(found[group])] for group in CATEGORIES]
        return self.groups[self.tab]

    def spawn_fields(self):
        session = self.session
        fields = [forms.Number("Count", lambda: session.count, lambda v: setattr(session, "count", v), 1, 20, 1, 5),
                  forms.Number("Distance in front", lambda: session.distance, lambda v: setattr(session, "distance", v),
                               0.0, 100.0, 1.0, 10.0),
                  forms.Number("Scale", lambda: session.spawn_scale if session.spawn_scale is not None else 0.0,
                               lambda s: setattr(session, "spawn_scale", None if s <= 0 else float(s)),
                               0.0, 20.0, 0.5, 2.0,
                               note="0: the actor's own scale; otherwise the @S spawn parameter")]
        if session.supports_equipment(session.spawn_name):
            for key, label_text in editor.EQUIP_SLOTS:
                names = ["Default"] + session.weapon_names()
                fields.append(forms.Choice(label_text, lambda k=key: session.equip[k],
                                           lambda name, k=key: setattr(session, "equip",
                                                                       {**session.equip, k: name}),
                                           lambda: names,
                                           note="What it holds when it appears (enemy AI). Default: what its AI "
                                                "picks; a Weapon_ / Armor_ actor name holds that item"))
            fields.append(forms.Choice("Arrows", lambda: session.arrow,
                                       lambda name: setattr(session, "arrow", name),
                                       lambda: ["Default", "NormalArrow", "FireArrow", "IceArrow", "ElectricArrow",
                                                "BombArrow_A", "AncientArrow"]))
        fields += [forms.Button("Spawn it", lambda: session.spawn(self.selected())),
                   forms.TextField("Spawn by name", lambda: session.spawn_name,
                                   lambda text: (setattr(session, "spawn_name", text), session.spawn(text))[1],
                                   note="Any actor in ActorInfo; A opens the keyboard"),
                   forms.Button("Spawn the last name again", lambda: session.spawn(session.spawn_name))]
        return fields

    def handle(self, menu):
        pad = menu.pad
        if self.form is None:
            self.form = forms.Form(menu, self.style, self.assets)
        if self.session is not None:
            self.form.set_fields(self.spawn_fields())
            if self.form.handle(pad):
                return
        kind, name = menu.shoulder.update(pad)
        if pad.hit("B"):
            menu.leave()
            return
        if kind == "tap":
            self.turn(1 if name == "R" else -1)
        self.move(pad)
        actor = self.selected()
        if pad.hit("Plus") and self.session is not None:
            self.form.active, self.form.index = True, 0
            return
        if actor is not None and pad.hit("A"):
            if self.session is None:
                menu.toast(self.SPAWN, base.C_ERR)
            else:
                menu.toast(self.session.spawn(actor), base.C_TEXT)
        elif actor is not None and pad.hit("X"):
            menu.copy(actor)

    def draw(self, menu):
        entries = self.entries()
        actor, first, page = self.selected(), self.first(), self.columns * self.rows
        status = f"{self.place + 1} / {len(entries)}" if entries else "0"
        if len(entries) > page:
            status += f"   page {first // page + 1} / {(len(entries) - 1) // page + 1}"
        self.frame(menu, status, [("A", "Spawn" if self.session else "Spawn (not available yet)"), ("Plus", "Spawner"), ("X", "Copy actor"), (("L", "R"), "Category"),
                                  (("ZL", "ZR"), "Page"), ("B", "Back")])
        if not entries:
            problem = self.assets.problem or "No compendium pictures yet: the game data is read from the running game"
            self.draw_note(self.style.wrap(problem, 700, 20))
        for index, name in enumerate(entries[first:first + page]):
            x = self.X0 + index % self.columns * (self.WIDTH + self.GAP)
            y = self.Y0 + index // self.columns * (self.HEIGHT + self.GAP)
            self.draw_cell(menu, name, x, y, name == actor)
        if len(entries) > page:
            menu.scroll_bar(SPLIT - 14, self.Y0, BOTTOM - 14, first, page, len(entries))
        if actor is not None:
            self.draw_details(actor)
        if self.form is not None and self.session is not None:
            self.form.draw(SPLIT + 24, BOTTOM - 196, RIGHT - 20, BOTTOM - 26, "Spawner (Plus)")
            self.form.draw_overlay(menu.pulse)
        self.finish(menu)

    def draw_cell(self, menu, name, x, y, selected):
        right, bottom, middle = x + self.WIDTH, y + self.HEIGHT, x + self.WIDTH / 2
        overlay.rect_filled((x, y), (right, bottom), CELL)
        if selected:
            theme.glow(x, y, right, bottom, menu.pulse)
        photo = middle - 64, y + 5, middle + 64, y + 133
        if not self.assets.draw_compendium(name, photo[:2], photo[2:]):
            theme.mark(middle, y + 69, 22, FAINT if self.assets.has(name, "compendium") else RULE_SOFT)
        overlay.rect(photo[:2], photo[2:], RULE if selected else RULE_FAINT, 0, 1.0)
        shown, size = self.style.shrink(label(name), self.WIDTH - 8, 16)
        self.style.text((middle, bottom - 23 + (16 - size) / 2), GOLD if selected else TEXT, shown, size, align=0.5)

    def draw_details(self, name):
        middle = (SPLIT + 4 + RIGHT) / 2
        photo = middle - 120, TOP + 14, middle + 120, TOP + 254
        if not self.assets.draw_compendium(name, photo[:2], photo[2:]):
            theme.mark(middle, TOP + 134, 40, RULE_SOFT)
        overlay.rect(photo[:2], photo[2:], RULE_SOFT, 0, 1.0)
        self.draw_name(name, TOP + 264)
        actor = self.actors.get(name, {})
        rows = [("Category", CATEGORIES[self.tab], TEXT), ("Profile", actor.get("profile", "?"), TEXT)]
        for title, key in (("Model", "mainModel"), ("Life", "generalLife"), ("Attack", "attackPower"),
                           ("Guard", "weaponCommonGuardPower"), ("Rank", "enemyRank"), ("Price", "itemSellingPrice")):
            if actor.get(key):
                rows.append((title, str(actor[key]), TEXT))
        self.draw_rows(rows, TOP + 336, BOTTOM - 200)


class MapPage(Grid):
    """A top-down map around Link: his respawn (reset) positions, the stage start, the respawn override, the save
    position, horse positions, map markers and the origins of the decoded map objects. D-pad moves the cursor,
    ZL / ZR zoom, the nearest point is inspected on the right; Plus twice warps Link there (botw.world.Warp)."""
    title, tabs = "Map", ("All", "Markers", "Objects")      # respawn and horse points are in All
    PALETTES = (
        ("Default", {"Link": GOLD, "Ground": theme.MARK_GROUND, "Reset": theme.MARK_RESPAWN, "Start": 0xFF9CE29C,
                     "Override": theme.MARK_OVERRIDE,
                     "Save": theme.MARK_SAVE, "Horse": theme.MARK_HORSE, "StartPos": 0xFFB79CE2, "LocationMarker": 0xFFE29CC8,
                     "DLCRestartPos": 0xFFE29CC8, "Object": 0x99CFC7B6}),
        ("High contrast", {"Link": 0xFFFFFF00, "Ground": 0xFF00FF80, "Reset": 0xFF00FFFF, "Start": 0xFF00FF00, "Override": 0xFFFF0000,
                           "Save": 0xFFFF8000, "Horse": 0xFFFF00FF, "StartPos": 0xFFFFFFFF, "LocationMarker": 0xFF80FF80,
                           "DLCRestartPos": 0xFF80FF80, "Object": 0xCCFFFFFF}),
        ("Colour-blind safe", {"Link": 0xFFF0E442, "Ground": 0xFF009E73, "Reset": 0xFF56B4E9, "Start": 0xFF009E73, "Override": 0xFFD55E00,
                               "Save": 0xFFE69F00, "Horse": 0xFFCC79A7, "StartPos": 0xFFFFFFFF,
                               "LocationMarker": 0xFF0072B2, "DLCRestartPos": 0xFF0072B2, "Object": 0xAABBBBBB}),
    )
    COLORS = PALETTES[0][1]
    TINTS = (("Map", 0xFFFFFFFF), ("Dimmed map", 0xFF808080), ("Dark map", 0xFF404040), ("No map", 0))
    LAYERS = {"Markers": {"Link", "StartPos", "LocationMarker", "DLCRestartPos"}, "Objects": {"Link", "Object"}}

    def __init__(self, style, assets, world, warp):
        super().__init__(style, assets)
        self.world, self.warp = world, warp
        self.game_state = None                 # botw.state.GameState: objects of the current unit outside MainField
        self.centre, self.scale, self.armed, self.points, self.near = None, 0.25, None, [], None   # scale: px / unit
        self.palette, self.tint = 0, 0
        self._placed = None                    # (view, x, z, points): placed() of the last view

    def opened(self):
        position = game.player_position()
        self.centre = (position[0], position[2]) if position else (0.0, 0.0)

    def gather(self):
        from . import world as worldmod
        points = []
        link = game.player_position()
        if link:
            points.append(("Link", "Link", link, None))
        count, rows, override, _state = game.reset_positions()
        points += [("Reset", f"Reset {i}", tuple(row[1:4]), {"yaw": row[4]}) for i, row in enumerate(rows)]
        if override:
            points.append(("Override", "Respawn override", override[:3], {"yaw": override[3]}))
        start = game.floats(game.STAGE_START_POS, 3) if game.pointer(game.PLAYER_INFO) else None
        if start and any(start):
            points.append(("Start", "Stage start", start, None))
        saved = worldmod.save_position()
        if saved:
            angle = worldmod.save_angle()
            points.append(("Save", "Save position", saved, {"yaw": angle} if angle is not None else None))
        from .ground import Grounds
        grounds = self.__dict__.setdefault("grounds", Grounds())
        grounds.update(getattr(self, "frames", 0))
        if grounds.link:
            points.append(("Ground", "Last valid ground", grounds.link,
                           {"yaw": grounds.link_yaw} if grounds.link_yaw is not None else None))
        points += [("Horse", label, position, None) for label, position in worldmod.horse_positions()]
        points += self.placed()
        layer = self.LAYERS.get(self.tabs[self.tab])
        return [p for p in points if layer is None or p[0] in layer]

    MOVE_PX = 24.0                             # how far the centre moves on screen before placed() looks again

    def placed(self):
        """The map markers and decoded objects around the map centre. Finding the objects looks at every placement of
        the sections around the centre (up to ~14,000) and they only change with the view, so the last result is
        kept until the centre moves MOVE_PX on screen or the zoom, tab or map changes.

        static.json is stepped via LazyJSON while the page is open; until it is ready, the last result (or []) is
        shown so opening Map never parses the whole file in one frame."""
        from . import world as worldmod
        x, z = self.centre
        state = self.game_state
        unit = state.unit if state is not None else None
        scene = state.scene if state is not None else "MainField"
        objects = self.tabs[self.tab] in ("All", "Objects")
        view = (self.scale, objects, scene, unit)
        kept = self._placed
        if kept is not None and kept[0] == view and abs(kept[1] - x) * self.scale < self.MOVE_PX \
                and abs(kept[2] - z) * self.scale < self.MOVE_PX:
            return kept[3]
        if not self.world.static_ready():
            return kept[3] if kept is not None else []
        radius = 640 / self.scale
        points = [(kind, name, position, row) for kind, name, position, row in self.world.markers
                  if abs(position[0] - x) <= radius and abs(position[2] - z) <= radius]
        if objects:
            if scene in worldmod.FIELDS:                 # MainField / AocField: the sections around the map centre
                rows = self.world.section_rows_near(x, z, radius, 400, scene)
            else:                                        # a shrine, a Divine Beast: the whole current map unit
                rows = self.world.unit(*unit) if unit is not None else []
            points += [("Object", row[0], tuple(row[1]), {"rotation": row[2], "scale": row[3], "hash": row[4],
                                                          "links": row[5]})
                       for row in rows]
        self._placed = (view, x, z, points)
        return points

    def closed(self):
        """Left Map: keep _placed / static cache (unchanged data); nothing else was mid-build."""
        return

    def screen(self, position):
        x0, y0, x1, y1 = LEFT + 8, TOP + 8, SPLIT - 16, BOTTOM - 8
        sx = (x0 + x1) / 2 + (position[0] - self.centre[0]) * self.scale
        sy = (y0 + y1) / 2 + (position[2] - self.centre[1]) * self.scale
        return (sx, sy) if x0 <= sx <= x1 and y0 <= sy <= y1 else None

    def handle(self, menu):
        pad = menu.pad
        kind, name = menu.shoulder.update(pad)
        if pad.hit("B"):
            menu.leave()
            return
        if kind == "tap":
            self.turn(1 if name == "R" else -1)
        if self.centre is None:
            self.opened()
        step = (48 if pad.down("Y") else 12) / self.scale
        x, z = self.centre
        x += step * (pad.hit("Right", True) - pad.hit("Left", True))
        z += step * (pad.hit("Down", True) - pad.hit("Up", True))
        state = menu.state or {}
        lx, ly = float(state.get("left_x", 0.0)), float(state.get("left_y", 0.0))
        speed = (24.0 if pad.down("Y") else 8.0) / self.scale
        if abs(lx) > 0.15:
            x += lx * speed
        if abs(ly) > 0.15:
            z -= ly * speed
        self.centre = (x, z)
        ry = float(state.get("right_y", 0.0))
        if pad.hit("ZR", True) or ry > 0.5 and menu.frame % 6 == 0:
            self.scale = min(8.0, self.scale * 1.5)
        if pad.hit("ZL", True) or ry < -0.5 and menu.frame % 6 == 0:
            self.scale = max(0.02, self.scale / 1.5)
        if pad.hit("StickL"):
            self.tint = (self.tint + 1) % len(self.TINTS)
            menu.toast(self.TINTS[self.tint][0], base.C_OK)
        elif pad.hit("StickR"):
            self.palette = (self.palette + 1) % len(self.PALETTES)
            self.COLORS = self.PALETTES[self.palette][1]
            menu.toast(f"Colours: {self.PALETTES[self.palette][0]}", base.C_OK)
        if pad.hit("A"):
            self.opened()
        if pad.hit("X") and self.near:
            menu.copy(self.near[1])
        if pad.hit("Plus") and self.near:
            target = self.near[2]
            if self.armed == target:
                extra = self.near[3] if isinstance(self.near[3], dict) else {}
                yaw = extra.get("yaw")
                if yaw is None and (extra.get("rotation") is not None or extra.get("Rotate") is not None):
                    from .world import facing_degrees          # objects and markers: the way they face
                    yaw = facing_degrees(extra.get("rotation", extra.get("Rotate")))
                yaw = yaw or 0.0
                try:
                    menu.toast(self.warp.start(target[0], target[1] + 1.0, target[2], yaw), base.C_OK)
                except RuntimeError as error:
                    menu.toast(str(error), base.C_ERR)
                self.armed = None
            else:
                self.armed = target
                menu.toast(f"Plus again to warp to {self.near[1]}", base.C_TEXT)

    def draw(self, menu):
        self.points = self.gather()
        section = world_section(self.centre)
        status = f"{self.centre[0]:.0f}, {self.centre[1]:.0f}  {section or 'outside'}  x{self.scale:g}"
        self.frame(menu, status, [(("Pad",), "Move (or left stick)"), ("A", "To Link"), (("ZL", "ZR"), "Zoom"),
                                  ("Plus", "Warp (twice)"), ("StickR", "Colours"), ("StickL", "Map tint"),
                                  ("X", "Copy"), (("L", "R"), "Layer"), ("B", "Back")])
        x0, y0, x1, y1 = LEFT + 8, TOP + 8, SPLIT - 16, BOTTOM - 8
        self.draw_map_tiles(x0, y0, x1, y1)
        grid = 1000.0 if self.scale < 0.2 else 100.0 if self.scale < 2 else 10.0
        start_x = (self.centre[0] - (x1 - x0) / 2 / self.scale) // grid * grid
        start_z = (self.centre[1] - (y1 - y0) / 2 / self.scale) // grid * grid
        for i in range(60):
            point = self.screen((start_x + i * grid, 0, self.centre[1]))
            if point:
                overlay.line((point[0], y0), (point[0], y1), RULE_FAINT, 1.0)
            point = self.screen((self.centre[0], 0, start_z + i * grid))
            if point:
                overlay.line((x0, point[1]), (x1, point[1]), RULE_FAINT, 1.0)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        overlay.line((cx - 8, cy), (cx + 8, cy), TEXT, 1.0)
        overlay.line((cx, cy - 8), (cx, cy + 8), TEXT, 1.0)
        self.near, best = None, 14.0
        for point in self.points:
            at = self.screen(point[2])
            if at is None:
                continue
            color = self.COLORS.get(point[0], TEXT)
            radius = 2.0 if point[0] == "Object" else 5.0 if point[0] == "Link" else 3.5
            overlay.circle_filled(at, radius, color)
            if point[0] in ("Save", "Ground") and isinstance(point[3], dict) and point[3].get("yaw") is not None:
                map_arrow(at, point[3]["yaw"], color)       # the way Link faces there (+X right, +Z down)
            distance = math.hypot(at[0] - cx, at[1] - cy)
            if distance < best:
                self.near, best = point, distance
        if self.near:
            at = self.screen(self.near[2])
            overlay.circle(at, 9, GOLD, 1.5)
            self.draw_point(self.near)
        self.draw_legend()
        self.finish(menu)

    def draw_legend(self):
        style, left, y = self.style, SPLIT + 22, BOTTOM - 150
        style.text((left, y), DIM, f"Colours: {self.PALETTES[self.palette][0]}", 14)
        names = (("Link", "Link"), ("Reset", "Respawn"), ("Override", "Override"), ("Save", "Save"),
                 ("Ground", "Ground"), ("Horse", "Horse"), ("Start", "Stage start"), ("StartPos", "StartPos"),
                 ("LocationMarker", "Marker"), ("Object", "Object"))
        for index, (key, text_label) in enumerate(names):
            x, row = left + (index % 3) * 112, y + 22 + (index // 3) * 20
            overlay.circle_filled((x + 5, row + 8), 4.5, self.COLORS.get(key, TEXT))
            style.text((x + 14, row), TEXT, text_label, 14)

    TILE_COLUMNS, TILE_ORIGIN, TILE_SIZE = "ABCDEFGHIJKZ", (-5000.0, -5000.0), 1000.0

    def draw_map_tiles(self, x0, y0, x1, y1):
        """The game's own map pictures (decode/maptex) under the points: 200 px tiles when zoomed out, 560 px in."""
        if not hasattr(overlay, "image"):
            return
        level = "MapTex2" if self.TILE_SIZE * self.scale <= 260 else "MapTex1"
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        span = self.TILE_SIZE * self.scale
        for column, letter in enumerate(self.TILE_COLUMNS):
            left = cx + (self.TILE_ORIGIN[0] + column * self.TILE_SIZE - self.centre[0]) * self.scale
            if left > x1 or left + span < x0:
                continue
            for row in range(10):
                top = cy + (self.TILE_ORIGIN[1] + row * self.TILE_SIZE - self.centre[1]) * self.scale
                if top > y1 or top + span < y0:
                    continue
                picture = self.assets.get(f"{level}_{letter}-{row}", "maptex")
                if picture is None:
                    continue
                a = (max(left, x0), max(top, y0))
                b = (min(left + span, x1), min(top + span, y1))
                uv0 = ((a[0] - left) / span, (a[1] - top) / span)
                uv1 = ((b[0] - left) / span, (b[1] - top) / span)
                tint = self.TINTS[self.tint][1]
                if tint:
                    overlay.image(picture.id, a, b, uv0, uv1, tint)

    def draw_point(self, point):
        kind, name, position, extra = point
        style, left, top = self.style, SPLIT + 22, TOP + 20
        style.text((left, top), TEXT, style.fit(label(name), RIGHT - left - 20, 24), 24)
        style.text((left, top + 32), DIM, style.fit(name, RIGHT - left - 20, 15), 15)
        rows = [("Kind", kind, TEXT), ("Position", "  ".join(f"{v:.1f}" for v in position), TEXT),
                ("Section", world_section((position[0], position[2])) or "-", TEXT)]
        if isinstance(extra, dict):
            for key, value in list(extra.items())[:8]:
                if key in ("rotation", "Rotate"):                 # map units keep radians: shown in degrees
                    turns = value if isinstance(value, list) else [0.0, value, 0.0]
                    if all(isinstance(v, (int, float)) for v in turns):
                        rows.append(("Rotation", "  ".join(f"{math.degrees(v):.1f}\u00b0" for v in turns), TEXT))
                        continue
                if isinstance(value, (int, float, str, list)):
                    rows.append((str(key), str(value)[:40], TEXT))
        if self.armed == position:
            rows.append(("Warp", "Plus again to go", GOLD))
        self.draw_rows(rows, top + 70, BOTTOM - 160)


def map_arrow(at, degrees, color, length=16.0):
    """An arrow from a map point towards a yaw (degrees; 0: +Z, which is down on the map, 90: +X, right)."""
    yaw = math.radians(degrees)
    dx, dy = math.sin(yaw), math.cos(yaw)
    tip = (at[0] + dx * length, at[1] + dy * length)
    overlay.line(at, tip, 0xC0000000, 4.0)
    overlay.line(at, tip, color, 2.0)
    back, side = (-dx * 6, -dy * 6), (-dy * 4, dx * 4)
    overlay.triangle_filled(tip, (tip[0] + back[0] + side[0], tip[1] + back[1] + side[1]),
                            (tip[0] + back[0] - side[0], tip[1] + back[1] - side[1]), color)


def world_section(centre):
    from .world import section_of
    return section_of(centre[0], centre[1]) if centre else None


PLAYER_WATCH = "Player"


class PlayerPage(Grid):
    """Link's live state on the left (every frame) and what can be changed on the right: hearts (his actor's own
    life field), max hearts, stamina, rupees and mons (game data flags) and a warp to any point."""
    title, tabs = "Player", ("Link",)
    split = 640.0                       # a narrower live column: the fields' explanations get the bottom right
    NOTE_TOP = BOTTOM - 168             # the explanation box, under the fields
    HEART_FLAGS = (("Max hearts (quarters)", "MaxHartValue", "s32", 4, 160, 4),)      # just below Hearts
    STAMINA_FLAGS = (("Stamina max", "StaminaMax", "f32", 0.0, 3000.0, 100.0),       # just below Stamina maximum
                     ("Stamina current max", "StaminaCurrentMax", "f32", 0.0, 3000.0, 100.0))
    FLAGS = (("Master Cycle energy", "Motorcycle_Energy", "f32", 0.0, 1000.0, 10.0),)

    def __init__(self, style, assets, warp, move_link=None):
        super().__init__(style, assets)
        self.warp, self.form, self.move_link = warp, None, move_link
        self.column, self.left_cursor = "right", 0          # ZL: the live rows (left) or the fields (right)

    def opened(self):
        pass

    def flag(self, name, kind):
        found = game.flag_address(name, kind)
        if found is None:
            return None
        return memory_read(found[0], kind)

    def set_flag(self, name, kind, value):
        return game.set_flag(kind, value, name=name)          # through the game's setter: it is saved

    def body(self):
        """botw.body.Body (the world view's, so both read the same), or None."""
        view = getattr(self, "world_view", None)
        if view is not None and getattr(view, "body", None) is not None:
            return view.body
        if getattr(self, "_body", None) is None:
            from .body import Body
            self._body = Body()
        return self._body

    def flip_fields(self, body):
        """Link's whole-body rotation (his matrix, player +0x1F8, and the physics controller's copy +0x80) and his
        own spin (player +0x268): the game turns the matrix by the spin every frame and pulls the spin back
        upright (except from exactly 180). Flip / direction write the rotation and zero the spin; X holds them."""
        angle = lambda i: (lambda a: None if a is None else round(a[i], 1))(body.body_flip())   # noqa: E731

        def shown_only(_value):
            raise RuntimeError("shown only: set Body Flip / Flip Direction instead")
        flip = forms.Number("Body Flip", lambda: angle(0), lambda v: body.set_body_flip(flip=v), 0.0, 180.0, 1.0,
                            15.0, fmt=lambda v: f"{v:.1f} deg",
                            note="How far Link's whole body is turned from upright: 0 standing, 180 upside down. A "
                                 "shield jump with a big stored skew and an early unequip rolls him; the game turns "
                                 "him back up by ~0.145 x (180 - flip) a frame (up to ~17), so exactly 180 stays. "
                                 "Written to his physics body too. X: lock")
        flip.tolerance = 0.5
        direction = forms.Number("Flip Direction", lambda: angle(1), lambda v: body.set_body_flip(direction=v),
                                 -180.0, 180.0, 1.0, 45.0, fmt=lambda v: f"{v:+.1f} deg",
                                 note="The yaw his head leans toward while flipped (0: +Z, 90: +X). X: lock")
        direction.tolerance = 0.5
        spin_of = lambda i: (lambda v: None if v is None else round(v[i], 1))(body.body_spin())   # noqa: E731
        spin = forms.Number("Body Spin", lambda: spin_of(0), lambda v: body.set_body_spin(speed=v), 0.0, 360.0, 1.0,
                            10.0, fmt=lambda v: f"{v:.1f} deg/frame",
                            note="Link's own spin (player +0x268, rad a frame): his body turns by it every frame. The "
                                 "board's spin hands it to him at a put-away (17 deg/frame recorded); it fades slowly, "
                                 "then the game's pull back upright drives it. 0 with Body Flip locked. X: lock")
        spin_direction = forms.Number("Spin Direction", lambda: spin_of(1),
                                      lambda v: body.set_body_spin(direction=v), -180.0, 180.0, 1.0, 45.0,
                                      fmt=lambda v: f"{v:+.1f} deg",
                                      note="The yaw the spin tips his head toward (0: +Z, 90: +X). X: lock")
        upside = forms.Button("Upside-down Link (180)", body.flip_upside_down,
                              note="Once: turns his physics body exactly upside down (rolled about the way he faces) "
                                   "and lifts him 1.2 m so he does not end up in the ground. Not kept: 180 is the "
                                   "angle the game does not turn him back from by itself, but a hit or a climb can")

        def set_curse(on):
            from . import curse as module
            if getattr(self, "_curse", None) is None:
                self._curse = module.LinkCarrier(body)
            if not on:
                self._curse.off()
                return
            self._curse.on()
        curse = forms.Toggle("Curse Link", lambda: bool(getattr(self, "_curse", None) and self._curse.active),
                             set_curse,
                             "Link carries the Rotation Bug (Boomerang Curse): each movable thing he touches gets "
                             "the curse in the Havok solver memory of all its pairs (friction data, each point's "
                             "impulse and solver data), as the bug leaves a cursed chest's ground pairs; from there "
                             "it is up to the game. Link himself is not cursed. Off: he stops carrying it")
        rows = [upside, curse, flip, direction, spin, spin_direction]
        for label, index, note in (("Body Pitch", 2, "Nose up (+) / down (-) of his facing axis"),
                                   ("Body Roll", 3, "His lean sideways, from his right axis")):
            field = forms.Number(label, lambda i=index: angle(i), shown_only, -180.0, 180.0, 1.0, 10.0,
                                 fmt=lambda v: f"{v:+.1f} deg", note=note + ". Shown only")
            field.lockable = False
            rows.append(field)
        return rows

    def flag_fields(self, flags):
        return [forms.Number(label_text, lambda n=name, k=kind: self.flag(n, k),
                             lambda v, n=name, k=kind: self.set_flag(n, k, v), lo, hi, step, 10,
                             note=f"Flag {name}" + (" (1000 = one wheel)" if "Stamina" in name else ""))
                for label_text, name, kind, lo, hi, step in flags]

    def fields(self):
        from . import player
        fields = [forms.Number("Hearts (quarters)", player.life, player.set_life, 0, 160, 1, 4,
                               fmt=lambda v: f"{v}  ({v / 4:g} hearts)",
                               note="Link's own life value; the game keeps it in step with the CurrentHart flag. "
                                    "X: lock"),
                  *self.flag_fields(self.HEART_FLAGS),
                  forms.Number("Stamina", player.stamina, player.set_stamina, 0.0, 3000.0, 10.0, 10,
                               note="Link's current stamina, 1000 = one wheel (PlayerInfo +0x68). "
                                    "X: lock for infinite stamina"),
                  forms.Number("Stamina maximum", player.stamina_max, player.set_stamina_max, 0.0, 3000.0, 100.0, 10,
                               note="What the stamina refills to (player +0x1324); the StaminaMax flag is what the "
                                    "game saves"),
                  *self.flag_fields(self.STAMINA_FLAGS)]
        position = game.player_position()
        if position:
            for index, axis in enumerate(("Link X", "Link Y", "Link Z")):
                fields.append(forms.Number(axis, lambda i=index: (lambda p: round(p[i], 2) if p else None)(
                                               game.player_position()),
                                           lambda v, i=index: self.move_axis(i, v), -6000.0, 6000.0, 0.5, 20,
                                           note="Moves Link with the game's teleport (no reload). X: lock to hold "
                                                "him in place on that axis"))
                fields[-1].tolerance = 0.3
        fields += self.flag_fields(self.FLAGS)
        body = self.body()
        tilt = lambda i: (lambda t: round(t[i], 1) if t is not None else None)(body.stored_tilt())  # noqa: E731
        spin = lambda i: (lambda t: round(t[i], 1) if t is not None else None)(body.stored_spin())  # noqa: E731
        fields += [forms.Number("Shield Tilt", lambda: tilt(0), lambda v: body.set_stored_tilt(tilt=v),
                                0.0, 89.0, 1.0, 10.0, fmt=lambda v: f"{v:.1f} deg",
                                note="How far the board physically tilts while surfing (surf object +0x18 pose); a "
                                     "slope leaves it behind and the next surf starts from it. X: lock"),
                   forms.Number("Tilt Direction", lambda: tilt(1),
                                lambda v: body.set_stored_tilt(direction=v), -180.0, 180.0, 1.0, 45.0,
                                fmt=lambda v: f"{v:+.1f} deg",
                                note="The yaw the tilt leans toward (0: +Z, 90: +X). X: lock"),
                   forms.Number("Shield Skew (Spin)", lambda: spin(0), lambda v: body.set_stored_spin(speed=v),
                                0.0, 3600.0, 1.0, 25.0, fmt=lambda v: f"{v:.1f} deg/frame",
                                note="The skew: the spin an early put-away leaves on the board (its Havok body "
                                     "+0x3DC). Each surf start / put-away turns it, and Link, by this for 1 - 2 frames "
                                     "(a bullet-time surf can leave 300+: a skew bounce). Set during a surf, it spins "
                                     "that surf's board. X: lock"),
                   forms.Number("Skew Direction", lambda: spin(1),
                                lambda v: body.set_stored_spin(direction=v), -180.0, 180.0, 1.0, 45.0,
                                fmt=lambda v: f"{v:+.1f} deg",
                                note="The yaw the skew tips the board toward (0: +Z, 90: +X). X: lock"),
                   forms.Number("Skew Cap", body.spin_cap, body.set_spin_cap, 0.0, 2.0e6, 1.0, 25.0,
                                fmt=lambda v: f"{v:.1f} deg/frame" + ("  (game)" if body.spin_cap_byte() == 0x7F
                                                                       else ""),
                                note="The board's Havok max angular velocity, a compressed byte (hkUFloat8, Havok "
                                     "body +0x3B7, and +0x697 in its saved motion): the game's 387.3 deg/frame clamps the "
                                     "spin (385.9 in game). It moves in ~7.5% steps; up to 1.9 million. X: lock"),
                   forms.Number("Board Velocity", lambda: (lambda v: None if v is None else round(v, 2))(
                                    body.board_velocity()), body.set_board_velocity, 0.0, 1000.0, 0.1, 5.0,
                                fmt=lambda v: f"{v:.2f} m/s",
                                note="The board's speed (its Havok body's linear velocity +0x3CC), kept pointing "
                                     "the way it moves (from still: the way the board faces). Havok clamps it at "
                                     "17.36 m/s (byte +0x3B6) when the board steps. Frozen between surfs, it keeps "
                                     "the last surf's. X: lock"),
                   *self.flip_fields(body),
                   forms.Button("Reset Skews", body.reset_stored_tilt,
                                note="Straight up and no spin, as a normal shield put-away leaves it: the next surf "
                                     "starts level")]
        fields += [forms.Button("Warp to the save position", self.warp_save)]
        view = getattr(self, "world_view", None)
        if view is not None:
            def toggle(text, name, note="", swatch=None):
                field = forms.Toggle(text, lambda: getattr(view, name), lambda on: setattr(view, name, on), note)
                field.swatch = swatch
                return field
            from .worldview import BOARD_PARTS
            board_switches = [] if not view.surf_board else [
                forms.Toggle(f"  {text}", lambda key=key: view.board_parts.get(key, True),
                             lambda on, key=key: view.board_parts.__setitem__(key, on), note)
                for key, text, _color, note in BOARD_PARTS]
            for field, (_key, _text, color, _note) in zip(board_switches, BOARD_PARTS):
                field.swatch = color
            from .surfimpulse import IMPULSE_PARTS
            from .horseslide import PUSH_COLOR as SLIDE_COLOR, PROTECTED_COLOR as LEDGE_SWATCH
            from .lockedstate import LOCKED_COLOR as LOCKED_SWATCH
            from .soul import SOUL_COLOR as SOUL_SWATCH
            impulse_switches = []
            if view.surf_impulse:
                for key, text, color, note in IMPULSE_PARTS:
                    field = forms.Toggle(f"  {text}", lambda key=key: view.impulse_parts.get(key, True),
                                         lambda on, key=key: view.impulse_parts.__setitem__(key, on), note)
                    field.swatch = color
                    impulse_switches.append(field)
            from .linkphysics import GROUPS as LINK_GROUPS, NOTES as LINK_NOTES, PARTS as LINK_PARTS
            link_toggles = []
            for key, text, color, note in LINK_GROUPS:
                link_toggles.append(toggle(text, f"link_{key}", note, color))
                if getattr(view, f"link_{key}"):             # each body of the group on its own switch
                    for name in LINK_PARTS[key]:
                        field = forms.Toggle(f"    {name}", lambda name=name: view.link_parts.get(name, True),
                                             lambda on, name=name: view.link_parts.__setitem__(name, on),
                                             LINK_NOTES.get(name, ""))
                        field.swatch = color
                        link_toggles.append(field)
            if view.link_groups():
                link_toggles.append(toggle("  Link body names", "link_labels",
                                           "Each body's Havok name beside it, with its speed while it moves (parked: "
                                           "outside the physics world; the controller form in use: his controller "
                                           "velocity)"))
            from .attention import ATTENTION_PARTS, POINT_COLOR as ATTENTION_SWATCH
            attention_switches = []
            for key, text, color, note in ATTENTION_PARTS if view.attention else ():
                field = forms.Toggle(f"  {text}", lambda key=key: view.attention_parts.get(key, True),
                                     lambda on, key=key: view.attention_parts.__setitem__(key, on), note)
                field.swatch = color
                attention_switches.append(field)
            fields += [*self.move_fields(),
                       *self.select_move_fields(),
                       *self.state_fields(),
                       toggle("Last valid ground circle", "ground_link",
                              "Where a save made now puts Link: follows him on the ground, stays behind (orange) "
                              "while he is in the air; drowning and void-outs put him back there", theme.MARK_GROUND),
                       toggle("Save position marker", "save_point",
                              "PlayerSavePos, every frame (the game copies the last valid ground into it a frame "
                              "late while saving is allowed)", theme.MARK_SAVE),
                       toggle("Horse last ground circle", "ground_horse",
                              "The horse's last grounded point (estimated: height steady)", theme.MARK_HORSE_GROUND),
                       toggle("Horse position markers", "horses", "Last_Ridden_Horse_Pos and Horse_Pos_For_Map",
                              theme.MARK_HORSE),
                       toggle("Respawn points (abyss list)", "respawn", "PlayerResetPosMgr's points (red: the "
                              "override); drowning and void-outs use the last valid ground instead",
                              theme.MARK_RESPAWN),
                       toggle("Horse slide plane", "horse_slide",
                              "While the ledge guard's push-back plane is armed (ZL at a ledge, then onto the "
                              "horse): where it was armed (yellow), the plane around the spot Link is pushed toward "
                              "(blue), and the push from Link with its speed (red; m/s = metres past the plane). "
                              "It is used the first step after Link gets off; ground friction stops him short",
                              SLIDE_COLOR),
                       toggle("Ledge protection", "ledge_guard",
                              "Whenever the game counts Link as on a ledge (edge contact or cliff rays): the edge "
                              "point, a patch of the plane the guard arms there and the way it pushes. Green: "
                              "protected (guard on, ground not NoPreventFall), with the push back when he is past "
                              "it; orange: on a ledge but not protected, and why",
                              LEDGE_SWATCH),
                       toggle("Locked state (stuck on a mount)", "locked_state",
                              "A cage around Link. Green: riding (his physics body is out of the world, tied to the "
                              "mount). Yellow: riding with an event active, when a freeze, shock or knock-down locks "
                              "him. Red and crossed out: locked, with the tie to the mount, where it happened and "
                              "what did it. Details: the 'Locked state' rows in the left column",
                              LOCKED_SWATCH),
                       toggle("Soul (physics body vs model)", "soul",
                              "Purple post: Link's main physics body in its true shape (eight sides, pointed foot, "
                              "0.7 m wide, 1.8 m tall; lower while he crouches or climbs), the one the game moves and "
                              "copies his position from (darker and crossed out while it is out of the physics world). "
                              "Its arrow: where it goes in 0.1 s, red from 90 m/s (its limit is 104.4). Cyan "
                              "stick figure: the bones of his model, so it shows him even when he is invisible. "
                              "Yellow: his position, when it is not at the body. Red: the soul and the model have "
                              "separated, and how far. Details: the 'Soul' rows in the left column",
                              SOUL_SWATCH),
                       toggle("Attention Point", "attention",
                              "The point the game measures from for the lock-on and the button prompts (pink lozenge). "
                              "It is the point the camera looks at, normally 1.5 m above Link's position; red once it is "
                              "over 1 m to his side, as in Ragdoll Lock. Details: the 'Attention Point' rows in the "
                              "left column",
                              ATTENTION_SWATCH),
                       *attention_switches,
                       toggle("Ground triangle under Link", "ground_triangle",
                              "The static collision triangle he stands on, coloured by material, with its normal; "
                              "details in the left column (needs the collision part of the game data, built last)"),
                       toggle("Body facing / moving arrows", "body_arrows",
                              "White: where Link's body faces (+0x19D4); cyan: where he actually moves. While "
                              "shield surfing the two part: the difference is the drift (Ground panel)"),
                       toggle("Shield surf board (rigid body)", "surf_board",
                              "The SurfingCharacter Havok body in the world: its capsule (pink; red at the skew cap), "
                              "axes (red X, green Y, blue Z), spin (orange arrow along its axis + the way it turns), "
                              "the capsule one step of spin on (dim pink: the next snap), velocity (yellow), the "
                              "Shield Tilt pose's up (white) and a grey line to Link when the frozen board is away"),
                       *board_switches,
                       toggle("Shield surf impulse (ragdoll)", "surf_impulse",
                              "The impulse a shield surf queues for the next ragdoll start (controller +0xB4, point "
                              "+0xC0): the point (red when stale, over 10 m away), the lever arm to Link, the "
                              "impulse, and each ragdoll bone's predicted velocity change and spin. Live rows "
                              "'Surf impulse...' / 'Predicted...' can be watched (R held)",
                              IMPULSE_PARTS[0][2]),
                       *impulse_switches,
                       *link_toggles]
        else:
            fields += self.move_fields() + self.select_move_fields()
        return [field for field in fields if field is not None]

    def state_fields(self):
        """The switch of the Player State panel, or nothing without one."""
        panel = getattr(self, "player_state", None)
        if panel is None:
            return []
        return [forms.Toggle("Player State panel", lambda: panel.enabled, lambda on: setattr(panel, "enabled", on),
                             "Over the game once this menu is closed: the AI state Link is in and the branch of his "
                             "AI it belongs to. Options > Move player state panel places it")]

    def move_fields(self):
        """Move Link and its speed (above the ground circles), or nothing without Move Link."""
        if self.move_link is None:
            return []
        return [forms.Toggle("Move Link (D-pad Down + L + R + X)", lambda: self.move_link.on,
                             lambda on: self.move_link.on != on and self.move_link.toggle(),
                             note="Down + L + R + B (Menu > combinations). Runs while the menu is closed: left stick moves Link, ZR / ZL up / down, hold Y faster"),
                forms.Number("Move Link speed", lambda: round(self.move_link.speed, 2),
                             lambda v: setattr(self.move_link, "speed", float(v)), 0.05, 10.0, 0.05, 10)]

    def select_move_fields(self):
        """Select Part Move: one of Link's parts moved on its own (botw.selectmove), or nothing without it."""
        mover = getattr(self, "select_move", None)
        if mover is None:
            return []

        def switch(on):
            if mover.on != on:
                return mover.toggle()
        labels = lambda: [label for _key, label, _entity in mover.targets()]                   # noqa: E731

        def pick(label):
            key = next((key for key, text, _entity in mover.targets() if text == label), None)
            if key is None:
                raise RuntimeError(f"{label} is gone")
            return mover.select(key)
        fields = [forms.Toggle("Select Part Move", lambda: mover.on, switch,
                               "Moves one of Link's parts on its own, the free camera circling it (as the Actor "
                               "viewer does). The menu closes by itself; then the left stick moves it, ZR / ZL up / down, hold Y faster, "
                               "right stick turns the camera, D-pad Left / Right the previous / next part, X locks it "
                               "where it is (X again unlocks), D-pad Down gives it back to the game, B stops. A moved "
                               "part stays where it was put until then; a locked one stays held after B too, while "
                               "Link is played, until unlocked or the stage changes"),
                  forms.Choice("  Part", mover.label, pick, labels,
                               note="The attention point (held with a code hook right after the game sets it, so "
                                    "the lock-on and the button prompts use it), the main physics body (Link "
                                    "follows it) or one of his other rigid bodies (names as in Link's physics "
                                    "bodies; found in a few frames)")]
        if mover.on or mover.holds:
            fields += [forms.Number("  Move speed", lambda: round(mover.speed, 2),
                                    lambda v: setattr(mover, "speed", float(v)), 0.01, 5.0, 0.01, 10,
                                    fmt=lambda v: f"{v:.2f} m/frame"),
                       forms.Toggle("  Camera follows it", lambda: mover.follow,
                                    lambda on: setattr(mover, "follow", on)),
                       forms.Button("  Camera on it", lambda: (mover.look(), f"Camera on {mover.label()}")[1]),
                       forms.Button("  Lock / unlock this part", mover.toggle_lock,
                                    "Held where it is, also after Select Part Move stops (X with the menu closed)"),
                       forms.Button("  Give this part back", mover.let_go,
                                    "The game moves it again (D-pad Down with the menu closed)"),
                       forms.Button("  Give every part back", mover.let_all_go)]
        return fields

    def move_axis(self, axis, value):
        """Teleport Link with one coordinate changed (the game's own teleport, as Move Link)."""
        from . import calls, player
        from cemu import memory
        position = list(game.player_position() or ())
        actor = player.player_actor()
        if not position or not actor:
            raise RuntimeError("Link is not loaded")
        if not calls.available():
            raise RuntimeError("This Cemu build cannot call game functions (rebuild it)")
        position[axis] = float(value)
        if getattr(self, "_block", None) is None:
            self._block = memory.scratch(0x40)
        memory.write_bytes(self._block, calls.yaw_matrix(position, math.radians(player.yaw_degrees() or 0.0)))
        memory.call(calls.SET_PLAYER_MATRIX[0], (actor, self._block), expected_opcode=calls.SET_PLAYER_MATRIX[1])
        return None

    def warp_save(self):
        from .world import save_position
        position = save_position()
        if not position:
            raise RuntimeError("no save position")
        return self.warp.start(position[0], position[1] + 1.0, position[2])

    def apply_locks(self):
        """Every frame, also while the page is closed."""
        if self.form is not None and self.form.locks:
            self.form.apply_locks()
        cursed = getattr(self, "_curse", None)
        if cursed is not None and cursed.active:
            try:
                cursed.update()                                # Curse Link: his pairs with movable bodies
            except (RuntimeError, ValueError):
                pass
        body = getattr(self, "_body", None) or getattr(getattr(self, "world_view", None), "body", None)
        if body is not None and getattr(body, "body_lock", 0.0):
            try:
                body.update_body_lock()                            # Upside-down Link: kept at 180
            except RuntimeError:
                pass

    def handle(self, menu):
        if self.form is None:
            self.form = forms.Form(menu, self.style, self.assets)
            self.form.active = True
        self.form.set_fields(self.fields())
        pad = menu.pad
        if self.form.overlay is None:
            kind, name = menu.shoulder.update(pad)
            if pad.hit("B"):
                menu.leave()
                return
            if pad.hit("ZL"):
                self.column = "left" if self.column == "right" else "right"
                return
            if self.column == "left":
                self.form.active = False
                rows = self.info_lines()
                if rows:
                    if pad.hit("Down", True):
                        self.left_cursor = (self.left_cursor + 1) % len(rows)
                    if pad.hit("Up", True):
                        self.left_cursor = (self.left_cursor - 1) % len(rows)
                    self.left_cursor = min(self.left_cursor, len(rows) - 1)
                    if kind == "hold" and name == "R":
                        label = rows[self.left_cursor][0]
                        menu.toggle_pin(self.watch_node("info", label), (PLAYER_WATCH, "info", label))
                return
            if kind == "hold" and name == "R" and self.form.fields:
                field = self.form.fields[self.form.index]
                menu.toggle_pin(self.watch_node("field", field.label), (PLAYER_WATCH, "field", field.label))
                return
        self.form.active = True
        self.form.handle(pad)

    def watch_node(self, part, label):
        """A Watches-panel row for a live row (part "info") or a field (part "field") of this page, read again
        every time it is drawn."""
        def value():
            if part == "info":
                view = getattr(self, "world_view", None)
                impulse = getattr(view, "impulse", None)
                if impulse is not None and label in impulse.ROW_NAMES:     # cheap: no full live column
                    return next((row[1] for row in impulse.rows(BAD, TEXT, DIM) if row[0] == label), "n/a")
                return next((row[1] for row in self.info_lines() if row[0] == label), "not shown now")
            field = next((f for f in self.fields() if f.label == label), None)
            return field.text() if field is not None else "not shown now"
        return base.Text(f"{label}", value, key=label)

    def resolve(self, path):
        """Watches of this page, also from the last run: (PLAYER_WATCH, "info" / "field", label)."""
        if len(path) == 3 and path[0] == PLAYER_WATCH and path[1] in ("info", "field"):
            return self.watch_node(path[1], path[2])
        return None

    def info_lines(self):
        """The live rows of the left column: [(name, value, colour)], built once a frame (the page's handle and
        draw and every watched row ask for them)."""
        frame = getattr(getattr(self, "game_state", None), "frame", None)
        cached = getattr(self, "_info_cache", None)
        if frame is not None and cached is not None and cached[0] == frame:
            return cached[1]
        lines = self.build_info_lines()
        self._info_cache = (frame, lines)
        return lines

    def build_info_lines(self):
        from . import player, world as worldmod
        position = game.player_position()
        count, rows, override, state = game.reset_positions()
        fmt = lambda p: "  ".join(f"{v:.2f}" for v in p) if p else "n/a"          # noqa: E731
        stamina, extra, top = player.stamina(), player.extra_hearts(), player.stamina_max()
        grounded = player.flags_word(0x8D4)
        body = self.body()
        if body is not None:
            body.update(getattr(getattr(self, "world_view", None), "frames", 0))
        surf = body.stored_tilt() if body is not None else None
        spin = body.stored_spin() if body is not None else None
        board_speed = body.board_velocity() if body is not None else None
        lines = [("Position", fmt(position), GOLD),
                 ("Facing (yaw)", f"{player.yaw_degrees()} deg" if position else "-", TEXT),
                 ("Shield Tilt", f"{surf[0]:.1f} deg toward {surf[1]:+.1f}" if surf is not None
                  else "n/a", BAD if surf is not None and surf[0] > 3.0 else TEXT),
                 ("Shield Skew (Spin)", f"{spin[0]:.1f} deg/frame toward {spin[1]:+.1f}" if spin is not None
                  else "n/a", BAD if spin is not None and spin[0] > 3.0 else TEXT),
                 ("Board Velocity", f"{board_speed:.2f} m/s" if board_speed is not None else "n/a", TEXT),
                 ("Stamina", f"{stamina:g} / {top:g}  ({stamina / 1000:.2f} wheels)" if stamina is not None
                  and top is not None else "n/a", TEXT),
                 ("Extra stamina? (+0x6C)", f"{player.stamina_extra()}", DIM),
                 ("Extra hearts? (+0x1A24)", str(extra) if extra is not None else "n/a", DIM),
                 ("State bits +0x8D4 (raw)", f"0x{grounded:08X}" if grounded is not None else "n/a", DIM),
                 ("Section", world_section((position[0], position[2])) if position else "-", TEXT),
                 ("Hearts", f"{(player.life() or 0) / 4:g}", TEXT),
                 ("Stage start", fmt(game.floats(game.STAGE_START_POS, 3)), TEXT),
                 ("Save position", fmt(worldmod.save_position()), theme.MARK_SAVE),
                 ("Respawn state", f"{state}  ({count} points)", BLUE if state else TEXT),
                 ("Respawn override", fmt(override[:3]) if override else "none",
                  theme.MARK_OVERRIDE if override else TEXT)]
        lines += [(f"Respawn {i}", fmt(row[1:4]), theme.MARK_RESPAWN) for i, row in enumerate(rows[:2])]
        lines += [(text, fmt(where), theme.MARK_HORSE) for text, where in worldmod.horse_positions()]
        view = getattr(self, "world_view", None)
        if view is not None and getattr(view, "impulse", None) is not None:
            at = next((i + 1 for i, row in enumerate(lines) if row[0] == "Board Velocity"), len(lines))
            lines[at:at] = view.impulse.rows(BAD, TEXT, DIM)
        locked = getattr(view, "locked", None)
        if locked is not None:
            at = next((i for i, row in enumerate(lines) if row[0] == "Shield Tilt"), len(lines))
            lines[at:at] = locked.rows(always=view.locked_state)
        if getattr(view, "attention", False):
            view.attention_point.update()
            at = next((i for i, row in enumerate(lines) if row[0] == "Locked state"), len(lines))
            lines[at:at] = view.attention_point.rows()
        if getattr(view, "prompt_triggers", False):
            at = next((i for i, row in enumerate(lines) if row[0] == "Locked state"), len(lines))
            lines[at:at] = view.triggers.rows()
        if getattr(self, "player_state", None) is not None:
            at = next((i for i, row in enumerate(lines) if row[0] == "Locked state"), len(lines))
            lines.insert(at, ("Player State", *self.player_state.summary()))
        soul = getattr(view, "soul_parts", None)
        if soul is not None:
            at = next((i for i, row in enumerate(lines) if row[0] == "Locked state"), len(lines))
            lines[at:at] = soul.rows(always=view.soul)
        if self.move_link is not None and self.move_link.on:
            lines.insert(1, ("Move Link", "ON (left stick, ZR / ZL, Y)", BLUE))
        mover = getattr(self, "select_move", None)
        if mover is not None:
            lines[1:1] = mover.rows()
        view = getattr(self, "world_view", None)
        if view is not None and view.grounds is not None:
            view.grounds.update(view.frames)
            lines[1:1] = view.grounds.colored_rows()
            if view.ground_info is not None and position:
                # Do not start the offline collision builder from a Player glance (leftover GIL hitches after B).
                view.ground_info.under(position, scene=view.scene(), request=False)
                at = 1 + len(view.grounds.rows())
                lines[at:at] = [(name, value, BLUE if index == 0 else TEXT)
                                for index, (name, value) in enumerate(view.ground_info.rows())]
        if getattr(self, "game_state", None) is not None:
            unit = self.game_state.unit
            lines.insert(2, ("Stage / map unit", f"{self.game_state.folder or '?'}  {'/'.join(unit) if unit else '-'}",
                             TEXT))
        return lines

    def draw(self, menu):
        left = self.column == "left"
        prompts = ([("Pad", "Row"), ("R held", "Watch"), ("ZL", "Change column"), ("B", "Back")] if left else
                   [("Pad", "Field / change"), ("A", "Press / type"), ("X", "Lock"), ("R held", "Watch"),
                    ("ZL", "Live column"), ("B", "Back")])
        self.frame(menu, "live", prompts)
        lines = self.info_lines()
        self.draw_left_rows(lines, menu)
        if self.form is None:
            self.form = forms.Form(menu, self.style, self.assets)
            self.form.active = True
        self.form.set_fields(self.fields())
        self.form.draw(self.split + 24, TOP + 18, RIGHT - 20, self.NOTE_TOP - 10, "Change",
                       note_box=(self.split + 16, self.NOTE_TOP, RIGHT - 12, BOTTOM - 10))
        self.form.draw_overlay(menu.pulse)
        self.finish(menu)

    def draw_left_rows(self, rows, menu=None):
        style, left, right, y = self.style, LEFT + 22, self.split - 30, TOP + 18
        visible = int((BOTTOM - 10 - y) // 29)
        active = self.column == "left" and rows
        place = min(self.left_cursor, len(rows) - 1) if rows else 0
        first = max(0, min(place - visible // 2, len(rows) - visible)) if active else 0
        watched = {pin[0] for pin in menu.pins} if menu is not None else set()
        for index, (name, value, color) in enumerate(rows[first:first + visible]):
            if active and first + index == place:
                theme.fill(left - 8, y - 3, right + 8, y + 25, 4, theme.fade(GOLD, 0.14 + 0.06 * menu.pulse))
                theme.outline(left - 8, y - 3, right + 8, y + 25, 4, GOLD, 1.2)
            if (PLAYER_WATCH, "info", name) in watched:
                overlay.circle_filled((left - 14, y + 10), 3.5, BLUE)
            style.text((left, y), DIM, name, 18)
            style.text((right, y), color, style.fit(value, right - left - 200, 18), 18, align=1.0)
            overlay.line((left, y + 25), (right, y + 25), RULE_FAINT, 1.0)
            y += 29
        if active and len(rows) > visible:
            menu.scroll_bar(self.split - 15, TOP + 14, BOTTOM - 14, first, visible, len(rows))


def memory_read(address, kind):
    from cemu import memory
    return memory.read_f32(address) if kind == "f32" else memory.read_s32(address)


def memory_write(address, kind, value):
    from cemu import memory
    if kind == "f32":
        memory.write_f32(address, float(value))
    else:
        memory.write_s32(address, int(value))


class WorldViewPage(Grid):
    """Settings of the world view (botw.worldview) in a small panel, so the game stays visible. The drawing goes on
    while the menu is closed. The free camera (D-pad Down + L + R + B) is switched here too."""
    title, tabs = "World view", ("View",)

    def __init__(self, style, assets, view, freecam=None):
        super().__init__(style, assets)
        self.view, self.form, self.freecam = view, None, freecam

    def fields(self):
        from .worldview import ORIGIN_TYPES
        v = self.view

        def toggle(text, name, note="", swatch=None):
            field = forms.Toggle(text, lambda: getattr(v, name), lambda on: setattr(v, name, on), note)
            field.swatch = swatch
            return field
        fields = []

        def under(parent, *children):
            """children show only while their parent is on (the list stays short)."""
            fields.append(parent)
            if parent.get():
                fields.extend(child for child in children if child is not None)

        if self.freecam is not None:
            under(forms.Toggle("Free camera", lambda: self.freecam.on,
                               lambda on: self.freecam.on != on and self.freecam.toggle(),
                               "Down + L + R + B (Menu > combinations). Runs while the menu is closed: left stick "
                               "moves, right stick looks, ZR / ZL up / down, hold Y faster"),
                  forms.Number("  speed", lambda: round(self.freecam.speed, 2),
                               lambda x: setattr(self.freecam, "speed", float(x)), 0.05, 20.0, 0.05, 10))
        from .actors import BODY_ROLES
        from .worldview import AREA_KINDS, COLLISION_COLORS, COLLISION_PARTS, COLLISION_SHAPES, COLOR_MODES, DRAW, \
            PART_COLORS

        def switch(table, key, text, color, note=""):
            field = forms.Toggle(text, lambda: table[key], lambda on: table.__setitem__(key, on), note)
            field.swatch = color
            return field
        progress = v.live_static_progress() if v.collision else ""
        under(toggle("Map collision (static)", "collision",
                     "The map's own collision around Link, not actors (see Actor colliders): terrain heightmap, "
                     "water, ground meshes, objects, trees, climbable walls; in shrines and dungeons all of it"),
              forms.Button("  refetch now" + (f" ({progress})" if progress else ""), v.refetch_collision,
                           "Read from the game's Havok world (what is loaded around Link, a few seconds to read): "
                           "forget what was read and read it again"),
              forms.Choice("  colour by", lambda: v.collision_colors,
                           lambda mode: setattr(v, "collision_colors", mode), lambda: list(COLOR_MODES),
                           note="shape: the kind of Havok shape; part: which part of the map; material: what it is "
                                "made of (grass, snow, water, hot water, lava...)"),
              toggle("  legend + what is under Link", "collision_legend",
                     "Bottom left, with colours by material: the terrain and water at Link and the materials drawn")
              if v.collision_colors == "material" else None,
              *[switch(v.collision_parts, key, f"  part: {label}",
                       PART_COLORS[key] if v.collision_colors == "part" else None,
                       note)
                for key, label, note in COLLISION_PARTS],
              *[switch(v.collision_shapes, kind, f"  shape: {label}",
                       COLLISION_COLORS[kind] if v.collision_colors == "shape" else None)
                for kind, label in COLLISION_SHAPES])
        types = [forms.Toggle(f"  {label_text}", lambda key=key: v.types_on[key],
                              lambda on, key=key: v.types_on.__setitem__(key, on))
                 for key, label_text, _color, _test in ORIGIN_TYPES]
        under(toggle("Map objects", "origins", "A small sphere at every map object's origin, coloured by type; an "
                                               "object whose actor is loaded gets a * after its name, and a line "
                                               "to where the actor is now when it moved"),
              forms.Choice("  from", lambda: v.load_mode, lambda mode: setattr(v, "load_mode", mode),
                           lambda: ["radius", "unit"],
                           note="radius: objects within Radius of Link; unit: every object of the current map unit "
                                "(MainField section, shrine or dungeon)"),
              toggle("  names", "labels", "Coloured like their origin type; green: Link is inside it"),
              toggle("  dim the unloaded", "loaded_check", "Dim the objects that have no live actor right now"),
              toggle("  loaded only", "loaded_only", "Only objects with a live actor right now: their origins, "
                                                     "names; the others are not drawn. Area and air wall shapes are drawn by Trigger "
                                                     "areas only, with its own switch"),
              *types)
        under(toggle("Live actors (moving too)", "live_actors", "Every other actor in the game's process lists "
                                                                "(not map objects), where it is now; * names"),
              toggle("  their names", "live_labels"))
        under(toggle("Actor colliders (live)", "live_colliders",
                     "Every frame: the Havok bodies of actors near Link (enemies, movable objects, weapons...), "
                     "coloured by what each body is for (its name in the actor's physics file). Not the map: see "
                     "Map collision"),
              *[switch(v.live_roles, key, f"  {text}", None if v.colliders_by_shape else color,
                       "Bodies named Attack...: they hit others" if key == "attack" else
                       "Tgt / TgtContact: what attacks hit" if key == "target" else
                       "Body / BodyContact: solid, pushes and is pushed" if key == "push" else
                       "ChemicalObject: takes and gives fire, ice, electricity" if key == "chemical" else
                       "Unnamed or other bodies (Link's, camera, sensors)")
                for key, text, color in BODY_ROLES],
              toggle("  colour by shape instead", "colliders_by_shape",
                     "Sphere yellow, capsule green, cylinder sand, box orange, convex violet"),
              toggle("  collider names", "collider_labels",
                     "Each collider named by its owner actor and body, with its collision layer and what it stops "
                     "or senses (from the game's layer tables), e.g. a wall that only stops horses"))
        from .hardcoded_triggers import HARDCODED_TRIGGERS
        under(toggle("Trigger areas", "areas", "Area / tag shapes, coloured by kind; green while Link is inside"),
              toggle("  loaded only" + ("" if not v.areas_loaded or v.loaded_known() else
                                        " (finding loaded actors...)"), "areas_loaded",
                     "Only areas whose actor is loaded right now (its own switch: Map objects' 'loaded only' does "
                     "not change it)"),
              toggle("  contact test", "trigger_contact"),
              *[switch(v.area_on, key, f"  {text}", color, "Names containing " +
                       (" / ".join(markers) if markers[0] else "Tag (anything else)"))
                for key, text, markers, color in AREA_KINDS],
              forms.Number("  fill opacity", lambda: round(v.trigger_opacity, 2),
                           lambda x: setattr(v, "trigger_opacity", max(0.05, min(1.0, float(x)))),
                           0.05, 1.0, 0.05, 4.0,
                           note="Shared opacity for Trigger areas fills and hard-coded wall faces. Raise it to make "
                                "walls less transparent (1.0 = fully opaque)"),
              toggle("  Hard-coded (wiki)", "hardcoded_triggers",
                     "Executable bounds from zeldamods: Great Plateau barrier (IsGet_PlayerStole2) and the One-Hit "
                     "Obliterator trial soft box (BalladOfHeroes_Step02 / Step03). Green while Link is inside and "
                     "the flag state says the trigger is active; grey when inactive"),
              *([switch(v.hardcoded_on, key, f"    {text}", color, note)
                 for key, text, color, note in HARDCODED_TRIGGERS] if v.hardcoded_triggers else []))
        from .prompttriggers import TRIGGER_PARTS
        under(toggle("Attention Display", "prompt_triggers",
                     "The game's attention checks near Link, read from its own check objects. Choose below: Button "
                     "prompts (talk, open, pick up, cook ...; within 40 m) and / or Target radius (lock-on, sword "
                     "search, name balloons ...; within 25 m); each can be shown on its own. Shown: the areas, the "
                     "line of sight to Link's attention point, the way Link must face, and the state checks (riding, "
                     "swimming, carrying ...). Green passes, red fails, grey not known; gold label: the game offers "
                     "it now. Filled shapes draws the areas see-through as well. Rows on the Player page"),
              *[switch(v.trigger_parts, key, f"  {text}", color, note) for key, text, color, note in TRIGGER_PARTS])
        under(toggle("Inspect centre object", "inspect", "Details of the object nearest the screen centre: unload "
                                                         "radius (generation group), trigger shape and contact"),
              toggle("  its unload radius", "unload_radius",
                     "Map object: its generation group's unload radius; live actor: its traverseDist around it"),
              forms.Toggle("  only its group (Down+L+R+ZR)",
                           lambda: (v.isolated is not None or v.isolated_live is not None) and v.focused is None
                           and v.focused_live is None,
                           lambda on: ((v.isolated is not None or v.isolated_live is not None) != on
                                       and v.toggle_isolate())),
              forms.Toggle("  inspect only it (L+R+RS)", lambda: v.focused is not None or v.focused_live is not None,
                           lambda on: (v.focused is not None or v.focused_live is not None) != on
                           and (v.toggle_focus_camera(self.freecam) if self.freecam is not None else v.toggle_focus()),
                           "Only the centre object or live actor is shown, with its shape and details, and the free "
                           "camera circles it: right stick turns around it, left stick zooms, ZR / ZL aim up / down. "
                           "X switches to moving it (left stick, ZR / ZL up / down, hold Y faster) and back. "
                           "It works with the free camera only: L + R + right stick click again (or the free camera "
                           "off) ends all of it"))
        fields += [
            toggle("Shrine entrance radius (100 m)", "shrine_radius",
                   "Infinite XZ cylinder in which Link can enter the shrine; green while inside"),
            toggle("Shrine elevator unload radius", "elevator_unload", "A_01 64 m, SP 528 m, DLC 1500 m"),
            forms.Number("Radius", lambda: v.radius, lambda x: setattr(v, "radius", x), 20.0, 1000000.0, 10.0, 10.0,
                         note="Object visibility radius in meters; increase for more objects, decrease for better "
                              "performance"),
            forms.Number("Collision draw distance", lambda: v.draw_distance,
                         lambda x: setattr(v, "draw_distance", max(20.0, min(12000.0, float(x)))),
                         20.0, 12000.0, 10.0, 50.0,
                         note="Map collision and actor colliders are drawn only where the game camera looks, up to "
                              "this many metres in front of it; lower it for more speed (300–800 is typical). "
                              "Filled map collision shares Cemu's 200,000 filled-triangle budget: if the fill "
                              "stops short of the lines, lower this"
                              + ("" if DRAW["supported"] else " (needs a newer Cemu build: drawn to Radius now)"))]
        fields += [forms.Number("Opacity", lambda: round(v.opacity, 2), lambda x: setattr(v, "opacity", x),
                                0.1, 1.0, 0.05, 4.0),
                   toggle("Show through terrain (all views)", "behind_terrain",
                          "On: every view is drawn through the terrain and map collision. Off: what is behind them "
                          "is hidden (the loaded map collision is read for that, up to the collision draw distance)"),
                   toggle("Filled (all views)", "fill_volumes",
                          "Every view that is on drawn as see-through volumes too, where it has one: map collision, "
                          "actor colliders, trigger areas and object bounds, the player page's shapes, shrine "
                          "cylinders"),
                   toggle("  map collision", "collision_filled"),
                   toggle("  actor colliders", "fill_colliders"),
                   toggle("  trigger areas and object bounds", "fill_areas"),
                   toggle("  player page shapes", "fill_player",
                          "Link's physics bodies, the surf board, the ledge guard and slide planes, the ground "
                          "triangle"),
                   toggle("  shrine entrance cylinders", "fill_shrines"),
                   toggle("Debug details", "debug_rows", "Actor search and timings beside this panel")]
        return fields

    def handle(self, menu):
        if self.form is None:
            self.form = forms.Form(menu, self.style, self.assets)
        self.form.active = True
        self.form.set_fields(self.fields())
        if menu.pad.hit("B"):
            menu.leave()
            return
        self.form.handle(menu.pad)

    def draw(self, menu):
        if self.form is None:
            self.form = forms.Form(menu, self.style, self.assets)
            self.form.active = True
        self.form.set_fields(self.fields())
        x0, y0, x1, y1 = 24, 24, 520, 676                # the explanation box is the panel's bottom: the right
        theme.panel(x0, y0, x1, y1)                      # side holds the state and object panels
        self.style.text((x0 + 16, y0 + 10), TEXT, "World view", 26, "Special")
        problem = self.view.problem
        self.form.draw(x0 + 20, y0 + 56, x1 - 20, y1 - 166 - (20 if problem else 0),
                       note_box=(x0 + 10, y1 - 150, x1 - 10, y1 - 10))
        if problem:
            self.style.text((x0 + 20, y1 - 174), BAD, self.style.fit(problem, x1 - x0 - 40, 14), 14)
        self.draw_state(x1 + 12, y0)
        self.style.prompts(x0, 690, [("Pad", "Change"), ("B", "Back")], 16, 600)
        self.finish(menu)

    def draw_state(self, x, y):
        """Game state and live actor counts beside the panel."""
        view, rows = self.view, []
        if view.state is not None:
            rows += view.state.rows() if getattr(view, "debug_rows", False) else view.state.rows()[:4]
        shape = getattr(view, "_shape", None)
        if shape is not None and getattr(view, "debug_rows", False):
            aspect, sx, sy, source = shape[2]
            fov = math.degrees(view.found_fovy) if view.auto_fovy and view.found_fovy else view.fovy_degrees
            at = f" @{view.fovy_address:08X}" if view.auto_fovy and view.fovy_address else ""
            near_far = getattr(view, "_near_far", None)
            depth = f", near {near_far[0]:g} far {near_far[1]:g}" if near_far else ""
            rows.append(("Projection", f"{fov:.1f} deg, aspect {aspect:.3f}, shift ({sx:+.3f}, {sy:+.3f}){depth}, "
                                       f"{source}{at}, {len(view.projections)} camera(s)"))
        if view.live is not None:
            live = view.live
            rows += [("Live actors", str(len(live.items))), ("Near Link", str(len(view.live_near))),
                     ("Loaded objects", f"{len(view.loaded_hashes)} of {len(view.by_hash)}")]
            if getattr(view, "debug_rows", False):
                rows += [("Matrix offset", "?" if live.matrix_offset is None else f"+0x{live.matrix_offset:X}"),
                         ("Hash path", "searching" if live.hash_path is None else
                          "+".join(f"0x{o:X}" for o in live.hash_path)),
                         ("Body classes", f"{len(live.body_paths)} done, {len(live.pending)} to search")]
                rows += view.timing_rows()
            if view.live_kinds and view.colliders_by_shape:
                from .actors import SHAPE_NAMES
                rows.append(("Shapes", ", ".join(f"{SHAPE_NAMES.get(k, 'other')} {n}"
                                                 for k, n in sorted(view.live_kinds.items(), key=str))))
            elif view.live_colliders and getattr(view, "role_counts", None):
                rows.append(("Bodies", ", ".join(f"{k} {n}" for k, n in sorted(view.role_counts.items()))))
        if getattr(view, "collision", False) and getattr(view, "collision_colors", "") == "material":
            rows += [(name, value) for name, value, _color in view.under_rows()]
            if view.legend:
                rows.append(("Materials drawn", ", ".join(label for label, _color, _n in view.legend[:6])))
        if not rows:
            return
        theme.panel(x, y, x + 330, y + 18 + 22 * len(rows), theme.PANEL, 8)
        for i, (name, value) in enumerate(rows):
            self.style.text((x + 14, y + 9 + 22 * i), DIM, name, 15)
            room = max(170, 290 - 9 * len(name))
            self.style.text((x + 316, y + 9 + 22 * i), TEXT, self.style.fit(value, room, 15), 15, align=1.0)
