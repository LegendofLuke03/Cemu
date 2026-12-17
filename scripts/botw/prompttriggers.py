"""Attention Display, button prompts and target radius (USA v208): the attention clients of the actors near Link, the checks the game runs before
it offers a prompt (talk, open, pick up, cook ...) or a lock-on. They are read from the game's own check objects every
frame, tested the way the game tests them, and drawn in the world view (docs/BotW/Glitches/RagdollLock.md, "Which prompts follow the
attention point").

Where they are (Ghidra):
  actor +0x3D0        attention holder: +0x8 client count, +0xC clients (0x48 each); actor +0x28C its attention point
  client (0x48)       +0x0 owner actor, +0x4 -> +0x54 the AttClient resource, +0x24 {count, matrices}: one 3x4 matrix
                      (0x30) a check, filled every frame by calcMtx (0x035DFCF8, from 0x0316FEC0), +0x2C the owner's
                      scale (actor +0x274, copied there)
  AttClient resource  +0x240 AttType (0 Action, 1 Lock ...), +0x244 action code (0x1800000 None, then Talk, Listen ...),
                      +0x33C check count, +0x340 the checks
  check               its class: the vtable at +0x48 (VTABLES). AttPos at +0x4C: node name pointer +0x58, offset +0x6C,
                      rotate +0x84 (radians, sead makeRT), YRotOnly +0x9C. Area checks: FromPlayer +0xAC.
The client's checks run in order and the first that fails stops it (0x035DFDA8, called by 0x0316FFF0 with the owner,
the player and the client's matrices). Here every check is shown.

Area checks, AttCheckArea::check 0x035D67F0:
  FromPlayer off   the shape sits on the owner (its AttPos on the owner's matrix or bone: the client's matrix) and the
                   point tested is Link's attention point (player +0x28C)
  FromPlayer on    the shape sits on Link (AttPos on Link's matrix, offset x his scale; a bone node is not followed
                   here) and the point tested is the owner's attention point
  The point is taken into the shape's frame, and the sizes are multiplied by the owner's scale (client +0x2C). Sizes
  come from the owner model's bounding box (actor +0x34C min / +0x358 max, while +0x330 has a model) unless
  ForceEditModelArea is on: sphere radius = the largest |y| / |z| extent, fan / cylinder radius = the largest |z|,
  top / bottom = max / min y, box = the box. Fixed* values are always added; Margin* only once the client is already
  the target (not drawn).
  Sphere 0x035D721C. Fan 0x035D7F1C: height, radius, and atan2(x, z) within +-Angle (skipped while locked on unless
  AngleCheckIgnoreLockOn). Cylinder fan 0x035D8D28: inside the cylinder radius, or inside the fan's radius and angle.
  Box 0x035D99BC. While Link rides, Attention +0x6BC is added to the heights and the radius can be scaled (+0x6B4 /
  +0x6B8, lock-on kinds): not modelled.
Line 0x035D65D8 -> 0x0339C0E0: a ray (a sphere cast when Radius > 0) from the owner's attention point to Link's;
  it passes when nothing is hit. Tested here against the map collision the world view decoded and the terrain
  heightfield (a guest call), so actors, doors and water in the way are not seen; AsLineOfSight picks other
  collision layers in the game (not modelled).
Angle 0x035DB464: which side of the owner Link is on (the two attention points) and his facing (his matrix Z) against
  the client matrix's Z: he must face the owner within Angle.
Screen 0x035D6778: the owner's attention point inside the camera's view (0x03190100).
State checks, from the attention manager's player object (*0x1046CE48 +0x6AC; its virtuals, called as guest calls):
  RideHorse passes when he does not ride (+0x9C), Swim when he does not swim (+0xDC), Carry when he carries something
  (+0xF4), NoCarry when he does not, FireContact when he touches no fire (+0x224); BootFirstTower: the flag
  FindDungeon_Activated; UnderWater: owner +0x478 <= 0.99. Weight, RideSpace, Grab, CharacterOn, EachOtherArea are not
  modelled (grey).
The game's own answer: the attention manager's list for the client's AttType (attention.py, +0x434 + 0x2C x kind)
holds the clients that passed this frame; a client on it is labelled PROMPT (or LOCK).
"""
import math
import struct
import time
from array import array

from cemu import memory
from .game import PLAYER_INFO

try:
    from cemu import fast                   # C++ helpers (src/scripting/ScriptFast.cpp); Python below otherwise
except ImportError:
    fast = None
FAST = fast is not None and fast.available()

MANAGER, LISTS, LIST_SIZE, LOCKED_ON = 0x1046CE48, 0x434, 0x2C, 0x80C
PLAYER_OBJECT = 0x6AC
HOLDER, POINT, MATRIX, SCALE = 0x3D0, 0x28C, 0x1F8, 0x274
MODEL, BOUNDS_MIN, BOUNDS_MAX, UNDERWATER = 0x330, 0x34C, 0x358, 0x478
CLIENT_SIZE, CLIENT_RESOURCE, CLIENT_MATRICES, CLIENT_SCALE = 0x48, 0x54, 0x24, 0x2C
ATT_TYPE, ACTION_CODE, CHECK_COUNT, CHECK_ARRAY = 0x240, 0x244, 0x33C, 0x340
CHECK_BYTES = 0x180
NO_ACTION = 0x1800000
UNDERWATER_LIMIT = 0.99                    # 0x102EE458
MOST_CLIENTS = 8                           # a holder
RANGE, LOCK_RANGE = 40.0, 25.0             # metres from Link: prompt clients / lock-on and other kinds
VTABLES = {0x102EE4B0: "Line", 0x102EE4F8: "Screen", 0x102EE5A0: "Sphere", 0x102EE600: "Fan",
           0x102EE660: "CylinderFan", 0x102EE6C0: "Box", 0x102EE720: "EachOtherArea", 0x102EE768: "Angle",
           0x102EE7B0: "Weight", 0x102EE7F8: "RideHorse", 0x102EE840: "RideSpace", 0x102EE888: "Swim",
           0x102EE8D0: "Carry", 0x102EE918: "NoCarry", 0x102EE960: "Grab", 0x102EE9A8: "BootFirstTower",
           0x102EE9F0: "FireContact", 0x102EEA38: "CharacterOn", 0x102EEA80: "UnderWater"}
AREAS = ("Sphere", "Fan", "CylinderFan", "Box")
STATE_VIRTUALS = (("riding", 0x9C), ("swimming", 0xDC), ("carrying", 0xF4), ("fire", 0x224))
STATE_CHECKS = {"RideHorse": ("riding", False), "Swim": ("swimming", False), "Carry": ("carrying", True),
                "NoCarry": ("carrying", False), "FireContact": ("fire", False)}
ATT_TYPES = ("Action", "Lock", "SwordSearch", "Attack", "Appeal", "JumpRide", "NameBalloon", "LookOnly", "Invalid")
ACTIONS = ("None", "Talk", "Listen", "Awake", "Grab", "Open", "Pick", "Catch", "CheckCatch", "CatchWeapon", "Skin",
           "Sleep", "Sit", "Lumber", "Pushpull", "Read", "Check", "Boot", "BootPStop", "Leave", "Remind", "Buy", "Ride",
           "Wakeboard", "WakeboardRide", "RideRito", "RideZora", "Cook", "KillTime", "Display", "DisplayBow",
           "DisplayShield", "PickUp", "Pray", "PullOut", "Waterfall", "CommandWait", "CommandCome", "Thrust", "Put",
           "PickToEvent", "Dummy")
PASS_COLOR, FAIL_COLOR, UNKNOWN_COLOR, PROMPT_COLOR, LOCK_AREA_COLOR = (
    0xFF69F0AE, 0xFFFF5252, 0xFF9E9E9E, 0xFFFFD54F, 0xFF4FC3F7)
TRIGGER_PARTS = (("prompts", "Button prompts", PASS_COLOR,
                  "Each nearby button prompt's areas (talk, open, pick up, cook ...; sphere, fan, cylinder fan, box) "
                  "where the game puts them: on the object, or on Link when the check is FromPlayer. Green: the point "
                  "the game tests is inside (Link's attention point, or the object's for FromPlayer areas); red: "
                  "outside"),
                 ("targets", "Target radius", LOCK_AREA_COLOR,
                  "The areas of the clients that are not button prompts: lock-on (Z-targeting), sword search, name "
                  "balloons ..., within 25 m. Bright: Link is inside; dim: outside"),
                 ("sight", "Line of sight", FAIL_COLOR,
                  "The Line checks: from the object's attention point to Link's. Green: clear; red: map collision "
                  "or terrain in the way; grey: not known yet (the collision around it is still being read)"),
                 ("others", "Facing and other checks", UNKNOWN_COLOR,
                  "Angle (the way Link must face, at the object), Screen, and the state checks (riding, swimming, "
                  "carrying ...) in each object's label"),
                 ("labels", "Labels", PROMPT_COLOR,
                  "Beside each object: its prompt, each check passed (+) / failed (-) / unknown (?), and PROMPT when "
                  "the game's own list has it this frame"),
                 ("fill", "Filled shapes", PASS_COLOR,
                  "The areas drawn filled (see-through) as well as outlined"))
CELL = 16.0                                 # metres: the map collision index for line of sight
SAMPLE = 1.0                                # metres between terrain samples along a line


TOP = 0x100000000                           # the end of the 32-bit guest address space


def valid(address, size=4):
    """A freed actor can hand back any word as a pointer: anything that runs past 4 GiB is not readable."""
    return 0 < address and address + size <= TOP and memory.is_valid_address(address, size)


def read_many(addresses, size):
    """[bytes or None] for each address; size: one int, or one per address. One C++ call when the build has it."""
    sizes = size if isinstance(size, (list, tuple)) else None
    addresses = [a if 0 < a and a + (sizes[i] if sizes else size) <= TOP else 0 for i, a in enumerate(addresses)]
    if hasattr(memory, "read_many"):
        return memory.read_many(addresses, sizes if sizes is not None else size)
    return [memory.read_bytes(a, n) if valid(a, n) else None
            for a, n in zip(addresses, sizes if sizes is not None else [size] * len(addresses))]


def u32_many(addresses):
    """[int] for each address, 0 where unreadable."""
    addresses = [a if 0 < a and a + 4 <= TOP else 0 for a in addresses]
    if hasattr(memory, "read_u32_many"):
        return memory.read_u32_many(addresses)
    return [u32(a) for a in addresses]


OWNER_SPAN = UNDERWATER + 4 - MATRIX        # one read covers every owner field the checks use


def owner_fields(blob):
    """The owner's matrix, attention point, scale, model box and underwater value from one OWNER_SPAN read."""
    def at(offset, count):
        return struct.unpack_from(f">{count}f", blob, offset - MATRIX)
    low, high = at(BOUNDS_MIN, 3), at(BOUNDS_MAX, 3)
    model = struct.unpack_from(">I", blob, MODEL - MATRIX)[0]
    return dict(matrix=at(MATRIX, 12), point=at(POINT, 3), scale=at(SCALE, 1)[0], underwater=at(UNDERWATER, 1),
                box=(low, high) if model and finite(low) and finite(high) else None)


def u32(address):
    return memory.read_u32(address) if valid(address) else 0


def floats(address, count):
    return struct.unpack(f">{count}f", memory.read_bytes(address, 4 * count)) if valid(address, 4 * count) else None


def finite(values, limit=1e6):
    return values is not None and all(math.isfinite(v) and abs(v) < limit for v in values)


def cstring(address, limit=32):
    if not valid(address, 1):
        return ""
    raw = memory.read_bytes(address, limit) if valid(address, limit) else memory.read_bytes(address, 1)
    return raw.split(b"\0", 1)[0].decode("ascii", "replace")


# ------------------------------------------------------------------ 3x4 matrices (sead rows, translation last)
def apply(m, p):
    return (m[0] * p[0] + m[1] * p[1] + m[2] * p[2] + m[3], m[4] * p[0] + m[5] * p[1] + m[6] * p[2] + m[7],
            m[8] * p[0] + m[9] * p[1] + m[10] * p[2] + m[11])


def to_local(m, p):
    """p in the frame of m (rotation assumed orthonormal, as the game assumes)."""
    dx, dy, dz = p[0] - m[3], p[1] - m[7], p[2] - m[11]
    return (m[0] * dx + m[4] * dy + m[8] * dz, m[1] * dx + m[5] * dy + m[9] * dz, m[2] * dx + m[6] * dy + m[10] * dz)


def multiply(a, b):
    out = []
    for r in range(3):
        row = a[4 * r:4 * r + 4]
        for c in range(4):
            value = row[0] * b[c] + row[1] * b[4 + c] + row[2] * b[8 + c]
            out.append(value + row[3] if c == 3 else value)
    return tuple(out)


def make_rt(rotate, translate):
    """sead Matrix34::makeRT (0x02000AFC): X, then Y, then Z rotation (radians), and a translation."""
    sx, sy, sz = (math.sin(v) for v in rotate)
    cx, cy, cz = (math.cos(v) for v in rotate)
    return (cy * cz, sx * sy * cz - cx * sz, cx * cz * sy + sx * sz, translate[0],
            cy * sz, sx * sy * sz + cx * cz, cx * sz * sy - sx * cz, translate[1],
            -sy, sx * cy, cx * cy, translate[2])


def yaw_only(m):
    """Only the turn about Y of m (YRotOnly), from its Z axis (its X axis when Z points up or down)."""
    zx, zz = m[2], m[10]
    if math.hypot(zx, zz) < 1e-4:
        yaw = math.atan2(-m[8], m[0])
    else:
        yaw = math.atan2(zx, zz)
    c, s = math.cos(yaw), math.sin(yaw)
    return (c, 0.0, s, m[3], 0.0, 1.0, 0.0, m[7], -s, 0.0, c, m[11])


def place(base, check, scale):
    """The matrix of an AttPos on `base` (AttPos::calc, 0x035E1464 / 0x035E15C0): YRotOnly, then the offset (times
    the actor's scale) and rotation."""
    if check.get("y_rot_only"):
        base = yaw_only(base)
    offset = tuple(v * scale for v in check["offset"])
    return multiply(base, make_rt(check["rotate"], offset))


# ------------------------------------------------------------------ the game's objects
def read_check(address):
    """A check's class and the parameters it is tested with, read from the check object."""
    vtable = u32(address + 0x48)
    kind = VTABLES.get(vtable, f"0x{vtable:08X}")
    check = dict(address=address, kind=kind)
    if not valid(address, CHECK_BYTES):
        return check
    raw = memory.read_bytes(address, CHECK_BYTES)
    f = lambda at: struct.unpack_from(">f", raw, at)[0]             # noqa: E731
    v = lambda at: struct.unpack_from(">3f", raw, at)                # noqa: E731
    b = lambda at: raw[at] != 0                                       # noqa: E731
    if kind in AREAS or kind == "Angle":
        check.update(node=cstring(struct.unpack_from(">I", raw, 0x58)[0]), offset=v(0x6C), rotate=v(0x84),
                     y_rot_only=b(0x9C))
    if kind in AREAS:
        check["from_player"] = b(0xAC)
    if kind == "Sphere":
        check.update(force=b(0xBC), radius=f(0xCC), fixed_radius=f(0xDC))
    elif kind == "Fan":
        check.update(ignore_lock=b(0xBC), force=b(0xCC), radius=f(0xDC), angle=f(0xEC), top=f(0xFC),
                     bottom=f(0x10C), fixed_radius=f(0x15C), fixed_top=f(0x16C), fixed_bottom=f(0x17C))
    elif kind == "CylinderFan":
        check.update(ignore_lock=b(0xBC), force=b(0xCC), radius=f(0xDC), top=f(0xEC), bottom=f(0xFC),
                     angle=f(0x10C), fixed_cylinder=f(0x11C), fixed_fan=f(0x12C), fixed_top=f(0x13C),
                     fixed_bottom=f(0x14C))
    elif kind == "Box":
        check.update(force=b(0xBC), min=v(0xCC), max=v(0xE4), fixed_min=v(0xFC), fixed_max=v(0x114))
    elif kind == "Line":
        check.update(radius=f(0x58), as_sight=b(0x68))
    elif kind == "Angle":
        check["angle"] = f(0xAC)
    return check


def read_resource(resource):
    """(AttType, action code, [check]) of an AttClient resource, or None."""
    if not valid(resource + CHECK_ARRAY, 4):
        return None
    count, array = u32(resource + CHECK_COUNT), u32(resource + CHECK_ARRAY)
    if count > 16 or (count and not valid(array, 4 * count)):
        return None
    checks = [read_check(u32(array + 4 * i)) for i in range(count)]
    return u32(resource + ATT_TYPE), u32(resource + ACTION_CODE), checks


def bounds(owner):
    """(min, max) of the owner model's bounding box, or None (FUN_030E1E64)."""
    if not u32(owner + MODEL):
        return None
    low, high = floats(owner + BOUNDS_MIN, 3), floats(owner + BOUNDS_MAX, 3)
    return (low, high) if finite(low) and finite(high) else None


def action_name(code):
    index = code - NO_ACTION
    return ACTIONS[index] if 0 <= index < len(ACTIONS) else f"0x{code:X}"


def type_name(kind):
    return ATT_TYPES[kind] if 0 <= kind < len(ATT_TYPES) else str(kind)


# ------------------------------------------------------------------ area sizes and tests
def sizes(check, box):
    """The shape's sizes before the owner's scale: model box unless ForceEditModelArea (or no model)."""
    kind, model = check["kind"], box if (box is not None and not check.get("force")) else None
    if kind == "Sphere":
        if model is None:
            return dict(radius=check["radius"])
        low, high = model
        r = max(abs(high[2]), abs(low[2]), abs(high[1]), abs(low[1]))
        return dict(radius=r if r > 0 else 0.01)
    if kind in ("Fan", "CylinderFan"):
        if model is None:                    # CylinderFan's radius getter gives 0 when the owner has no model box
            radius = 0.0 if kind == "CylinderFan" and not check.get("force") else check["radius"]
            return dict(radius=radius, top=check["top"], bottom=check["bottom"])
        low, high = model
        return dict(radius=max(abs(high[2]), abs(low[2])), top=high[1], bottom=low[1])
    if kind == "Box":
        return dict(min=model[0], max=model[1]) if model is not None else dict(min=check["min"], max=check["max"])
    return {}


def limits(check, size, scale):
    """The shape as tested: radius / heights / box corners in the shape's frame, Fixed* added."""
    kind = check["kind"]
    if kind == "Sphere":
        return dict(radius=size["radius"] * scale + check["fixed_radius"])
    if kind == "Fan":
        return dict(radius=size["radius"] * scale + check["fixed_radius"], top=size["top"] * scale + check["fixed_top"],
                    bottom=size["bottom"] * scale - check["fixed_bottom"], angle=check["angle"])
    if kind == "CylinderFan":
        r = size["radius"] * scale
        return dict(cylinder=r + check["fixed_cylinder"], radius=r + check["fixed_fan"],
                    top=size["top"] * scale + check["fixed_top"], bottom=size["bottom"] * scale - check["fixed_bottom"],
                    angle=check["angle"])
    if kind == "Box":
        return dict(low=tuple(size["min"][i] * scale - check["fixed_min"][i] for i in range(3)),
                    high=tuple(size["max"][i] * scale + check["fixed_max"][i] for i in range(3)))
    return {}


def in_angle(p, angle):
    """The fan's angle test: atan2(x, z) within +-angle, and in front when the angle is under 90 degrees."""
    a = math.atan2(p[0], p[2])
    if a < -angle or a > angle:
        return False
    return angle >= math.pi / 2 or -math.pi / 2 <= a <= math.pi / 2


def inside(check, shape, p, locked=False):
    """Whether the local point p passes the area check (0x035D721C / 0x035D7F1C / 0x035D8D28 / 0x035D99BC)."""
    kind = check["kind"]
    if kind == "Sphere":
        return p[0] * p[0] + p[1] * p[1] + p[2] * p[2] <= shape["radius"] ** 2
    if kind == "Box":
        return all(shape["low"][i] <= p[i] <= shape["high"][i] for i in range(3))
    if not shape["bottom"] <= p[1] <= shape["top"]:
        return False
    flat = p[0] * p[0] + p[2] * p[2]
    if kind == "CylinderFan" and flat <= shape["cylinder"] ** 2:
        return True
    if flat > shape["radius"] ** 2:
        return False
    if locked and not check.get("ignore_lock"):
        return True
    return in_angle(p, shape["angle"])


def facing_ok(owner_point, link_point, client_matrix, link_matrix, angle):
    """AttCheckAngle::check (0x035DB464): Link on the back side of the client's Z faces along it, or on its front
    side faces against it, within `angle`."""
    def flat(x, z):
        length = math.hypot(x, z)
        return (x / length, z / length) if length > 1e-6 else None
    d = flat(link_point[0] - owner_point[0], link_point[2] - owner_point[2])
    f = flat(-client_matrix[8], client_matrix[0])
    e = flat(link_matrix[2], link_matrix[10])
    if d is None or f is None or e is None:
        return False
    side, facing, c = d[0] * f[0] + d[1] * f[1], f[0] * e[0] + f[1] * e[1], math.cos(angle)
    return facing >= c if side <= 0.0 else facing <= -c


# ------------------------------------------------------------------ line of sight
class Sight:
    """Segments against the decoded map collision (LiveStatic.done; triangles indexed in CELL-metre squares, a few
    milliseconds of indexing a frame) and the terrain heightfield (one guest call of collideSpheres for every
    segment's samples)."""

    def __init__(self):
        self.index = {}                     # (body key, kind) -> (triangle values, {cell: [start]})
        self.building = None                # (body key, kind, values, next start, cells)
        self.terrain = {}                   # segment key -> True (under terrain) / False
        self.call, self.blocks, self.shape, self.shape_at = None, None, 0, None
        self.problem = ""
        self.fast = fast.tris_new(CELL) if FAST else None     # the C++ index (cells and tests in C++)
        self.ids, self.next_id = {}, 0                         # (body key, kind) -> its id in the C++ index

    def step(self, done, budget=0.004):
        """Index more of the decoded collision (call once a frame)."""
        if done is None:
            return
        wanted = {(key, kind): values for key, kinds in done.items() for kind, (values, _m) in kinds.items()}
        for gone in [key for key in self.index if key not in wanted or len(wanted[key]) != len(self.index[key][0])]:
            del self.index[gone]
            if self.fast is not None:
                fast.tris_drop(self.fast, self.ids.pop(gone))
        if self.building is not None and self.building[0] not in wanted:
            self.building = None
        stop = time.perf_counter() + budget
        if self.fast is not None:
            for key, values in wanted.items():
                if key in self.index:
                    continue
                if time.perf_counter() >= stop:
                    self.building = [key, values, 0, None]          # more to add next frame
                    return
                self.next_id += 1
                self.ids[key] = self.next_id
                buffer = values if isinstance(values, array) and values.typecode == "f" else array("f", values)
                fast.tris_set(self.fast, self.ids[key], buffer)
                self.index[key] = (values, None)
            self.building = None
            return
        while time.perf_counter() < stop:
            if self.building is None:
                todo = next((key for key in wanted if key not in self.index), None)
                if todo is None:
                    return
                self.building = [todo, wanted[todo], 0, {}]
            key, values, at, cells = self.building
            end = min(len(values) - len(values) % 9, at + 9 * 400)
            for start in range(at, end, 9):
                x0, z0 = values[start], values[start + 2]
                x1, z1 = values[start + 3], values[start + 5]
                x2, z2 = values[start + 6], values[start + 8]
                for cx in range(int(math.floor(min(x0, x1, x2) / CELL)), int(math.floor(max(x0, x1, x2) / CELL)) + 1):
                    for cz in range(int(math.floor(min(z0, z1, z2) / CELL)),
                                    int(math.floor(max(z0, z1, z2) / CELL)) + 1):
                        cells.setdefault((cx, cz), []).append(start)
            self.building[2] = end
            if end >= len(values) - len(values) % 9:
                self.index[key] = (values, cells)
                self.building = None

    @property
    def complete(self):
        return self.building is None

    def blocked_many(self, segments):
        """[blocked_static(a, b)] for [(a, b)]: one C++ call for all of them when the build has it."""
        if self.fast is not None:
            return fast.tris_hits(self.fast, [(*a, *b) for a, b in segments]) if segments else []
        return [self.blocked_static(a, b) for a, b in segments]

    def blocked_static(self, a, b):
        """True when a triangle of the indexed collision crosses the segment a-b, else False."""
        if self.fast is not None:
            return fast.tris_hits(self.fast, [(*a, *b)])[0]
        dx, dy, dz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        length = math.hypot(dx, dz)
        steps = max(1, int(length / (CELL * 0.5)) + 1)
        cells = {(int(math.floor((a[0] + dx * i / steps) / CELL)), int(math.floor((a[2] + dz * i / steps) / CELL)))
                 for i in range(steps + 1)}
        for values, index in self.index.values():
            seen = set()
            for cell in cells:
                for start in index.get(cell, ()):
                    if start in seen:
                        continue
                    seen.add(start)
                    if segment_hits(a, (dx, dy, dz), values, start):
                        return True
        return False

    def samples(self, a, b):
        length = math.dist(a, b)
        count = max(1, min(64, int(length / SAMPLE)))
        return [tuple(a[i] + (b[i] - a[i]) * (k + 0.5) / count for i in range(3)) for k in range(count)]

    def terrain_step(self, segments, frame):
        """Read the last call's heights, then ask for the heights under every segment's samples. segments: {key:
        (a, b)}. Results in self.terrain (kept until the next answer)."""
        from . import livecollision as lc
        if not (hasattr(memory, "call") and hasattr(memory, "scratch")):
            self.problem = "no guest calls in this Cemu build: terrain not tested"
            return
        if self.call is not None:
            call, plan, count = self.call
            if not call.done:
                return
            self.call = None
            try:
                call.result()
                values = struct.unpack(f">{4 * count}f", memory.read_bytes(self.blocks[2], 16 * count))
                found = {}
                for k, (key, y) in enumerate(plan):
                    height = lc.sphere_result(values, k)
                    if math.isfinite(height) and y < height - 0.05:
                        found[key] = True
                    else:
                        found.setdefault(key, False)
                self.terrain = found
            except RuntimeError as error:
                self.problem = f"terrain test failed: {error}"
        if self.shape_at is None or frame - self.shape_at >= 120:
            self.shape, self.shape_at = lc.terrain_shape(), frame
        if not self.shape or not segments:
            if not self.shape:
                self.terrain = {}
            return
        plan, points = [], []
        for key, (a, b) in segments.items():
            for point in self.samples(a, b):
                if len(points) >= 256:
                    break
                plan.append((key, point[1]))
                points.append(point)
        if self.blocks is None:
            self.blocks = (memory.scratch(16), (memory.scratch(16 * 256 + 16) + 15) & ~15,
                           (memory.scratch(16 * 256 + 16) + 15) & ~15)
        header, at, _out = self.blocks
        ox, oz = floats(self.shape + 0x88, 1)[0], floats(self.shape + 0x90, 1)[0]
        values = []
        for x, _y, z in points:
            values += (x - ox, 0.0, z - oz, 0.0)
        memory.write_bytes(at, struct.pack(f">{len(values)}f", *values))
        memory.write_bytes(header, struct.pack(">II", at, len(points)))
        try:
            call = memory.call(lc.COLLIDE_SPHERES[0], (self.shape, header, self.blocks[2]),
                               expected_opcode=lc.COLLIDE_SPHERES[1])
        except RuntimeError as error:
            self.problem = f"terrain test: {error}"
            return
        self.call = (call, plan, len(points))


def segment_hits(a, d, values, start):
    """Moller-Trumbore: whether the triangle at values[start:start + 9] crosses a + t d for 0 < t < 1."""
    v0x, v0y, v0z = values[start], values[start + 1], values[start + 2]
    e1x, e1y, e1z = values[start + 3] - v0x, values[start + 4] - v0y, values[start + 5] - v0z
    e2x, e2y, e2z = values[start + 6] - v0x, values[start + 7] - v0y, values[start + 8] - v0z
    px, py, pz = d[1] * e2z - d[2] * e2y, d[2] * e2x - d[0] * e2z, d[0] * e2y - d[1] * e2x
    det = e1x * px + e1y * py + e1z * pz
    if -1e-9 < det < 1e-9:
        return False
    inv = 1.0 / det
    sx, sy, sz = a[0] - v0x, a[1] - v0y, a[2] - v0z
    u = (sx * px + sy * py + sz * pz) * inv
    if u < 0.0 or u > 1.0:
        return False
    qx, qy, qz = sy * e1z - sz * e1y, sz * e1x - sx * e1z, sx * e1y - sy * e1x
    v = (d[0] * qx + d[1] * qy + d[2] * qz) * inv
    if v < 0.0 or u + v > 1.0:
        return False
    t = (e2x * qx + e2y * qy + e2z * qz) * inv
    return 0.002 < t < 0.998


# ------------------------------------------------------------------ the triggers
class PromptTriggers:
    """update() once a frame with the live actors near Link, then lines() for the world view."""

    def __init__(self):
        self.clients = []                   # this frame's clients: dicts (see evaluate)
        self.resources = {}                 # resource -> (frame read, (type, action, checks))
        self.sight = Sight()
        self.state = {}                     # riding / swimming / carrying / fire -> bool (guest calls)
        self.state_calls = None
        self.sight_results = {}             # segment key -> (a, b, static result)
        self.frame = 0
        self.problem = ""
        self.lap = None                     # WorldView.lap: stage timings (perf.json)

    # ---------------------------------------------------------------- reading
    def link(self):
        info = u32(PLAYER_INFO)
        link = u32(info + 0x30) if info else 0
        return link if valid(link, 0x2000) else 0

    def resource(self, address):
        cached = self.resources.get(address)
        if cached is None or not 0 <= self.frame - cached[0] < 60:
            cached = self.resources[address] = (self.frame, read_resource(address))
        return cached[1]

    def lists(self, manager):
        """{kind: set(client addresses)} of the manager's lists (the clients that passed this frame)."""
        found = {}
        for kind in range(len(ATT_TYPES)):
            at = manager + LISTS + LIST_SIZE * kind
            count, array = u32(at), u32(at + 8)
            if count and count < 256 and valid(array, 4 * count):
                found[kind] = set(struct.unpack(f">{count}I", memory.read_bytes(array, 4 * count)))
        return found

    def step_state(self):
        """Ask the attention manager's player object what Link is doing (its virtuals), every 6 frames; the answers
        arrive a frame later."""
        if self.state_calls is not None:
            if not all(call.done for _key, call in self.state_calls):
                return
            state = {}
            for key, call in self.state_calls:
                try:
                    state[key] = bool(call.result()[0] & 0xFF)
                except RuntimeError:
                    pass
            self.state, self.state_calls = state, None
        if self.frame % 6 or not hasattr(memory, "call"):
            return
        manager = u32(MANAGER)
        player = u32(manager + PLAYER_OBJECT) if manager else 0
        vtable = u32(player) if player else 0
        if not vtable:
            self.state = {}
            return
        calls = []
        for key, offset in STATE_VIRTUALS:
            function = u32(vtable + offset)
            if not valid(function, 4) or function < 0x02000000 or function >= 0x10000000:
                continue
            try:
                calls.append((key, memory.call(function, (player,), expected_opcode=memory.read_u32(function))))
            except RuntimeError:
                break
        self.state_calls = calls or None

    def update(self, items, frame, on_screen=None, done=None, sight=True, prompts=True, targets=True):
        """items: [(actor address, name)] near Link; on_screen(point) -> bool or None; done: LiveStatic.done (the
        decoded map collision) or None; prompts / targets: which clients to read (button prompts, the others)."""
        self.frame, self.problem = frame, ""
        start = time.perf_counter()
        link = self.link()
        if not link:
            self.clients, self.problem = [], "Link is not loaded"
            return self.clients
        link_point = floats(link + POINT, 3)
        link_matrix = floats(link + MATRIX, 12)
        link_scale = (floats(link + SCALE, 1) or (1.0,))[0]
        if not finite(link_point) or not finite(link_matrix):
            self.clients, self.problem = [], "Link's attention point is not readable"
            return self.clients
        link_position = (link_matrix[3], link_matrix[7], link_matrix[11])
        manager = u32(MANAGER)
        manager = manager if valid(manager, 0x810) else 0
        passed = self.lists(manager) if manager else {}
        locked = bool(manager and memory.read_u8(manager + LOCKED_ON))
        self.step_state()
        context = dict(link=link, link_point=link_point, link_matrix=link_matrix, link_scale=link_scale,
                       locked=locked, on_screen=on_screen, passed=passed)
        # Every read is batched (a handful of calls for all actors), and an unloaded actor reads as None, not junk.
        actors = [(address, name) for address, name in items if address != link]
        holders = u32_many([address + HOLDER for address, _name in actors])
        heads = read_many([holder + 8 if holder else 0 for holder in holders], 8)
        entries = []
        for (address, name), head in zip(actors, heads):
            if head is not None:
                count, array = struct.unpack(">2I", head)
                if 0 < count <= MOST_CLIENTS and array:
                    entries.extend((array + CLIENT_SIZE * index, address, name) for index in range(count))
        raws = read_many([entry for entry, _owner, _name in entries], CLIENT_SIZE)
        entries = [(*entry, raw) for entry, raw in zip(entries, raws)
                   if raw is not None and struct.unpack_from(">I", raw)[0] == entry[1]]
        settings = [struct.unpack_from(">I", raw, 4)[0] for *_entry, raw in entries]
        resources = u32_many([setting + CLIENT_RESOURCE if setting else 0 for setting in settings])
        owners = list(dict.fromkeys(owner for _entry, owner, _name, _raw in entries))
        infos = {owner: owner_fields(blob) for owner, blob in zip(owners, read_many([o + MATRIX for o in owners],
                                                                                   OWNER_SPAN)) if blob is not None}
        chosen = []
        for (entry, owner, name, raw), resource in zip(entries, resources):
            read = self.resource(resource) if resource else None
            info = infos.get(owner)
            if read is None or info is None or not finite(info["point"]) or not finite(info["matrix"]):
                continue
            if not (prompts if read[0] == 0 else targets):
                continue
            far = math.dist(info["point"], link_position)
            if far > (RANGE if read[0] == 0 else LOCK_RANGE):
                continue
            count, matrices = struct.unpack_from(">2I", raw, CLIENT_MATRICES)
            stored = min(count, len(read[2]), 32) if matrices else 0
            chosen.append((entry, owner, name, raw, read, info, far, matrices, stored))
        blobs = read_many([c[7] if c[8] else 0 for c in chosen], [0x30 * max(c[8], 1) for c in chosen])
        clients = []
        for (entry, owner, name, raw, read, info, far, _m, stored), blob in zip(chosen, blobs):
            matrices = [struct.unpack_from(">12f", blob, 0x30 * i) for i in range(stored)] if blob else []
            scale = struct.unpack_from(">f", raw, CLIENT_SCALE)[0]
            client = self.evaluate(entry, owner, name, context, read, info, far, matrices, scale)
            if client is not None:
                clients.append(client)
        self.clients = clients
        start = self.lap("prompts: read actors", start) if self.lap else start
        if sight:
            self.update_sight(done)
        return clients

    def evaluate(self, entry, owner, name, context, read, info, far, matrices, scale):
        """One client: its checks with their shapes and results. read: (AttType, action, checks) of its resource;
        info: owner_fields; matrices: the client's stored check matrices."""
        att_type, action, checks = read
        owner_point, owner_matrix, owner_scale, box = info["point"], info["matrix"], info["scale"], info["box"]
        if not math.isfinite(scale):
            scale = 1.0
        results = []
        for index, check in enumerate(checks):
            kind = check["kind"]
            result = dict(kind=kind, ok=None)
            if kind in AREAS:
                if check["from_player"]:
                    matrix = place(context["link_matrix"], check, context["link_scale"])
                    point = owner_point
                else:
                    stored = matrices[index] if index < len(matrices) else None
                    matrix = stored if finite(stored) else place(owner_matrix, check, owner_scale)
                    point = context["link_point"]
                shape = limits(check, sizes(check, box), scale)
                local = to_local(matrix, point)
                result.update(ok=inside(check, shape, local, context["locked"]), matrix=matrix, shape=shape,
                              point=point, from_player=check["from_player"], node=check.get("node", ""))
            elif kind == "Line":
                result.update(a=owner_point, b=context["link_point"], radius=check["radius"],
                              key=(entry, index))
                known = self.sight_results.get((entry, index))
                if known is not None and math.dist(known[0], owner_point) < 0.3 \
                        and math.dist(known[1], context["link_point"]) < 0.3:
                    static, terrain = known[2], self.sight.terrain.get((entry, index))
                    result["ok"] = False if (static or terrain) else (None if static is None else True)
            elif kind == "Angle":
                stored = matrices[index] if index < len(matrices) else None
                matrix = stored if finite(stored) else place(owner_matrix, check, owner_scale)
                result.update(ok=facing_ok(owner_point, context["link_point"], matrix, context["link_matrix"],
                                           check["angle"]), matrix=matrix, angle=check["angle"])
            elif kind == "Screen":
                on_screen = context["on_screen"]
                result["ok"] = None if on_screen is None else bool(on_screen(owner_point))
            elif kind in STATE_CHECKS:
                key, wanted = STATE_CHECKS[kind]
                if key in self.state:
                    result["ok"] = self.state[key] == wanted
            elif kind == "UnderWater":
                value = info["underwater"]
                result["ok"] = None if not finite(value) else value[0] <= UNDERWATER_LIMIT
            elif kind == "BootFirstTower":
                result["ok"] = boot_first_tower()
            results.append(result)
        known = [r["ok"] for r in results]
        verdict = False if False in known else (None if None in known else True)
        game = entry in context["passed"].get(att_type, ())
        return dict(entry=entry, owner=owner, name=name or "?", type=att_type, action=action_name(action),
                    owner_point=owner_point, checks=results, ok=verdict, game=game, distance=far)

    def update_sight(self, done):
        """The static part of each Line check (every 4 frames, or when its ends moved) and the terrain part (one
        guest call for all of them)."""
        sight = self.sight
        start = time.perf_counter()
        sight.step(done)
        start = self.lap("prompts: sight index", start) if self.lap else start
        segments = {}
        for client in self.clients:
            for check in client["checks"]:
                if check["kind"] == "Line":
                    segments[check["key"]] = (check["a"], check["b"])
        todo = []
        for key, (a, b) in segments.items():
            known = self.sight_results.get(key)
            moved = known is None or math.dist(known[0], a) >= 0.3 or math.dist(known[1], b) >= 0.3
            if moved or (self.frame % 4 == 0 and known[2] is None):
                todo.append(key)
        answers = sight.blocked_many([segments[key] for key in todo]) if sight.index else [None] * len(todo)
        for key, static in zip(todo, answers):
            if static is False and not sight.complete:
                static = None
            self.sight_results[key] = (*segments[key], static)
        for key in [key for key in self.sight_results if key not in segments]:
            del self.sight_results[key]
        start = self.lap("prompts: sight tests", start) if self.lap else start
        if self.frame % 4 == 0:
            sight.terrain_step(segments, self.frame)
        if self.lap:
            self.lap("prompts: terrain call", start)

    # ---------------------------------------------------------------- drawing
    def lines(self, out, colors, labels=None, parts=None, fill=None):
        """Outlines into out / colors (and, with fill = (triangles, colours) and the fill part on, see-through
        triangles)."""
        parts = parts or {}
        fill = fill if parts.get("fill", False) else None
        shown = [c for c in self.clients if parts.get("prompts" if c["type"] == 0 else "targets", True)]
        geometry = iter(area_geometry([check for c in shown for check in c["checks"] if check["kind"] in AREAS],
                                      fill is not None))
        for client in shown:
            prompt = client["type"] == 0
            for check in client["checks"]:
                color = color_of(check["ok"])
                kind = check["kind"]
                if kind in AREAS:
                    tint = color if prompt else (LOCK_AREA_COLOR if check["ok"] else dim(LOCK_AREA_COLOR))
                    segments, triangles_ = next(geometry)
                    out.extend(segments)
                    colors.extend([tint] * (len(segments) // 6))
                    if fill is not None:
                        fill[0].extend(triangles_)
                        fill[1].extend([(tint & 0xFFFFFF) | FILL_ALPHA] * (len(triangles_) // 9))
                    if check["from_player"]:                   # the point tested: the object's attention point
                        colors.extend([tint] * cross(check["point"], 0.12, out))
                elif kind == "Line" and parts.get("sight", True):
                    out.extend((*check["a"], *check["b"]))
                    colors.append(color)
                elif kind == "Angle" and parts.get("others", True):
                    colors.extend([color] * angle_lines(check, client, out))
            if labels is not None and parts.get("labels", True):
                marks = " ".join(f"{c['kind']}{mark(c['ok'])}" for c in client["checks"])
                said = (" PROMPT" if prompt else f" {type_name(client['type']).upper()}") if client["game"] else ""
                text = f"{client['name']}: {client['action'] if prompt else type_name(client['type'])}{said}  {marks}"
                tint = PROMPT_COLOR if client["game"] else color_of(client["ok"])
                x, y, z = client["owner_point"]
                labels.append(((x, y + 0.25, z), tint, text))

    def rows(self):
        """[(name, value, colour)]: the prompts near Link and which the game offers now."""
        prompts = [c for c in self.clients if c["type"] == 0]
        if not prompts:
            return [("Prompt triggers", self.problem or "none near", UNKNOWN_COLOR)]
        offered = [c for c in prompts if c["game"]]
        rows = [("Prompt triggers", f"{len(prompts)} near, {len(offered)} offered now",
                 PROMPT_COLOR if offered else UNKNOWN_COLOR)]
        for client in sorted(prompts, key=lambda c: c["distance"])[:6]:
            failed = [c["kind"] for c in client["checks"] if c["ok"] is False]
            rows.append((f"  {client['name']}", f"{client['action']}: " + (
                "PROMPT" if client["game"] else ("fails " + ", ".join(failed)) if failed else "passes"),
                PROMPT_COLOR if client["game"] else color_of(client["ok"])))
        return rows


def boot_first_tower():
    """AttCheckBootFirstTower (0x035DBCA0): the flag FindDungeon_Activated (true when it is not found)."""
    try:
        from . import game
        found = game.flag_address("FindDungeon_Activated", "bool")
    except Exception:                                   # noqa: BLE001 - no flags yet (loading)
        return None
    if not found:
        return True
    return memory.read_u8(found[0]) != 0 if valid(found[0], 1) else None


def color_of(ok):
    return PASS_COLOR if ok else FAIL_COLOR if ok is False else UNKNOWN_COLOR


def mark(ok):
    return "+" if ok else "-" if ok is False else "?"


def dim(color):
    return (color & 0x00FFFFFF) | 0x80000000


def cross(at, size, out):
    for axis in ((size, 0.0, 0.0), (0.0, size, 0.0), (0.0, 0.0, size)):
        out.extend((at[0] - axis[0], at[1] - axis[1], at[2] - axis[2], at[0] + axis[0], at[1] + axis[1],
                    at[2] + axis[2]))
    return 3


def polyline(m, points, out):
    count = 0
    for a, b in zip(points, points[1:]):
        out.extend((*apply(m, a), *apply(m, b)))
        count += 1
    return count


def arc(radius, y, angle, segments=16):
    """Points of a horizontal arc (local frame, around +Z) from -angle to +angle."""
    span = min(angle, math.pi)
    steps = max(2, int(segments * span / math.pi) + 1)
    return [(radius * math.sin(-span + 2 * span * k / steps), y, radius * math.cos(-span + 2 * span * k / steps))
            for k in range(steps + 1)]


def shape_lines(check, out):
    """Lines of an area check's shape in the world; returns the count."""
    m, shape, kind = check["matrix"], check["shape"], check["kind"]
    count = 0
    if kind == "Sphere":
        r = shape["radius"]
        for axis in range(3):
            ring = []
            for k in range(25):
                a = 2 * math.pi * k / 24
                c, s = r * math.cos(a), r * math.sin(a)
                ring.append((c, s, 0.0) if axis == 0 else (c, 0.0, s) if axis == 1 else (0.0, c, s))
            count += polyline(m, ring, out)
        return count
    if kind == "Box":
        lo, hi = shape["low"], shape["high"]
        corners = [(x, y, z) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
        for a, b in ((0, 1), (2, 3), (4, 5), (6, 7), (0, 2), (1, 3), (4, 6), (5, 7), (0, 4), (1, 5), (2, 6), (3, 7)):
            out.extend((*apply(m, corners[a]), *apply(m, corners[b])))
        return 12
    top, bottom = shape["top"], shape["bottom"]
    if kind == "CylinderFan" and shape["cylinder"] > 0.0:
        for y in (bottom, top):
            count += polyline(m, arc(shape["cylinder"], y, math.pi, 12), out)
        for k in range(4):
            a = math.pi * k / 2
            x, z = shape["cylinder"] * math.sin(a), shape["cylinder"] * math.cos(a)
            count += polyline(m, [(x, bottom, z), (x, top, z)], out)
    r, angle = shape["radius"], shape["angle"]
    for y in (bottom, top):
        points = arc(r, y, angle)
        count += polyline(m, points, out)
        if angle < math.pi:                              # the fan's straight sides
            count += polyline(m, [points[-1], (0.0, y, 0.0), points[0]], out)
    for a in ((-min(angle, math.pi), min(angle, math.pi)) if angle < math.pi else (0.0, math.pi / 2, math.pi,
                                                                                    -math.pi / 2)):
        x, z = r * math.sin(a), r * math.cos(a)
        count += polyline(m, [(x, bottom, z), (x, top, z)], out)
    count += polyline(m, [(0.0, bottom, 0.0), (0.0, top, 0.0)], out)
    return count


SHAPE_KINDS = {"Sphere": 0, "Box": 1, "Fan": 2, "CylinderFan": 3}    # ScriptFast::ShapeKind


def shape_sizes(check):
    shape = check["shape"]
    kind = check["kind"]
    if kind == "Sphere":
        return (shape["radius"],)
    if kind == "Box":
        return (*shape["low"], *shape["high"])
    sizes = (shape["radius"], shape["angle"], shape["bottom"], shape["top"])
    return sizes + (shape["cylinder"],) if kind == "CylinderFan" else sizes


def area_geometry(checks, fill=False):
    """[(line floats, triangle floats)] for each area check, in the world: one C++ call for all of them when the
    build has it (src/scripting/ScriptFast.cpp, the same shapes as shape_lines / shape_triangles below)."""
    if FAST and checks:
        line_bytes, line_counts, triangle_bytes, triangle_counts = fast.shape_geometry(
            [(SHAPE_KINDS[c["kind"]], c["matrix"], shape_sizes(c)) for c in checks], fill)
        segments, triangles_ = array("f"), array("f")
        segments.frombytes(line_bytes or b"")          # older builds: None when there is nothing (not filled)
        triangles_.frombytes(triangle_bytes or b"")
        found, at, tat = [], 0, 0
        for lines_, tris in zip(line_counts, triangle_counts):
            found.append((segments[at:at + 6 * lines_], triangles_[tat:tat + 9 * tris]))
            at, tat = at + 6 * lines_, tat + 9 * tris
        return found
    found = []
    for check in checks:
        segments, triangles_ = [], []
        shape_lines(check, segments)
        if fill:
            shape_triangles(check, triangles_)
        found.append((segments, triangles_))
    return found


FILL_ALPHA = 0x50000000                     # see-through fills


def triangles(m, points, out):
    """Triangles (local points, three a triangle) into out in the world; returns the count."""
    for p in points:
        out.extend(apply(m, p))
    return len(points) // 3


def band(ring_a, ring_b):
    """The quads between two point rings of the same length, as triangles."""
    found = []
    for k in range(len(ring_a) - 1):
        a, b, c, d = ring_a[k], ring_a[k + 1], ring_b[k], ring_b[k + 1]
        found += (a, b, d, a, d, c)
    return found


def shape_triangles(check, out):
    """The filled version of shape_lines: triangles of the area's surface; returns the count."""
    m, shape, kind = check["matrix"], check["shape"], check["kind"]
    if kind == "Sphere":
        r, rings = shape["radius"], []
        for i in range(9):                                    # latitude rings, pole to pole
            t = math.pi * i / 8
            y, rr = r * math.cos(t), r * math.sin(t)
            rings.append([(rr * math.sin(2 * math.pi * k / 16), y, rr * math.cos(2 * math.pi * k / 16))
                          for k in range(17)])
        return triangles(m, [p for a, b in zip(rings, rings[1:]) for p in band(a, b)], out)
    if kind == "Box":
        lo, hi = shape["low"], shape["high"]
        c = [(x, y, z) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
        faces = ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3))
        return triangles(m, [c[i] for a, b, cc, d in faces for i in (a, b, cc, a, cc, d)], out)
    top, bottom, found = shape["top"], shape["bottom"], []
    if kind == "CylinderFan" and shape["cylinder"] > 0.0:
        low, high = arc(shape["cylinder"], bottom, math.pi, 12), arc(shape["cylinder"], top, math.pi, 12)
        found += band(low, high)
        for ring in (low, high):
            found += [p for a, b in zip(ring, ring[1:]) for p in ((0.0, ring[0][1], 0.0), a, b)]
    r, angle = shape["radius"], shape["angle"]
    low, high = arc(r, bottom, angle), arc(r, top, angle)
    found += band(low, high)
    for ring in (low, high):                                  # the fan's top and bottom
        found += [p for a, b in zip(ring, ring[1:]) for p in ((0.0, ring[0][1], 0.0), a, b)]
    if angle < math.pi:                                       # its straight sides
        for edge in (0, -1):
            a, b = low[edge], high[edge]
            found += ((0.0, bottom, 0.0), a, b, (0.0, bottom, 0.0), b, (0.0, top, 0.0))
    return triangles(m, found, out)


def angle_lines(check, client, out):
    """The ways Link may face to pass an Angle check, drawn at the owner's attention point: the client's Z axis
    and the cone of +-Angle around it, on both sides."""
    m, angle, at = check["matrix"], check["angle"], client["owner_point"]
    fx, fz = -m[8], m[0]
    length = math.hypot(fx, fz)
    if length < 1e-6:
        return 0
    fx, fz = fx / length, fz / length
    count = 0
    for sign in (1.0, -1.0):
        for turn in (-angle, 0.0, angle):
            c, s = math.cos(turn), math.sin(turn)
            dx, dz = sign * (fx * c + fz * s), sign * (fz * c - fx * s)
            out.extend((*at, at[0] + dx * 1.2, at[1], at[2] + dz * 1.2))
            count += 1
    return count
