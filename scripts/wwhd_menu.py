"""In-game debug menu for Wind Waker HD USA, styled after the game's own menus.

Hold L and press Minus to open or close it, on the GamePad or a Wii U Pro / Classic controller. By
default the game sees a neutral pad while the menu is open; turn off "Menu > Block game input while
open" to let the game keep receiving it. Sections:

  View            collision mesh (filled / wireframe / movable BG, opacity, draw radius), colliders
                  (attack / target / push, fills; attack info = damage type + DMG, target info, and
                  owner names per role, as in the Collision Viewer), triggers (the Collision
                  Viewer's load zones / load zone floors, event, switch and other areas, with fills and
                  names), culling (each cull-checked actor's cull box / sphere, green when drawn, red when
                  not), a draw radius for the collision mesh and all labels, and a free camera (left stick moves,
                  right stick looks, ZR / ZL rise / sink, hold R for speed; Link holds still while it
                  is driven unless "Link keeps control" is on; actor culling stays at the game camera
                  unless "Culling stays at game camera" is off), hide game picture

  Player          Move Link: while it is on and the menu is closed, the left stick moves Link (relative to
                  the camera), ZR / ZL raise / lower him, the right stick turns him and R held goes 3x
                  faster; the game's input is held neutral and Link hangs where he is put.
                  Link's position, velocity, speed, facing, room and state; health, magic, rupees and
                  wallet; Inventory (21 item slots, button assignments, equipment, ammo and capacity,
                  Spoils / Bait / Delivery bags with counts, songs, Triforce, pearls); position slots
  Stage           current and pending stage, the next-stage request (editable, then "Latch"), the
                  stage's and each loaded room's exits (A warps), room FILI, the event list
  Flags           Story Flags and Event Registers (dSv_event_c) in groups of 16 bytes, each byte's bits
                  named from the zsr.gg sheets with their 0xBBMM codes; Scene Flags for the current stage
                  (live, editable) or any saved stage bank (read-only); Zone Flags for every loaded zone;
                  a flag-code tool that reads / sets any 0xBBMM event flag; Flag watcher: shows each flag
                  the game sets (story flags by name and code, registers, scene, stage and zone flags)
                  at the bottom right as it happens, and keeps a log
  Collision       background meshes (dBgS), Link's floor query and his floor triangle's Ti properties
                  (each bit field editable)
  Colliders       the cCcS AT/TG/CO registry (frame snapshot through a code hook), each collider's
                  roles, owner, attack/target types and editable object and shape fields
  Actor Processes every process (actors, kankyo, message, scenes, cameras) with what it did last frame;
                  each one's base, actor and status fields editable; move Link to an actor or back;
                  Pedestal items (Fobj): every daStandItem_c with its BCK animation pointer (+0x3C0) and
                  model, and each item's shared model data root joint mMtxCalc with a live OK / STALE
                  status (the Fountain Idol crash pointer; watch it with R);
                  Actor watcher: shows each actor the game creates (name, room, position) at the
                  bottom left as it happens, optionally deletions too, and keeps a log
  Heaps           GameHeap, GameHeap2, ZeldaHeap, CommandHeap and ArchiveHeap: usage, a usage trend,
                  the largest used blocks with their owning process, free blocks, and (with "Track
                  changes") a live log of blocks allocated and freed; reserve manual blocks from a
                  heap's largest free block and release them again (Manual blocks)
  Combos          Free cam (default ZR + L + D-pad Up) and Move Link (ZR + L + D-pad Down) toggle with a
                  button combo while the menu is closed; set them under View > Free cam options and
                  Player > Move Link (hold the new buttons, let go)
  Menu            block game input while open, size, visible rows, width, value column, position;
                  Input display (a GamePad drawing that lights up the buttons, shoulders and sticks
                  you press, with the stick values); move the menu, the Watches panel or the input
                  display with the D-pad (Move ...: hold Y for speed, A done, B cancel); Watches

Settings: Menu > Save settings as default stores the menu layout, the Watches panel and input display
(position, size), View, Move Link and flag watcher settings (and the watches) in the ww data directory; they are loaded at every start. Without a
saved file the built-in defaults in ww/data/menu_defaults.json apply (every View mode off, game input
blocked while open, flag watcher and actor watcher on); Menu > Reset to built-in defaults removes the
saved file.
Watches: R on any row watches it (R again unwatches); a watched folder shows all its rows. Watched rows
stay on screen in the Watches panel (top right unless moved), also while the menu is closed, and are
remembered between runs.
Controls are listed in ww/menu.py and in the menu's footer. Y on a value locks it: the menu writes
it again every frame (until Y again or the script stops). Make a normal in-game save before writing.
"""
import json
import math
import os
import struct

from cemu import controller, event, overlay
from ww import collision, colliders, draw, flags, floor, game, heap, memory, process, stage_info
from ww import inventory as inv
from ww import paths, viewer
from ww.input_display import InputDisplay
from ww.flag_watch import FlagWatcher
from ww.actor_watch import ActorWatcher
from ww import stand_items
from ww.actor import Actor
from ww.actors import Player
from ww.camera import Projector
from ww.mathutils import halfword_to_deg
from ww.menu import Action, Bit, BitField, Field, Folder, Menu, Pad, Text, Toggle, Value
from ww.profile import UnsupportedBuild, require_supported

BUTTONS = controller.BUTTONS
TOGGLE = ("L", "Minus")         # hold all, press any: opens / closes the menu

try:
    P = require_supported()
except UnsupportedBuild as error:
    P = None
    print(error)


# --------------------------------------------------------------------------------------- helpers
def link_base():
    try:
        return Player().base
    except RuntimeError:
        return None


def link_at(offset):
    def resolve():
        base = link_base()
        return None if base is None else base + offset
    return resolve


def _xyz(label, address, kind="f32", key=None, readonly=False):
    resolve = address if callable(address) else (lambda: address)
    return [Field(f"{label} {axis}", (lambda i=i: (lambda a: None if a is None else a + 4 * i)(resolve())), kind,
                  readonly=readonly, key=f"{key or label}{axis}") for i, axis in enumerate("XYZ")]


def _hearts(value):
    return f"({value / 4:g} hearts)"


slots = {}


def save_slot(n):
    def run():
        link = Player()
        slots[n] = (link.pos3d(), link.angle_y)
        x, y, z = slots[n][0]
        return f"Saved slot {n}: {x:.1f}, {y:.1f}, {z:.1f}"
    return run


def load_slot(n):
    def run():
        if n not in slots:
            return f"Slot {n} is empty"
        (x, y, z), angle = slots[n]
        link = Player()
        link.teleport(x, y, z)
        memory.write_bytes(link.base + P.actor_velocity, struct.pack(">fff", 0.0, 0.0, 0.0))
        memory.write_u16(link.base + P.actor_rotation + 2, angle)
        return f"Loaded slot {n}"
    return run


def zero_velocity():
    link = Player()
    memory.write_bytes(link.base + P.actor_velocity, struct.pack(">fff", 0.0, 0.0, 0.0))
    link.set_speed(0.0)
    return "Velocity and speed zeroed"


# ---------------------------------------------------------------------------------------- Player
def link_rows():
    if link_base() is None:
        return [Text("Link", "not loaded")]
    return (_xyz("Position", link_at(P.actor_position))
            + _xyz("Velocity", link_at(P.actor_velocity))
            + [Field("Forward speed", link_at(P.player_speed), "f32"),
               Field("Facing (angle Y)", link_at(P.actor_rotation + 2), "s16",
                     fmt=lambda v: f"({halfword_to_deg(v & 0xFFFF):.1f} deg)"),
               Field("Room", link_at(P.actor_room), "s8", readonly=True),
               Field("Action proc", link_at(P.player_proc), "u32", hex=True, readonly=True,
                     note="daPy_lk_c current procedure pointer"),
               Field("Stick distance", link_at(P.player_stick_distance), "f32", readonly=True),
               Text("Actor address", lambda: f"0x{link_base() or 0:08X}"),
               Action("Zero velocity and speed", zero_velocity)])


def status_rows():
    at = inv.at
    return [
        Field("Health", at(inv.LIFE), "u16", fmt=_hearts, note="quarter hearts"),
        Field("Max health", at(inv.MAX_LIFE), "u16", fmt=_hearts),
        Field("Magic", at(inv.MAGIC), "u8"),
        Field("Max magic", at(inv.MAX_MAGIC), "u8", options={0: "none", 16: "normal", 32: "double"}),
        Field("Rupees", at(inv.RUPEES), "u16"),
        Field("Wallet", at(inv.WALLET), "u8", options=inv.WALLETS),
        Action("Refill everything", inv.refill),
    ]


class ItemSlot(Field):
    """An item slot: writes go through inv.set_item (got bits, the sail button, live buttons)."""

    def __init__(self, slot, name, items):
        super().__init__(f"{slot:2d} {name}", inv.at(inv.ITEMS + slot), "u8", options=inv.options(items),
                         key=f"item{slot}")
        self.slot = slot

    def write(self, value):
        inv.set_item(self.slot, max(0, min(0xFF, int(value))))


def item_rows():
    rows = [ItemSlot(index, name, items) for index, (name, items) in enumerate(inv.ITEM_SLOTS)]
    rows.append(Action("Use Sail", lambda: (inv.set_item(inv.SAIL_SLOT, 0x78), "Sail on button 5")[1],
                       key="use_sail"))
    rows.append(Action("Use Swift Sail", lambda: (inv.set_item(inv.SAIL_SLOT, 0x77), "Swift Sail on button 5")[1],
                       key="use_swift_sail"))
    rows.append(Action("Give all missing items", inv.give_all_items))
    return rows


def bag_rows(base, count_base, items, label):
    rows = []
    for index in range(8):
        rows.append(Field(f"{label} {index + 1}", inv.at(base + index), "u8", options=inv.options(items),
                          key=f"{label}{index}"))
        rows.append(Field(f"{label} {index + 1} count", inv.at(count_base + index), "u8", key=f"{label}n{index}"))
    return rows


def bits(offset, names, key):
    return [Bit(name, inv.at(offset), 1 << bit, key=f"{key}{bit}") for bit, name in enumerate(names)]


def inventory_rows():
    buttons = inv.button_slot_names()
    return [
        Folder("Items", item_rows, ttl=1 << 30),
        Folder("Item buttons", [Field(f"Button {index + 1}", inv.at(inv.BUTTONS + index), "u8", options=buttons,
                                      key=f"button{index}",
                                      note="slot index the button uses; the item shows after a menu refresh")
                                for index in range(5)]),
        Folder("Equipment", [Field(name, inv.at(inv.EQUIP + index), "u8", options=inv.options(items),
                                   key=f"equip{index}", note="Link's model updates on the next load")
                             for index, (name, items) in enumerate(inv.EQUIP_SLOTS)]),
        Folder("Ammo and capacity", [
            Field("Arrows", inv.at(inv.ARROWS), "u8"), Field("Max arrows", inv.at(inv.MAX_ARROWS), "u8"),
            Field("Bombs", inv.at(inv.BOMBS), "u8"), Field("Max bombs", inv.at(inv.MAX_BOMBS), "u8"),
            Field("Pictographs", inv.at(inv.PICTURES), "u8")]),
        Folder("Spoils Bag", lambda: bag_rows(inv.SPOILS, inv.SPOILS_NUM, inv.SPOILS_ITEMS, "Spoils"), ttl=1 << 30),
        Folder("Bait Bag", lambda: bag_rows(inv.BAIT, inv.BAIT_NUM, inv.BAIT_ITEMS, "Bait"), ttl=1 << 30),
        Folder("Delivery Bag", lambda: bag_rows(inv.DELIVERY, inv.DELIVERY_NUM, inv.DELIVERY_ITEMS, "Delivery"),
               ttl=1 << 30),
        Folder("Songs", bits(inv.SONGS, inv.SONGS_BITS, "song")),
        Folder("Triforce Shards", bits(inv.TRIFORCE, [f"Shard {n + 1}" for n in range(8)], "tri")),
        Folder("Pearls", bits(inv.PEARLS, inv.PEARL_BITS, "pearl")),
        Folder("Collection bytes (mCollect)", [Field(f"mCollect[{n}]", inv.at(inv.COLLECT + n), "u8", hex=True,
                                                     key=f"col{n}") for n in range(8)]),
    ]


# ---------------------------------------------------------------------------------- Move Player
# fopAc_ac_c (GameCube + 0x11C): old position +0x300, current position +0x314, current angle +0x320
# (Y +0x322), shape angle +0x328 (Y +0x32A), speed +0x33C, forward speed +0x370.
#
# WWHD runs actor logic on another emulated core than GX2SwapScanBuffers (where scripts run), so a
# position written from the frame callback races with Link's own update and is usually lost. The
# position is therefore placed by an absolute patch hook at the entry of daPy_lk_c::posMove
# (0x023FDA70, `stwu r1,-0xd8(r1)`, Link in r3), on Link's thread just before he moves himself, and so
# are his current and shape angle Y (16-bit hook writes; posMove reads the shape angle at +0x32A).
OLD_POSITION, SHAPE_ANGLE, FORWARD_SPEED = 0x300, 0x328, 0x370
POS_MOVE, POS_MOVE_OPCODE = 0x023FDA70, 0x9421FF28
DEAD = 0.15
mover = dict(active=False, speed=15.0, turn=0x400, target=None, angle=None, hook=None, hooked=None, error="")


def _release_hook():
    hook, mover["hook"] = mover["hook"], None
    if hook is not None:
        try:
            if mover["hooked"]:
                hook.set(mover["hooked"], None)
            hook.remove()
        except (KeyError, RuntimeError):
            pass
    mover["hooked"] = None


def _place(base, position, angle):
    """Have the game itself put Link at `position` (see the notes above); False without hooks."""
    if mover["hook"] is None and not mover["error"]:
        try:
            mover["hook"] = memory.add_patch_hook(POS_MOVE, 3, expected_opcode=POS_MOVE_OPCODE)
            mover["hook"].set(0, None, absolute=True)        # does this build write absolute values?
        except (AttributeError, RuntimeError, TypeError, ValueError) as error:
            mover["error"] = str(error) or type(error).__name__
            _release_hook()
    if mover["hook"] is None:
        return False
    if mover["hooked"] not in (None, base):
        mover["hook"].set(mover["hooked"], None)            # Link was re-created (stage load)
    values = [(P.actor_position + 4 * i, position[i]) for i in range(3)]
    values += [(OLD_POSITION + 4 * i, position[i]) for i in range(3)]
    values += [(P.actor_velocity + 4 * i, 0.0) for i in range(3)] + [(FORWARD_SPEED, 0.0)]
    values += [(P.actor_rotation + 2, angle, 2), (SHAPE_ANGLE + 2, angle, 2)]
    try:
        mover["hook"].set(base, values, absolute=True)
    except ValueError:                                       # build without 16-bit hook writes
        mover["hook"].set(base, values[:-2], absolute=True)
        return "position"
    mover["hooked"] = base
    return True


def set_mover(on):
    mover.update(active=bool(on), target=None, angle=None)
    if on:
        world.set("freecam_link_control", False)     # one thing drives from the sticks at a time
    else:
        _release_hook()


# ------------------------------------------------------------------------------- button combos
DEFAULT_COMBOS = dict(freecam=("ZR", "L", "Up"), move_link=("ZR", "L", "Down"))
COMBO_NAMES = dict(freecam="Free cam", move_link="Move Link")
combos = {name: tuple(buttons) for name, buttons in DEFAULT_COMBOS.items()}
combo_pad = Pad()
capture = dict(name=None, armed=False, best=0)
BUTTON_ORDER = ("ZL", "ZR", "L", "R", "A", "B", "X", "Y", "Up", "Down", "Left", "Right", "Plus", "Minus",
                "StickL", "StickR", "Home")


def combo_text(name):
    return " + ".join(combos[name]) if combos[name] else "none"


def _buttons_of(mask):
    return tuple(n for n in BUTTON_ORDER if mask & controller.BUTTONS[n])


def toggle_feature(name):
    if name == "freecam":
        world.set("freecam", not world.get("freecam"))
        return "Free cam " + ("on" if world.get("freecam") else "off")
    set_mover(not mover["active"])
    return "Move Link " + ("on" if mover["active"] else "off")


def run_combos(state, menu_open):
    """Each feature's combo toggles it while the menu is closed (pressed together, any order)."""
    combo_pad.read(state)
    if menu_open:
        return
    for name, buttons in combos.items():
        if buttons and combo_pad.combo(buttons):
            menu.toast(toggle_feature(name), 0xFF8CEB7A, 60)


def start_capture(name):
    """Record a new combo: hold the buttons together, then release them (B alone cancels)."""
    capture.update(name=name, armed=False, best=0)
    menu.input_hook = _capture_input
    return f"Hold the new {COMBO_NAMES[name]} combo, then let go (B alone cancels)"


def _capture_input(pad):
    name = capture["name"]
    if not capture["armed"]:                 # wait until the A that started this is let go
        capture["armed"] = pad.held == 0
        return
    if pad.held:
        if bin(pad.held).count("1") >= bin(capture["best"]).count("1"):
            capture["best"] = pad.held
        return
    if not capture["best"]:
        return
    menu.input_hook = None
    buttons = _buttons_of(capture["best"])
    capture.update(name=None, best=0)
    if buttons == ("B",):
        menu.toast("Combo unchanged", 0xFF7F9BC4, 60)
        return
    combos[name] = buttons
    menu.toast(f"{COMBO_NAMES[name]} combo: {combo_text(name)}", 0xFF8CEB7A, 90)


def combo_rows(name):
    def capturing():
        return capture["name"] == name and menu.input_hook is not None
    return [
        Text(f"{COMBO_NAMES[name]} combo", lambda: "press now..." if capturing() else combo_text(name),
             key=f"{name}_combo", note="toggles it while the menu is closed"),
        Action(f"Set {COMBO_NAMES[name]} combo", lambda: start_capture(name), key=f"{name}_combo_set",
               note="hold the buttons together, then let go; B alone cancels"),
        Action(f"Default combo ({' + '.join(DEFAULT_COMBOS[name])})",
               lambda: (combos.__setitem__(name, DEFAULT_COMBOS[name]), f"{COMBO_NAMES[name]} combo reset")[1],
               key=f"{name}_combo_default"),
        Action("Clear combo", lambda: (combos.__setitem__(name, ()), "Combo cleared")[1], key=f"{name}_combo_clear"),
    ]


def _camera_forward(link):
    """Horizontal unit vector away from the camera (the game's view), else Link's facing."""
    camera = Projector()
    if camera.valid:
        back = camera.view[2][:3]
        fx, fz = -back[0], -back[2]
    else:
        angle = link.angle_y / 0x10000 * 2 * math.pi
        fx, fz = math.sin(angle), math.cos(angle)
    length = math.hypot(fx, fz) or 1.0
    return fx / length, fz / length


def move_player(state, menu_open):
    """Hold Link where the tool puts him; drive him from the sticks while the menu is closed."""
    if not mover["active"]:
        return
    try:
        link = Player()
    except RuntimeError:
        mover.update(target=None, angle=None)        # loading: start again from where he appears
        _release_hook()
        return
    if mover["target"] is None:
        mover.update(target=list(link.pos3d()), angle=link.angle_y)
    if state is not None and not menu_open:
        buttons = state["buttons"]
        fast = 3.0 if buttons & BUTTONS["R"] else 1.0
        lx, ly, rx = (v if abs(v) > DEAD else 0.0 for v in (state["left_x"], state["left_y"], state["right_x"]))
        fx, fz = _camera_forward(link)
        step = mover["speed"] * fast
        mover["target"][0] += (fx * ly - fz * lx) * step
        mover["target"][2] += (fz * ly + fx * lx) * step
        mover["target"][1] += ((1.0 if buttons & BUTTONS["ZR"] else 0.0)
                               - (1.0 if buttons & BUTTONS["ZL"] else 0.0)) * step
        mover["angle"] = int(mover["angle"] - rx * mover["turn"] * fast) & 0xFFFF
    placed = _place(link.base, mover["target"], mover["angle"])
    if not placed:                                    # older Cemu: write from here (may be overridden)
        position = struct.pack(">fff", *mover["target"])
        memory.write_bytes(link.base + P.actor_position, position)
        memory.write_bytes(link.base + OLD_POSITION, position)
        memory.write_bytes(link.base + P.actor_velocity, struct.pack(">fff", 0.0, 0.0, 0.0))
        memory.write_f32(link.base + FORWARD_SPEED, 0.0)
    memory.write_f32(link.base + P.player_speed, 0.0)
    if placed is not True:                            # angles not set by the hook on this build
        memory.write_u16(link.base + P.actor_rotation + 2, mover["angle"])
        memory.write_u16(link.base + SHAPE_ANGLE + 2, mover["angle"])
    if not menu_open:
        x, y, z = mover["target"]
        draw_banner(f"MOVE LINK   {x:.1f}  {y:.1f}  {z:.1f}   angle 0x{mover['angle']:04X}",
                    "L stick move   ZR / ZL up / down   R stick turn   hold R fast   L + - menu")


def draw_banner(title, hint):
    from ww.menu import panel, text_width
    width = max(text_width(title, 15), text_width(hint, 13)) + 24
    x0, y0 = 12.0, 720.0 - 58
    panel(x0, y0, x0 + width, y0 + 46, None, 15)
    draw.text((x0 + 12, y0 + 6), 0xFFFFD45A, title, 15)
    overlay.text((x0 + 12, y0 + 26), 0xFFF7EED6, hint, 13)


def move_rows():
    return [
        Toggle("Move Link (sticks, ZL / ZR)", lambda: mover["active"], set_mover, key="move",
               note="close the menu to drive; open it to stop"),
        Value("Move speed", lambda: mover["speed"], lambda v: mover.update(speed=max(0.5, min(500.0, v))),
              kind="float", key="move_speed"),
        Value("Turn speed", lambda: mover["turn"], lambda v: mover.update(turn=max(0x40, min(0x2000, v))),
              kind="int", hex=True, lo=0x40, hi=0x2000, key="turn_speed"),
        Action("Drop Link here (stop moving)", lambda: (set_mover(False), "Link released")[1]),
    ] + combo_rows("move_link")


def player_section():
    return Folder("Player", [
        Folder("Move Link", move_rows),
        Folder("Link", link_rows, ttl=60),
        Folder("Status", status_rows, ttl=1 << 30),
        Folder("Inventory", inventory_rows, ttl=1 << 30),
        Folder("Position slots", [node for n in (1, 2, 3) for node in (
            Action(f"Save position {n}", save_slot(n)), Action(f"Load position {n}", load_slot(n)))]),
    ], summary=lambda: "Link loaded" if link_base() else "Link not loaded")


# ----------------------------------------------------------------------------------------- Stage
def current_stage_text():
    cur = P.current_stage
    return (f"{memory.read_string(cur, 8)}  room {memory.read_s8(cur + 10)}  point {memory.read_s16(cur + 8)}"
            f"  layer {memory.read_s8(cur + 11)}")


def set_next_name(text):
    raw = text.encode("ascii")
    if not 1 <= len(raw) <= 7:
        raise ValueError("1-7 characters")
    memory.write_bytes(P.next_stage, raw.ljust(8, b"\0"))


def latch():
    nxt = game.next_stage()
    if nxt["pending"]:
        return "A transition is already pending"
    game.warp(nxt["stage"], spawn=nxt["spawn"], room=nxt["room"], layer=nxt["layer"], wipe=nxt["wipe"])
    return f"Loading {nxt['stage']} room {nxt['room']} spawn {nxt['spawn']}"


def exit_rows(entries):
    if not entries:
        return [Text("(no exits)", "")]
    return [ExitAction(e) for e in entries]


class ExitAction(Action):
    """One SCLS exit: A latches the same next-stage request the game builds for it."""

    def __init__(self, entry):
        super().__init__(f"Exit {entry['index']:2d}: {entry['stage']}", self.warp, key=entry["address"])
        self.entry = entry

    def warp(self):
        stage_info.warp_to_exit(self.entry)
        return f"Warping to {self.entry['stage']} room {self.entry['room']}"

    def value_text(self):
        e = self.entry
        return f"room {e['room']}  spawn {e['start']}  wipe {e['wipe']}   [A warp]"


def exits():
    rows = [Folder("Stage exits", lambda: exit_rows(stage_info.stage_scls()), ttl=120)]
    for room in range(64):
        entries = stage_info.room_scls(room)
        if entries:
            rows.append(Folder(f"Room {room} exits", lambda entries=entries: exit_rows(entries), key=f"room{room}",
                               summary=lambda n=len(entries): f"{n} exits", ttl=120))
    return rows


def fili_rows():
    room = memory.read_s8(P.stay_room)
    info = stage_info.fili(room)
    if info is None:
        return [Text(f"Room {room}", "no FILI")]
    rows = [Text("Room", str(room)), Field("Parameter word", info["address"], "u32", hex=True),
            Field("Sea level", info["address"] + 4, "f32")]
    for label, mask in stage_info.FILI_BITS:
        shift = (mask & -mask).bit_length() - 1
        rows.append(BitField(label, info["address"], shift, bin(mask).count("1"), key=label))
    return rows


def event_rows():
    events = stage_info.event_list()
    if events is None:
        return [Text("Events", "not loaded")]
    return [Text(f"{e['index']:3d} {e['name'][:28]}", f"{stage_info.EVENT_STATES.get(e['state'], e['state'])}"
                 f"  staff {e['staff']}", key=e["address"]) for e in events["events"][:256]]


def stage_section():
    nxt = P.next_stage
    return Folder("Stage", [
        Text("Current stage", current_stage_text),
        Field("Stay room", P.stay_room, "s8", readonly=True),
        Folder("Next stage request", [
            Value("Stage name", lambda: memory.read_string(nxt, 8), set_next_name, kind="text", length=7),
            Field("Spawn point", nxt + 8, "s16"), Field("Room", nxt + 10, "s8"), Field("Layer", nxt + 11, "s8"),
            Field("Wipe", nxt + 13, "u8"), Field("Pending", nxt + 12, "u8", readonly=True),
            Action("Latch transition (load it)", latch)]),
        Folder("Exits (SCLS)", exits, ttl=120),
        Folder("Room FILI", fili_rows, ttl=60),
        Folder("Events", event_rows, ttl=30),
    ], summary=lambda: memory.read_string(P.current_stage, 8))


# ----------------------------------------------------------------------------------------- Flags
flag_view = dict(code=0x0280, bank=-1)


def _cell(row, cell, code=None):
    """One flag cell: a Bit (one bit, A toggles) or a BitField (a multi-bit register value)."""
    column, span = cell["column"], cell["span"]
    label = cell.get("label") or (f"bit {7 - column}" if span == 1 else f"bits {8 - column - span}-{7 - column}")
    readonly = not cell.get("writable", True)
    key = (row["address"], column)
    if code is not None:
        label = f"{code:02X}{flags.mask(column, span):02X} {label}"
    if span == 1:
        return Bit(label, row["address"], flags.mask(column), readonly=readonly, key=key)
    return BitField(label, row["address"], 8 - column - span, span, kind="u8", readonly=readonly, key=key)


def _byte(row, coded=False):
    """A flag byte: a folder of its cells, summarised by its value and how many bits are set."""
    address, writable = row["address"], row.get("writable", True)
    offset = int(row["label"][3:], 16) if coded else None
    named = next((c["label"] for c in row["cells"] if c.get("label") and not c["label"].startswith(
        ("Switch ", "Chest ", "Item ", "Room ", "Actor "))), "")
    label = f"{row['label']}  {named}"[:40] if named else row["label"]

    def summary():
        value = memory.read_u8(address)
        return f"0x{value:02X}  {bin(value).count('1')}/8 set" + ("" if writable else "  (read-only)")
    return Folder(label, [_cell(row, cell, offset) for cell in row["cells"]], key=address, summary=summary)


def _nest(rows):
    """Sheet rows (headers with levels, then byte rows) as nested folders."""
    root = []
    stack = [(-1, root)]
    for row in rows:
        if "header" in row:
            while stack[-1][0] >= row["level"]:
                stack.pop()
            children = []
            stack[-1][1].append(Folder(row["header"][:44], children, key=row["folder"]))
            stack.append((row["level"], children))
        else:
            stack[-1][1].append(_byte(row))
    return root


def _event_groups(table):
    rows = flags.sheet(table)["rows"]
    groups = []
    for start in range(0, len(rows), 16):
        chunk = rows[start:start + 16]
        first, last = int(chunk[0]["label"][3:], 16), int(chunk[-1]["label"][3:], 16)
        groups.append(Folder(f"Bytes 0x{first:02X}-0x{last:02X}", [_byte(r, coded=True) for r in chunk],
                             key=f"{table}{first:02X}"))
    return groups


def _bank_options():
    names = {-1: "current stage (live)"}
    names.update((bank, f"0x{bank:02X} {flags.scene_sheet_name(bank)}") for bank in range(16))
    return names


def scene_rows():
    bank = None if flag_view["bank"] < 0 else flag_view["bank"]
    sheet = flags.scene_sheet(bank)
    return ([Value("Stage bank", lambda: flag_view["bank"], lambda v: flag_view.update(bank=v), kind="enum",
                   options=_bank_options(), lo=-1, hi=15, key="bank",
                   note="saved banks are read-only; the current stage's flags are live"),
             Text("Showing", sheet["title"].replace("Scene Flags: ", "")[:56])]
            + _nest(sheet["rows"]))


_names = {}


def flag_name(code):
    """The zsr.gg name of an 0xBBMM event flag, if the sheets have one."""
    if not _names:
        for table in ("story", "registers"):
            for row in flags._catalog()[table]["rows"]:
                for cell in row["cells"]:
                    if cell.get("label"):
                        _names[(row["offset"] << 8) | flags.mask(cell["column"], cell["span"])] = cell["label"]
    return _names.get(code, "(no name in the sheets)")


def set_event(code, on):
    address = flags.base_address() + (code >> 8)
    value = memory.read_u8(address)
    memory.write_u8(address, (value | (code & 0xFF)) if on else (value & ~code & 0xFF))


watcher = FlagWatcher()


def watcher_rows():
    rows = [Toggle("Watch flags", lambda: watcher.enabled, lambda on: setattr(watcher, "enabled", on), key="watch",
                   note="shows each flag the game sets at the bottom right"),
            Toggle("Also show cleared flags", lambda: watcher.show_cleared,
                   lambda on: setattr(watcher, "show_cleared", on), key="cleared"),
            Toggle("Include actor setIDs (enemy kills)", lambda: watcher.watch_actors,
                   lambda on: setattr(watcher, "watch_actors", on), key="actors"),
            Action("Clear log", lambda: (watcher.log.clear(), "Flag log cleared")[1], key="clear")]
    for index, entry in enumerate(reversed(watcher.log)):
        rows.append(Text(("+ " if entry["set"] else "- ") + entry["text"], f"frame {entry['frame']}",
                         key=("log", len(watcher.log) - index)))
    return rows


def draw_watcher(frame):
    from ww.menu import text_box, text_width
    recent = watcher.recent(frame)[-6:]
    for index, entry in enumerate(reversed(recent)):
        text = ("+ " if entry["set"] else "- ") + entry["text"]
        text = text[:70]
        width = text_width(text, 14) + 44
        text_box(1280 - width - 16, 720 - 44 - index * 32, text, 0xFF8CEB7A if entry["set"] else 0xFFFF9A7A,
                 14, frame)


def flags_section():
    code = lambda: flag_view["code"]
    return Folder("Flags", [
        Folder("Flag watcher", watcher_rows, ttl=10,
               summary=lambda: ("on" if watcher.enabled else "off") + f", {len(watcher.log)} logged"),
        Folder("Flag code", [
            Value("Code (0xBBMM)", code, lambda v: flag_view.update(code=v), hex=True, lo=0, hi=0xFFFF, key="code",
                  note="byte BB of dSv_event_c, mask MM"),
            Text("Name", lambda: flag_name(code())[:56]),
            Toggle("Set", lambda: flags.is_event_bit(code()), lambda on: set_event(code(), on), key="set"),
            Text("Address", lambda: f"0x{flags.base_address() + (code() >> 8):08X}  mask 0x{code() & 0xFF:02X}")]),
        Folder("Story Flags", lambda: _event_groups("story"), ttl=300,
               summary=lambda: "dSv_event_c 0x00-0x6F"),
        Folder("Event Registers", lambda: _event_groups("registers"), ttl=300,
               summary=lambda: "dSv_event_c 0x70-0xFF"),
        Folder("Scene Flags", scene_rows, ttl=15, summary=lambda: flags.scene_sheet_name(flags.stage_number())),
        Folder("Zone Flags", lambda: _nest(flags.zone_sheet()["rows"]), ttl=60,
               summary=lambda: f"{len(flags.zones())} loaded zones"),
    ])


# ------------------------------------------------------------------------------------- Collision
_bg = dict(snapshot=None, frame=-1000)


def bg_snapshot():
    now = event.get_frame_count()
    if _bg["snapshot"] is None or now - _bg["frame"] >= 30:
        _bg["snapshot"] = collision.read_collision(_bg["snapshot"])
        _bg["frame"] = now
    return _bg["snapshot"]


def floor_rows():
    query = floor.read_link_ground()
    rows = [Text("Floor query", floor.describe(query).replace("Floor query", "").strip(" |") or "-")]
    if not query or not query["floor"]:
        return rows
    slot, index = query["floor"]
    mesh = bg_snapshot()["meshes"].get(slot)
    info = collision.triangle_info(mesh, index) if mesh else None
    if info is None:
        return rows + [Text("Triangle", "not in the mesh snapshot")]
    rows += [Text("Surface", info["surface"]), Text("Ti record", str(info["ti"])),
             Text("Normal", "%.3f %.3f %.3f" % info["normal"])]
    if info["ti_address"] is not None:
        for name, (word, shift, width) in collision.PROPERTY_FIELDS.items():
            rows.append(BitField(name, (lambda a=info["ti_address"] + 4 * word: a), shift, width,
                                 key=f"ti_{name}"))
    return rows


def mesh_rows():
    out = []
    for slot, mesh in sorted(bg_snapshot()["meshes"].items()):
        owner = ""
        if mesh["actor"]:
            try:
                owner = Actor(mesh["actor"]).label
            except RuntimeError:
                owner = f"0x{mesh['actor']:08X}"
        out.append(Folder(f"BG {slot:3d} {'move' if mesh['is_movebg'] else 'static'} {owner}", [
            Text("Triangles", str(mesh["t_num"])), Text("Vertices", str(mesh["v_num"])),
            Text("cBgW", f"0x{mesh['bgw']:08X}"), Text("DZB", f"0x{mesh['pm_bgd']:08X}"),
            Field("cBgW flags", mesh["bgw"] + collision.OFF_CBGW_FLAGS, "u8", hex=True)],
            key=slot, summary=lambda m=mesh: f"{m['t_num']} tris"))
    return out


def collision_section():
    def summary():
        s = collision.summary(bg_snapshot())
        return f"{s['meshes']} meshes, {s['triangles']} tris"
    return Folder("Collision", [
        Text("Meshes", summary),
        Folder("Link floor", floor_rows, ttl=10),
        Folder("Meshes", mesh_rows, ttl=60),
    ])


# ------------------------------------------------------------------------------------- Colliders
def collider_rows():
    found = colliders.read_colliders()
    rows = [Text("Source", f"{found['source']}  {found.get('note') or ''}"[:60]),
            Text("Counts", "AT {at}  TG {tg}  CO {co}".format(**found["counts"]) + f"  unknown {found['unknown']}")]
    records = sorted(found["colliders"].values(), key=lambda r: (colliders.owner_label(r), r["address"]))
    for n, record in enumerate(records[:200]):
        roles = " ".join(r.upper() for r in ("at", "tg", "co") if r in record["roles"])
        children = [Text("Owner", colliders.owner_label(record)), Text("Roles", roles),
                    Text("Shape", record["kind"])]
        if "at" in record["roles"]:
            children.append(Text("Attack type", " ".join(colliders.attack_type_names(record["at_type"]))[:50]))
        if "tg" in record["roles"]:
            children.append(Text("Target type", colliders.target_type_name(record["tg_type"])[:50]))
        for folder, label, address, kind in colliders.record_fields(record):
            children.append(Field(f"{label}", address, kind, hex=kind == "u32", key=address))
        rows.append(Folder(f"{colliders.owner_label(record)[:16]:<16} {record['kind']}", children,
                           key=record["address"], summary=lambda roles=roles: roles))
    return rows


def colliders_section():
    return Folder("Colliders", [
        Toggle("Freeze list", colliders.frozen, lambda on: colliders.freeze() if on else colliders.unfreeze()),
        Toggle("Keep last list while none register", lambda: colliders._hold["keep_last"], colliders.set_keep_last),
        Folder("Registry", collider_rows, ttl=10),
    ])


# ------------------------------------------------------------------------------- Actor Processes
view = dict(actors_only=False, by_distance=True)


def _distance(address, origin):
    try:
        x, y, z = Actor(address).pos3d()
    except RuntimeError:
        return math.inf
    return math.dist((x, y, z), origin)


def process_children(proc):
    address = proc["address"]
    rows = [Text("Kind", f"{proc['kind']}  {proc['lifecycle']}"), Text("Address", f"0x{address:08X}"),
            Text("Class", proc["cls"] or proc["proc_name"] or "-"),
            Text("Last frame", lambda: "exec {execute}  draw {draw}".format(**process.run_state(proc)))]
    for label, field_address, kind in process.fields(proc):
        rows.append(Field(label, field_address, kind, hex=kind == "u32", key=field_address))
    if proc["kind"] == "actor":
        rows.append(Folder("Status bits (+0x2E0)", [Bit(name, address + process.ACTOR_STATUS, mask, kind="u32",
                                                        key=mask) for mask, name in process.STATUS_BITS]))
        rows.append(Bit("Pause execute", address + 0x0B, 1, key="pause_exec"))
        rows.append(Bit("Pause draw", address + 0x0B, 2, key="pause_draw"))
        rows.append(Action("Move Link here", lambda: (Player().teleport(*Actor(address).pos3d()), "Moved Link")[1]))
        rows.append(Action("Move actor to Link", lambda: (memory.write_bytes(
            address + P.actor_position, struct.pack(">fff", *Player().pos3d())), "Moved actor")[1]))
    return rows


def process_rows():
    procs = process.processes()
    if view["actors_only"]:
        procs = [p for p in procs if p["kind"] == "actor"]
    if view["by_distance"]:
        try:
            origin = Player().pos3d()
            procs.sort(key=lambda p: _distance(p["address"], origin) if p["kind"] == "actor" else math.inf)
        except RuntimeError:
            pass
    rows = []
    for proc in procs[:400]:
        state = process.run_state(proc)
        rows.append(Folder(f"{proc['name'][:18]:<18} {proc['kind'][:6]}", lambda proc=proc: process_children(proc),
                           key=proc["address"], ttl=1 << 30,
                           summary=lambda s=state: f"exec {s['execute']:<8} draw {s['draw']}"))
    return rows


def process_summary():
    procs = process.processes()
    kinds = {}
    for p in procs:
        kinds[p["kind"]] = kinds.get(p["kind"], 0) + 1
    return f"{len(procs)}: " + ", ".join(f"{n} {k}" for k, n in sorted(kinds.items(), key=lambda kv: -kv[1])[:3])


_summary_cache = dict(frame=-1000, text="")


def cached_process_summary():
    now = event.get_frame_count()
    if now - _summary_cache["frame"] >= 60:
        _summary_cache.update(frame=now, text=process_summary())
    return _summary_cache["text"]


actors_watch = ActorWatcher()


def _move_link_to(entry):
    if not actors_watch.alive(entry):
        return "That actor is gone"
    Player().teleport(*Actor(entry["address"]).pos3d())
    return f"Moved Link to {entry['name']}"


def actor_watch_rows():
    rows = [Toggle("Watch new actors", lambda: actors_watch.enabled, lambda on: setattr(actors_watch, "enabled", on),
                   key="watch", note="shows each actor the game creates at the bottom left"),
            Toggle("Also show deleted actors", lambda: actors_watch.show_deleted,
                   lambda on: setattr(actors_watch, "show_deleted", on), key="deleted"),
            Value("Summarise bursts above", lambda: actors_watch.burst,
                  lambda v: setattr(actors_watch, "burst", max(1, min(500, v))), lo=1, hi=500, key="burst",
                  note="a room / stage load creates many actors at once"),
            Action("Clear log", lambda: (actors_watch.log.clear(), "Actor log cleared")[1], key="clear")]
    for index, entry in enumerate(reversed(actors_watch.log)):
        key = ("log", len(actors_watch.log) - index)
        label = ("+ " if entry["created"] else "- ") + entry["text"]
        if not entry.get("address"):
            rows.append(Text(label, f"frame {entry['frame']}", key=key))
            continue
        rows.append(Folder(label[:44], [
            Text("Address", f"0x{entry['address']:08X}  bsPcId {entry['pid']}"),
            Text("Frame", str(entry["frame"])),
            Text("Still exists", lambda e=entry: "yes" if actors_watch.alive(e) else "no"),
            Action("Move Link to it", lambda e=entry: _move_link_to(e))],
            key=key, summary=lambda e=entry: f"frame {e['frame']}"))
    return rows


def draw_actor_watch(frame):
    from ww.menu import text_box
    recent = actors_watch.recent(frame)[-5:]
    for index, entry in enumerate(reversed(recent)):
        text = ("+ " if entry["created"] else "- ") + entry["text"]
        text_box(16, 720 - 44 - (2 if mover["active"] else 0) * 40 - index * 32, text[:64],
                 0xFF8FD3FF if entry["created"] else 0xFFFF9A7A, 14, frame)


stand_watch = stand_items.StandItemWatch()
_stand_frame = dict(frame=-1000)


def _stand_refresh():
    frame = event.get_frame_count()
    if frame - _stand_frame["frame"] >= 15:
        _stand_frame["frame"] = frame
        stand_watch.refresh()
    return stand_watch


def _model_data_rows(item):
    def data():
        return _stand_refresh().model_data.get(item)

    def joint_field():
        return stand_items.joint_mtx_calc_address(data())

    def status():
        return _stand_refresh().status(item, event.get_frame_count())[1]

    def mtx_calc():
        """The J3DMtxCalc the root joint points at (its first word is the vtable), or None."""
        address = joint_field()
        pointer = memory.read_u32(address) if address else 0
        return pointer if pointer and memory.is_valid_address(pointer, 4) else None

    def vtable_slot():
        """vtable + 0x24: where J3DModel::calc reads the function it calls."""
        pointer = mtx_calc()
        vtable = memory.read_u32(pointer) if pointer else 0
        return vtable + 0x24 if vtable and memory.is_valid_address(vtable + 0x24, 4) else None

    def calls():
        pointer = mtx_calc()
        if not pointer:
            return "n/a (no mMtxCalc)"
        return stand_items.describe_vtable(memory.read_u32(pointer), _stand_refresh().vtables.get(item))[:56]

    def vtable_note(value):
        expected = _stand_refresh().vtables.get(item)
        if expected is None:
            return "(expected not seen yet)"
        return "OK" if value == expected else f"OVERWRITTEN (expected 0x{expected:08X})"
    return [
        Field("Root joint mMtxCalc", joint_field, "u32", hex=True, key="mtx",
              note="J3DModelData joint[0] +0x14: the pointer J3DModel::calc follows"),
        Field("Vtable word (*mMtxCalc)", mtx_calc, "u32", hex=True, readonly=True, fmt=vtable_note, key="vtable_now",
              note="the J3DMtxCalc's vtable; the crash needs this overwritten while the pointer is stale"),
        Field("Called function (vtable + 0x24)", vtable_slot, "u32", hex=True, readonly=True, key="calc_fn",
              note="what J3DModel::calc calls; n/a when the vtable no longer points at readable memory"),
        Text("Calls", calls, key="calls",
             note="vtable 0x101E3A74 + 4*N calls item N's get function (item_func_ptr 0x101E3A98)"),
        Text("Status", status, key="status"),
        Text("Model data", lambda: f"0x{data() or 0:08X}", key="data"),
        Text("Root joint", lambda: f"0x{stand_items.root_joint(data()) or 0:08X}", key="joint"),
        Text("Expected vtable", lambda: f"0x{_stand_refresh().vtables.get(item, 0):08X}", key="vtable"),
    ]


def _points_here(item):
    address = stand_items.joint_mtx_calc_address(item["model_data"])
    if address is None or not item["mtx_calc"]:
        return "-"
    return "yes" if memory.read_u32(address) == item["mtx_calc"] else "no (another actor's BCK, or stale)"


def stand_item_rows():
    watch = _stand_refresh()
    rows = []
    for item in sorted(set(watch.model_data) | {stand_items.FOUNTAIN_IDOL}):
        rows.append(Folder(f"{stand_items.item_name(item)} model data", lambda item=item: _model_data_rows(item),
                           key=("model", item), ttl=1 << 30,
                           summary=lambda item=item: {"ok": "OK", "null": "null", "stale": "STALE!",
                                                      "none": "not seen"}[watch.status(item, event.get_frame_count())[0]]))
    for s in watch.live:
        a = s["address"]
        rows.append(Folder(f"{s['name']} 0x{a:08X}", [
            Field("Item number (+0x734)", a + stand_items.ITEM, "u8", hex=True, readonly=True, key="item"),
            Field("BCK anim pointer (+0x3C0)", a + stand_items.BCK, "u32", hex=True, key="bck",
                  note="mDoExt_bckAnm (0x8C bytes, allocated in this actor's heap)"),
            Text("BCK MtxCalc (anim + 0x10)", lambda s=s: f"0x{s['mtx_calc']:08X}" if s["mtx_calc"] else "none"),
            Field("Model (+0x3BC)", a + stand_items.MODEL, "u32", hex=True, key="model"),
            Text("Model data (model + 0xAC)", f"0x{s['model_data']:08X}"),
            Text("Model data's joint points here", lambda s=s: _points_here(s)),
        ], key=("fobj", a), summary=lambda s=s: f"room {memory.read_s8(s['address'] + P.actor_room)}"))
    return rows


def processes_section():
    return Folder("Actor Processes", [
        Folder("Pedestal items (Fobj)", stand_item_rows, ttl=15, key="fobj",
               summary=lambda: f"{len(stand_watch.live)} live"),
        Folder("Actor watcher", actor_watch_rows, ttl=10, key="actor_watcher",
               summary=lambda: ("on" if actors_watch.enabled else "off") + f", {len(actors_watch.log)} logged"),
        Text("Loaded", cached_process_summary),
        Toggle("Actors only", lambda: view["actors_only"], lambda on: view.update(actors_only=on)),
        Toggle("Nearest to Link first", lambda: view["by_distance"], lambda on: view.update(by_distance=on)),
        Folder("Processes", process_rows, ttl=30),
    ])


# ----------------------------------------------------------------------------------------- Heaps
heaps = heap.HeapMonitor()
reserve_size = dict(value=0x100)
manual_blocks = []


def _kb(value):
    return f"{value / 1024:.1f} KB" if value < 1 << 20 else f"{value / (1 << 20):.2f} MB"


def _heap_data(label):
    """The latest sample of a heap (sampled now when tracking is off)."""
    if not heaps.heaps or not heaps.enabled:
        heaps.sample(event.get_frame_count())
    return next((h for h in heaps.heaps if h["label"] == label), None)


def _change_rows(label=None):
    rows = []
    for index, e in enumerate(reversed(heaps.log)):
        if label and e["heap"] != label:
            continue
        if e["sign"] == "*":
            text = f"{e['heap']}: {e['owner']}"
            value = f"net {e['size']:+d} bytes"
        else:
            text = f"{e['sign']} 0x{e['data']:08X} {e['owner'] or ''}"
            value = f"{_kb(e['size'])}  f{e['frame']}"
        rows.append(Text(text if label else f"{e['heap']} {text}", value, key=("chg", len(heaps.log) - index)))
        if len(rows) >= 60:
            break
    return rows or [Text("No changes yet", "turn on Track changes" if not heaps.enabled else "")]


def _reserve(label):
    record = heap.reserve(label, reserve_size["value"])
    manual_blocks.append(record)
    heaps.frame = None                                   # resample now
    return f"Reserved 0x{record['size']:X} bytes in {label} at 0x{record['data']:08X}"


def heap_rows(label):
    h = _heap_data(label)
    if h is None:
        return [Text(label, "not set up")]
    owners = heaps.owners
    used_blocks = sorted(h["used"], key=lambda b: -b["size"])[:120]
    pct = h["used_bytes"] / h["size"] * 100 if h["size"] else 0.0
    return [
        Text("Heap object", f"0x{h['address']:08X}  {h['name']}"),
        Text("Range", f"0x{h['start']:08X} - 0x{h['start'] + h['size']:08X}  ({_kb(h['size'])})"),
        Text("Used", f"{_kb(h['used_bytes'])}  ({pct:.1f}%)  {h['used_count']} blocks"),
        Text("Free", f"{_kb(h['free_bytes'])}  {h['free_count']} blocks, largest {_kb(h['largest_free'])}"),
        Text("Trend (used)", lambda: heap.sparkline(heaps.history.get(label, [])) or "-"),
        Folder("Recent changes", lambda: _change_rows(label), ttl=10, key="changes"),
        Folder(f"Used blocks (largest {len(used_blocks)})", [
            Text(f"0x{b['data']:08X} {heap.block_owner(b, owners, {})}"[:40], _kb(b['size']), key=b["address"])
            for b in used_blocks], key="used"),
        Folder(f"Free blocks ({len(h['free'])})", [
            Text(f"0x{b['data']:08X}", _kb(b['size']), key=b["address"]) for b in h["free"][:120]], key="free"),
        Folder("Reserve a block", [
            Value("Size (bytes)", lambda: reserve_size["value"], lambda v: reserve_size.update(value=v),
                  hex=True, lo=4, hi=0x1000000, key="size"),
            Action(f"Reserve from {label}", lambda: _reserve(label), key="reserve",
                   note="takes the top of the largest free block, like the game's own allocation")],
               key="reserve"),
    ]


def manual_rows():
    rows = []
    for index, record in enumerate(list(manual_blocks)):
        def release(record=record):
            heap.release(record)
            manual_blocks.remove(record)
            heaps.frame = None
            return f"Released 0x{record['data']:08X}"

        def forget(record=record):
            manual_blocks.remove(record)
            return "Forgotten (the heap had already dropped it)"

        alive = heap.is_reserved(record)
        rows.append(Folder(f"{record['heap']} 0x{record['data']:08X}", [
            Text("Data address", f"0x{record['data']:08X}"),
            Text("Size", f"0x{record['size']:X} ({_kb(record['size'])})"),
            Text("Status", "reserved" if alive else "gone (heap reset)"),
            Field("First word", record["data"], "u32", hex=True, key="w0"),
            Action("Zero fill", lambda r=record: (memory.write_bytes(r["data"], bytes(r["size"])), "Zeroed")[1]),
            Action("Release block" if alive else "Forget block", release if alive else forget)],
            key=("blk", record["block"]), summary=lambda r=record: _kb(r["size"])))
    return rows or [Text("No manual blocks", "Heaps > a heap > Reserve a block")]


def heaps_section():
    rows = [
        Toggle("Track changes", lambda: heaps.enabled, lambda on: setattr(heaps, "enabled", on), key="track",
               note="samples every heap and logs blocks allocated / freed"),
        Value("Sample every (frames)", lambda: heaps.interval, lambda v: setattr(heaps, "interval", max(1, min(600, v))),
              lo=1, hi=600, key="interval"),
        Folder("All recent changes", _change_rows, ttl=10, key="all_changes",
               summary=lambda: f"{len(heaps.log)} logged"),
        Folder("Manual blocks", manual_rows, ttl=10, summary=lambda: f"{len(manual_blocks)} reserved"),
        Text("Note", "reserve/release cannot lock the heap: use while nothing loads"),
    ]
    for label, _address in heap.HEAPS:
        def summary(label=label):
            h = next((x for x in heaps.heaps if x["label"] == label), None)
            return f"{_kb(h['used_bytes'])} / {_kb(h['size'])}" if h else ""
        rows.append(Folder(label, lambda label=label: heap_rows(label), ttl=30, key=label, summary=summary))
    return Folder("Heaps", rows)


# ------------------------------------------------------------------------------------------ Menu
# -------------------------------------------------------------------------------------- Settings
MENU_KEYS = ("size", "rows", "width", "value_column", "block_game", "pins_while_open", "pin_width", "pin_rows")
BUILTIN_DEFAULTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ww", "data", "menu_defaults.json")


def settings_file():
    return paths.ensure("menu") / "settings.json"


def collect_settings():
    return dict(
        menu=dict({key: getattr(menu, key) for key in MENU_KEYS}, origin=list(menu.origin),
                  pin_origin=list(menu.pin_origin) if menu.pin_origin is not None else None),
        input_display=dict(enabled=inputs.enabled, origin=list(inputs.origin), scale=inputs.scale),
        combos={name: list(buttons) for name, buttons in combos.items()},
        pins=[list(path) for path, _node in menu.pins],
        view=dict(world.settings),
        move=dict(speed=mover["speed"], turn=mover["turn"]),
        watcher=dict(enabled=watcher.enabled, show_cleared=watcher.show_cleared, watch_actors=watcher.watch_actors),
        actor_watcher=dict(enabled=actors_watch.enabled, show_deleted=actors_watch.show_deleted,
                           burst=actors_watch.burst))


def apply_settings(data, pins=True):
    """Apply a settings dict (unknown or wrongly typed entries are skipped)."""
    m = data.get("menu", {})
    for key in MENU_KEYS:
        if key in m and isinstance(m[key], type(getattr(menu, key))) or (
                key in m and isinstance(getattr(menu, key), float) and isinstance(m[key], (int, float))):
            setattr(menu, key, type(getattr(menu, key))(m[key]))
    if isinstance(m.get("origin"), list) and len(m["origin"]) == 2:
        menu.origin = (float(m["origin"][0]), float(m["origin"][1]))
    if "pin_origin" in m:
        po = m["pin_origin"]
        menu.pin_origin = (float(po[0]), float(po[1])) if isinstance(po, list) and len(po) == 2 else None
    for name, buttons in (data.get("combos") or {}).items():
        if name in combos and isinstance(buttons, list) and all(b in controller.BUTTONS for b in buttons):
            combos[name] = tuple(buttons)
    shown = data.get("input_display", {})
    if isinstance(shown.get("enabled"), bool):
        inputs.enabled = shown["enabled"]
    if isinstance(shown.get("origin"), list) and len(shown["origin"]) == 2:
        inputs.origin = (float(shown["origin"][0]), float(shown["origin"][1]))
    if isinstance(shown.get("scale"), (int, float)) and not isinstance(shown.get("scale"), bool):
        inputs.scale = max(0.5, min(2.0, float(shown["scale"])))
    for key, value in data.get("view", {}).items():
        if key in world.settings and isinstance(value, (bool, int, float)):
            world.settings[key] = type(world.settings[key])(value)
    move = data.get("move", {})
    mover.update({k: type(mover[k])(move[k]) for k in ("speed", "turn") if isinstance(move.get(k), (int, float))})
    for key in ("enabled", "show_cleared", "watch_actors"):
        if isinstance(data.get("watcher", {}).get(key), bool):
            setattr(watcher, key, data["watcher"][key])
    aw = data.get("actor_watcher", {})
    for key in ("enabled", "show_deleted"):
        if isinstance(aw.get(key), bool):
            setattr(actors_watch, key, aw[key])
    if isinstance(aw.get("burst"), int) and not isinstance(aw.get("burst"), bool):
        actors_watch.burst = max(1, min(500, aw["burst"]))
    if pins and isinstance(data.get("pins"), list):
        def tup(value):
            return tuple(tup(v) for v in value) if isinstance(value, list) else value
        menu.pins = [(tuple(tup(k) for k in path), None) for path in data["pins"] if isinstance(path, list) and path]


def load_settings():
    """Built-in defaults, then the saved settings (if any) on top; pins.json still wins for pins."""
    for path in (BUILTIN_DEFAULTS, settings_file()):
        try:
            with open(path, encoding="utf-8") as source:
                apply_settings(json.load(source))
        except (OSError, ValueError):
            pass
    menu.load_pins()


def save_settings():
    settings_file().write_text(json.dumps(collect_settings(), indent=1), encoding="utf-8")
    menu.save_pins()
    return "Settings saved as default"


def reset_settings():
    try:
        settings_file().unlink()
    except OSError:
        pass
    try:
        with open(BUILTIN_DEFAULTS, encoding="utf-8") as source:
            apply_settings(json.load(source))
    except (OSError, ValueError):
        return "No built-in defaults file"
    menu.save_pins()
    world.keys.clear()
    return "Built-in defaults restored"


def settings_section(menu):
    def number(name, lo, hi, kind="int"):
        return Value(name.replace("_", " ").capitalize(), lambda: getattr(menu, name),
                     lambda v: setattr(menu, name, max(lo, min(hi, v))), kind=kind, lo=lo, hi=hi)

    def input_sources():
        pad = menu.state or {}
        return f"{pad.get('sources', 0)} controller(s)" + ("" if menu.pad.pro else "  (no Pro API: rebuild Cemu)")
    return Folder("Menu", [
        Toggle("Block game input while open", lambda: menu.block_game, lambda on: setattr(menu, "block_game", on),
               note="Off: the game also gets every button you press in the menu"),
        Toggle("Input display", lambda: inputs.enabled, lambda on: setattr(inputs, "enabled", on), key="input_display",
               note="the buttons, shoulders and sticks you press, drawn as a GamePad"),
        Value("Input display size", lambda: inputs.scale, lambda v: setattr(inputs, "scale", max(0.5, min(2.0, v))),
              kind="float", lo=0.5, hi=2.0, key="input_scale", fmt=lambda v: f"{v:.2f}"),
        Action("Move menu", lambda: menu.start_move("Menu"), key="move_menu",
               note="D-pad moves it (hold Y: fast), A done, B cancel"),
        Action("Move Watches panel", lambda: menu.start_move("Watches"), key="move_watches"),
        Action("Move input display", lambda: menu.start_move("Input display"), key="move_inputs"),
        Text("Input", input_sources),
        number("size", 10, 30, "float"), number("rows", 6, 40),
        number("width", 400, 1240, "float"), number("value_column", 150, 900, "float"),
        Value("Left", lambda: menu.origin[0], lambda v: setattr(menu, "origin", (max(0.0, min(1200.0, v)),
                                                                                  menu.origin[1])), kind="float"),
        Value("Top", lambda: menu.origin[1], lambda v: setattr(menu, "origin", (menu.origin[0],
                                                                                 max(0.0, min(680.0, v)))),
              kind="float"),
        Action("Save settings as default", save_settings, key="save_defaults",
               note="menu, Watches, input display, View, Move Link and flag watcher settings; loaded at every start"),
        Action("Reset to built-in defaults", reset_settings, key="reset_defaults"),
        Action("Clear all locks", lambda: (menu.locks.clear(), "Locks cleared")[1]),
        Folder("Watches", lambda: pin_rows(menu), ttl=10, summary=lambda: f"{len(menu.pins)} watched"),
    ])


def pin_rows(menu):
    rows = [Toggle("Show watches while the menu is open", lambda: menu.pins_while_open,
                   lambda on: setattr(menu, "pins_while_open", on), key="pins_open"),
            Value("Watches panel width", lambda: menu.pin_width, lambda v: setattr(menu, "pin_width", max(240.0, min(700.0, v))),
                  kind="float", key="pin_width"),
            Value("Watches panel rows", lambda: menu.pin_rows, lambda v: setattr(menu, "pin_rows", max(4, min(40, v))),
                  key="pin_rows"),
            Action("Move Watches panel", lambda: menu.start_move("Watches"), key="move_watches"),
            Action("Watches panel to top right", lambda: (setattr(menu, "pin_origin", None), "Watches panel reset")[1],
                   key="reset_watches"),
            Action("Unwatch everything", menu.clear_pins, key="unpin_all")]
    for path, node in list(menu.pins):
        label = " > ".join(str(k) for k in path[-2:])
        rows.append(Action(f"Unwatch {node.label if node else label}"[:40],
                           (lambda path=path, node=node: (menu.toggle_pin(node or Text(str(path[-1])), path), "Unwatched")[1]),
                           key=("unpin",) + path))
    return rows


# ------------------------------------------------------------------------------------------ View
world = viewer.WorldView()
inputs = InputDisplay()


def _toggle(label, name, note=""):
    return Toggle(label, lambda: world.get(name), lambda on: world.set(name, on), key=name, note=note)


def _number(label, name, lo, hi, kind="float"):
    return Value(label, lambda: world.get(name), lambda v: world.set(name, max(lo, min(hi, v))), kind=kind,
                 lo=lo, hi=hi, key=name, fmt=(lambda v: f"{v:.2f}") if kind == "float" else None)


def view_section():
    return Folder("View", [
        _toggle("Collision", "collision"),
        _toggle("Colliders", "colliders"),
        _toggle("Triggers", "triggers", note="load zones (magenta), event areas (yellow), switch (blue), other (lime)"),
        _toggle("Culling", "culling", note="cull box / sphere of each cull-checked actor: green drawn, red not drawn"),
        _toggle("Free cam", "freecam"),
        Value("Draw radius (0 = all)", lambda: world.get("radius"), lambda v: world.set("radius", max(0.0, min(50000.0, v))),
              kind="float", lo=0.0, hi=50000.0, key="radius", fmt=lambda v: f"{v:.0f}",
              note="collision, collider labels and culling names within this distance of the camera"),
        _toggle("Render through collision", "render_through",
                note="Off: colliders, triggers, culls and collision wireframes behind collision are hidden"),
        _toggle("Hide game picture", "hide_game"),
        Folder("Collision options", [
            _toggle("Movable BG", "movebg"), _toggle("Filled", "filled"), _toggle("Wireframe", "wireframe"),
            _number("Fill opacity", "fill_opacity", 0.0, 1.0), _number("Wireframe opacity", "wire_opacity", 0.0, 1.0),
            _number("Max triangles", "max_triangles", 1000, 60000, kind="int")]),
        Folder("Collider options", [
            _toggle("Attack (AT)", "attack"), _toggle("Target (TG)", "target"), _toggle("Push (CO)", "push"),
            _toggle("Filled", "collider_fill"),
            _toggle("Attack info (damage type, DMG)", "attack_info"), _toggle("Attack names", "attack_names"),
            _toggle("Target info (target type)", "target_info"), _toggle("Target names", "target_names"),
            _toggle("Push names", "push_names"),
            Toggle("Freeze list", colliders.frozen, lambda on: colliders.freeze() if on else colliders.unfreeze())]),
        Folder("Trigger options", [
            _toggle("Load zones", "trigger_load"),
            _toggle("Load zone floors (collision exits)", "trigger_load_floors"),
            _toggle("Event areas", "trigger_event"), _toggle("Switch areas", "trigger_switch"),
            _toggle("Other triggers", "trigger_other"),
            _toggle("Filled", "trigger_fill"), _number("Fill opacity", "trigger_opacity", 0.0, 1.0),
            _toggle("On top", "trigger_on_top", note="Off: hidden behind the game's geometry"),
            _toggle("Trigger names", "trigger_names"),
            Text("Status", lambda: world.trigger_info or "off")]),
        Folder("Culling options", [
            _toggle("Drawn (green)", "cull_visible"), _toggle("Not drawn (red)", "cull_hidden"),
            _toggle("Actor names", "cull_names"), _toggle("Filled", "cull_fill"),
            _number("Fill opacity", "cull_fill_opacity", 0.0, 1.0),
            Text("Status", lambda: world.cull_info or "off")]),
        Folder("Free cam options", [
            _number("Speed", "freecam_speed", 1.0, 1000.0),
            _toggle("Link keeps control", "freecam_link_control",
                    note="Off: the pad drives only the camera while the menu is closed"),
            _toggle("Culling stays at game camera", "freecam_game_cull",
                    note="On: actors are culled from the game camera's view; off: from the free cam's"),
            Text("Culling from", world.cull_status, key="cull_from"),
            *combo_rows("freecam"),
            Action("Move to game camera", world.reset_freecam),
            Text("Controls", "L stick move, R stick look, ZR/ZL up/down, R fast")]),
        Text("Status", lambda: world.message or ("drawing" if world.active else "off")),
    ], summary=lambda: ", ".join(n for n, k in (("collision", "collision"), ("colliders", "colliders"),
                                               ("triggers", "triggers"), ("culling", "culling"),
                                               ("free cam", "freecam"))
                                 if world.get(k)) or "off")


def draw_world(state, menu_open):
    run_combos(state, menu_open)
    inputs.draw(state, highlight=bool(menu.moving and menu.moving[0] == "Input display"))
    try:
        world.update(event.get_frame_count(), state, menu_open or mover["active"])   # sticks: one user
    except (RuntimeError, ValueError) as error:     # loading screen, no stage yet
        world.message = str(error)[:80]
    frame = event.get_frame_count()
    watcher.update(frame)
    heaps.update(frame)
    actors_watch.update(frame)
    if frame % 15 == 0:
        try:
            _stand_refresh()                 # remember each item's model data while one is loaded
        except (RuntimeError, ValueError):
            pass
    if watcher.enabled:
        draw_watcher(frame)
    if actors_watch.enabled:
        draw_actor_watch(frame)
    try:
        move_player(state, menu_open)
    except (RuntimeError, ValueError) as error:
        menu.toast(f"Move Link: {error}"[:90], 0xFFFF6B5A, 30)


menu = Menu("WWHD Menu", [], toggle=TOGGLE)
if P is not None:
    menu.root = [view_section(), player_section(), stage_section(), flags_section(), collision_section(), colliders_section(),
                 processes_section(), heaps_section(), settings_section(menu)]
    menu.underlay = draw_world
    menu.movers["Input display"] = (lambda: inputs.origin, lambda value: setattr(inputs, "origin", value))
    menu.capture_request = lambda: world.wants_pad(menu.open) or (mover["active"] and not menu.open)
    menu.pin_file = paths.ensure("menu") / "pins.json"
    load_settings()
else:
    menu.root = [Text("Unsupported game", "WWHD USA v0 only; nothing is read or written")]
print("WWHD menu running: hold " + " + ".join(TOGGLE) + " to open.")


@event.on_frameadvance
def update():
    try:
        menu.update()
        menu.errors = 0
    except Exception as error:        # noqa: BLE001 - keep the menu alive across loading screens
        menu.errors += 1
        if menu.errors in (1, 300):
            print(f"WWHD menu: {type(error).__name__}: {error}")
        menu.toast(f"{type(error).__name__}: {error}"[:100], 0xFFFF6B6B, 60)


@event.on_stop
def stop():
    _release_hook()
    menu.stop()
    world.stop()
    colliders.release_snapshot()
