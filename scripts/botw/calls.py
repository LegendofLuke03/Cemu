"""Game functions the BotW menu calls through memory.call (Cemu builds with guest calls; see src/scripting/README.md).

Every call names its first instruction, so a call into another executable is refused before it runs. Addresses are
for USA v208 (RPX FB7911AD) and come from Ghidra:

  0x037B5E8C  ActorCreator::requestCreateActor(this, name, heap, BaseProcHandle*, InstParamPack*, map object,
              task lane) -> bool. Found as the call at 0x02A005D8 in the auto-placement spawner (0x029FFA58), which
              passes *0x1047C2B8 (the ActorCreator) and *(*0x10463F6C + 0x10) (the heap), handle/map object may be
              0. The request is queued: the create task copies the name and the parameters before it returns.
  0x02EB3D38  PauseMenuDataMgr::updateAfterAddingItem(this, only_sort): under the manager's lock, sorts the item
              list (stable; by category, arrows by their own order), then updateInventoryInfo (0x02EB2884: tabs),
              updateListHeads (0x02EB3460) and saveToGameData (0x02EB3764: PorchItem flags, weapon modifiers).

InstParamPack on the Wii U: +0 the owner process (0), +4 Buffer {u16 count, s16 bytes used, u8 data[0xC0]}; an
entry is a key pointer, a type byte and the value inline (Int/UInt 4, Float 4, Bool 1, Vec3 12 = type 4, String
NUL-terminated = type 5, as Buffer::pop reads them; confirmed in the decompilation and on the running game). The
actor init (0x037B6594) matches keys as strings: "@P" position, "@R" rotation in radians (made into a matrix by
0x02000AFC), "@S" scale. Entries the init does not consume (any key) travel with the create task into the AI
program init (0x037a9394), which reads the AI's MapUnitInstParams by name - ActorCreator::addAITreeParam
(decomp actActorCreator.cpp) writes one Bool entry with key "=AT" before every such param, so equipment
(EquipItem1-4, ArrowName: AIDef_Game.product.yml MapUnitInstParams) is passed the same way.
"""
import math
import struct

from cemu import memory
from . import game

REQUEST_CREATE = (0x037B5E8C, 0x9421FFD0)
UPDATE_POUCH = (0x02EB3D38, 0x7C0802A6)
INVENTORY_INFO = (0x02EB2884, 0x9421FF80)     # PauseMenuDataMgr::updateInventoryInfo(this, list): the tab bar
LIST_HEADS = (0x02EB3460, 0x3D200003)         # updateListHeads(this): the first tab of each category
SAVE_POUCH = (0x02EB3764, 0x9421FF00)         # saveToGameData(this, list): PorchItem flags, in list order
ACTOR_CREATOR, HEAP_HOLDER = 0x1047C2B8, 0x10463F6C
CAMERA = 0x1046CF88
VEC3, STRING, BOOL = 4, 5, 3
AI_TREE = "=AT"                                        # ActorCreator::addAITreeParam marks AI params with this
PACK_DATA = 0xC0


def available():
    return hasattr(memory, "call") and hasattr(memory, "scratch")


def camera():
    """(eye, target) of the game camera, or None. Camera (0x1046CF88) + 0x14 + 0xC0 holds {?, index, ptr[2]}
    (FUN_03191b70 -> FUN_0396b19c); the selected camera has eye at +0x34 and target at +0x40."""
    owner = game.pointer(CAMERA)
    if owner is None:
        return None
    holder = owner + 0x14 + 0xC0
    if not memory.is_valid_address(holder, 16):
        return None
    index = memory.read_u32(holder + 4)
    if index == 0xFFFFFFFF:
        return None
    current = game.pointer(holder + 8 + 4 * (index if index < 2 else 0))
    if current is None or not memory.is_valid_address(current + 0x34, 24):
        return None
    return game.floats(current + 0x34, 3), game.floats(current + 0x40, 3)


def in_front(distance=4.0, up=1.0):
    """A point `distance` in front of Link, in the camera's direction, and the matching yaw (radians)."""
    position = game.player_position()
    if position is None:
        raise RuntimeError("Link is not loaded")
    view = camera()
    dx, dz = (0.0, 1.0) if view is None else (view[1][0] - view[0][0], view[1][2] - view[0][2])
    length = math.hypot(dx, dz) or 1.0
    dx, dz = dx / length, dz / length
    x, y, z = position
    return (x + dx * distance, y + up, z + dz * distance), math.atan2(-dx, -dz)


class Spawner:
    """Queues actor creation requests one at a time (the scratch block is reused once a call has run).

    spawn(name, position, yaw, scale=None, params=None): params are the actor's map-unit parameters
    (AIDef MapUnitInstParams, e.g. [("EquipItem1", "Weapon_Bow_003"), ("ArrowName", "FireArrow")]); each is
    written as one Bool "=AT" entry followed by a String entry with the param's name, exactly what
    ActorCreator::addAITreeParam does. The strings live in the same scratch block as the SafeString keys.
    """

    def __init__(self, actors):
        self.actors = actors
        self.scratch = None
        self.pending = []          # [(call, name)]
        self.log = []              # [(name, outcome)] newest last

    def _block(self):
        if self.scratch is None:
            self.scratch = memory.scratch(0x620)
        return self.scratch

    def check(self, name):
        name = str(name).strip()
        if not name or len(name) > 63 or not all(32 < ord(c) < 127 for c in name):
            return name, "Actor names are 1-63 plain characters"
        if self.actors and name not in self.actors:
            return name, f"{name} is not in ActorInfo (decode/actors.json)"
        return name, ""

    def _entries(self, block, name, position, yaw, scale, params):
        """Write the actor name, its keys and every string value into the block; return (count, data bytes).
        Layout (all offsets are multiples of 0x40 so nothing overlaps at any count):
          +0x000 actor name, +0x040.. SafeString keys and values (8 bytes each), then the pack at
          PACK_AT. Params are capped at 8 pairs, so at most 21 SafeStrings (+0x540) are written."""
        texts = [name, "@P", "@R", "@S"] + [AI_TREE] + [key for key, _value in params] \
            + [str(value) for _key, value in params]
        for index, text in enumerate(texts):
            memory.write_bytes(block + 0x40 * index, str(text).encode("ascii")[:63].ljust(0x40, b"\0"))
        key_at = lambda index: block + 0x40 * index                      # noqa: E731
        safe = lambda index: struct.pack(">II", key_at(index), SAFE_STRING_VTABLE)   # noqa: E731
        p_pos, p_rot, p_scale, p_at = 1, 2, 3, 4
        keys = {key: 5 + index for index, (key, _value) in enumerate(params)}
        values_at = 5 + len(params)
        for index, (_key, value) in enumerate(params):
            memory.write_bytes(block + 0x40 * (values_at + index), safe(key_at(values_at + index)))
        data = struct.pack(">IB", key_at(p_pos), VEC3) + struct.pack(">3f", *position)
        rotate = tuple(float(v) for v in yaw) if isinstance(yaw, (list, tuple)) else (0.0, float(yaw), 0.0)
        data += struct.pack(">IB", key_at(p_rot), VEC3) + struct.pack(">3f", *rotate)
        if scale is not None:
            sizes = tuple(float(v) for v in scale) if isinstance(scale, (list, tuple)) else (float(scale),) * 3
            data += struct.pack(">IB", key_at(p_scale), VEC3) + struct.pack(">3f", *sizes)
        for key, value in params:
            text = str(value).encode("ascii")[:0x20]
            data += struct.pack(">IB", key_at(p_at), BOOL) + struct.pack(">B", 1)
            data += struct.pack(">IB", key_at(keys[key]), STRING) + text + b"\0"
        return 2 + (1 if scale is not None else 0) + 2 * len(params), data

    def spawn(self, name, position, yaw=0.0, scale=None, params=None):
        """Queue one request; returns None or why it was refused. Results arrive in update(). yaw: radians about Y,
        or a map unit's whole Rotate (x, y, z radians); scale: a number or (x, y, z)."""
        if not available():
            return "This Cemu build cannot call game functions (rebuild it)"
        name, problem = self.check(name)
        if problem:
            return problem
        if self.pending:
            return "busy"
        params = [list(pair) for pair in (params or [])][:8]
        for key, value in params:
            if not str(key) or not all(32 < ord(c) < 127 for c in f"{key}{value}"):
                return "parameter names and values must be plain characters"
        creator, holder = game.pointer(ACTOR_CREATOR), game.pointer(HEAP_HOLDER)
        heap = creator and holder and game.pointer(holder + 0x10)
        if not heap:
            return "The game is not ready to create actors"
        block = self._block()
        count, data = self._entries(block, name, position, yaw, scale, params)
        pack = block + 0x540
        memory.write_bytes(pack, struct.pack(">IHh", 0, count, len(data)) + data.ljust(PACK_DATA, b"\0"))
        address, opcode = REQUEST_CREATE
        call = memory.call(address, (creator, block, heap, 0, pack, 0, 0), expected_opcode=opcode)
        self.pending.append((call, name))
        return None

    def update(self):
        """Collect finished requests: [(name, ok, text)]."""
        done = []
        for call, name in list(self.pending):
            if not call.done:
                continue
            self.pending.remove((call, name))
            try:
                ok = call.result()[0] & 0xFF != 0
                text = "spawned" if ok else "the game refused the request"
            except RuntimeError as error:
                ok, text = False, str(error)
            done.append((name, ok, text))
            self.log = (self.log + [(name, text)])[-8:]
        return done


def update_pouch():
    """Let the game re-sort the inventory, rebuild its tabs and save it to game data. Returns the GuestCall."""
    if not available():
        raise RuntimeError("This Cemu build cannot call game functions (rebuild it); the change is in memory only")
    manager = game.pointer(game.PAUSE_MENU_DATA)
    if manager is None:
        raise RuntimeError("the inventory is not loaded")
    address, opcode = UPDATE_POUCH
    return memory.call(address, (manager, 0), expected_opcode=opcode)


def rebuild_tabs():
    """The tabs, list heads and saved inventory rebuilt from the list as it is, without the sort
    updateAfterAddingItem does first (so a record placed among another category's items stays there)."""
    if not available():
        raise RuntimeError("This Cemu build cannot call game functions (rebuild it); the change is in memory only")
    manager = game.pointer(game.PAUSE_MENU_DATA)
    if manager is None:
        raise RuntimeError("the inventory is not loaded")
    memory.call(INVENTORY_INFO[0], (manager, manager + game.POUCH_LIST), expected_opcode=INVENTORY_INFO[1])
    memory.call(LIST_HEADS[0], (manager,), expected_opcode=LIST_HEADS[1])
    return memory.call(SAVE_POUCH[0], (manager, manager + game.POUCH_LIST), expected_opcode=SAVE_POUCH[1])


# ---------------------------------------------------------------------------------------------- scene, events
# Demo_ChangeScene (EventSystemActor action, vtable 0x1002A5D0): params FadeType +0x28, WarpDestMapName +0x2C,
# WarpDestPosName +0x34 (loader 0x02138848); base class StartType +0x10, EvflName +0x14, EntryPointName +0x1C (loader
# 0x021399F4). Its enter (0x0213869C) starts the fade 0x02C345AC(&type); its calc (0x021387CC) waits for the fade, sets
# the event to play after loading with 0x02C2D878(&EvflName, &EntryPointName) (or, without an EvflName, the loading
# screen kind: Field, WarpMarker, Remains, CDungeon_Tower; 0x02139DB8) and calls 0x0338C5FC(&map, &pos, StartType, 0),
# which jumps to the scene change callback RootTask installs (0x02C3BDB0 -> 0x02C3A6C4). Strings are sead::SafeString
# {const char* text, vtable 0x10263910}. Maps are "Folder/Map" (MainField, AocField, CDungeon/Dungeon000,
# MainFieldDungeon/RemainsFire) like WarpDestMapName in the event flows.
SAFE_STRING_VTABLE = 0x10263910
SET_NEXT_EVENT = (0x02C2D878, 0x9421FFD8)
FADE = (0x02C345AC, 0x7C0802A6)
CHANGE_SCENE = (0x0338C5FC, 0x3D801047)
# EventMgr call (the one 0x030480C4 uses for Demo042_1): 0x02DDF744(actor or 0, &flow, &entry, bool, bool) -> bool
CALL_EVENT = (0x02DDF744, 0x9421FE88)
# Link teleport, as PlayerResetPosMgr (0x02C1E504) does it: copies a Matrix34f to player +0x1208 and sets +0x8D4 | 0x80
SET_PLAYER_MATRIX = (0x02D377BC, 0x7C0802A6)


_TELEPORT_BLOCK = []


def teleport_link(position, yaw=0.0):
    """Put Link at a position with the game's own teleport (0x02D377BC, as Move Link does); runs at the end of the
    frame."""
    info = game.pointer(game.PLAYER_INFO)
    player = info and game.pointer(info + 0x30)
    if player is None:
        raise RuntimeError("Link is not loaded")
    if not available():
        raise RuntimeError("This Cemu build cannot call game functions (rebuild it)")
    if not _TELEPORT_BLOCK:
        _TELEPORT_BLOCK.append(memory.scratch(0x40))
    memory.write_bytes(_TELEPORT_BLOCK[0], yaw_matrix(position, yaw))
    return memory.call(SET_PLAYER_MATRIX[0], (player, _TELEPORT_BLOCK[0]), expected_opcode=SET_PLAYER_MATRIX[1])


def _strings(block, texts):
    """Write texts at block + 0x40 * i and SafeStrings for them after them; returns the SafeString addresses."""
    names = []
    for index, text in enumerate(texts):
        data = str(text).encode("ascii", "replace")[:63]
        memory.write_bytes(block + 0x40 * index, data.ljust(64, b"\0"))
    base = block + 0x40 * len(texts)
    for index in range(len(texts)):
        memory.write_bytes(base + 8 * index, struct.pack(">II", block + 0x40 * index, SAFE_STRING_VTABLE))
        names.append(base + 8 * index)
    return names


def loading_kind(map_name):
    """The loading screen the game picks for a map when the change names no event (0x02139DB8, simplified)."""
    if map_name.startswith("MainFieldDungeon/Remains"):
        return "Remains"
    if map_name.startswith("CDungeon/"):
        return "CDungeon_Tower"
    return "Field"


class SceneChange:
    """Demo_ChangeScene from the menu: optional fade, the event to play after loading, then the scene change."""
    FADE_WAIT = 40

    def __init__(self):
        self.block, self.state, self.call, self.args, self.wait, self.log = None, "idle", None, None, 0, ""

    def start(self, map_name, pos_name, start_type=0, fade_type=-1, evfl="", entry=""):
        if not available():
            raise RuntimeError("This Cemu build cannot call game functions (rebuild it)")
        if self.state != "idle":
            raise RuntimeError("a scene change is already running")
        if not map_name or len(map_name) < 3:
            raise ValueError("WarpDestMapName is empty")
        if self.block is None:
            self.block = memory.scratch(0x200)
        self.args = (str(map_name), str(pos_name), int(start_type), int(fade_type), str(evfl), str(entry))
        self.state = "fade" if 0 <= int(fade_type) <= 2 else "next"
        return f"Changing scene to {map_name} / {pos_name or '(no StartPos)'}"

    def update(self):
        """Every frame; returns a message when something finished or failed."""
        if self.state == "idle":
            return None
        if self.call is not None:
            if not self.call.done:
                return None
            call, self.call = self.call, None
            try:
                call.result()
            except RuntimeError as error:
                self.state = "idle"
                return f"Scene change failed: {error}"
        map_name, pos_name, start_type, fade_type, evfl, entry = self.args
        if self.state == "fade":
            memory.write_s32(self.block + 0x1F0, fade_type)
            self.call = memory.call(FADE[0], (self.block + 0x1F0,), expected_opcode=FADE[1])
            self.state, self.wait = "fading", self.FADE_WAIT
        elif self.state == "fading":
            self.wait -= 1
            if self.wait <= 0:
                self.state = "next"
        elif self.state == "next":
            if not evfl:
                entry = entry or loading_kind(map_name)        # what 0x02139DB8 sets without an EvflName
            flow, point = _strings(self.block + 0x100, (evfl, entry))
            self.call = memory.call(SET_NEXT_EVENT[0], (flow, point), expected_opcode=SET_NEXT_EVENT[1])
            self.state = "change"
        elif self.state == "change":
            scene, pos = _strings(self.block, (map_name, pos_name))
            self.call = memory.call(CHANGE_SCENE[0], (scene, pos, start_type, 0), expected_opcode=CHANGE_SCENE[1])
            self.state = "done"
        elif self.state == "done":
            self.state = "idle"
            self.log = f"{map_name} / {pos_name}"
            return f"Scene change requested: {self.log}"
        return None


EVENT_MGR = 0x1046D3AC                       # EventMgr::sInstance
END_ALL_EVENTS = (0x031CA080, 0x9421FFE0)     # EventMgr: finish every running event (respawn uses it)


class EventCall:
    """Start an event flow entry point right now (EventMgr), one at a time."""

    def __init__(self):
        self.block, self.call, self.name = None, None, ""

    def start(self, flow, entry):
        if not available():
            raise RuntimeError("This Cemu build cannot call game functions (rebuild it)")
        if self.call is not None:
            raise RuntimeError("an event call is already waiting")
        if self.block is None:
            self.block = memory.scratch(0x100)
        names = _strings(self.block, (flow, entry))
        self.name = f"{flow}<{entry}>"
        self.call = memory.call(CALL_EVENT[0], (0, names[0], names[1], 0, 0), expected_opcode=CALL_EVENT[1])
        return f"Calling {self.name}"

    def end_all(self):
        """End every running event now: EventMgr's own end-all (FUN_031CA080), which the respawn sequence calls
        (FUN_02C1E504 step 1) before it moves Link. Each event's current flow is told to finish (FUN_031D80EC)."""
        if not available():
            raise RuntimeError("This Cemu build cannot call game functions (rebuild it)")
        if self.call is not None:
            raise RuntimeError("an event call is already waiting")
        manager = game.pointer(EVENT_MGR)
        if manager is None:
            raise RuntimeError("EventMgr is not loaded")
        self.name = "end events"
        self.ending = True
        self.call = memory.call(END_ALL_EVENTS[0], (manager,), expected_opcode=END_ALL_EVENTS[1])
        return "Ending the running event"

    def update(self):
        if self.call is None or not self.call.done:
            return None
        call, self.call = self.call, None
        if getattr(self, "ending", False):
            self.ending = False
            try:
                call.result()
            except RuntimeError as error:
                return f"end events: {error}"
            return "Event ended"
        try:
            ok = call.result()[0] & 0xFF
        except RuntimeError as error:
            return f"{self.name}: {error}"
        return f"{self.name}: {'started' if ok else 'refused by the event manager (busy, or not loaded)'}"


def yaw_matrix(position, yaw):
    """Matrix34f rows (sead, row major, translation last) for a yaw in radians around +Y."""
    c, s = math.cos(yaw), math.sin(yaw)
    x, y, z = position
    return struct.pack(">12f", c, 0.0, s, x, 0.0, 1.0, 0.0, y, -s, 0.0, c, z)


def camera_yaw():
    """The yaw (radians) of the camera's view direction, for moving relative to it."""
    view = camera()
    if view is None:
        return 0.0
    (ex, _ey, ez), (ax, _ay, az) = view
    return math.atan2(ax - ex, az - ez)


class MoveLink:
    """Moves Link with the sticks while on: the game's own teleport each frame (0x02D377BC), so his physics follows.
    Left stick: move relative to the camera; ZR / ZL: up / down; hold Y: faster."""

    def __init__(self):
        self.on, self.block, self.call, self.position, self.speed, self.yaw = False, None, None, None, 0.6, 0.0

    def toggle(self):
        if self.on:
            self.on = False
            return "Move Link off"
        if not available():
            raise RuntimeError("This Cemu build cannot call game functions (rebuild it)")
        position = game.player_position()
        if position is None:
            raise RuntimeError("Link is not loaded")
        if self.block is None:
            self.block = memory.scratch(0x40)
        self.position, self.on = list(position), True
        return "Move Link on: left stick moves, ZR / ZL up / down, hold Y faster"

    def update(self, state, held):
        if not self.on:
            return None
        from cemu import controller
        player = game.pointer(game.PLAYER_INFO)
        player = player and game.pointer(player + 0x30)
        if player is None:
            self.on = False
            return "Move Link off: Link is gone"
        if self.call is not None and not self.call.done:
            return None
        self.call = None
        fast = 4.0 if held & controller.BUTTONS["Y"] else 1.0
        lx, ly = float(state.get("left_x", 0.0)), float(state.get("left_y", 0.0))
        up = (1 if held & controller.BUTTONS["ZR"] else 0) - (1 if held & controller.BUTTONS["ZL"] else 0)
        yaw = camera_yaw()
        step = self.speed * fast
        if abs(lx) > 0.15 or abs(ly) > 0.15:
            fx, fz = math.sin(yaw), math.cos(yaw)
            self.position[0] += (fx * ly - fz * lx) * step
            self.position[2] += (fz * ly + fx * lx) * step
            self.yaw = math.atan2(fx * ly - fz * lx, fz * ly + fx * lx)
        self.position[1] += up * step
        memory.write_bytes(self.block, yaw_matrix(self.position, self.yaw))
        self.call = memory.call(SET_PLAYER_MATRIX[0], (player, self.block), expected_opcode=SET_PLAYER_MATRIX[1])
        return None


def lookat_update_function(camera_address):
    """The sead::LookAtCamera::doUpdateMatrix of the camera at `camera_address`, found through its vtable (+0x30;
    GHS entries are {this adjust, function}): the virtual that loads this+0x34, +0x40 and +0x4C (eye, target, up)."""
    vtable = game.pointer(camera_address + 0x30)
    if vtable is None or not memory.is_valid_address(vtable, 0x80):
        return None
    for slot in range(16):
        function = memory.read_u32(vtable + 8 * slot + 4)
        if not 0x02000000 <= function < 0x10000000 or function & 3 or not memory.is_valid_address(function, 0x200):
            continue
        words = struct.unpack(">128I", memory.read_bytes(function, 0x200))
        if {0x34, 0x40, 0x4C} <= max(camera_reads(words).values(), key=len, default=set()):
            return function, words[0]
    return None


def camera_reads(words):
    """{base register: offsets} it reads (lfs, lwz, psq_l) or takes the address of (addi) in this code. BotW's
    LookAtCamera::doUpdateMatrix (0x030BF280) copies this to r30 first (mr r30, r3), then reads eye +0x34,
    target +0x40 (psq_l) and up +0x4C (addi r3, r30, 0x4C)."""
    found = {}
    for w in words:
        if w == 0x4E800020:                                   # blr: the end of the function
            break
        op, base = w >> 26, w >> 16 & 31
        if op in (48, 32, 14, 56) and base not in (0, 1):
            found.setdefault(base, set()).add((w & 0xFFF) if op == 56 else (w & 0xFFFF))
    return found


class FreeCamera:
    """A free camera: writes eye / target / up into the game's LookAtCamera every time it builds its view matrix
    (a patch hook on doUpdateMatrix, found at run time). Adding or removing a code hook makes Cemu drop all of its
    compiled code (a stutter), so the hook stays in once made: turning the camera off only stops its writes, and
    prepare() makes it during a loading screen, where the stutter is not seen. Left stick moves, right stick looks, ZR / ZL up / down,
    hold Y faster. If the hook never fires (the camera updates another way), a direct write fallback sets
    eye / target / up every frame instead; `hits` on the World view page shows which one is driving."""

    def __init__(self):
        self.on, self.hook, self.camera, self.eye, self.yaw, self.pitch, self.speed = False, None, None, None, 0.0, 0.0, 0.5
        self.orbit = None                        # a point (x, y, z) to circle around (the Actor viewer's actor)
        self.distance, self.lift = 8.0, 1.0      # orbit: how far from it, and how high above it the view aims
        self.problem = ""
        self.hits = 0                            # how often the hook ran (0: the fallback is doing the work)
        self.hook_at = None                      # the instruction the kept hook is on
        self._frames_since_toggle = 0

    def make_hook(self, camera_address, quiet=False):
        """The patch hook on the camera's doUpdateMatrix (made once, then kept), or None."""
        found = lookat_update_function(camera_address)
        if found is None:
            if quiet:
                return None
            vtable = game.pointer(camera_address + 0x30) or 0
            slots = [memory.read_u32(vtable + 4 * i) for i in range(24)] if vtable else []
            print(f"free camera: no matrix update found; camera 0x{camera_address:08X} vtable 0x{vtable:08X}: "
                  + " ".join(f"{w:08X}" for w in slots))
            raise RuntimeError(f"camera update not found (vtable 0x{vtable:08X}; details in the script output)")
        if self.hook is None or self.hook_at != found[0]:
            if self.hook is not None:
                self.hook.remove()
            self.hook, self.hook_at = memory.add_patch_hook(found[0], 3, expected_opcode=found[1]), found[0]
        return self.hook

    def prepare(self):
        """Make the hook now if it is not made yet (call during a loading screen). True once it is there."""
        if self.hook is not None:
            return True
        if not hasattr(memory, "add_patch_hook"):
            return True                                    # nothing to prepare
        from .worldview import look_at_camera
        camera_address = look_at_camera()
        if camera_address is None:
            return False
        try:
            return self.make_hook(camera_address, quiet=True) is not None
        except (RuntimeError, ValueError):
            return False

    def toggle(self):
        if self.on:
            self.stop()
            return "Free camera off"
        if not hasattr(memory, "add_patch_hook"):
            raise RuntimeError("This Cemu build has no patch hooks")
        from .worldview import look_at_camera
        camera_address = look_at_camera()
        view = camera()
        if camera_address is None or view is None:
            raise RuntimeError("the game camera is not loaded")
        self.make_hook(camera_address)
        eye, target = view
        self.eye = list(eye)
        dx, dy, dz = (target[i] - eye[i] for i in range(3))
        self.yaw = math.atan2(dx, dz)
        self.pitch = math.atan2(dy, math.hypot(dx, dz))
        self.camera, self.on = camera_address, True
        self.hits, self._frames_since_toggle = 0, 0
        return f"Free camera on (hook 0x{self.hook_at:08X}): left stick moves, right stick looks, ZR / ZL up / down"

    def look_at(self, point, distance=8.0, pitch=-0.35):
        """Turn the free camera on if needed and circle `point` from `distance`, as the game's camera circles Link:
        right stick turns around it, left stick up / down closer / farther, ZR / ZL aim higher / lower."""
        if not self.on:
            self.toggle()
        self.pitch, self.distance = pitch, distance
        self.orbit = tuple(point)
        self.place_on_orbit()
        return "Camera on it: right stick turns around it, left stick zooms, ZR / ZL aim up / down"

    def place_on_orbit(self):
        forward = (math.sin(self.yaw) * math.cos(self.pitch), math.sin(self.pitch),
                   math.cos(self.yaw) * math.cos(self.pitch))
        aim = (self.orbit[0], self.orbit[1] + self.lift, self.orbit[2])
        self.eye = [aim[i] - forward[i] * self.distance for i in range(3)]

    def shift(self, delta):
        """Move the eye by delta (following a moving actor)."""
        if self.on and self.eye is not None:
            self.eye = [self.eye[i] + delta[i] for i in range(3)]

    def stop(self):
        """Off: the hook stays (removing it would stutter again) but writes nothing."""
        if self.hook is not None and self.camera is not None:
            try:
                self.hook.set(self.camera, None)
            except (RuntimeError, ValueError):
                self.hook = self.hook_at = None
        self.camera, self.on, self.orbit = None, False, None

    def _values(self):
        forward = (math.sin(self.yaw) * math.cos(self.pitch), math.sin(self.pitch),
                   math.cos(self.yaw) * math.cos(self.pitch))
        target = [self.eye[i] + forward[i] for i in range(3)]
        return [(0x34 + 4 * i, self.eye[i]) for i in range(3)] + [(0x40 + 4 * i, target[i]) for i in range(3)] + \
               [(0x4C, 0.0), (0x50, 1.0), (0x54, 0.0)]

    def update(self, state, held):
        if not self.on:
            return
        from cemu import controller
        from .worldview import look_at_camera
        current = look_at_camera()
        if current is None:
            return
        fast = 5.0 if held & controller.BUTTONS["Y"] else 1.0
        rx, ry = float(state.get("right_x", 0.0)), float(state.get("right_y", 0.0))
        if abs(rx) > 0.12:
            self.yaw -= rx * 0.04
        if abs(ry) > 0.12:
            self.pitch = max(-1.5, min(1.5, self.pitch + ry * 0.03))
        lx, ly = float(state.get("left_x", 0.0)), float(state.get("left_y", 0.0))
        if self.orbit is not None:                         # circling an actor: the sticks turn and zoom around it
            if abs(ly) > 0.12:
                self.distance = max(1.0, min(200.0, self.distance - ly * self.speed * fast))
            if abs(lx) > 0.12:
                self.yaw -= lx * 0.03
            lift = (1 if held & controller.BUTTONS["ZR"] else 0) - (1 if held & controller.BUTTONS["ZL"] else 0)
            self.lift = max(-20.0, min(40.0, self.lift + lift * 0.1 * fast))
            self.place_on_orbit()
            lx = ly = 0.0
            held &= ~(controller.BUTTONS["ZR"] | controller.BUTTONS["ZL"])
        forward = (math.sin(self.yaw) * math.cos(self.pitch), math.sin(self.pitch), math.cos(self.yaw) * math.cos(self.pitch))
        right = (-math.cos(self.yaw), 0.0, math.sin(self.yaw))
        step = self.speed * fast
        if abs(lx) < 0.12:
            lx = 0.0
        if abs(ly) < 0.12:
            ly = 0.0
        up = (1 if held & controller.BUTTONS["ZR"] else 0) - (1 if held & controller.BUTTONS["ZL"] else 0)
        for axis in range(3):
            self.eye[axis] += (forward[axis] * ly + right[axis] * lx) * step
        self.eye[1] += up * step
        self._frames_since_toggle += 1
        if self.hook is not None:
            self.hook.set(current, self._values(), absolute=True)
            if self._frames_since_toggle % 30 == 0:
                try:
                    hits, _frame, _data = self.hook.read()
                    self.hits = hits or 0
                except RuntimeError:
                    self.hits = 0
        if current != self.camera:
            if self.camera is not None:
                self.hook.set(self.camera, None)   # the old camera keeps no writes
            self.camera = current
        # Fallback when the hook is not running (0 hits after two seconds): write the camera fields directly
        # every frame. The game may overwrite them later in its frame, but for a still camera this usually holds.
        if self.hook is not None and self.hits == 0 and self._frames_since_toggle > 120:
            if memory.is_valid_address(current, 0x58):
                for offset, value in self._values():
                    memory.write_f32(current + offset, float(value))
