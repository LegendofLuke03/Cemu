"""Wind Waker HD collider (dCcD / cCcS) reader, ported from the Dolphin toolkit's collider.py
and collider_view.py.

Layouts verified in the USA v0 executable (cking.rpx):
  cCcS registry   = g_dComIfG_gameInfo + 0x26A4 (cCcS::Set call at 0x021150B0; GameCube +0x27A4)
                    AT[256] +0, TG[768] +0x400, CO[256] +0x1000, all[1280] +0x1400,
                    counts u32 +0x2800/+0x2804/+0x2808/+0x280C (cCcS::Set 0x0200E240)
  cCcD_Obj        AT sprm +0, rprm +4, hit obj +8, type +0x10, atp +0x14; TG sprm +0x18,
                  rprm +0x1C, type +0x28; CO sprm +0x2C, rprm +0x30 (cCcD_Obj::Set 0x0200C0D4);
                  object vtable +0x3C, area flags +0x40, cCcD_Stts* +0x44; Stts actor +0xC
                  (cCcD_Stts::Init 0x0200BDD0)
  shapes          shape vtable +0x114, data +0x118 (dCcD_Cyl::Set / dCcD_Sph::Set: this+0x118)
  vtables         object/shape: capsule 0x1004AF18/0x1004AF70 (dCcD_Cps ctor, size 0x138),
                  triangle 0x1004B010/0x1004B068, cylinder 0x1004B108/0x1004B160,
                  sphere 0x1004B200/0x1004B258 (dCcD_Sph ctor, size 0x12C). Triangle and
                  cylinder were told apart by their GetShapeAttr thunks, which sit next to
                  dCcD_Tri::Set (0x0251650C) and dCcD_Cyl::Set (0x02516518).
Hit flags and attack/target type bits are the GameCube ones.

Registration timing: cCcS::Move (FUN_0200E558, called from dScnPly_Draw at 0x025AF938) runs the
frame's AT/TG/CO checks and then zeroes the four counts (0x0200E594 li r12,0 / stw r12,0x2800(r31)
...); by GX2SwapScanBuffers, where scripts run, the whole registry (counts and arrays) reads 0.
read_registry therefore takes a code-hook snapshot of the registry at 0x0200E580 (memory.add_code_hook):
`lwz r12,0x2850(r31)` in cCcS::Move, after the three check passes and before the clear, so it holds
that frame's complete AT/TG/CO lists with their hit results. Move is reached through the `b`
thunk at 0x02518798, whose compiled code carries its own copy of Move; Cemu's code hooks therefore
drop all compiled code when a hook is armed (ScriptCodeHooks.cpp), otherwise the hook only fires
after something else happens to recompile the thunk. Without code hooks it falls back to the
GameCube viewer's approach: scan the arrays and keep enabled records (sprm bit 0).

Holding: the registry only lists what registered this frame, so a sword's attack collider is gone
the moment the game pauses (paused actors register nothing). read_colliders therefore keeps the
last non-empty list while the game registers none ("held"), and freeze() pins the current list
until unfreeze(). Held records are decoded from memory on every read, so their fields stay live
(and editable in the Inspector); a record whose object no longer decodes counts as unrecognised.
"""
import math
import struct

from . import memory
from .profile import require_supported

CCS_OFFSET = 0x26A4
ROLE_CAPACITIES = {"at": 256, "tg": 768, "co": 256}
ROLE_ARRAYS = {"at": 0x0, "tg": 0x400, "co": 0x1000}
COUNTS_OFFSET = 0x2800
RECORD_SIZE = 0x150

OBJECT_VTABLES = {0x1004AF18: "capsule", 0x1004B010: "triangle", 0x1004B108: "cylinder", 0x1004B200: "sphere"}
SHAPE_VTABLES = {0x1004AF70: "capsule", 0x1004B068: "triangle", 0x1004B160: "cylinder", 0x1004B258: "sphere"}
REQUIRED_SIZE = {"sphere": 0x12C, "cylinder": 0x130, "capsule": 0x138, "triangle": 0x150}

ATTACK_TYPE_FLAGS = (
    (0x00000002, "SWORD"), (0x00000008, "IMPACT"), (0x00000020, "BOMB"), (0x00000040, "BOOMERANG"),
    (0x00000080, "BOKO_STICK"), (0x00000100, "WATER"), (0x00000200, "FIRE"), (0x00000400, "MACHETE"),
    (0x00000800, "ENERGY"), (0x00001000, "SPIKE"), (0x00002000, "SPIN"), (0x00004000, "NORMAL_ARROW"),
    (0x00008000, "HOOKSHOT"), (0x00010000, "SKULL_HAMMER"), (0x00020000, "FLAME"), (0x00040000, "FIRE_ARROW"),
    (0x00080000, "ICE_ARROW"), (0x00100000, "LIGHT_ARROW"), (0x00200000, "WIND"), (0x00400000, "WIND_GUST"),
    (0x00800000, "LIGHT"), (0x01000000, "STALFOS_MACE"), (0x02000000, "FAN_SWING"),
    (0x04000000, "DARKNUT_SWORD"), (0x08000000, "GRAPPLING_HOOK"), (0x10000000, "MOBLIN_SPEAR"),
    (0x20000000, "PGANON_SWORD"),
)
ATTACK_TYPE_MASK = 0
for _flag, _name in ATTACK_TYPE_FLAGS:
    ATTACK_TYPE_MASK |= _flag


def attack_type_names(damage_type):
    names = [name for flag, name in ATTACK_TYPE_FLAGS if damage_type & flag]
    leftover = damage_type & ~ATTACK_TYPE_MASK & 0xFFFFFFFF
    if leftover:
        names.append("0x%X" % leftover)
    return names


def target_type_name(target_type):
    """Short form, as in the Dolphin Inspector: ALL ~X ~Y when most bits are set."""
    set_names = [name for flag, name in ATTACK_TYPE_FLAGS if target_type & flag]
    clear_names = [name for flag, name in ATTACK_TYPE_FLAGS if not target_type & flag]
    if len(set_names) <= len(clear_names):
        leftover = target_type & ~ATTACK_TYPE_MASK & 0xFFFFFFFF
        if leftover:
            set_names.append("0x%X" % leftover)
        return "/".join(set_names) if set_names else "NONE"
    return " ".join(["ALL"] + ["~" + name for name in clear_names])


def physical_collision_name(co_sprm):
    """cCcD_CoSPrm filter groups and correction mode."""
    def groups(mask):
        if mask == 7:
            return "All"
        return "/".join(name for bit, name in ((1, "Enemy"), (2, "Player"), (4, "Other")) if mask & bit) or "None"
    mode = "no push" if co_sprm & 0x100 else ("3D push if both allow" if co_sprm & 0x80 else "horizontal push")
    membership, contacts = (co_sprm >> 1) & 7, (co_sprm >> 4) & 7
    own = "All groups" if membership == 7 else ("No group" if not membership else groups(membership) + " group")
    return "%s; contacts %s; %s" % (own, "any group" if contacts == 7 else groups(contacts), mode)


def ccs_address():
    return require_supported().game_info + CCS_OFFSET


def _finite(vector):
    return all(math.isfinite(value) and abs(value) < 1000000.0 for value in vector)


HOOK_ADDRESS, HOOK_OPCODE = 0x0200E580, 0x819F2850   # cCcS::Move: lwz r12,0x2850(r31), after the checks
REGISTRY_SIZE = COUNTS_OFFSET + 16
SPRM_OFFSETS = {"at": 0x00, "tg": 0x18, "co": 0x2C}
_snapshot = dict(hook=None, error="", last_hits=0)


def _hooked_registry(base):
    """(registry bytes, error) from this frame's code-hook snapshot, arming the hook if needed."""
    hook = _snapshot["hook"]
    if hook is None:
        if _snapshot["error"]:                 # failed once (no hooks / wrong executable): don't retry
            return None, _snapshot["error"]
        try:
            hook = memory.add_code_hook(HOOK_ADDRESS, [(base, REGISTRY_SIZE)], expected_opcode=HOOK_OPCODE)
        except (ValueError, RuntimeError) as error:
            _snapshot["error"] = str(error)
            return None, str(error)
        _snapshot.update(hook=hook, error="", last_hits=0)
    try:
        hits, _frame, data = hook.read()
    except KeyError:                       # the script that armed it stopped: re-arm for this one
        _snapshot["hook"] = None
        return _hooked_registry(base)
    if data is None or hits == 0:
        return None, "waiting for the first collision check"
    _snapshot["last_hits"] = hits
    return data, ""


def release_snapshot():
    """Remove the registry code hook (it is also removed when the arming script stops)."""
    hook, _snapshot["hook"], _snapshot["error"] = _snapshot["hook"], None, ""
    if hook is not None:
        try:
            hook.remove()
        except KeyError:
            pass


def read_registry(use_hook=True):
    """The colliders registered with cCcS this frame:
    {"counts": {...}, "roles": {role: [addresses]}, "source": "snapshot" | "live" | "arrays"}."""
    base = ccs_address()
    data, note = _hooked_registry(base) if use_hook else (None, "disabled")
    source = "snapshot"
    if data is None:
        data = bytes(memory.read_bytes(base, REGISTRY_SIZE))
        source = "live"
    counts = struct.unpack_from(">4I", data, COUNTS_OFFSET)
    roles = {}
    if source == "live" and not any(counts[:3]):
        # Counts already cleared: scan the uncleared arrays for enabled records (GameCube fallback).
        source = "arrays"
        for role, offset in ROLE_ARRAYS.items():
            found = []
            for address in struct.unpack_from(">%dI" % ROLE_CAPACITIES[role], data, offset):
                if not address or address & 3 or address in found or not memory.is_valid_address(address, 0x40):
                    continue
                if memory.read_u32(address + SPRM_OFFSETS[role]) & 1:
                    found.append(address)
            roles[role] = found
        counts = (len(roles["at"]), len(roles["tg"]), len(roles["co"]), counts[3])
    else:
        for (role, offset), count in zip(ROLE_ARRAYS.items(), counts):
            count = min(count, ROLE_CAPACITIES[role])
            roles[role] = [a for a in struct.unpack_from(">%dI" % count, data, offset) if a and not a & 3]
    return dict(counts=dict(zip(("at", "tg", "co", "all"), counts)), roles=roles, base=base, source=source,
                note=note)


def shape_kind(data):
    kind = SHAPE_VTABLES.get(struct.unpack_from(">I", data, 0x114)[0])
    object_kind = OBJECT_VTABLES.get(struct.unpack_from(">I", data, 0x3C)[0])
    if kind and object_kind and kind != object_kind:
        return None
    return kind or object_kind


def _vec(data, offset):
    return struct.unpack_from(">3f", data, offset)


def decode(address):
    """One collider record, or None if it is not a recognised, sane dCcD shape."""
    if not memory.is_valid_address(address, RECORD_SIZE):
        if not memory.is_valid_address(address, 0x12C):
            return None
        data = bytes(memory.read_bytes(address, 0x12C))
    else:
        data = bytes(memory.read_bytes(address, RECORD_SIZE))
    kind = shape_kind(data)
    if kind is None or len(data) < REQUIRED_SIZE[kind]:
        return None
    if kind == "cylinder":
        center = _vec(data, 0x118)
        radius, height = struct.unpack_from(">2f", data, 0x124)
        if not (_finite(center) and 0.01 <= radius <= 100000.0 and 0.01 <= height <= 100000.0):
            return None
        shape = dict(center=center, radius=radius, height=height)
    elif kind == "sphere":
        center = _vec(data, 0x118)
        radius = struct.unpack_from(">f", data, 0x124)[0]
        if not (_finite(center) and 0.01 <= radius <= 100000.0):
            return None
        shape = dict(center=center, radius=radius)
    elif kind == "capsule":
        start, end = _vec(data, 0x118), _vec(data, 0x124)
        radius = struct.unpack_from(">f", data, 0x134)[0]
        if not (_finite(start) and _finite(end) and 0.01 <= radius <= 100000.0):
            return None
        shape = dict(start=start, end=end, radius=radius,
                     center=tuple((a + b) / 2 for a, b in zip(start, end)))
    else:
        points = (_vec(data, 0x12C), _vec(data, 0x138), _vec(data, 0x144))
        if not all(_finite(p) for p in points):
            return None
        shape = dict(points=points, center=tuple(sum(p[i] for p in points) / 3 for i in range(3)))
    at_sprm, at_rprm, at_hit, _vt, at_type = struct.unpack_from(">5I", data, 0x00)
    tg_sprm, tg_rprm = struct.unpack_from(">2I", data, 0x18)
    tg_type, co_sprm, co_rprm = struct.unpack_from(">3I", data, 0x28)
    stts = struct.unpack_from(">I", data, 0x44)[0]
    owner = 0
    if stts and memory.is_valid_address(stts, 0x10):
        owner = memory.read_u32(stts + 0x0C)
        if not memory.is_valid_address(owner, 0x37C):
            owner = 0
    return dict(address=address, kind=kind, shape=shape, owner=owner, stts=stts,
                at_set=bool(at_sprm & 1), tg_set=bool(tg_sprm & 1), co_set=bool(co_sprm & 1),
                at_hit=bool(at_rprm & 1), tg_hit=bool(tg_rprm & 1), co_hit=bool(co_rprm & 1),
                at_hit_obj=at_hit, at_type=at_type, at_power=data[0x14], tg_type=tg_type,
                at_sprm=at_sprm, tg_sprm=tg_sprm, co_sprm=co_sprm, area_flags=struct.unpack_from(">I", data, 0x40)[0])


# Inspector field folders for one collider: (folder, label, offset, type).
RECORD_FIELDS = (
    ("Attack (AT)", "AT sprm (bit 0 = set)", 0x00, "u32"), ("Attack (AT)", "AT rprm (bit 0 = hit)", 0x04, "u32"),
    ("Attack (AT)", "AT hit object", 0x08, "u32"), ("Attack (AT)", "AT type", 0x10, "u32"),
    ("Attack (AT)", "AT power", 0x14, "u8"),
    ("Target (TG)", "TG sprm (bit 0 = set)", 0x18, "u32"), ("Target (TG)", "TG rprm (bit 0 = hit)", 0x1C, "u32"),
    ("Target (TG)", "TG type", 0x28, "u32"),
    ("Push (CO)", "CO sprm", 0x2C, "u32"), ("Push (CO)", "CO rprm (bit 0 = hit)", 0x30, "u32"),
    ("Object", "Area flags", 0x40, "u32"), ("Object", "Stts pointer", 0x44, "u32"),
)
SHAPE_FIELDS = {
    "cylinder": (("Centre X", 0x118), ("Centre Y", 0x11C), ("Centre Z", 0x120), ("Radius", 0x124), ("Height", 0x128)),
    "sphere": (("Centre X", 0x118), ("Centre Y", 0x11C), ("Centre Z", 0x120), ("Radius", 0x124)),
    "capsule": (("Start X", 0x118), ("Start Y", 0x11C), ("Start Z", 0x120), ("End X", 0x124), ("End Y", 0x128),
                ("End Z", 0x12C), ("Radius", 0x134)),
    "triangle": tuple((f"Point {p} {axis}", 0x12C + 12 * p + 4 * i) for p in range(3) for i, axis in enumerate("XYZ")),
}


def record_fields(record):
    """[(folder, label, address, type)] for the Inspector's expanded collider row."""
    base = record["address"]
    rows = [(folder, label, base + offset, kind) for folder, label, offset, kind in RECORD_FIELDS]
    rows += [("Shape (" + record["kind"] + ")", label, base + offset, "f32")
             for label, offset in SHAPE_FIELDS[record["kind"]]]
    return rows


# Decoding is shared by every script that reads colliders in the same game frame (the Inspector and
# the Collision Viewer), keyed on the snapshot hook's hit count: a new count means a new frame.
_decoded = dict(key=None, value=None)
_owner_names = dict(key=None, names={})
_wire_cache = {}


_hold = dict(last=None, frozen=None, keep_last=True)


def freeze():
    """Pin the current collider list (the last non-empty one) until unfreeze()."""
    _hold["frozen"] = _hold["last"]


def unfreeze():
    _hold["frozen"] = None


def frozen():
    return _hold["frozen"] is not None


def set_keep_last(enabled):
    """Keep showing the last non-empty list while the game registers none (default on)."""
    _hold["keep_last"] = bool(enabled)


def _registered(registry):
    return any(registry["roles"].get(role) for role in ("at", "tg", "co"))


def _held_registry(registry):
    """The registry to show: the frozen list, this frame's, or the last non-empty one while empty."""
    if _registered(registry):
        _hold["last"] = dict(registry, frame_hits=_snapshot["last_hits"])
    if _hold["frozen"] is not None:
        return dict(_hold["frozen"], source="frozen", note="frozen list; fields are live")
    if _hold["keep_last"] and not _registered(registry) and _hold["last"] is not None:
        return dict(_hold["last"], source="held",
                    note="nothing registered now (paused?); showing the last colliders, fields live")
    return registry


def read_colliders():
    """Registry plus decoded records: {"counts", "colliders": {address: record}, "roles", "unknown"}.
    Records are shared between callers in the same frame: treat them as read-only."""
    registry = _held_registry(read_registry())
    key = ("snapshot", _snapshot["last_hits"]) if registry["source"] == "snapshot" else None
    if key is not None and _decoded["key"] == key:
        return _decoded["value"]
    colliders, unknown = {}, 0
    for role, addresses in registry["roles"].items():
        for address in addresses:
            record = colliders.get(address)
            if record is None:
                record = decode(address)
                if record is None:
                    unknown += 1
                    continue
                record["roles"] = set()
                colliders[address] = record
            record["roles"].add(role)
    value = dict(counts=registry["counts"], roles=registry["roles"], colliders=colliders, unknown=unknown,
                 base=registry["base"], source=registry["source"], note=registry["note"])
    _decoded.update(key=key, value=value)
    return value


def owner_label(record):
    """The owning actor's name for labels ("(ownerless)" when none); names are re-read every 30 frames."""
    owner = record["owner"]
    if not owner:
        return "(ownerless)"
    key = _snapshot["last_hits"] // 30
    if _owner_names["key"] != key:
        _owner_names.update(key=key, names={})
    names = _owner_names["names"]
    if owner not in names:
        from .actor import Actor
        try:
            names[owner] = Actor(owner).label
        except (RuntimeError, ValueError):
            names[owner] = f"0x{owner:08X}"
    return names[owner]


def wire_positions(record, segments=16):
    """wire_segments flattened to (x0, y0, z0, x1, y1, z1, ...) and the segment count, cached by
    shape: most colliders do not move, so their outlines are not recomputed every frame."""
    shape = record["shape"]
    key = (record["kind"], segments, tuple(sorted(shape.items())))
    cached = _wire_cache.get(key)
    if cached is None:
        if len(_wire_cache) > 4096:
            _wire_cache.clear()
        lines = wire_segments(record, segments)
        cached = _wire_cache[key] = (tuple(v for a, b in lines for v in a + b), len(lines))
    return cached


_fill_cache = {}


def fill_positions(record, segments=16):
    """The collider shape as filled triangles, flattened, and the triangle count (cached by shape)."""
    from . import solids
    shape, kind = record["shape"], record["kind"]
    key = (kind, segments, tuple(sorted(shape.items())))
    cached = _fill_cache.get(key)
    if cached is None:
        if len(_fill_cache) > 4096:
            _fill_cache.clear()
        if kind == "cylinder":
            tris = solids.cylinder(shape["center"], shape["radius"], shape["height"], segments)
        elif kind == "sphere":
            tris = solids.sphere(shape["center"], shape["radius"])
        elif kind == "capsule":
            tris = solids.capsule(shape["start"], shape["end"], shape["radius"], segments)
        else:
            tris = [tuple(shape["points"][:3])]
        cached = _fill_cache[key] = (tuple(v for tri in tris for point in tri for v in point), len(tris))
    return cached


def wire_segments(record, segments=16):
    """Line segments (pairs of points) outlining a collider shape in world space."""
    shape, kind = record["shape"], record["kind"]
    lines = []

    def ring(center, radius, axis_u, axis_v):
        points = [tuple(center[i] + radius * (math.cos(t) * axis_u[i] + math.sin(t) * axis_v[i]) for i in range(3))
                  for t in (2 * math.pi * k / segments for k in range(segments))]
        return points, [(points[k], points[(k + 1) % segments]) for k in range(segments)]

    if kind == "cylinder":
        c, r, h = shape["center"], shape["radius"], shape["height"]
        bottom, bottom_lines = ring(c, r, (1, 0, 0), (0, 0, 1))
        top, top_lines = ring((c[0], c[1] + h, c[2]), r, (1, 0, 0), (0, 0, 1))
        lines += bottom_lines + top_lines + [(bottom[k], top[k]) for k in range(0, segments, segments // 4)]
    elif kind == "sphere":
        c, r = shape["center"], shape["radius"]
        for u, v in (((1, 0, 0), (0, 0, 1)), ((1, 0, 0), (0, 1, 0)), ((0, 1, 0), (0, 0, 1))):
            lines += ring(c, r, u, v)[1]
    elif kind == "capsule":
        a, b, r = shape["start"], shape["end"], shape["radius"]
        axis = tuple(b[i] - a[i] for i in range(3))
        length = math.sqrt(sum(v * v for v in axis)) or 1.0
        axis = tuple(v / length for v in axis)
        helper = (0, 1, 0) if abs(axis[1]) < 0.9 else (1, 0, 0)
        u = (axis[1] * helper[2] - axis[2] * helper[1], axis[2] * helper[0] - axis[0] * helper[2],
             axis[0] * helper[1] - axis[1] * helper[0])
        norm = math.sqrt(sum(x * x for x in u)) or 1.0
        u = tuple(x / norm for x in u)
        v = (axis[1] * u[2] - axis[2] * u[1], axis[2] * u[0] - axis[0] * u[2], axis[0] * u[1] - axis[1] * u[0])
        start_ring, start_lines = ring(a, r, u, v)
        end_ring, end_lines = ring(b, r, u, v)
        lines += start_lines + end_lines + [(start_ring[k], end_ring[k]) for k in range(0, segments, segments // 4)]
        for center in (a, b):
            lines += ring(center, r, axis, u)[1] + ring(center, r, axis, v)[1]
    else:
        p = shape["points"]
        lines += [(p[0], p[1]), (p[1], p[2]), (p[2], p[0])]
    return lines
