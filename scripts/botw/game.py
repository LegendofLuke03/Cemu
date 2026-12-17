"""BotW USA v208 memory layouts, read from the matching U-King.rpx in Ghidra (see docs/BotW/MenuTool/botw-port.md).

The inventory walk is static analysis only, so Pouch checks every record it reads: one that does not look like
the layout says has Item.problem set, is shown as it is, and must not be written (Pouch.write refuses it).
"""
import re
import struct
import zlib

from cemu import event, memory

TITLE, RPX_HASH = 0x00050000101C9400, 0xFB7911AD
PAUSE_MENU_DATA, RESET_POS, PLAYER_INFO, GAME_DATA = 0x10469978, 0x10463DC0, 0x10463F38, 0x1046D5B0
STAGE_START_POS = 0x1051365C
POUCH_LIST, POUCH_ITEMS, POUCH_SIZE, POUCH_MAX = 0x4C, 0x6C, 0x220, 420     # in PauseMenuDataMgr
POUCH_VTABLE, NAME_ROOM = 0x1021B5D4, 64                                    # of PouchItem, of its name buffer
TYPES = ("Sword", "Bow", "Arrow", "Shield", "Head", "Upper", "Lower", "Material", "Food", "Key item")
SWORD, BOW, ARROW, SHIELD, HEAD, UPPER, LOWER, MATERIAL, FOOD, KEY_ITEM = range(10)
WEAPONS, ARMOR = (SWORD, BOW, SHIELD), (HEAD, UPPER, LOWER)                 # WEAPONS: value = durability x 100
# Categories the game sorts and pages separately (bows and arrows share the bow pages; armour one category)
# PauseMenuDataMgr's tab bar, rebuilt by updateInventoryInfo (0x02EB2884): the first item of each tab, its type and
# the count. A new tab starts where the category changes or after 20 items (0x13 < count).
TABS, TAB_TYPES, TAB_COUNT, TAB_ITEMS = 0x37D08, 0x37DD0, 0x37EA4, 20
# The two sead::OffsetLists of PauseMenuDataMgr: list1 (the items, +0x4C) and list2 (the free records, +0x5C); each
# {head prev, head next, mCount, offset}. mCount0 / mCount1 are their counts.
COUNTS = {"mCount0": 0x54, "mCount1": 0x64}
CATEGORY_NAMES = ("Weapons", "Bows", "Shields", "Armor", "Materials", "Food", "Key items")
KIND_GROUP = {SWORD: 0, BOW: 1, ARROW: 1, SHIELD: 2, HEAD: 3, UPPER: 3, LOWER: 3, MATERIAL: 4, FOOD: 5, KEY_ITEM: 6}
VALUE_MAX = 1_000_000
S32_MAX = 2_147_483_647                     # what a signed 32-bit value field holds at most
# flag kind -> (array index in TriggerParam, value offset, hash offset, value format)
FLAG_KINDS = {"bool": (0, 0x07, 0x08, "u8"), "s32": (1, 0x14, 0x18, "s32"), "f32": (2, 0x14, 0x18, "f32"),
              "vector2f": (6, 0x20, 0x28, "vec2"), "vector3f": (7, 0x2C, 0x38, "vec3"),
              "vector4f": (8, 0x38, 0x48, "vec4"), "string": (3, 0x8C, 0xAC, "str"),
              "string64": (4, 0xEC, 0x12C, "str"), "string256": (5, 0x32C, 0x42C, "str")}


def supported():
    import cemu
    info = cemu.get_game_info()
    return bool(info.get("running")) and info.get("title_id") == TITLE and info.get("rpx_hash") == RPX_HASH


def pointer(address):
    value = memory.read_u32(address) if memory.is_valid_address(address, 4) else 0
    return value if value and memory.is_valid_address(value, 4) else None


def text(address, limit=64):
    at = pointer(address)
    return memory.read_bytes(at, limit).split(b"\0", 1)[0].decode("ascii", "replace") if at else ""


def floats(address, count):
    return tuple(memory.read_f32(address + 4 * i) for i in range(count))


class Item:
    """One PouchItem record. `problem` is "" or why the record cannot be trusted (then: read only)."""
    __slots__ = ("address", "slot", "type", "use", "value", "equipped", "owned", "name", "modifier_value",
                 "modifier", "problem")
    HEAD = struct.Struct(">2I3i2B2x3I")                # prev, next, type, use, value, equipped, owned, name
    TAIL = struct.Struct(">iII")                       # at 64: modifier value, ?, modifier
    NAME = re.compile(rb"([A-Za-z][A-Za-z0-9_-]{2,62})\0")

    def __init__(self, data, at, address, slot, actors):
        _prev, _next, self.type, self.use, self.value, equipped, owned, name_at, _vtable, room = \
            self.HEAD.unpack_from(data, at)
        self.address, self.slot, self.equipped, self.owned = address, slot, equipped != 0, owned != 0
        self.modifier_value, _word, self.modifier = self.TAIL.unpack_from(data, at + 0x64)
        raw = data[at + 0x24:at + 0x24 + NAME_ROOM]
        found = self.NAME.match(raw)
        self.name = (found.group(1) if found else re.sub(rb"[^ -~]", b"?", raw.split(b"\0", 1)[0])).decode("ascii")
        self.problem = ""
        if not 0 <= self.type < len(TYPES):
            self.problem = f"type {self.type} is out of range"
        elif struct.unpack_from(">I", data, at + POUCH_SIZE - 4)[0] != POUCH_VTABLE:
            self.problem = "it is not a PouchItem (vtable)"
        elif name_at != address + 0x24 or room != NAME_ROOM:
            self.problem = "its name buffer is not where it should be"
        elif found is None:
            self.problem = "its name is not an actor name"
        elif actors and self.name not in actors:
            self.problem = "its name is not a known actor"
        elif not self.name_fits(actors):
            self.problem = f"its name does not fit the type {TYPES[self.type]}"
        elif equipped > 1 or owned > 1:
            self.problem = "its flags are not 0 or 1"
        elif self.value < 0:                       # any value up to the s32 limit is the user's to set
            self.problem = f"value {self.value} is out of range"

    def name_fits(self, actors=None):
        """Weapons and armour normally have Weapon_ / Armor_ names, but anything the game can hold and swing (a
        torch, a branch, an item made a weapon with the changer) is accepted when ActorInfo knows it."""
        if self.type in WEAPONS:
            return self.name.startswith("Weapon_") or bool(actors and self.name in actors)
        if self.type in ARMOR:
            return self.name.startswith("Armor_") or bool(actors and self.name in actors)
        return "Arrow" in self.name if self.type == ARROW else True

    @property
    def value_max(self):
        """The largest value an edit may set (durability x 100, dye number or quantity): the field's own limit, a
        signed 32-bit number (the game's dyes stop at 15; above is untested)."""
        return S32_MAX


class Pouch:
    """The inventory, read in one copy at most once per `max_age` frames.

    items: [Item] in menu order; slots: {slot: Item}; problem: "" or why the list itself cannot be trusted (then
    every record is read only); serial: changes with every new reading. actors: decode/actors.json, if there, to
    check names."""

    def __init__(self, actors=None):
        self.actors = actors or {}
        self.items, self.slots, self.problem, self.serial, self._frame = [], {}, "not read yet", 0, None
        self.warning = ""

    def refresh(self, max_age=0):
        frame = event.get_frame_count()
        if self._frame is None or frame < self._frame or frame - self._frame > max_age:
            self._frame, self.serial = frame, self.serial + 1
            self.items, self.problem = self._read()
            self.slots = {item.slot: item for item in self.items}
        return self.items

    def _read(self):
        manager = pointer(PAUSE_MENU_DATA)
        size = POUCH_SIZE * POUCH_MAX
        if manager is None or not memory.is_valid_address(manager, POUCH_ITEMS + size):
            return [], "the inventory is not loaded"
        data, head, low = memory.read_bytes(manager, POUCH_ITEMS + size), manager + POUCH_LIST, manager + POUCH_ITEMS
        _prev, node, count, link = struct.unpack_from(">2I2i", data, POUCH_LIST)
        if link:
            return [], f"the item list is not laid out as expected (link offset {link})"
        items, seen = [], set()
        while node != head:
            slot, rest = divmod(node - low, POUCH_SIZE)
            if rest or not 0 <= slot < POUCH_MAX or slot in seen:
                return items, f"the item list is broken after {len(items)} items"
            seen.add(slot)
            at = POUCH_ITEMS + POUCH_SIZE * slot
            items.append(Item(data, at, node, slot, self.actors))
            node = struct.unpack_from(">I", data, at + 4)[0]
        # mCount0 may be set by hand (inventory glitch research): a count that differs from the walked list is
        # reported (self.warning) but does not make the inventory read only.
        self.warning = "" if count == len(items) else f"mCount0 is {count}, the list holds {len(items)} items"
        return items, ""

    def find(self, slot, name, max_age=0):
        """The record of this name in this slot if it is still in the list, else None."""
        self.refresh(max_age)
        item = self.slots.get(slot)
        return item if item is not None and item.name == name else None

    def refusal(self, item):
        """Why this record must not be written, or ""."""
        return self.problem or item.problem

    def write(self, slot, name, value):
        """Set a record's value, after checking the list and the record as they are in this frame."""
        item = self.find(slot, name)
        if item is None:
            raise RuntimeError(self.problem or "the item is no longer there")
        refused = self.refusal(item)
        if refused:
            raise RuntimeError(f"refused: {refused}")
        item.value = max(0, min(item.value_max, int(value)))
        memory.write_s32(item.address + 0x10, item.value)

    def _checked(self, slot, name):
        item = self.find(slot, name)
        if item is None:
            raise RuntimeError(self.problem or "the item is no longer there")
        refused = self.refusal(item)
        if refused:
            raise RuntimeError(f"refused: {refused}")
        return item

    def rename(self, slot, name, new_name, allow_unknown=False, key_items=None, any_category=False):
        """Make the record another actor (weapon changer / typed name). Type and item use follow the new actor's
        profile for weapons and armour, and the key item list for key items. With any_category, materials, food,
        arrows and key items may become any item the pouch can hold (the type follows the new actor's profile or
        the key item list); otherwise such a record keeps its type. Returns the record's new type."""
        item = self._checked(slot, name)
        kind, use = change_target(self.actors, item, new_name, allow_unknown, key_items, any_category)
        if kind != item.type and item.equipped:
            raise RuntimeError("unequip it first: an equipped item cannot change category")
        memory.write_bytes(item.address + 0x24, str(new_name).encode("ascii").ljust(NAME_ROOM, b"\0")[:NAME_ROOM])
        memory.write_s32(item.address + 0x08, kind)
        memory.write_s32(item.address + 0x0C, use)
        self._frame = None
        return kind

    def set_modifier(self, slot, name, bits=None, value=None):
        """Weapon modifier bits (+0x6C) and value (+0x64): swords, bows and shields only."""
        item = self._checked(slot, name)
        if item.type not in WEAPONS:
            raise RuntimeError("only swords, bows and shields have modifiers")
        if bits is not None:
            memory.write_u32(item.address + 0x6C, int(bits) & MODIFIER_MASK)
        if value is not None:
            memory.write_s32(item.address + 0x64, max(0, min(S32_MAX, int(value))))
        self._frame = None

    def count(self, name):
        manager = pointer(PAUSE_MENU_DATA)
        return memory.read_s32(manager + COUNTS[name]) if manager else None

    def set_count(self, name, value):
        """Write mCount0 (the item list's count) or mCount1 (the free list's) as given: the game trusts these."""
        manager = pointer(PAUSE_MENU_DATA)
        if manager is None:
            raise RuntimeError("the inventory is not loaded")
        memory.write_s32(manager + COUNTS[name], int(value))
        self._frame = None
        return f"{name} = {int(value)}"

    def tab_choices(self, item=None):
        """Every place an item can be put, from the other records (so the list does not shift when the item
        moves): each category, a page per 20 of its records, and the categories with no records ("no tab yet";
        a tab the game has not discovered stays hidden). [{label, group, page, before}] in tab bar order, where
        before is the list node to insert in front of (the list head: the end)."""
        manager = pointer(PAUSE_MENU_DATA)
        head = manager + POUCH_LIST if manager else 0
        others = [e for e in self.items if item is None or e.slot != item.slot]
        by_group = {}
        for entry in others:
            by_group.setdefault(KIND_GROUP.get(entry.type, len(CATEGORY_NAMES)), []).append(entry)
        choices = []
        for group, name in enumerate(CATEGORY_NAMES):
            members = by_group.get(group, [])
            after = next((e.address for e in others if KIND_GROUP.get(e.type, 99) > group), head)
            pages = max(1, -(-len(members) // TAB_ITEMS))
            for page in range(pages):
                end = (page + 1) * TAB_ITEMS
                before = members[end].address if end < len(members) else after
                label = name if pages == 1 else f"{name} {page + 1}"
                choices.append(dict(label=label + ("" if members else " (no tab yet)"), group=group, page=page,
                                    before=before))
        return choices

    def choice_of(self, item, choices=None):
        """Which of tab_choices(item) the record sits in now: its own category when a record of the same category is
        next to it (the first material is in Materials, not in the tab before), else the category of the record
        before it (a record put at the end of another category's tab); the page counts that category's records
        before it."""
        choices = self.tab_choices(item) if choices is None else choices
        order = self.items
        at = next((i for i, e in enumerate(order) if e.slot == item.slot), None)
        if at is None:
            return 0
        own = KIND_GROUP.get(item.type)
        previous = order[at - 1] if at > 0 else None
        following = order[at + 1] if at + 1 < len(order) else None
        if any(e is not None and KIND_GROUP.get(e.type) == own for e in (previous, following)):
            group = own
        elif previous is not None:
            group = KIND_GROUP.get(previous.type)
        else:
            group = KIND_GROUP.get(following.type) if following is not None else own
        before = sum(1 for e in order[:at] if KIND_GROUP.get(e.type) == group)
        page = before // TAB_ITEMS if group == own or before == 0 else (before - 1) // TAB_ITEMS
        return next((i for i, c in enumerate(choices) if c["group"] == group and c["page"] == page),
                    next((i for i, c in enumerate(choices) if c["group"] == group), 0))

    def move_to_choice(self, slot, name, index):
        """(moved, keeps, label): put the record at the end of tab_choices()[index]. keeps: its own category (the
        game's sort, stable within a category, leaves it there); otherwise until the game sorts again."""
        item = self._checked(slot, name)
        choices = self.tab_choices(item)
        if not 0 <= index < len(choices):
            raise RuntimeError(f"there are {len(choices)} places")
        if index == self.choice_of(item, choices):
            return 0, True, choices[index]["label"]
        if any(self.refusal(entry) for entry in self.items):
            raise RuntimeError("refused: a record in the inventory looks wrong")
        choice = choices[index]
        self._insert_before(item.address, choice["before"])
        return 1, choice["group"] == KIND_GROUP.get(item.type), choice["label"]

    def _insert_before(self, node, following):
        """Unlink a record and link it back in front of `following` (a record, or the list head: the end)."""
        if following == node:
            following = memory.read_u32(node + 4)
        prev, after = memory.read_u32(node), memory.read_u32(node + 4)
        memory.write_u32(prev + 4, after)                       # unlink
        memory.write_u32(after, prev)
        before = memory.read_u32(following)                     # insert before `following`
        memory.write_u32(node, before)
        memory.write_u32(node + 4, following)
        memory.write_u32(before + 4, node)
        memory.write_u32(following, node)
        self._frame = None

    def tabs(self):
        """[(first item address, its type)] of the game's tab bar, in order (empty when not readable)."""
        manager = pointer(PAUSE_MENU_DATA)
        if manager is None or not memory.is_valid_address(manager + TAB_COUNT, 4):
            return []
        count = memory.read_s32(manager + TAB_COUNT)
        if not 0 < count <= 50:
            return []
        firsts = struct.unpack(f">{count}I", memory.read_bytes(manager + TABS, 4 * count))
        kinds = struct.unpack(f">{count}i", memory.read_bytes(manager + TAB_TYPES, 4 * count))
        return list(zip(firsts, kinds))

    def tab_of(self, item, tabs=None):
        """The index of the tab the item is shown in (its place in the list after a tab's first item)."""
        tabs = self.tabs() if tabs is None else tabs
        firsts, index = {first: i for i, (first, _kind) in enumerate(tabs)}, -1
        for entry in self.items:
            index = firsts.get(entry.address, index)
            if entry.slot == item.slot:
                return index
        return -1

    def tab_label(self, index, tabs=None):
        tabs = self.tabs() if tabs is None else tabs
        if not 0 <= index < len(tabs):
            return "?"
        group = KIND_GROUP.get(tabs[index][1])
        name = CATEGORY_NAMES[group] if group is not None else f"type {tabs[index][1]}"
        same = [i for i, (_first, kind) in enumerate(tabs) if KIND_GROUP.get(kind) == group]
        return name if len(same) < 2 else f"{name} {same.index(index) + 1}"

    def move_to_tab(self, slot, name, tab):
        """Put a record in another tab of the game's tab bar. (moved, keeps) - keeps: the game's sort leaves it
        there (a page of its own category); otherwise it sits among another category's items, which lasts until
        the game sorts the inventory again (picking something up, the Sort button), and only the tabs may be
        rebuilt (botw.calls.rebuild_tabs), not re-sorted."""
        item = self._checked(slot, name)
        tabs = self.tabs()
        if not 0 <= tab < len(tabs):
            raise RuntimeError(f"there are {len(tabs)} tabs")
        current = self.tab_of(item, tabs)
        if tab == current:
            return 0, True
        first, kind = tabs[tab]
        if KIND_GROUP.get(kind) == KIND_GROUP.get(item.type):
            group = [entry for entry in self.items if KIND_GROUP.get(entry.type) == KIND_GROUP.get(item.type)]
            index = next(i for i, entry in enumerate(group) if entry.slot == item.slot)
            start = next((i for i, entry in enumerate(group) if entry.address == first), None)
            if start is None:
                raise RuntimeError("that tab's first item was not found")
            return self.move(slot, name, start - index), True
        if any(self.refusal(entry) for entry in self.items):
            raise RuntimeError("refused: a record in the inventory looks wrong")
        manager = pointer(PAUSE_MENU_DATA)
        following = tabs[tab + 1][0] if tab + 1 < len(tabs) else manager + POUCH_LIST   # end of that tab
        self._insert_before(item.address, following)
        return 1, False

    def move(self, slot, name, steps):
        """Move a record `steps` places among the records of its own category (negative: earlier), relinking the
        list nodes {prev +0, next +4}. The game's own sort is stable within a category, so the order stays."""
        item = self._checked(slot, name)
        group = [entry for entry in self.items if KIND_GROUP.get(entry.type) == KIND_GROUP.get(item.type)]
        index = next(i for i, entry in enumerate(group) if entry.slot == item.slot)
        target = max(0, min(len(group) - 1, index + int(steps)))
        if target == index:
            return 0
        if any(self.refusal(entry) for entry in group):
            raise RuntimeError("refused: another record in this category looks wrong")
        manager = pointer(PAUSE_MENU_DATA)
        node, anchor = item.address, group[target].address
        prev, after = memory.read_u32(node), memory.read_u32(node + 4)
        memory.write_u32(prev + 4, after)                       # unlink
        memory.write_u32(after, prev)
        if target > index:                                      # insert after the anchor
            following = memory.read_u32(anchor + 4)
            memory.write_u32(node, anchor)
            memory.write_u32(node + 4, following)
            memory.write_u32(following, node)
            memory.write_u32(anchor + 4, node)
        else:                                                   # insert before the anchor
            before = memory.read_u32(anchor)
            memory.write_u32(node, before)
            memory.write_u32(node + 4, anchor)
            memory.write_u32(before + 4, node)
            memory.write_u32(anchor, node)
        self._frame = None
        return target - index


# Actor profile -> (pouch type, item use), as PauseMenuDataMgr::getType does it (decomp uiPauseMenuDataMgr.cpp)
PROFILE_TYPE = {"WeaponSmallSword": (SWORD, 0), "WeaponLargeSword": (SWORD, 1), "WeaponSpear": (SWORD, 2),
                "WeaponBow": (BOW, 3), "WeaponShield": (SHIELD, 4), "ArmorHead": (HEAD, 5),
                "ArmorUpper": (UPPER, 6), "ArmorLower": (LOWER, 7)}
# The record's use byte for the non-equipment kinds (ItemUse in the same decompilation); decode/key_items.json
# holds the actors the game tags Important (use 9) or makes HorseReins (also 9).
USE_ITEM, USE_KEY_ITEM = 8, 9
# Weapon modifier bits (decomp actWeapon.h WeaponModifier); the game reads +0x6C (bits) and +0x64 (value) for
# types below 4 (WeaponModifierInfo 0x0249C700) and saves them for swords, bows and shields (0x02EB3764).
MODIFIER_BITS = ((0x1, "Attack up"), (0x2, "Durability up"), (0x4, "Critical hit"), (0x8, "Long throw"),
                 (0x10, "Multi shot"), (0x20, "Zoom"), (0x40, "Quick shot"), (0x80, "Shield surf"),
                 (0x100, "Guard up"), (0x80000000, "Yellow (+)"))
MODIFIER_MASK = sum(bit for bit, _name in MODIFIER_BITS)


def change_target(actors, item, name, allow_unknown=False, key_items=None, any_category=False):
    """(type, use) a record becomes when renamed to `name`, or raise ValueError saying why not.

    Weapons and armour may become any weapon or armour (the type and tab follow the new actor's profile); any
    record may become a key item (decode/key_items.json: the game's Important-tagged actors and bridles, tab
    Key items, use 9). With any_category, other records (materials, food, arrows) may also become weapons,
    armour or key items - i.e. anything the pouch has a category for; otherwise they keep their type. Unknown
    names are refused unless allow_unknown (the game may not cope with them)."""
    name = str(name)
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{2,62}", name):
        raise ValueError("names are 3-63 letters, digits, _ or -")
    info = actors.get(name)
    if info is None and not allow_unknown and not (key_items and name in key_items):   # key items: their own list
        raise ValueError(f"{name} is not in ActorInfo (decode/actors.json)")
    if item.type in WEAPONS + ARMOR and not any_category:
        target = PROFILE_TYPE.get((info or {}).get("profile", ""))
        if target is not None:
            return target
        if not allow_unknown and not (key_items and name in key_items):
            raise ValueError(f"{name} is not a weapon or armour (turn on 'Allow names not in ActorInfo' to "
                             "keep its category anyway)")
        if key_items and name in key_items:
            return KEY_ITEM, USE_KEY_ITEM
        return item.type, item.use
    if item.type == ARROW and "Arrow" not in name and not any_category:
        raise ValueError("arrows can only become other arrows")
    if key_items and name in key_items:
        return KEY_ITEM, USE_KEY_ITEM
    if any_category:
        # The game's own getItemUse (decomp uiPauseMenuDataMgr.cpp): equipment by profile, Important items 9,
        # everything else Item 8; the pouch type follows the actor (item_kind).
        target = PROFILE_TYPE.get((info or {}).get("profile", ""))
        if target is not None:
            return target
        kind = item_kind(info, name, key_items or ())
        if kind == KEY_ITEM:
            return KEY_ITEM, USE_KEY_ITEM
        if kind in (ARROW, FOOD, MATERIAL):
            return kind, USE_ITEM
        if "Arrow" in name:
            return ARROW, USE_ITEM
        return MATERIAL, USE_ITEM
    return item.type, item.use


def item_kind(info, name, key_items=()):
    """The pouch type an actor has as an item, or None if it is not one: equipment by profile, key items from
    decode/key_items.json, arrows (profile Bullet), food (CookResult, or Item with sortKey 50000-69999: roasted,
    chilled: sortKey 60000-69999) and materials (Item / CapturedActor, sortKey 30000-39999), as the game's
    tabs sort them."""
    profile = (info or {}).get("profile", "")
    if profile in PROFILE_TYPE:
        return PROFILE_TYPE[profile][0]
    if name in key_items:
        return KEY_ITEM
    if profile == "Bullet" and "Arrow" in name:
        return ARROW
    sort = (info or {}).get("sortKey") or 0
    if profile == "CookResult" or profile == "Item" and 60000 <= sort < 70000:    # dishes; roasted, chilled
        return FOOD
    if profile in ("Item", "CapturedActor") and 30000 <= sort < 40000:          # plants, meat, fish, insects,
        return MATERIAL                                       # ores, monster parts (not rupees, dyes, arrows)
    return None


def player_position():
    info = pointer(PLAYER_INFO)
    return floats(info + 0x4C, 3) if info and pointer(info + 0x30) else None


def reset_positions():
    """(count, [(address, x, y, z, angle)], override or None, state) of PlayerResetPosMgr."""
    manager = pointer(RESET_POS)
    if manager is None:
        return 0, [], None, 0
    count = max(0, min(64, memory.read_s32(manager + 0x10)))
    rows = [(manager + 0x14 + 16 * i, *floats(manager + 0x14 + 16 * i, 4)) for i in range(count)]
    override = floats(manager + 0x41C, 4) if memory.read_u8(manager + 0x418) else None
    return count, rows, override, memory.read_s32(manager + 0x434)


_DIGESTS = {}                     # kind -> hash offset confirmed on the running game


TRIGGER_PARAM = 0x710                  # GameDataMgr: **(+0x710) is the TriggerParam the game's getters read (0x02E146A4)
HASH_SLOT, VALUE_SLOT = 0x14, 0x8C       # flag vtable (+0): getHash (0x03208CD4), getValue (0x03234B08)
_LAYOUTS = {}                            # kind -> (hash steps, value steps)


def parse_getter(function):
    """The loads a tiny getter does on its object: [(op, displacement)] ending in the value it returns, or None.
    ops: "lwz" (follow a pointer, or the final u32), "lbz", "lhz", "lfs" (final values), "addi" (an address)."""
    if not function or not memory.is_valid_address(function, 32):
        return None
    steps = []
    for word in struct.unpack(">8I", memory.read_bytes(function, 32)):
        op, rt, ra, d = word >> 26, word >> 21 & 31, word >> 16 & 31, word & 0xFFFF
        d = d - 0x10000 if d & 0x8000 else d
        if word == 0x4E800020:
            return steps or None
        if ra != 3:
            return None
        if op == 32 and rt == 3:
            steps.append(("lwz", d))
        elif op == 34 and rt == 3:
            steps.append(("lbz", d))
        elif op == 40 and rt == 3:
            steps.append(("lhz", d))
        elif op == 48 and rt == 1:
            steps.append(("lfs", d))
        elif op == 14 and rt == 3:
            steps.append(("addi", d))
        elif op == 21 and rt == 3:                   # rlwinm r3, r3, ...: masking a loaded byte
            continue
        else:
            return None
    return None


def flag_layout(kind, flag):
    """(hash steps, value steps) of a kind, read once from the getters of one of its flags."""
    if kind not in _LAYOUTS:
        vtable = pointer(flag)
        if vtable is None or not memory.is_valid_address(vtable + VALUE_SLOT, 4):
            return None
        hash_steps = parse_getter(memory.read_u32(vtable + HASH_SLOT))
        value_steps = parse_getter(memory.read_u32(vtable + VALUE_SLOT))
        if not hash_steps or hash_steps[-1][0] != "lwz":
            return None
        _LAYOUTS[kind] = (hash_steps, value_steps)
    return _LAYOUTS[kind]


def follow_steps(base, steps):
    """The address of the final load of a getter run on `base` (or the address it returns for "addi")."""
    at = base
    for op, d in steps[:-1]:
        if op == "lwz":
            at = memory.read_u32(at + d) if memory.is_valid_address(at + d, 4) else 0
            if not at:
                return None
        elif op == "addi":
            at += d
    return at + steps[-1][1]


def getter_offset(flag, slot=0x14):
    """The field a flag's virtual getter returns: the game reads a flag's hash through vtable (+0) slot +0x14
    (binary search 0x03208CD4); the getter is `lwz r3, d(r3)` (possibly after a few other instructions), so d is the
    hash offset. None if the code is not of that form."""
    vtable = pointer(flag)
    function = vtable and memory.read_u32(vtable + slot) if vtable and memory.is_valid_address(vtable + slot, 4) else 0
    if not function or not memory.is_valid_address(function, 16):
        return None
    for word in struct.unpack(">4I", memory.read_bytes(function, 16)):
        if word >> 16 == 0x8063:                          # lwz r3, d(r3)
            return word & 0xFFFF
        if word == 0x4E800020:
            break
    return None


def digest_offset(kind, table, count):
    """Where this kind keeps its CRC32: the documented offset if the first flags' words there ascend, else the first
    offset that does (the vector kinds did not match the documented one on the running game)."""
    if kind in _DIGESTS:
        return _DIGESTS[kind]
    flags = [pointer(table + 4 * i) for i in range(min(count, 12))]
    if len(flags) < 3 or None in flags:
        return FLAG_KINDS[kind][2]
    offset = getter_offset(flags[0])
    if offset is not None:
        _DIGESTS[kind] = offset
        return offset
    documented = FLAG_KINDS[kind][2]
    for offset in [documented] + list(range(4, 0x100, 4)):
        words = [memory.read_u32(flag + offset) for flag in flags]
        if all(0 < a < b for a, b in zip(words, words[1:])):
            _DIGESTS[kind] = offset
            return offset
    return documented


# The game's own flag setters (TriggerParam, value, index, check permission, force): they write the value and record
# the change (FUN_03210780), which is how a change reaches the save; a plain memory write is lost on reload.
# FUN_032163cc / 03216440 / 032164b4 are the by-name wrappers. f32 takes its value in f1.
FLAG_SETTERS = {"bool": (0x0321095C, 0x7C0802A6), "s32": (0x03210A70, 0x9421FDE8), "f32": (0x032118F0, 0x9421FDE8)}


def flag_address(name, kind):
    """(value address, format) of a game data flag (binary search on its CRC32), or None."""
    found = flag_slot(zlib.crc32(name.encode()), kind)
    return found[2:] if found else None


def flag_text(name, kind="string"):
    """A string flag's text (e.g. PlayerSavePosMapName), or None when it is not loaded. The value may be the text
    itself or a SafeString {text pointer, vtable} just before it."""
    found = flag_address(name, kind)
    if not found:
        return None
    at = found[0]
    size = {"string": 32, "string64": 64}.get(kind, 256)
    inner = memory.read_u32(at) if memory.is_valid_address(at, 4) else 0
    if inner and 0 <= inner - at < 0x400 and memory.is_valid_address(inner, size):
        at = inner
    if not memory.is_valid_address(at, size):
        return None
    raw = memory.read_bytes(at, size).split(b"\0", 1)[0]
    return raw.decode("ascii", "replace") if all(32 <= c < 127 for c in raw) else None


def set_flag(kind, value, name=None, digest=None):
    """Set a bool / s32 / f32 flag through the game's setter so it is saved (a queued guest call, done at the end of
    this frame); without guest calls, a plain write. Returns a message."""
    want = digest if digest is not None else zlib.crc32(name.encode())
    found = flag_slot(want, kind)
    if found is None:
        raise RuntimeError(f"{name or hex(want)} is not loaded")
    param, index, address, _fmt = found
    if kind not in FLAG_SETTERS or not hasattr(memory, "call"):
        {"bool": memory.write_u8, "s32": memory.write_s32}.get(kind, memory.write_f32)(
            address, float(value) if kind == "f32" else int(value))
        return f"{name or hex(want)} = {value} (not saved: this Cemu build has no guest calls)"
    function, opcode = FLAG_SETTERS[kind]
    for target in flag_buffers(param, kind):
        if kind == "f32":
            memory.call(function, (target, index, 0, 1), (float(value),), expected_opcode=opcode)
        else:
            memory.call(function, (target, int(value), index, 0, 1), expected_opcode=opcode)
    return f"{name or hex(want)} = {value:g}" if isinstance(value, float) else f"{name or hex(want)} = {value}"


# GameDataMgr's TriggerParamRef (+0x6FC): {TriggerParam** mParam, TriggerParam** mParam1, check, propagate, once}.
# The game's own setters (FUN_0313b9e8) write *mParam (buffer A, compact flag objects) and copy to *mParam1 only when
# +0x705 is set (it is 0 in game); the getters read *mParam1 (buffer B, the one at **(+0x710) that flag_slot searches).
# A is what the save is written from: a change made only in B shows in game but is gone after saving and loading.
# Both buffers hold the same flags in the same order (checked: MaxHartValue is index 438 in both).
PARAM_REF = 0x6FC


def flag_buffers(found_param, kind=None):
    """[buffer A, buffer B]: every TriggerParam the change must reach, each once (B = the one flag_slot found)."""
    manager = pointer(GAME_DATA)
    buffers = []
    for offset in (PARAM_REF, PARAM_REF + 4):
        outer = manager and pointer(manager + offset)
        param = outer and pointer(outer)
        if param and param not in buffers and same_layout(param, found_param, kind):
            buffers.append(param)
    if found_param not in buffers:
        buffers.append(found_param)
    return buffers


def same_layout(param, other, kind):
    """True when two TriggerParams hold the same number of flags of this kind (so an index means the same flag)."""
    if param == other or kind not in FLAG_KINDS:
        return True
    index = FLAG_KINDS[kind][0]
    at, there = param + 4 + 12 * index, other + 4 + 12 * index
    return memory.is_valid_address(at, 4) and memory.is_valid_address(there, 4) and \
        memory.read_u32(at) == memory.read_u32(there)


# Bool arrays (TriggerParam +0x70: count, +0x78: table of {count, max, flags}); every element is a bool flag object with
# the array's own hash, and the table is sorted by it. The setter is (TriggerParam, value, array, element, check
# permission, force): FUN_03216690, the array twin of FLAG_SETTERS["bool"].
BOOL_ARRAYS, BOOL_ARRAY_SETTER = 0x70, (0x03216690, 0x9421FFE0)


def bool_array(name):
    """(TriggerParam, index in its bool array table, [the elements' value addresses]), or None when not loaded."""
    want, manager = zlib.crc32(name.encode()), pointer(GAME_DATA)
    outer = manager and pointer(manager + TRIGGER_PARAM)
    param = outer and pointer(outer)
    if not param or not memory.is_valid_address(param + BOOL_ARRAYS, 12):
        return None
    count, table = memory.read_u32(param + BOOL_ARRAYS), pointer(param + BOOL_ARRAYS + 8)
    if not table or count > 10000:
        return None

    def elements(index):
        entry = pointer(table + 4 * index)
        size, flags = (memory.read_u32(entry), pointer(entry + 8)) if entry else (0, None)
        return [pointer(flags + 4 * i) for i in range(size)] if flags and 0 < size <= 1000 else []
    low, high = 0, count
    while low < high:
        middle = (low + high) // 2
        flags = elements(middle)
        if not flags or None in flags:
            return None
        layout = flag_layout("bool", flags[0])
        at = follow_steps(flags[0], layout[0]) if layout else flags[0] + FLAG_KINDS["bool"][2]
        found = memory.read_u32(at) if at and memory.is_valid_address(at, 4) else None
        if found is None:
            return None
        if found == want:
            values = [follow_steps(flag, layout[1]) if layout and layout[1] else flag + FLAG_KINDS["bool"][1]
                      for flag in flags]
            return None if None in values else (param, middle, values)
        low, high = (middle + 1, high) if found < want else (low, middle)
    return None


def get_bool_array(name, element):
    """One element of a bool array flag as True / False, or None when it is not loaded."""
    found = bool_array(name)
    return bool(memory.read_u8(found[2][element])) if found and 0 <= element < len(found[2]) else None


def set_bool_array(name, element, value):
    """Set one element of a bool array flag through the game's setter, in both buffers as set_flag does."""
    found = bool_array(name)
    if found is None or not 0 <= element < len(found[2]):
        raise RuntimeError(f"{name}[{element}] is not loaded")
    param, index, values = found
    if not hasattr(memory, "call"):
        memory.write_u8(values[element], int(bool(value)))
        return f"{name}[{element}] = {int(bool(value))} (not saved: this Cemu build has no guest calls)"
    function, opcode = BOOL_ARRAY_SETTER
    for target in flag_buffers(param):
        if target != param and (not memory.is_valid_address(target + BOOL_ARRAYS, 4)
                                or memory.read_u32(target + BOOL_ARRAYS) != memory.read_u32(param + BOOL_ARRAYS)):
            continue                                    # not the same arrays: the index would mean another flag
        memory.call(function, (target, int(bool(value)), index, element, 0, 1), expected_opcode=opcode)
    return f"{name}[{element}] = {int(bool(value))}"


def flag_slot(want, kind):
    """(TriggerParam, index in its table, value address, format) of the flag with hash `want`, or None."""
    index, value, _digest, fmt = FLAG_KINDS[kind]
    manager = pointer(GAME_DATA)
    outer = manager and pointer(manager + TRIGGER_PARAM)
    param = outer and pointer(outer)
    if not param:
        return None
    count, table = memory.read_u32(param + 4 + 12 * index), pointer(param + 12 + 12 * index)
    if not table or count > 100000:
        return None
    first = pointer(table)
    layout = flag_layout(kind, first) if first else None
    if layout and layout[1]:
        low, high = 0, count
        while low < high:                            # the game's own order: unsigned hashes (0x03208CD4)
            middle = (low + high) // 2
            flag = pointer(table + 4 * middle)
            at = flag and follow_steps(flag, layout[0])
            if not at or not memory.is_valid_address(at, 4):
                return None
            found = memory.read_u32(at)
            if found == want:
                address = follow_steps(flag, layout[1])
                return (param, middle, address, fmt) if address else None
            low, high = (middle + 1, high) if found < want else (low, middle)
        return None
    digest = digest_offset(kind, table, count)
    signed = lambda v: v - (1 << 32) if v & 0x80000000 else v                # noqa: E731
    for key in (lambda v: v, signed):                   # the tables may be sorted as unsigned or as signed hashes
        low, high, target = 0, count, key(want)
        while low < high:
            middle = (low + high) // 2
            flag = pointer(table + 4 * middle)
            if flag is None:
                return None
            found = memory.read_u32(flag + digest)
            if found == want:
                return param, middle, flag + value, fmt
            low, high = (middle + 1, high) if key(found) < target else (low, middle)
    if count <= 4000:                                   # small tables: look at every flag
        pointers = struct.unpack(f">{count}I", memory.read_bytes(table, 4 * count)) if count else ()
        for flag in pointers:
            if memory.is_valid_address(flag + digest, 4) and memory.read_u32(flag + digest) == want:
                return flag + value, fmt
    return None
