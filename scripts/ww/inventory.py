"""Link's save-file inventory (dSv_player_c) for Wind Waker HD USA v0.

dSv_info_c is *save_pointer + 0x20 and keeps the GameCube dSv_player_c layout inside it. Checked in
cking.rpx:
  dSv_player_status_a_c::init (0x025B4DC0): max life u16 +0, life u16 +2, rupees u16 +4, the item
    slot index on each of the 5 item buttons u8[5] +9, equipment u8[4] +0xE, wallet size +0x12, max
    magic +0x13, magic +0x14. The button slot indices are 0x00-0x14 for the 21 item slots (+0x3C),
    0x18-0x1F spoils (+0x76), 0x24-0x2B bait (+0x7E) and 0x30-0x37 delivery bag (+0x86): the init
    reads each through exactly those bases.
  dSv_player_item_c (+0x3C, 21 slots): bottles are slots 14-17 (setBottleItemIn 0x025B51DC updates the
    buttons whose slot is index + 0xE; checkBottle 0x025B5C80 scans the 4 slots after mBombsSlot).
  dSv_player_item_record_c (+0x66): timer u16, then the GameCube picture / arrow / bomb counts
    (+0x68/+0x69/+0x6A) and u8[3] (init 0x025B60EC); dSv_player_item_max_c (+0x6E): reserved, max
    arrows +0x6F, max bombs +0x70 (init 0x025B61E4).
  dSv_player_collect_c (+0xB4): mCollect u8[8] +0xB4, songs (mTact) +0xBD (isTact 0x025B7B10 tests
    this + 9), Triforce +0xBE, pearls (mSymbol) +0xBF.
Item numbers are the GameCube dItem numbers: HD's item-get function table at 0x101E3A98 is indexed
by them (item_func_camera2 at entry 0x26, item_func_bow 0x27, item_func_light_arrow 0x36).

Obtaining an item is more than filling its slot. The item-get functions also set the slot's "got"
bit in dSv_player_get_item_c (+0x51, onItem 0x025B5CCC) and refresh the item buttons. The Sail's
(entry 0x78, 0x0254F7D0) writes slot 1 = 0x78, sets got bit 1:0 and puts slot 1 on item button 5
(+0x0D, the HD sail button); the Swift Sail's (entry 0x77, 0x0254F5D0, HD-only) does the same with
0x77 and got bit 1:1. daShip_c::setInitMessage (0x02473454) refuses to sail (message 0x5DE) unless
got bit 1:0 is set. The buttons' live items are dComIfG_play_c::mSelectItem[5] (game_info + 0x12A0 +
0x491B), which the game copies from the slots (dSv_player_status_a_c::init 0x025B4DC0).
"""
from . import memory
from .profile import require_supported

INFO = 0x20
MAX_LIFE, LIFE, RUPEES, BUTTONS, EQUIP = 0x00, 0x02, 0x04, 0x09, 0x0E
WALLET, MAX_MAGIC, MAGIC = 0x12, 0x13, 0x14
ITEMS, GOT_ITEM = 0x3C, 0x51
PICTURES, ARROWS, BOMBS = 0x68, 0x69, 0x6A
MAX_ARROWS, MAX_BOMBS = 0x6F, 0x70
SPOILS, BAIT, DELIVERY = 0x76, 0x7E, 0x86
SPOILS_NUM, BAIT_NUM, DELIVERY_NUM = 0x9C, 0xA4, 0xAC
COLLECT, SONGS, TRIFORCE, PEARLS = 0xB4, 0xBD, 0xBE, 0xBF

NONE = 0xFF
SAIL_SLOT, SAIL_BUTTON = 1, 4
SELECT_ITEM = 0x12A0 + 0x491B              # dComIfG_play_c::mSelectItem[5], from game_info
# Got bits (dSv_player_get_item_c field = slot) for items with variants; others use bit 0.
GOT_BITS = {0x78: (0,), 0x77: (0, 1), 0x23: (0,), 0x26: (0, 1), 0x27: (0,), 0x35: (0, 1), 0x36: (0, 1, 2)}

ITEM_NAMES = {
    0xFF: "(none)",
    0x20: "Telescope", 0x21: "Tingle Bottle/Tuner", 0x22: "Wind Waker", 0x23: "Picto Box",
    0x24: "Spoils Bag", 0x25: "Grappling Hook", 0x26: "Deluxe Picto Box", 0x27: "Hero's Bow",
    0x28: "Power Bracelets", 0x29: "Iron Boots", 0x2A: "Magic Armor", 0x2C: "Bait Bag",
    0x2D: "Boomerang", 0x2F: "Hookshot", 0x30: "Delivery Bag", 0x31: "Bombs", 0x32: "Hero's Clothes",
    0x33: "Skull Hammer", 0x34: "Deku Leaf", 0x35: "Bow + Fire & Ice Arrows", 0x36: "Bow + Light Arrows",
    0x38: "Hero's Sword", 0x39: "Master Sword (powerless)", 0x3A: "Master Sword (half power)",
    0x3B: "Hero's Shield", 0x3C: "Mirror Shield", 0x3E: "Master Sword (full power)",
    0x42: "Pirate's Charm", 0x43: "Hero's Charm",
    0x45: "Joy Pendant", 0x46: "Skull Necklace", 0x47: "Boko Baba Seed", 0x48: "Golden Feather",
    0x49: "Knight's Crest", 0x4A: "Red Chu Jelly", 0x4B: "Green Chu Jelly", 0x4C: "Blue Chu Jelly",
    0x50: "Empty Bottle", 0x51: "Red Potion", 0x52: "Green Potion", 0x53: "Blue Potion",
    0x54: "Elixir Soup (1/2)", 0x55: "Elixir Soup", 0x56: "Water", 0x57: "Fairy", 0x58: "Forest Firefly",
    0x59: "Forest Water",
    0x77: "Swift Sail", 0x78: "Sail",
    0x82: "All-Purpose Bait", 0x83: "Hyoi Pear",
    0x8C: "Town Flower", 0x8D: "Sea Flower", 0x8E: "Exotic Flower", 0x8F: "Hero's Flag",
    0x90: "Big Catch Flag", 0x91: "Big Sale Flag", 0x92: "Pinwheel", 0x93: "Sickle Moon Flag",
    0x94: "Skull Tower Idol", 0x95: "Fountain Idol", 0x96: "Postman Statue", 0x97: "Shop Guru Statue",
    0x98: "Father's Letter", 0x99: "Note to Mom", 0x9A: "Maggie's Letter", 0x9B: "Moblin's Letter",
    0x9C: "Cabana Deed", 0x9D: "Complimentary ID", 0x9E: "Fill-Up Coupon",
}

BOTTLE_CONTENTS = (0x50, 0x51, 0x52, 0x53, 0x54, 0x55, 0x56, 0x57, 0x58, 0x59)
# (slot name, the item numbers that belong in it; the first is what "Give all" writes)
ITEM_SLOTS = (
    ("Telescope", (0x20,)), ("Sail", (0x78, 0x77)), ("Wind Waker", (0x22,)), ("Grappling Hook", (0x25,)),
    ("Spoils Bag", (0x24,)), ("Boomerang", (0x2D,)), ("Deku Leaf", (0x34,)), ("Tingle Bottle", (0x21,)),
    ("Picto Box", (0x26, 0x23)), ("Iron Boots", (0x29,)), ("Magic Armor", (0x2A,)), ("Bait Bag", (0x2C,)),
    ("Bow", (0x36, 0x35, 0x27)), ("Bombs", (0x31,)),
    ("Bottle 1", BOTTLE_CONTENTS), ("Bottle 2", BOTTLE_CONTENTS), ("Bottle 3", BOTTLE_CONTENTS),
    ("Bottle 4", BOTTLE_CONTENTS),
    ("Delivery Bag", (0x30,)), ("Hookshot", (0x2F,)), ("Skull Hammer", (0x33,)),
)
SPOILS_ITEMS = tuple(range(0x45, 0x4D))
BAIT_ITEMS = (0x82, 0x83)
DELIVERY_ITEMS = tuple(range(0x8C, 0x9F))

EQUIP_SLOTS = (
    ("Sword", (0x38, 0x39, 0x3A, 0x3E)),
    ("Shield", (0x3B, 0x3C)),
    ("Bracelets", (0x28,)),
    ("Equip slot 4", ()),
)
WALLETS = {0: "200 rupees", 1: "1000 rupees", 2: "5000 rupees"}
WALLET_CAPACITY = (200, 1000, 5000)
SONGS_BITS = ("Wind's Requiem", "Ballad of Gales", "Command Melody", "Earth God's Lyric",
              "Wind God's Aria", "Song of Passing")
PEARL_BITS = ("Din's Pearl", "Farore's Pearl", "Nayru's Pearl")


def info_address():
    """dSv_info_c (the live save file), or None while no save is loaded."""
    p = require_supported()
    save = memory.read_pointer(p.save_pointer, 0x200)
    return None if save is None else save + INFO


def at(offset):
    """A callable address for menu fields: dSv_info_c + offset, re-resolved every frame."""
    def resolve():
        base = info_address()
        return None if base is None else base + offset
    return resolve


def options(items):
    names = {NONE: ITEM_NAMES[NONE]}
    names.update((item, ITEM_NAMES.get(item, f"item 0x{item:02X}")) for item in items)
    return names


def button_slot_names():
    names = {NONE: "(none)"}
    names.update((index, f"slot {index}: {name}") for index, (name, _items) in enumerate(ITEM_SLOTS))
    names.update((0x18 + i, f"spoils {i + 1}") for i in range(8))
    names.update((0x24 + i, f"bait {i + 1}") for i in range(8))
    names.update((0x30 + i, f"delivery {i + 1}") for i in range(8))
    return names


def set_item(slot, item):
    """Put `item` in item slot `slot` the way the game's item-get does: the slot, its got bits, the
    Sail on button 5, and the live button items. 0xFF empties the slot (got bits are kept)."""
    base = info_address()
    if base is None:
        raise RuntimeError("No save loaded")
    if not 0 <= slot < len(ITEM_SLOTS) or not 0 <= item <= 0xFF:
        raise ValueError("Invalid slot or item")
    memory.write_u8(base + ITEMS + slot, item)
    if item != NONE:
        got = memory.read_u8(base + GOT_ITEM + slot)
        for bit in GOT_BITS.get(item, (0,)):
            got |= 1 << bit
        memory.write_u8(base + GOT_ITEM + slot, got)
        if slot == SAIL_SLOT:
            memory.write_u8(base + BUTTONS + SAIL_BUTTON, SAIL_SLOT)
    refresh_buttons(base)


def refresh_buttons(base=None):
    """Copy the slots the item buttons point at into mSelectItem, as dSv_player_status_a_c::init does."""
    base = info_address() if base is None else base
    play = require_supported().game_info + SELECT_ITEM
    for button in range(5):
        slot = memory.read_u8(base + BUTTONS + button)
        if slot < len(ITEM_SLOTS):
            item = memory.read_u8(base + ITEMS + slot)
        elif 0x18 <= slot < 0x20:
            item = memory.read_u8(base + SPOILS + slot - 0x18)
        elif 0x24 <= slot < 0x2C:
            item = memory.read_u8(base + BAIT + slot - 0x24)
        elif 0x30 <= slot < 0x38:
            item = memory.read_u8(base + DELIVERY + slot - 0x30)
        else:
            item = NONE
        memory.write_u8(play + button, item)


def give_all_items():
    """Fill every empty item slot with its item (bottles get an empty bottle); returns a message."""
    base = info_address()
    if base is None:
        raise RuntimeError("No save loaded")
    given = 0
    for index, (_name, items) in enumerate(ITEM_SLOTS):
        if memory.read_u8(base + ITEMS + index) == NONE:
            set_item(index, items[0])
            given += 1
    if memory.read_u8(base + MAX_ARROWS) == 0:
        memory.write_u8(base + MAX_ARROWS, 30)
    if memory.read_u8(base + MAX_BOMBS) == 0:
        memory.write_u8(base + MAX_BOMBS, 30)
    return f"Gave {given} item(s)"


def refill():
    """Health, magic, arrows, bombs to their maximum; rupees to the wallet's capacity."""
    base = info_address()
    if base is None:
        raise RuntimeError("No save loaded")
    memory.write_u16(base + LIFE, memory.read_u16(base + MAX_LIFE))
    memory.write_u8(base + MAGIC, memory.read_u8(base + MAX_MAGIC))
    memory.write_u8(base + ARROWS, memory.read_u8(base + MAX_ARROWS))
    memory.write_u8(base + BOMBS, memory.read_u8(base + MAX_BOMBS))
    wallet = memory.read_u8(base + WALLET)
    memory.write_u16(base + RUPEES, WALLET_CAPACITY[wallet] if wallet < 3 else 5000)
    return "Refilled health, magic, ammo and rupees"
