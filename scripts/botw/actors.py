"""Live actors of BotW (USA v208): the game's process lists, each actor's position, its Havok rigid bodies and shapes,
and which decoded map objects are loaded right now.

Process lists (Ghidra, BaseProcMgr 0x1047C244; walks 0x0378EC20 / 0x03791FCC / 0x037920D8): mgr + 0x64 job count,
mgr + 0x68 -> job groups of 0xC0 bytes = 8 priorities x 2 lists of {prev, next, count}; a node is {prev, next, proc}
and the list ends at its own head. A process appears in several jobs; the walk keeps each once. The process vtable
is at +0xE8 (docs/BotW/MenuTool/botw-port.md).

Checked on the running game (scripts/probes/botw_probe.py): 613 processes / 508 actors in F-2; names are the FixedSafeString
at +4 (text at +0x10); Link's matrix +0x1F8; map object hash +0x408 (479 actors matched); Link 4 bodies (capsule),
ferns and bushes spheres, Item_Plant_J boxes. The game's heaps are at 0x6A000000 - 0x72000000.

Found at run time from Link (PlayerInfo + 0x30), because static analysis has not named them yet:
- the actor matrix: the 3x4 row-major matrix in the actor whose translation is PlayerInfo's cached position (+0x1F8
  on the running game; a copy at +0x1568);
- per actor class (vtable), the paths to its hkpRigidBody objects: pointers (up to three levels) whose target has
  the hkpRigidBody signature collidable.motion (+0x18) == body + 0xF0 (its motion state) with a shape at +0x10. Body transform: rotation
  columns +0xF0 / +0x100 / +0x110, translation +0x120 (hkpMotion at 0xE0, motion state at +0x10; the packfile layout
  in tools/botw-havok-research);
- the map object hash: the offset (direct, or one pointer deep) that holds the HashId of the decoded placement with
  the actor's name next to it, accepted once two actors agree.

Shapes by hkcdShapeType (byte at +8): 0 sphere (radius +0x10), 1 cylinder (radius +0x14, A +0x20, B +0x30), 3 box
(half extents +0x20), 4 capsule (radius +0x10, A +0x20, B +0x30), 5 convex vertices (AABB half extents +0x20,
centre +0x30), 8 list (children {shape, ...} x 16 at +0x18, count +0x1C), 10 convex translate (child +0x18,
translation +0x20), 11 convex transform (child +0x18, translation +0x20, rotation quaternion +0x30, scale +0x40).
Other kinds are drawn as a small cross. Every value is checked before it is drawn.
"""
import math
import struct
from array import array
from itertools import repeat
from operator import add, mul

from cemu import event, memory

try:
    from cemu import fast as _fast                  # C++ readers (src/scripting/ScriptFastGuest.cpp)
except ImportError:
    _fast = None


def fast(name):
    """The C++ version of a function when this Cemu build has it, else None (the Python below is used)."""
    return getattr(_fast, name, None) if _fast is not None else None
from . import game

PROC_MGR = 0x1047C244
MAX_PROCS = 4000
BODY_SIG_MOTION = 0xF0                   # collidable.m_motion -> the entity's hkMotionState (motion + 0x10)
SHAPE_NAMES = {0: "sphere", 1: "cylinder", 3: "box", 4: "capsule", 5: "convex", 8: "list", 10: "translate",
               11: "transform"}
SHAPE_COLORS = {0: 0xFFD9D95F, 1: 0xFFD9B35F, 3: 0xFFD97F5F, 4: 0xFF6FCF7F, 5: 0xFFC77FD9, None: 0xFF9AA5B4}
# What a rigid body is for, from its name in the actor's physics file (ksys RigidBody: hkpRigidBody userData +0x0C,
# its +0x64 -> SafeString; seen in game: Body, BodyContact, Tgt, TgtContact, AttackCommon, ChemicalObject).
# (key, label, colour); colours chosen apart from the trigger area kinds.
BODY_ROLES = (("attack", "Attack (hits others)", 0xFFFF3B3B), ("target", "Target (can be hit: Tgt)", 0xFFFFE14D),
              ("push", "Push / body (solid)", 0xFF3FD8FF), ("chemical", "Chemistry (fire, ice, shock)", 0xFFC86BFF),
              ("other", "Other / unnamed", 0xFFB4B4B4))
ROLE_COLOR = {key: color for key, _label, color in BODY_ROLES}
BODY_USER, USER_NAME = 0x0C, 0x64


def body_role(name):
    """attack / target / push / chemical / other, from the rigid body's name."""
    if not name:
        return "other"
    if "Att" in name:
        return "attack"
    if name.startswith("Tgt") or "Target" in name:
        return "target"
    if "Chemical" in name:
        return "chemical"
    if "Body" in name or "Contact" in name or name.startswith(("RigidBody", "Hull", "Collision")):
        return "push"
    return "other"


def body_name(body):
    """The ksys RigidBody's name ("Tgt", "Body", ...) or ""."""
    user = memory.read_u32(body + BODY_USER) if valid(body + BODY_USER) else 0
    string = memory.read_u32(user + USER_NAME) if valid(user + USER_NAME) else 0
    text = memory.read_u32(string) if valid(string) else 0
    if not valid(text, 0x20):
        return ""
    raw = memory.read_bytes(text, 0x20).split(b"\0", 1)[0]
    return raw.decode("ascii") if 2 <= len(raw) < 31 and all(32 < c < 127 for c in raw) else ""


def valid(address, size=4):
    """A guest data address (the game's heaps sit at 0x6A000000 - 0x72000000 in Cemu, beyond MEM2's 0x50000000)."""
    return 0x10000000 <= address < 0xC0000000 and not address & 3 and memory.is_valid_address(address, size)


def read_name(proc):
    """The actor's name: a FixedSafeString at +4 {text pointer (= proc + 0x10), vtable, capacity 0x40} in the game
    (checked on Link: "GameROMPlayer" at +0x10); +0 is the process vtable-like word."""
    if not valid(proc, 0x50):
        return ""
    for at in (memory.read_u32(proc + 4), memory.read_u32(proc), proc + 0x10):
        if valid(at, 0x40):
            raw = memory.read_bytes(at, 0x40).split(b"\0", 1)[0]
            if 3 <= len(raw) < 63 and raw[:1].isalpha() and all(32 < c < 127 for c in raw):
                return raw.decode("ascii")
    return ""


def procs():
    """Every process in BaseProcMgr's lists, each once (addresses)."""
    mgr = game.pointer(PROC_MGR)
    if mgr is None or not memory.is_valid_address(mgr + 0x64, 8):
        return []
    count, base = memory.read_s32(mgr + 0x64), memory.read_u32(mgr + 0x68)
    if not 0 < count <= 16 or not valid(base, count * 0xC0):
        return []
    found, seen = [], set()
    groups = memory.read_bytes(base, count * 0xC0)
    for job in range(count):
        for index in range(16):
            head = base + job * 0xC0 + index * 0xC
            node, size = struct.unpack_from(">Ii", groups, job * 0xC0 + index * 0xC + 4)
            if size <= 0:
                continue
            steps = 0
            while node and node != head and steps < MAX_PROCS and valid(node, 12):
                link, proc = struct.unpack(">II", memory.read_bytes(node + 4, 8))
                if proc not in seen and valid(proc, 0x100):
                    seen.add(proc)
                    found.append(proc)
                node, steps = link, steps + 1
            if len(found) >= MAX_PROCS:
                return found
    return found


def matrix_ok(values):
    rows = (values[0:3], values[4:7], values[8:11])
    return all(math.isfinite(v) for v in values) and all(0.9 < math.sqrt(sum(v * v for v in row)) < 1.1
                                                         for row in rows)


def find_matrix_offset(actor, position, limit=0x1000):
    """Offset of the 3x4 matrix in Link's actor whose translation is his cached position."""
    if not valid(actor, limit):
        return None
    data = memory.read_bytes(actor, limit)
    for at in range(0, limit - 48, 4):
        values = struct.unpack_from(">12f", data, at)
        if all(abs(values[3 + 4 * i] - position[i]) < 0.05 for i in range(3)) and matrix_ok(values):
            return at
    return None


def is_body(address):
    if not valid(address, 0x130):
        return False
    shape, _key, motion, parent = struct.unpack(">4I", memory.read_bytes(address + 0x10, 16))
    return motion == address + BODY_SIG_MOTION and parent == 0 and valid(shape, 0x40)


def body_transform(body):
    values = struct.unpack(">16f", memory.read_bytes(body + 0xF0, 64))
    columns = (values[0:3], values[4:7], values[8:11])
    return columns, values[12:15]


def apply(columns, translation, point):
    return tuple(columns[0][i] * point[0] + columns[1][i] * point[1] + columns[2][i] * point[2] + translation[i]
                 for i in range(3))


def quat_columns(q):
    x, y, z, w = q
    return ((1 - 2 * (y * y + z * z), 2 * (x * y + z * w), 2 * (x * z - y * w)),
            (2 * (x * y - z * w), 1 - 2 * (x * x + z * z), 2 * (y * z + x * w)),
            (2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y)))


def compose(columns, translation, local_columns, local_translation):
    world_columns = tuple(tuple(sum(columns[k][i] * local_columns[j][k] for k in range(3)) for i in range(3))
                          for j in range(3))
    return world_columns, apply(columns, translation, local_translation)


def transformed(points, a, b, c, d, e, f, g, h, i, x0, y0, z0):
    """Points (xs, ys, zs) through columns (a b c), (d e f), (g h i) and translation (x0 y0 z0), flat x,y,z.
    All in C (map over operator functions, strided array stores): no Python line runs per point, which the
    script's per-line budget tracing would make slow."""
    xs, ys, zs = points
    world = array("f", bytes(12 * len(xs)))
    for start, (p, q, r, t) in enumerate(((a, d, g, x0), (b, e, h, y0), (c, f, i, z0))):
        world[start::3] = array("f", map(add, map(add, map(mul, xs, repeat(p)), map(mul, ys, repeat(q))),
                                         map(add, map(mul, zs, repeat(r)), repeat(t))))
    return world


def sane(*values, top=200.0):
    return all(math.isfinite(v) and abs(v) < top for v in values)


def ring(columns, translation, centre, axis_u, axis_v, radius, out, segments=8):
    for i in range(segments):
        for k in (i, i + 1):
            a = 2 * math.pi * k / segments
            local = tuple(centre[j] + (axis_u[j] * math.cos(a) + axis_v[j] * math.sin(a)) * radius for j in range(3))
            out.extend(apply(columns, translation, local))
    return segments


def perpendicular(direction):
    x, y, z = direction
    length = math.sqrt(x * x + y * y + z * z) or 1.0
    d = (x / length, y / length, z / length)
    helper = (1.0, 0.0, 0.0) if abs(d[0]) < 0.9 else (0.0, 1.0, 0.0)
    u = (d[1] * helper[2] - d[2] * helper[1], d[2] * helper[0] - d[0] * helper[2], d[0] * helper[1] - d[1] * helper[0])
    ul = math.sqrt(sum(c * c for c in u)) or 1.0
    u = tuple(c / ul for c in u)
    v = (d[1] * u[2] - d[2] * u[1], d[2] * u[0] - d[0] * u[2], d[0] * u[1] - d[1] * u[0])
    return d, u, v


def shape_lines(shape, columns, translation, out, colors, kinds, depth=0):
    """Lines of one Havok shape in world space; returns {kind: line count}."""
    if depth > 6 or not valid(shape, 0x50):
        return kinds
    data = memory.read_bytes(shape, 0x50)
    kind = data[8]
    floats = struct.unpack(">16f", data[0x10:0x50])
    if kind in (0, 4, 1):                                       # sphere, capsule, cylinder
        radius = floats[1] if kind == 1 else floats[0]
        a, b = (floats[4:7], floats[8:11]) if kind != 0 else ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
        if not sane(radius, *a, *b) or radius <= 0:
            return kinds
        count = 0
        if kind == 0:
            for u, v in (((1, 0, 0), (0, 1, 0)), ((1, 0, 0), (0, 0, 1)), ((0, 1, 0), (0, 0, 1))):
                count += ring(columns, translation, a, u, v, radius, out)
        else:
            direction = tuple(b[i] - a[i] for i in range(3))
            d, u, v = perpendicular(direction if any(direction) else (0, 1, 0))
            for end in (a, b):
                count += ring(columns, translation, end, u, v, radius, out)
            for sign_u, sign_v in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                offset = tuple((u[i] * sign_u + v[i] * sign_v) * radius for i in range(3))
                out.extend(apply(columns, translation, tuple(a[i] + offset[i] for i in range(3))))
                out.extend(apply(columns, translation, tuple(b[i] + offset[i] for i in range(3))))
                count += 1
            if kind == 4:                                        # capsule caps
                for end, sign in ((a, -1), (b, 1)):
                    count += ring(columns, translation, end, u, tuple(d[i] * sign for i in range(3)), radius, out, 6)
                    count += ring(columns, translation, end, v, tuple(d[i] * sign for i in range(3)), radius, out, 6)
        kinds[kind] = kinds.get(kind, 0) + count
        colors.extend([SHAPE_COLORS[kind]] * count)
    elif kind in (3, 5):                                          # box, convex (its AABB)
        half = floats[4:7]
        centre = floats[8:11] if kind == 5 else (0.0, 0.0, 0.0)
        if not sane(*half, *centre) or min(half) < 0:
            return kinds
        corners = [apply(columns, translation, (centre[0] + sx * half[0], centre[1] + sy * half[1],
                                                centre[2] + sz * half[2]))
                   for sx, sy, sz in ((-1, -1, -1), (1, -1, -1), (1, -1, 1), (-1, -1, 1), (-1, 1, -1), (1, 1, -1),
                                      (1, 1, 1), (-1, 1, 1))]
        for i, j in ((0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4), (0, 4), (1, 5), (2, 6), (3, 7)):
            out.extend(corners[i])
            out.extend(corners[j])
        kinds[kind] = kinds.get(kind, 0) + 12
        colors.extend([SHAPE_COLORS[kind]] * 12)
    elif kind == 8:                                               # list
        children, count = struct.unpack_from(">Ii", data, 0x18)
        if 0 < count <= 64 and valid(children, 16 * count):
            table = memory.read_bytes(children, 16 * count)
            for i in range(count):
                shape_lines(struct.unpack_from(">I", table, 16 * i)[0], columns, translation, out, colors, kinds,
                            depth + 1)
    elif kind in (10, 11):                                        # convex translate / transform
        child = struct.unpack_from(">I", data, 0x18)[0]
        offset = floats[4:7]
        if not sane(*offset):
            return kinds
        local = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
        if kind == 11:
            q = floats[8:12]
            if not sane(*q, top=2.0):
                return kinds
            local = quat_columns(q)
        world_columns, world_translation = compose(columns, translation, local, offset)
        shape_lines(child, world_columns, world_translation, out, colors, kinds, depth + 1)
    else:
        centre = translation
        for axis in range(3):
            a = list(centre)
            b = list(centre)
            a[axis] -= 0.3
            b[axis] += 0.3
            out.extend(a)
            out.extend(b)
        kinds[None] = kinds.get(None, 0) + 3
        colors.extend([SHAPE_COLORS[None]] * 3)
    return kinds


def sphere_fill(columns, translation, centre, radius, out, rings=5, segments=10):
    """Triangles of a sphere (local centre and radius, then the body transform). Returns the count."""
    def point(i, j):
        theta, phi = math.pi * i / rings, 2 * math.pi * j / segments
        local = (centre[0] + radius * math.sin(theta) * math.cos(phi), centre[1] + radius * math.cos(theta),
                 centre[2] + radius * math.sin(theta) * math.sin(phi))
        return apply(columns, translation, local)
    count = 0
    for i in range(rings):
        for j in range(segments):
            a, b, c, d = point(i, j), point(i + 1, j), point(i + 1, j + 1), point(i, j + 1)
            out.extend((*a, *b, *c, *a, *c, *d))
            count += 2
    return count


def tube_fill(columns, translation, a, b, radius, out, segments=10, caps=True):
    """Triangles of a cylinder from local a to b (side, and end discs when caps)."""
    direction = tuple(b[i] - a[i] for i in range(3))
    _d, u, v = perpendicular(direction if any(direction) else (0, 1, 0))

    def rim(end, k):
        angle = 2 * math.pi * k / segments
        return apply(columns, translation, tuple(end[i] + (u[i] * math.cos(angle) + v[i] * math.sin(angle)) * radius
                                                 for i in range(3)))
    count = 0
    ca, cb = apply(columns, translation, a), apply(columns, translation, b)
    for k in range(segments):
        p, q, r, t = rim(a, k), rim(a, k + 1), rim(b, k + 1), rim(b, k)
        out.extend((*p, *q, *r, *p, *r, *t))
        count += 2
        if caps:
            out.extend((*ca, *p, *q, *cb, *t, *r))
            count += 2
    return count


def box_fill(corners, out):
    """12 triangles of a box from its 8 corners (bottom 0-3, top 4-7, as shape_lines orders them)."""
    for face in ((0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):
        p, q, r, t = (corners[i] for i in face)
        out.extend((*p, *q, *r, *p, *r, *t))
    return 12


def shape_fill(shape, columns, translation, out, depth=0):
    """Triangles of one Havok shape in world space (the filled version of shape_lines). Returns the count."""
    if depth > 6 or not valid(shape, 0x50):
        return 0
    data = memory.read_bytes(shape, 0x50)
    kind = data[8]
    floats = struct.unpack(">16f", data[0x10:0x50])
    if kind == 0:
        radius = floats[0]
        return sphere_fill(columns, translation, (0.0, 0.0, 0.0), radius, out) if sane(radius) and radius > 0 else 0
    if kind in (1, 4):
        radius = floats[1] if kind == 1 else floats[0]
        a, b = floats[4:7], floats[8:11]
        if not sane(radius, *a, *b) or radius <= 0:
            return 0
        count = tube_fill(columns, translation, a, b, radius, out, caps=kind == 1)
        if kind == 4:
            count += sphere_fill(columns, translation, a, radius, out, 4, 8)
            count += sphere_fill(columns, translation, b, radius, out, 4, 8)
        return count
    if kind in (3, 5):
        half = floats[4:7]
        centre = floats[8:11] if kind == 5 else (0.0, 0.0, 0.0)
        if not sane(*half, *centre) or min(half) < 0:
            return 0
        corners = [apply(columns, translation, (centre[0] + sx * half[0], centre[1] + sy * half[1],
                                                centre[2] + sz * half[2]))
                   for sx, sy, sz in ((-1, -1, -1), (1, -1, -1), (1, -1, 1), (-1, -1, 1), (-1, 1, -1), (1, 1, -1),
                                      (1, 1, 1), (-1, 1, 1))]
        return box_fill(corners, out)
    if kind == 8:
        children, count = struct.unpack_from(">Ii", data, 0x18)
        total = 0
        if 0 < count <= 64 and valid(children, 16 * count):
            table = memory.read_bytes(children, 16 * count)
            for i in range(count):
                total += shape_fill(struct.unpack_from(">I", table, 16 * i)[0], columns, translation, out, depth + 1)
        return total
    if kind in (10, 11):
        child = struct.unpack_from(">I", data, 0x18)[0]
        offset = floats[4:7]
        if not sane(*offset):
            return 0
        local = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
        if kind == 11:
            q = floats[8:12]
            if not sane(*q, top=2.0):
                return 0
            local = quat_columns(q)
        world_columns, world_translation = compose(columns, translation, local, offset)
        return shape_fill(child, world_columns, world_translation, out, depth + 1)
    return 0


class Actor:
    __slots__ = ("address", "name", "vtable", "position", "hash", "bodies")


class Actors:
    """The live actor list, refreshed every `every` frames, with layouts found at run time."""

    def __init__(self, every=20):
        self.every, self.frame = every, None
        self.items, self.by_hash = [], {}
        self.matrix_offset = None
        self.body_paths = {}          # vtable -> [path] (offset tuples to hkpRigidBody)
        self.pending = []             # vtables still to search
        self.searching = None         # (vtable, generator)
        self.hash_path = None         # (offset,) or (offset, inner)
        self.hash_votes = {}
        self.shape_cache = {}         # body -> (transform bytes, lines, colours, kinds)
        self.names = {}               # body -> (its RigidBody, that one's name)
        self.problem = ""

    def reset(self):
        """After a stage change: processes and their addresses are new."""
        self.items, self.by_hash, self.frame = [], {}, None
        self.body_paths.clear()
        self.shape_cache.clear()
        self.names.clear()
        self.pending.clear()
        self.searching = None

    # ------------------------------------------------------------------ layouts
    def discover_matrix(self):
        info = game.pointer(game.PLAYER_INFO)
        link = info and game.pointer(info + 0x30)
        position = game.player_position()
        if link and position:
            self.matrix_offset = find_matrix_offset(link, position)

    def body_search(self, actor):
        """Generator over search steps; finally returns the paths to hkpRigidBody objects (up to 8)."""
        paths, visited = [], set()
        level1 = memory.read_bytes(actor, 0x800) if valid(actor, 0x800) else b""
        for a in range(0, len(level1), 4):
            p1 = struct.unpack_from(">I", level1, a)[0]
            if p1 in visited or not valid(p1, 0x100) or abs(p1 - actor) < 0x800:
                continue
            visited.add(p1)
            if is_body(p1):
                paths.append((a,))
                continue
            level2 = memory.read_bytes(p1, 0x100)
            for b in range(0, 0x100, 4):
                p2 = struct.unpack_from(">I", level2, b)[0]
                if p2 in visited or not valid(p2, 0x80):
                    continue
                visited.add(p2)
                if is_body(p2):
                    paths.append((a, b))
                    continue
                level3 = memory.read_bytes(p2, 0x80)
                for c in range(0, 0x80, 4):
                    p3 = struct.unpack_from(">I", level3, c)[0]
                    if p3 not in visited and is_body(p3):
                        visited.add(p3)
                        paths.append((a, b, c))
                if len(visited) > 1500 or len(paths) >= 8:
                    return paths
                yield                                   # one second-level object per step
            yield
        return paths

    @staticmethod
    def follow(actor, path):
        at = actor
        for index, offset in enumerate(path):
            target = memory.read_u32(at + offset) if valid(at + offset) else 0
            if not valid(target, 0x40):
                return None
            at = target
        return at if is_body(at) else None

    def bodies_of(self, actor, paths):
        """The distinct rigid bodies reached by the paths (several paths can lead to the same body)."""
        return list(dict.fromkeys(b for b in (self.follow(actor, p) for p in paths) if b))

    def vote_hash(self, actor, rows):
        """Look for the HashId of a nearby placement with the actor's name, in the actor or one pointer deep."""
        wanted = {row[4] for row in rows if row[4]}
        if not wanted or not valid(actor, 0x800):
            return
        data = memory.read_bytes(actor, 0x800)
        words = struct.unpack(">512I", data)
        for at, word in enumerate(words):
            if word in wanted:
                key = (4 * at,)
                self.hash_votes[key] = self.hash_votes.get(key, 0) + 1
        for at, word in enumerate(words[:256]):
            if valid(word, 0x40):
                inner = struct.unpack(">16I", memory.read_bytes(word, 0x40))
                for k, value in enumerate(inner):
                    if value in wanted:
                        key = (4 * at, 4 * k)
                        self.hash_votes[key] = self.hash_votes.get(key, 0) + 1
        best = max(self.hash_votes.items(), key=lambda item: item[1], default=None)
        if best and best[1] >= 2:
            self.hash_path = best[0]

    def read_hash(self, actor):
        path = self.hash_path
        if not path:
            return None
        if len(path) == 1:
            return memory.read_u32(actor + path[0]) if valid(actor + path[0]) else None
        target = memory.read_u32(actor + path[0]) if valid(actor + path[0]) else 0
        return memory.read_u32(target + path[1]) if valid(target + path[1]) else None

    # ------------------------------------------------------------------ frame
    def update(self, nearby_rows=None, search_steps=24):
        """Refresh the list now and then, and work on one body search a little every frame."""
        frame = event.get_frame_count()
        if self.matrix_offset is None:
            self.discover_matrix()
        if self.frame is None or not 0 <= frame - self.frame < self.every:
            self.frame = frame
            self.refresh(nearby_rows or {})
        if self.searching is None and self.pending:
            vtable = self.pending.pop(0)
            actor = next((item.address for item in self.items if item.vtable == vtable), None)
            if actor is not None:
                self.searching = (vtable, self.body_search(actor))
        if self.searching is not None:
            vtable, steps = self.searching
            try:
                for _ in range(search_steps):
                    next(steps)
            except StopIteration as done:
                self.body_paths[vtable] = done.value or []
                self.searching = None
                for item in self.items:
                    if item.vtable == vtable:
                        item.bodies = self.bodies_of(item.address, done.value or [])

    def refresh(self, nearby_rows):
        """nearby_rows: {name: [placement rows]} of decoded objects near Link (for the hash path)."""
        if self.matrix_offset is None:
            self.items, self.problem = [], "Link's matrix was not found yet"
            return
        items, by_hash, votes = [], {}, 0
        offset = self.matrix_offset
        native = fast("botw_actors")
        if native is not None:
            self.refresh_fast(native, nearby_rows)
            return
        for address in procs():
            if not valid(address + offset, 48) or not valid(address + 0xE8):
                continue
            values = struct.unpack(">12f", memory.read_bytes(address + offset, 48))
            if not matrix_ok(values):
                continue
            item = Actor()
            item.address, item.position = address, (values[3], values[7], values[11])
            item.vtable = memory.read_u32(address + 0xE8)
            item.name = read_name(address)
            item.hash = self.read_hash(address)
            paths = self.body_paths.get(item.vtable)
            if paths is None:
                item.bodies = []
                if item.vtable not in self.pending and (self.searching is None or self.searching[0] != item.vtable):
                    self.pending.append(item.vtable)
            else:
                item.bodies = self.bodies_of(address, paths)
            if self.hash_path is None and votes < 6 and item.name in nearby_rows:
                self.vote_hash(address, nearby_rows[item.name])
                votes += 1
            if item.hash is not None:
                by_hash[item.hash] = item
            items.append(item)
        self.items, self.by_hash = items, by_hash
        self.problem = "" if items else "no actors (loading, or the process lists moved)"

    def refresh_fast(self, native, nearby_rows):
        """refresh() with the list walk and every actor's reads in one C++ call (thousands of reads)."""
        rows = native(PROC_MGR, self.matrix_offset, self.hash_path or (), self.body_paths)
        items, by_hash, votes = [], {}, 0
        for address, x, y, z, vtable, name, hash_, bodies in rows:
            item = Actor()
            item.address, item.position, item.vtable, item.name, item.hash = address, (x, y, z), vtable, name, hash_
            item.bodies = list(bodies)
            if vtable not in self.body_paths and vtable not in self.pending \
                    and (self.searching is None or self.searching[0] != vtable):
                self.pending.append(vtable)
            if self.hash_path is None and votes < 6 and name in nearby_rows:
                self.vote_hash(address, nearby_rows[name])
                votes += 1
            if hash_ is not None:
                by_hash[hash_] = item
            items.append(item)
        self.items, self.by_hash = items, by_hash
        self.problem = "" if items else "no actors (loading, or the process lists moved)"

    def track(self, items):
        """Re-read the positions of these actors now (between list refreshes), so moving ones follow smoothly."""
        offset = self.matrix_offset
        if offset is None:
            return
        if hasattr(memory, "read_many"):                  # one call for all of them
            for item, raw in zip(items, memory.read_many([i.address + offset for i in items], 48)):
                if raw is not None:
                    values = struct.unpack(">12f", raw)
                    if math.isfinite(values[3]) and math.isfinite(values[7]) and math.isfinite(values[11]):
                        item.position = (values[3], values[7], values[11])
            return
        for item in items:
            if valid(item.address + offset, 48):
                values = struct.unpack(">12f", memory.read_bytes(item.address + offset, 48))
                if math.isfinite(values[3]) and math.isfinite(values[7]) and math.isfinite(values[11]):
                    item.position = (values[3], values[7], values[11])

    def near(self, position, radius, limit=200):
        x, _y, z = position
        found = [item for item in self.items
                 if abs(item.position[0] - x) <= radius and abs(item.position[2] - z) <= radius]
        found.sort(key=lambda item: (item.position[0] - x) ** 2 + (item.position[2] - z) ** 2)
        return found[:limit]

    def body_name(self, body, user=None):
        """Cached while the body keeps the same RigidBody (a freed body's address can be reused); user: its RigidBody
        word when already read."""
        if user is None:
            user = memory.read_u32(body + BODY_USER) if valid(body + BODY_USER) else 0
        cached = self.names.get(body)
        if cached is None or cached[0] != user:
            cached = self.names[body] = (user, body_name(body))
        return cached[1]

    def roles_of(self, item):
        """[(body name, role)] of an actor's rigid bodies."""
        return [(self.body_name(body), body_role(self.body_name(body))) for body in item.bodies]

    @staticmethod
    def is_sensor(body):
        """Whether a body is a sensor (sensor layers): its ksys RigidBody's IsSensor flag (botw.physlayers)."""
        from . import physlayers
        user = memory.read_u32(body + physlayers.USER) if valid(body + physlayers.USER) else 0
        return bool(valid(user + physlayers.FLAGS) and memory.read_u32(user + physlayers.FLAGS) & physlayers.IS_SENSOR)

    def collider_names(self, eye, limit=40):
        """[(point, colour, text)] for the colliders drawn last (collider_lines), nearest the camera first: owner
        actor / body name, then its collision layer and what that layer collides with (botw.physlayers), with the
        raw filter word."""
        from . import physlayers
        rows = []
        for item, body, role, raw in getattr(self, "drawn", ()):
            values = struct.unpack(">16f", raw)
            x, y, z = values[12:15]
            rows.append(((x - eye[0]) ** 2 + (y - eye[1]) ** 2 + (z - eye[2]) ** 2, item, body, role, (x, y, z)))
        rows.sort(key=lambda row: row[0])
        found = []
        for _distance, item, body, role, at in rows[:limit]:
            name = self.body_name(body)
            word = memory.read_u32(body + physlayers.FILTER_INFO) if valid(body + physlayers.FILTER_INFO) else 0
            sensor = self.is_sensor(body)
            text = f"{item.name or '?'} / {name or 'unnamed'}: {physlayers.describe(word, sensor)}  [{word:08X}]"
            found.append(((at[0], at[1] + 0.3, at[2]), ROLE_COLOR[role], text))
        return found

    def collider_lines(self, actors, out, colors, roles=None, by_shape=False, fill=None, fill_reach=None):
        """Lines of every rigid body shape of these actors (world space), coloured by what the body is for (attack,
        target, push...) or, by_shape, by shape kind; roles: the set of roles to draw (None: all). A body's lines are
        kept and reused while its transform (64 bytes at +0xF0) is unchanged, so only moving bodies are rebuilt.
        fill: (triangles, colours) to add each body's filled shape to (its colour, see-through); fill_reach: (camera
        eye, metres): only bodies that near are filled, as their lines stop at the collision draw distance.
        Returns {shape kind: lines}; self.role_counts is {role: bodies drawn}."""
        from array import array
        cache, kinds_seen, seen, counts = self.shape_cache, {}, set(), {}
        self.drawn = []                                   # (actor, body, role, raw transform) drawn this time
        pairs = []
        for item in actors:
            for body in item.bodies:
                if body not in seen:
                    seen.add(body)
                    pairs.append((item, body))
        if hasattr(memory, "read_many"):                  # every body's transform and RigidBody word: two calls
            raws = memory.read_many([body + 0xF0 for _item, body in pairs], 0x40)
            users = memory.read_u32_many([body + BODY_USER for _item, body in pairs])
        else:
            raws = [memory.read_bytes(body + 0xF0, 0x40) if valid(body + 0xF0, 0x40) else None for _i, body in pairs]
            users = [None] * len(pairs)
        native = fast("havok_shape")
        for (item, body), raw, user in zip(pairs, raws, users):
            if raw is None:
                continue
            role = body_role(self.body_name(body, user))
            if roles is not None and role not in roles:
                continue
            entry = cache.get(body)
            if entry is None or entry[0] != raw:
                if not is_body(body):
                    cache.pop(body, None)
                    self.names.pop(body, None)
                    continue
                values = struct.unpack(">16f", raw)
                columns, translation = (values[0:3], values[4:7], values[8:11]), values[12:15]
                if not sane(*translation, top=20000.0):
                    continue
                lines, line_colors = array("f"), array("I")
                if native is not None:                # the shape tree walked in C++
                    found = native(memory.read_u32(body + 0x10), (*columns[0], *columns[1], *columns[2]),
                                   translation, fill is not None)
                    lines.frombytes(found[0])
                    line_colors.frombytes(found[1])
                    kinds = found[3]
                    triangles = array("f")
                    triangles.frombytes(found[2])
                    entry = cache[body] = [raw, lines, line_colors, kinds, triangles if fill is not None else None]
                else:
                    kinds = shape_lines(memory.read_u32(body + 0x10), columns, translation, lines, line_colors, {})
                    entry = cache[body] = [raw, lines, line_colors, kinds, None]
            out.extend(entry[1])
            self.drawn.append((item, body, role, raw))
            if by_shape:
                colors.extend(entry[2])
            else:
                colors.extend(array("I", [ROLE_COLOR[role]]) * len(entry[2]))
            if fill is not None and entry[2] and fill_reach is not None and fill_reach[0] is not None:
                eye, reach = fill_reach
                t = struct.unpack_from(">3f", raw, 0x30)
                far = (t[0] - eye[0]) ** 2 + (t[1] - eye[1]) ** 2 + (t[2] - eye[2]) ** 2 > reach * reach
            else:
                far = False
            if fill is not None and entry[2] and not far:
                if entry[4] is None:                          # built once per transform, only when asked
                    values = struct.unpack(">16f", raw)
                    triangles = array("f")
                    if native is not None:
                        triangles.frombytes(native(memory.read_u32(body + 0x10), (*values[0:3], *values[4:7],
                                                                                  *values[8:11]), values[12:15],
                                                   True)[2])
                    else:
                        shape_fill(memory.read_u32(body + 0x10), (values[0:3], values[4:7], values[8:11]),
                                   values[12:15], triangles)
                    entry[4] = triangles
                color = entry[2][0] if by_shape else ROLE_COLOR[role]
                fill[0].extend(entry[4])
                fill[1].extend(array("I", [(color & 0xFFFFFF) | 0x70000000]) * (len(entry[4]) // 9))
            counts[role] = counts.get(role, 0) + 1
            for kind, count in entry[3].items():
                kinds_seen[kind] = kinds_seen.get(kind, 0) + count
        self.role_counts = counts
        if len(cache) > 3000:
            for body in [b for b in cache if b not in seen]:
                del cache[body]
                self.names.pop(body, None)
        return kinds_seen
