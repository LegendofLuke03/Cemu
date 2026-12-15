"""World view of the BotW menu: map collision, actor colliders, map object origins (by type, colour coded), trigger areas (by
type, green while Link is inside), Link's respawn / save / horse points, shrine entrance cylinders and unload radii,
drawn in the game world with Cemu's mesh projector, plus inspecting the object nearest the screen centre.

Camera: the game's sead::LookAtCamera (Camera 0x1046CF88 + 0x14 + 0xC0 -> {?, index, ptr[2]}, see botw.calls). On the
Wii U sead puts the vtable after the data, so the 3x4 view matrix is at +0x00, eye +0x34, target +0x40, up +0x4C.
The projection is found at run time where possible (a float angle followed by its half-angle sine, cosine and tangent,
as sead::PerspectiveProjection keeps them); otherwise the field of view set on the World view page is used.

Data: decode/objects/<map>.json rows [name, position, rotation, scale, hash id, link count, params, links]. Map
collision (the static collision of the map, in parts: terrain heightmap, water, and the static compound layers ground /
objects / trees / climbable walls / other, each made of shapes of some kinds): read from the game's Havok world
(botw.livecollision: the static compounds loaded around Link, decoded a few milliseconds a frame, and the terrain and
water heightfields sampled around Link with guest calls). Coloured by shape kind, by part, or by material (each
triangle's Havok material word, and the terrain's and water's from the game's own lookups). Actor colliders are something else: the rigid bodies of
live actors, read every frame (botw.actors).

Drawing: map collision and actor colliders are drawn only inside the game camera's view frustum, up to the collision
draw distance in front of it (World view page; Cemu culls whole chunks of 64 primitives against the frustum each
frame, so turning the camera costs no upload). Map objects, areas and markers keep the camera's distance (Radius).

Unload radius: an actor unloads when Link is further than its unload distance; actors linked together form a
generation group that loads and unloads as one, with the largest unload distance of its members. The distance comes
from ActorInfo traverseDist, with the shrine values measured by players (DgnObj_EntranceElevator_A_01 64 m,
DgnObj_EntranceElevatorSP 528 m, DLC shrines 1500 m). A shrine can be entered within 100 m of its entrance on the
XZ plane (an infinite vertical cylinder).

Trigger contact: Link's position tested against each area's shape (sphere, box, cylinder, capsule; rotation about Y),
which is the test the game makes for most area and tag actors. Not read from the game's own state.
"""
import colorsys
import heapq
import json
import math
import os
import struct
import time
from array import array
from collections import Counter

from cemu import memory, overlay
from . import calls, game, theme, world
from .actors import BODY_ROLES, ROLE_COLOR, transformed

COLLISION_COLORS = {"hkpBvCompressedMeshShape": 0xFF5FA8D3, "hkpCapsuleShape": 0xFF6FCF7F,
                    "hkpCylinderShape": 0xFFD9B35F, "hkpBoxShape": 0xFFD97F5F, "hkpConvexVerticesShape": 0xFFC77FD9,
                    "hkpSphereShape": 0xFFD9D95F, "TerrainHeightField": 0xFF9CC46A, "Water": 0xFF3F8FFF}
# Map collision parts: (key, label, note); "heightmap" and "water" are sampled, the others are static compound layers
COLLISION_PARTS = (
    ("heightmap", "terrain heightmap", "The ground's heightfield (grass, rock, snow...), sampled every 2 m within "
                                       "96 m of Link (MainField)"),
    ("water", "water surfaces", "Water, hot water, poison, lava and bog: the water heightfield where it is above the "
                                "ground, within 96 m of Link (MainField)"),
    ("ground", "ground meshes", "EntityGround / Smooth / Rough: cliffs, rocks, roads, riverbeds"),
    ("objects", "objects", "EntityObject / GroundObject: ruins, buildings, fences, bridges"),
    ("trees", "trees", "EntityTree: trunks (capsules, cylinders) and canopies"),
    ("climb", "climbable walls", "EntityWallForClimb"),
    ("other", "other layers", "Anything else (shrines and dungeons name theirs differently)"))
PART_COLORS = {"heightmap": 0xFF9CC46A, "water": 0xFF3F8FFF, "ground": 0xFF5FA8D3, "objects": 0xFFD97F5F,
               "trees": 0xFF6FCF7F, "climb": 0xFFC77FD9, "other": 0xFFB0B0B0}
COLLISION_SHAPES = (("hkpBvCompressedMeshShape", "meshes"), ("hkpBoxShape", "boxes"), ("hkpCapsuleShape", "capsules"),
                    ("hkpCylinderShape", "cylinders"), ("hkpConvexVerticesShape", "convex hulls"),
                    ("hkpSphereShape", "spheres"))
SURFACE_KINDS = ("hkpBvCompressedMeshShape", "TerrainHeightField", "Water")    # drawn in GROUP_MESH
COLOR_MODES = ("shape", "part", "material")
SAVE_COLOR = theme.MARK_SAVE
GROUP_MESH, GROUP_COLLIDERS, GROUP_ORIGINS, GROUP_AREAS, GROUP_PICK = 0, 1, 2, 3, 4
GROUP_SPOTS, GROUP_DISCS, GROUP_SHRINES, GROUP_LIVE, GROUP_LIVE_COLLIDERS, GROUP_GROUND = 5, 6, 7, 8, 9, 10
DRAW_GROUPS = frozenset((GROUP_MESH, GROUP_COLLIDERS, GROUP_LIVE_COLLIDERS, 12))   # 12: GROUP_TERRAIN   # drawn up to the draw distance
GROUND_LINK, GROUND_LINK_AIR, GROUND_HORSE = theme.MARK_GROUND, theme.MARK_GROUND_AIR, theme.MARK_HORSE_GROUND
GROUP_TRIANGLE = GROUP_GROUND               # the ground triangle shares the ground markers' group
GROUP_FILL = 11                             # filled live colliders and shrine cylinders (see-through triangles)
GROUP_TERRAIN = 12                          # the terrain heightmap and water around Link (they change on their own)
GROUP_TRIGGER_FILL = 13                     # map trigger + hard-coded wall fills (own opacity; kMeshGroups is 16)
TERRAIN = {"own": True}
COLLISION_PROBLEMS = ("reading the map collision from the game", "no map collision loaded")                     # False on a Cemu with 12 mesh groups: the terrain goes in GROUP_MESH
MATERIAL_COLORS = {"Soil": 0xFFB08850, "Stone": 0xFFB0B0B8, "Sand": 0xFFE8D090, "Metal": 0xFF90A8C0,
                   "Grass": 0xFF6FCF5F, "Wood": 0xFFC08040, "Water": 0xFF4FA8FF, "Snow": 0xFFF0F8FF, "Ice": 0xFFA0E8FF,
                   "Lava": 0xFFFF5020, "Bog": 0xFF708040, "HeavySand": 0xFFD8B060, "WireNet": 0xFF8898A8,
                   "Cloth": 0xFFD080B0, "Glass": 0xFFB8F0F0, "Bone": 0xFFE8E0C8, "Rope": 0xFFB09060,
                   "HeavySnow": 0xFFD0E0FF, "Grudge": 0xFFC03060, "GrudgeSlow": 0xFFA02050, "Barrier": 0xFFFFE060,
                   "AirWall": 0xFFE0E0E0}
SUB_MATERIAL_COLORS = {"Water_Hot": 0xFFFF9F4F, "Water_Poison": 0xFFB04FE0, "Water_Ice": 0xFF9FE8FF,
                       "Bog_Poison": 0xFF8F40A0}         # sub-materials worth their own colour (the rest: the material's)
UNKNOWN_MATERIAL = 0xFF707070                             # material not read yet (terrain and water fill in nearest first)
MATERIAL_LABELS = {}                                      # material word -> (label, colour)


def material_label(word):
    """(label, colour) of a Havok material word: the sub-material where it has a colour of its own (Water_Hot,
    Water_Poison...), else the material."""
    found = MATERIAL_LABELS.get(word)
    if found is None:
        if not word:
            found = ("not read yet", UNKNOWN_MATERIAL)
        else:
            from .groundinfo import describe
            names = describe(word)
            sub = names["sub"]
            found = (sub, SUB_MATERIAL_COLORS[sub]) if sub in SUB_MATERIAL_COLORS else \
                (names["material"], MATERIAL_COLORS.get(names["material"], 0xFFFFFFFF))
        MATERIAL_LABELS[word] = found
    return found
LOAD_MODES = ("radius", "unit")
LABEL_CANDIDATES = 150                       # nearest objects considered for names and the centre pick (reduced from 250)
RING = 12
CONTACT = 0xFF5BE36B                                 # an area Link is inside

# Origin types: (key, label, colour, test(name)) - the first that matches wins
ORIGIN_TYPES = (
    ("enemy", "Enemies", 0xFFE5604F, lambda n: n.startswith(("Enemy_", "Guardian")) or "Enemy" in n.split("_")[0]),
    ("animal", "Animals, insects, fish", 0xFF7FD36B, lambda n: n.startswith(("Animal_", "Insect_", "Fish_"))),
    ("npc", "NPCs", 0xFF6FD3E8, lambda n: n.startswith("Npc_")),
    ("korok", "Koroks", 0xFFB8E85A, lambda n: "Korok" in n or "HiddenKorok" in n),
    ("treasure", "Chests, ore", 0xFFF0A040, lambda n: n.startswith(("TBox_", "Obj_Mineral", "Obj_Treasure"))),
    ("item", "Items, weapons", 0xFFFFD45A, lambda n: n.startswith(("Item_", "Weapon_", "Obj_Item", "Armor_"))),
    ("shrine", "Shrines, dungeon objects", 0xFFC08CF0, lambda n: n.startswith(("DgnObj_", "DgnMrgPrt_", "Dgn"))),
    ("airwall", "Air walls", 0xFFFF7A1A, lambda n: "AirWall" in n),
    ("area", "Areas", 0xFFFFA0C0, lambda n: n.startswith("Area")),
    ("tag", "Tags, links, logic", 0xFF9AA5B4, lambda n: n.endswith("Tag") or n.startswith(("LinkTag", "EfLocater",
                                                                                           "Switch", "Sign"))),
    ("object", "Map objects", 0xFFEFE6D2, lambda n: n.startswith(("Obj_", "FldObj_", "TwnObj_", "FidObj_", "Kibako",
                                                                   "Barrel", "Pot", "BoxWater", "MapObj"))),
    ("other", "Other", 0xFFB0A898, lambda n: True),
)
TYPE_COLOR = {key: color for key, _label, color, _test in ORIGIN_TYPES}
# Trigger kinds (by actor name; the first whose marker is in the name wins, so the specific ones come first), their
# colours (apart from each other, from the live collider roles and from CONTACT green) and labels
AREA_KINDS = (("event", "Event", ("Event",), 0xFFF5F5F5), ("warp", "Warp", ("Warp",), 0xFFFF3DD0),
              ("location", "Location", ("Location",), 0xFF26C6A0), ("bgm", "Music (Bgm)", ("Bgm",), 0xFF7B61FF),
              ("weather", "Weather", ("Weather",), 0xFFE0C89A), ("culling", "Culling", ("Culling",), 0xFF3D5AFE),
              ("airwall", "Air walls", ("AirWall",), 0xFFFF7A1A), ("area", "Other areas", ("Area",), 0xFFFFA0C0),
              ("tag", "Other tags", ("",), 0xFFA8A878))
AREA_COLOR = {key: color for key, _label, _markers, color in AREA_KINDS}
UNLOAD = {"DgnObj_EntranceElevator_A_01": 64.0, "DgnObj_EntranceElevatorSP": 528.0}
SHRINE_ENTRANCES = ("DgnObj_EntranceElevator_A_01", "DgnObj_EntranceElevatorSP")
SHRINE_RADIUS = 100.0
# Live actors never drawn: the game camera's own actor sits at the eye, so its bodies and marker sweep across the view
HIDDEN_ACTORS = frozenset(("GameRomCamera", "GameROMCamera"))
# BaseProc::deleteLater(proc, reason) (FUN_0378A374): refuses a proc already deleting (state +0x54 == 3 or flag bit 0
# of +0x64), sets that bit through the state flag setter (0x0378A1B8) and calls the proc's onDeleteRequested
DELETE_LATER = (0x0378A374, 0x7C0802A6)
PROTECTED_ACTORS = frozenset(("GameROMPlayer", "EventSystemActor", "SignalFlowchart"))


def origin_type(name):
    for key, _label, _color, test in ORIGIN_TYPES:
        if test(name):
            return key
    return "other"


MOVED_AREA = 0.05     # m: a trigger area's live actor this far from its map place is drawn where the actor is


def area_kind(name):
    for key, _label, markers, _color in AREA_KINDS:
        if any(marker in name for marker in markers):
            return key
    return "tag"


def area_color(name):
    return AREA_COLOR[area_kind(name)]


def unload_distance(name, actors):
    if name in UNLOAD:
        return UNLOAD[name]
    if name.startswith("DgnObj_DLC") and "Entrance" in name:
        return 1500.0
    value = actors.get(name, {}).get("traverseDist")
    return float(value) if isinstance(value, (int, float)) and value > 0 else None


def look_at_camera():
    owner = game.pointer(calls.CAMERA)
    if owner is None:
        return None
    holder = owner + 0x14 + 0xC0
    if not memory.is_valid_address(holder, 16):
        return None
    index = memory.read_u32(holder + 4)
    if index == 0xFFFFFFFF:
        return None
    current = game.pointer(holder + 8 + 4 * (index if index < 2 else 0))
    return current if current and memory.is_valid_address(current, 0x58) else None


def view_matrix(camera):
    values = struct.unpack(">12f", memory.read_bytes(camera, 48))
    rows = [values[0:4], values[4:8], values[8:12]]
    for row in rows:
        if not 0.98 <= math.sqrt(sum(v * v for v in row[:3])) <= 1.02:
            return None
    return rows


def eye_of(view):
    """The camera position: -R^T t of the 3x4 view matrix."""
    (a0, a1, a2, a3), (b0, b1, b2, b3), (c0, c1, c2, c3) = view
    return (-(a0 * a3 + b0 * b3 + c0 * c3), -(a1 * a3 + b1 * b3 + c1 * c3), -(a2 * a3 + b2 * b3 + c2 * c3))


NARROW = 0.005          # the narrowest field of view kept once found (the Sheikah Slate scope zooms far below 0.3)


def projection_angle(address, low=0.3):
    """The field of view kept at `address` if it is still a sead projection's angle (followed by the sine, cosine
    and tangent of its half), else None. low: the narrowest angle taken (searches keep 0.3, so a stray small number
    is not taken for a projection; an address already found takes NARROW, for zooming in)."""
    if not address or not memory.is_valid_address(address, 16):
        return None
    angle, sine, cosine, tangent = struct.unpack(">4f", memory.read_bytes(address, 16))
    if not (low < angle < 2.6 and math.isfinite(angle)):
        return None
    half = angle / 2
    tolerance = min(1e-3, half * 0.01)                    # tight enough to mean something at small angles
    if all(abs(value - expect) <= tolerance for value, expect in ((sine, math.sin(half)), (cosine, math.cos(half)),
                                                                  (tangent, math.tan(half)))):
        return angle
    return None


def find_fovy_address(camera):
    """Where the game keeps the field of view of the projection near the camera (read again every frame: BotW
    widens and narrows it while sprinting, gliding, falling and aiming), or None."""
    owner = game.pointer(calls.CAMERA)
    candidates = [address for address in (owner, camera) if address]
    for base in list(candidates):
        if memory.is_valid_address(base, 0x400):
            words = struct.unpack(">256I", memory.read_bytes(base, 0x400))
            candidates += [w for w in words[:96] if 0x10000000 <= w < 0xC0000000 and not w & 3]
    seen = set()
    for base in candidates[:80]:
        if base in seen or not memory.is_valid_address(base, 0x200):
            continue
        seen.add(base)
        values = struct.unpack(">128f", memory.read_bytes(base, 0x200))
        for i in range(len(values) - 3):
            angle = values[i]
            if 0.3 < angle < 2.6 and math.isfinite(angle):
                half = angle / 2
                expect = (math.sin(half), math.cos(half), math.tan(half))
                if all(abs(values[i + 1 + k] - expect[k]) < 1e-3 for k in range(3)):
                    return base + 4 * i
    return None


def find_fovy(camera):
    """The vertical field of view in radians if a sead projection is found near the camera, else None."""
    owner = game.pointer(calls.CAMERA)
    candidates = [address for address in (owner, camera) if address]
    for base in list(candidates):
        if memory.is_valid_address(base, 0x400):
            words = struct.unpack(">256I", memory.read_bytes(base, 0x400))
            candidates += [w for w in words[:96] if 0x10000000 <= w < 0xC0000000 and not w & 3]
    seen = set()
    for base in candidates[:80]:
        if base in seen or not memory.is_valid_address(base, 0x200):
            continue
        seen.add(base)
        values = struct.unpack(">128f", memory.read_bytes(base, 0x200))
        for i in range(len(values) - 3):
            angle = values[i]
            if 0.3 < angle < 2.0 and math.isfinite(angle):
                half = angle / 2
                expect = (math.sin(half), math.cos(half), math.tan(half))
                if all(abs(values[i + 1 + k] - expect[k]) < 1e-3 for k in range(3)):
                    return angle
    return None


def projection(fovy, aspect=16 / 9, near=0.1, far=30000.0, shift=(0.0, 0.0)):
    """A perspective projection (row major, camera looking down -Z). shift: the frustum's sideways / upward offset in
    normalised screen units (x right, y up), as the game's own matrix has it in its third column."""
    f = 1.0 / math.tan(fovy / 2)
    return [f / aspect, 0, -shift[0], 0, 0, f, -shift[1], 0, 0, 0, (far + near) / (near - far),
            2 * far * near / (near - far), 0, 0, -1, 0]


def game_matrix(angle_address, offset):
    """The 16 floats of the game's projection matrix `offset` bytes before its field of view, if they still look like
    a perspective projection (row w = 0 0 -1 0, no skew), else None."""
    start = angle_address - offset
    if offset is None or not memory.is_valid_address(start, 64):
        return None
    m = struct.unpack(">16f", memory.read_bytes(start, 64))
    if not all(math.isfinite(v) for v in m) or abs(m[14] + 1.0) > 1e-4 or abs(m[12]) > 1e-4 or abs(m[13]) > 1e-4 \
            or abs(m[15]) > 1e-4 or abs(m[1]) > 1e-4 or abs(m[4]) > 1e-4 or not 0.0 < m[0] < m[5]:
        return None
    return list(m)


def game_near_far(angle_address):
    """(near, far) sead keeps just before the field of view, or None."""
    if not memory.is_valid_address(angle_address - 8, 8):
        return None
    near, far = struct.unpack(">2f", memory.read_bytes(angle_address - 8, 8))
    return (near, far) if math.isfinite(near) and math.isfinite(far) and 0.0 < near < far < 1e7 else None


def game_projection_shape(angle_address, known=None, low=0.3, exact=False):
    """(aspect, shift x, shift y, where) of the game's projection whose field of view is at `angle_address`, read
    from its own projection matrix (sead keeps it before the angle: rows x, y, z, w; row w = 0 0 -1 0), else from the
    aspect word after the angle's tangent, else None. The matrix nearest before the angle whose y scale is the live
    field of view's is taken: other projections (other cameras, shadows, the map) sit close by in memory with their
    own aspect, and the first matrix found from further back can be one of theirs. A matrix within 2x is taken only
    when none matches (the game has changed the angle and not rebuilt its matrix yet). known: the matrix's offset
    found before (tried first)."""
    angle = projection_angle(angle_address, low)
    if angle is None:
        return None
    f = 1.0 / math.tan(angle / 2)
    start = angle_address - 0x140
    if memory.is_valid_address(start, 0x140):
        values = struct.unpack(">80f", memory.read_bytes(start, 0x140))
        order = list(range(80 - 16, -1, -1))                     # nearest the angle first
        if known is not None and 0 <= (0x140 - known) // 4 <= 80 - 16:
            order.insert(0, (0x140 - known) // 4)
        loose = None
        for i in order:
            m = values[i:i + 16]
            if not all(math.isfinite(v) for v in m):
                continue
            if abs(m[14] + 1.0) > 1e-4 or abs(m[12]) > 1e-4 or abs(m[13]) > 1e-4 or abs(m[15]) > 1e-4:
                continue
            if abs(m[1]) > 1e-4 or abs(m[4]) > 1e-4 or not 0.0 < m[0] < m[5] or abs(m[2]) > 1.0 or abs(m[6]) > 1.0:
                continue
            if not 1.3 <= m[5] / m[0] <= 4.0:                     # narrower than 4:3: not the screen's view
                continue
            found = (m[5] / m[0], -m[2], -m[6], 0x140 - 4 * i)
            if abs(m[5] - f) <= 0.01 * f:
                return found
            if loose is None and 0.5 * f < m[5] < 2.0 * f:
                loose = found
        if loose is not None and not exact:
            return loose
    if exact:                     # only a matrix that matches the live field of view
        return None
    if memory.is_valid_address(angle_address + 16, 4):
        aspect = struct.unpack(">f", memory.read_bytes(angle_address + 16, 4))[0]
        if math.isfinite(aspect) and 1.0 <= aspect <= 3.0:
            return aspect, 0.0, 0.0, None
    return None


# Collision draw distance: the map collision and actor collider groups are drawn only inside the game camera's view
# frustum, up to DRAW["distance"] m in front of it (Cemu skips whole chunks of 64 primitives outside it each frame;
# a Cemu build without per-group max_distance draws them up to the camera's max_distance as before).
DRAW = {"distance": 300.0, "supported": True, "occluder": True, "set_distance": True}
LAST_UPLOAD = {}               # collision group -> (positions, colors, lines, on_top, options): re-sent on a new distance
DISTANCE_DIRTY = set()         # DRAW_GROUPS that still need their max_distance refreshed (one group a frame)
MAX_PRIMITIVES = 2000000       # Cemu's limit for a mesh group and for the occluder (triangles)
CAMERA_DISTANCE_CAP = 12000.0  # mesh_camera depth cull; object Radius may be larger for selection only
BROKEN = set()                 # mesh groups already reported with a partial primitive
SHOWING = set()                # mesh groups whose last upload had something in it (WorldView.sweep clears them)
COLLISION_BUILD_BUDGET = 0.008 # seconds of merge+upload work a frame (script watchdog is 250 ms)


def upload(group, positions, colors, lines=False, on_top=False, **options):
    """overlay.mesh, but a trailing partial line or triangle (a layer that added an odd number of points) is dropped
    and reported once per group instead of the whole upload failing with ValueError."""
    per = 6 if lines else 9
    extra = len(positions) % per
    if extra:
        vertices = len(positions) // 3
        if group not in BROKEN:
            BROKEN.add(group)
            print(f"botw_menu: world view mesh group {group} had {len(positions)} floats (not whole "
                  f"{'lines' if lines else 'triangles'}); the last {extra} were dropped")
        positions = positions[:len(positions) - extra]
        if len(colors) == vertices:
            colors = colors[:len(positions) // 3]
        elif len(colors) > max(1, len(positions) // per):
            colors = colors[:max(1, len(positions) // per)]
    if len(positions) > per * MAX_PRIMITIVES:               # Cemu refuses more: keep the first ones
        if (group, "limit") not in BROKEN:
            BROKEN.add((group, "limit"))
            print(f"botw_menu: world view mesh group {group} had {len(positions) // per} primitives; only the "
                  f"first {MAX_PRIMITIVES} are drawn")
        if len(colors) == len(positions) // 3:              # a colour per vertex
            colors = colors[:per * MAX_PRIMITIVES // 3]
        elif len(colors) > 1:                               # a colour per primitive
            colors = colors[:MAX_PRIMITIVES]
        positions = positions[:per * MAX_PRIMITIVES]
    if group in DRAW_GROUPS:
        LAST_UPLOAD[group] = (positions, colors, lines, on_top, dict(options)) if len(positions) else None
        DISTANCE_DIRTY.discard(group)
        if DRAW["supported"]:
            try:
                overlay.mesh(group, positions, colors, lines=lines, on_top=on_top, max_distance=DRAW["distance"],
                             **options)
            except TypeError:                         # an older Cemu: no per-group draw distance
                DRAW["supported"] = False
            except ValueError as problem:             # e.g. bad max_distance / primitive limit
                if (group, "upload") not in BROKEN:
                    BROKEN.add((group, "upload"))
                    print(f"botw_menu: world view mesh group {group}: {problem}")
                return
            else:
                options = None
    if options is not None:
        try:
            overlay.mesh(group, positions, colors, lines=lines, on_top=on_top, **options)
        except ValueError as problem:
            if (group, "upload") not in BROKEN:
                BROKEN.add((group, "upload"))
                print(f"botw_menu: world view mesh group {group}: {problem}")
            return
    if len(positions):
        SHOWING.add(group)
    else:
        SHOWING.discard(group)


def _finite_distance(distance, fallback=300.0):
    try:
        value = float(distance)
    except (TypeError, ValueError):
        return fallback
    return value if math.isfinite(value) and value >= 0.0 else fallback


def set_draw_distance(distance):
    """A new collision draw distance. Prefer a cheap native distance update; otherwise refresh one cached group
    per frame so enabling Map collision never re-uploads every mesh in one go (that hit the 250 ms script limit)."""
    distance = _finite_distance(distance, DRAW["distance"])
    if distance == DRAW["distance"]:
        return
    DRAW["distance"] = distance
    if not DRAW["supported"]:
        return
    setter = getattr(overlay, "mesh_set_distance", None)
    if DRAW["set_distance"] and callable(setter):
        try:
            for group, last in list(LAST_UPLOAD.items()):
                if last is not None:
                    setter(group, distance)
            DISTANCE_DIRTY.clear()
            return
        except TypeError:
            DRAW["set_distance"] = False
        except ValueError as problem:
            print(f"botw_menu: collision draw distance {distance}: {problem}")
            return
    DISTANCE_DIRTY.update(group for group, last in LAST_UPLOAD.items() if last is not None)


def flush_draw_distance(budget=0.006):
    """Re-upload at most a few DRAW_GROUPS with the current draw distance (fallback when mesh_set_distance is missing)."""
    if not DISTANCE_DIRTY:
        return
    ends = time.perf_counter() + budget
    for group in list(DISTANCE_DIRTY):
        last = LAST_UPLOAD.get(group)
        DISTANCE_DIRTY.discard(group)
        if last is None:
            continue
        positions, colors, lines, on_top, options = last
        upload(group, positions, colors, lines=lines, on_top=on_top, **options)
        if time.perf_counter() >= ends:
            break


def clear_groups(groups):
    """Upload nothing to these mesh groups (only the ones that show something)."""
    for group in [g for g in groups if g in SHOWING]:
        upload(group, array("f"), array("I", [0xFFFFFFFF]), lines=True)


def ring_lines(centre, radius, out, axes=(0, 1, 2), segments=RING):
    """Circles of `radius` around `centre`: axis 0 in XY, 1 in XZ (horizontal), 2 in YZ. Returns the line count."""
    x, y, z = centre
    for axis in axes:
        for i in range(segments):
            a0, a1 = 2 * math.pi * i / segments, 2 * math.pi * (i + 1) / segments
            for angle in (a0, a1):
                c, s = math.cos(angle) * radius, math.sin(angle) * radius
                out.extend((x + c, y + s, z) if axis == 0 else (x + c, y, z + s) if axis == 1 else (x, y + c, z + s))
    return len(axes) * segments


def arrow_lines(at, degrees, length, out):
    """An arrow on the ground from `at` towards a yaw (degrees; 0: +Z, 90: +X, the game's facing). Returns the
    number of lines added."""
    yaw = math.radians(degrees)
    fx, fz = math.sin(yaw), math.cos(yaw)
    x, y, z = at
    tip = (x + fx * length, y, z + fz * length)
    head = length * 0.35
    out.extend((x, y, z, *tip))
    for side in (-1, 1):                          # the two barbs, 30 degrees off the shaft
        bx = math.sin(yaw + math.pi + side * 0.52) * head
        bz = math.cos(yaw + math.pi + side * 0.52) * head
        out.extend((*tip, tip[0] + bx, y, tip[2] + bz))
    return 3


def box_lines(centre, half, yaw, out):
    cx, cy, cz = centre
    hx, hy, hz = half
    c, s = math.cos(yaw), math.sin(yaw)
    corners = []
    for dx, dy, dz in ((-1, -1, -1), (1, -1, -1), (1, -1, 1), (-1, -1, 1), (-1, 1, -1), (1, 1, -1), (1, 1, 1),
                       (-1, 1, 1)):
        x, z = dx * hx, dz * hz
        corners.append((cx + x * c + z * s, cy + dy * hy, cz - x * s + z * c))
    for a, b in ((0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4), (0, 4), (1, 5), (2, 6), (3, 7)):
        out.extend(corners[a])
        out.extend(corners[b])
    return 12


def cylinder_lines(centre, radius, bottom, top, out, segments=24, verticals=8):
    """A vertical cylinder from y = bottom to y = top: rings at both ends and the middle, and vertical lines."""
    x, _y, z = centre
    count = 0
    for height in (bottom, (bottom + top) / 2, top):
        count += ring_lines((x, height, z), radius, out, (1,), segments)
    for i in range(verticals):
        angle = 2 * math.pi * i / verticals
        px, pz = x + math.cos(angle) * radius, z + math.sin(angle) * radius
        out.extend((px, bottom, pz, px, top, pz))
        count += 1
    return count


# ------------------------------------------------------------------ the shield-surf board (SurfingCharacter body)
BOARD_SHAPE, BOARD_GHOST, BOARD_CAPPED = 0xFFFF5FD2, 0xFF8A3A78, 0xFFFF3030
BOARD_AXES = (0xFFFF4545, 0xFF45E845, 0xFF4F8CFF)          # its local X, Y, Z
BOARD_SPIN, BOARD_VELOCITY, BOARD_POSE, BOARD_LINK = 0xFFFFA126, 0xFFFFF04A, 0xFFFFFFFF, 0xFF7A7A7A
BOARD_PARTS = (                     # (key, Player page label, swatch, note): each can be shown on its own
    ("shape", "Capsule", BOARD_SHAPE, "Its collision shape (Havok capsule r 0.55); red at the Skew Cap"),
    ("axes", "Axes", BOARD_AXES[1], "Its local X (red), Y (green), Z (blue) from the centre of mass"),
    ("spin", "Spin arrow + arc", BOARD_SPIN, "Along the spin axis, longer the faster; the arc turns the way it spins"),
    ("ghost", "Next snap ghost", BOARD_GHOST, "The capsule one more step of spin on: where the next snap turns it"),
    ("velocity", "Velocity", BOARD_VELOCITY, "Its linear velocity: a quarter second of travel"),
    ("pose", "Shield Tilt up", BOARD_POSE, "The stored surf pose's up axis (surf object +0x18)"),
    ("link", "Line to Link", BOARD_LINK, "From the frozen board to Link when it is over 2 m away"),
    ("labels", "Text labels", 0xFFE8E8E8, "Values written beside the parts that are on: spin (deg/frame, direction, "
                                          "rad/s), the next snap's turn, velocity, Shield Tilt, the cap, distance"))


def _add(a, b, scale=1.0):
    return (a[0] + b[0] * scale, a[1] + b[1] * scale, a[2] + b[2] * scale)


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _unit(v):
    length = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    return (v[0] / length, v[1] / length, v[2] / length) if length > 1e-9 else None


def perpendiculars(axis):
    """Two unit vectors at right angles to a unit axis and to each other (p, axis x p)."""
    other = (0.0, 1.0, 0.0) if abs(axis[1]) < 0.9 else (1.0, 0.0, 0.0)
    p = _unit(_cross(other, axis))
    return p, _cross(axis, p)


def rotate(axis, angle, v):
    """v turned by `angle` radians about a unit axis (right hand)."""
    c, s = math.cos(angle), math.sin(angle)
    k_v = _cross(axis, v)
    dot = axis[0] * v[0] + axis[1] * v[1] + axis[2] * v[2]
    return tuple(v[i] * c + k_v[i] * s + axis[i] * dot * (1.0 - c) for i in range(3))


def arrow3d_lines(start, tip, out, head=0.25):
    """A shaft from start to tip and four barbs. Returns the line count."""
    axis = _unit(tuple(t - s for s, t in zip(start, tip)))
    out.extend((*start, *tip))
    if axis is None:
        return 1
    p, q = perpendiculars(axis)
    for side in (p, q, tuple(-v for v in p), tuple(-v for v in q)):
        out.extend((*tip, *_add(_add(tip, axis, -head), side, head * 0.45)))
    return 5


def arc_lines(centre, axis, radius, out, sweep=5.2, segments=20):
    """An arc around a unit axis turning the right-hand way, with an arrowhead at its end. Returns the line count."""
    p, q = perpendiculars(axis)
    point = lambda a: _add(_add(centre, p, radius * math.cos(a)), q, radius * math.sin(a))
    for i in range(segments):
        out.extend((*point(sweep * i / segments), *point(sweep * (i + 1) / segments)))
    end = point(sweep)
    tangent = _add(_add((0.0, 0.0, 0.0), p, -math.sin(sweep)), q, math.cos(sweep))
    outward = _add(_add((0.0, 0.0, 0.0), p, math.cos(sweep)), q, math.sin(sweep))
    head = radius * 0.3
    for side in (-1, 1):
        out.extend((*end, *_add(_add(end, tangent, -head), outward, side * head * 0.5)))
    return segments + 2


def shape_lines(shape, place, out, segments=16):
    """A Havok shape's wireframe; `place` maps a point in the body's space to the world. shape: ("sphere", r),
    ("capsule", r, a, b) or ("box", r, half). Returns the line count."""
    def circle(centre, u, v, radius, start=0.0, sweep=2 * math.pi):
        for i in range(segments):
            a0, a1 = start + sweep * i / segments, start + sweep * (i + 1) / segments
            for a in (a0, a1):
                out.extend(place(_add(_add(centre, u, radius * math.cos(a)), v, radius * math.sin(a))))
        return segments

    kind, radius = shape[0], shape[1]
    x, y, z = (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)
    if kind == "box":
        hx, hy, hz = (h + radius for h in shape[2])
        corners = [(sx * hx, sy * hy, sz * hz) for sx, sy, sz in ((-1, -1, -1), (1, -1, -1), (1, -1, 1), (-1, -1, 1),
                                                                   (-1, 1, -1), (1, 1, -1), (1, 1, 1), (-1, 1, 1))]
        for a, b in ((0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4), (0, 4), (1, 5), (2, 6), (3, 7)):
            out.extend(place(corners[a]))
            out.extend(place(corners[b]))
        return 12
    a, b = (shape[2], shape[3]) if kind == "capsule" else ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
    axis = _unit(tuple(j - i for i, j in zip(a, b)))
    if axis is None:                                   # a sphere (or a capsule of no length)
        return circle(a, x, y, radius) + circle(a, x, z, radius) + circle(a, y, z, radius)
    p, q = perpendiculars(axis)
    count = circle(a, p, q, radius) + circle(b, p, q, radius) + circle(_add(a, tuple(j - i for i, j in zip(a, b)),
                                                                              0.5), p, q, radius)
    for side in (p, q):                                # the end caps: half circles over each end
        count += circle(b, side, axis, radius, 0.0, math.pi)
        count += circle(a, side, axis, radius, math.pi, math.pi)
    for side in (p, q, tuple(-v for v in p), tuple(-v for v in q)):
        out.extend(place(_add(a, side, radius)))
        out.extend(place(_add(b, side, radius)))
    return count + 4


LOCAL_SHAPES = {}                      # (shape, segments) -> its wireframe in the body's space (xs, ys, zs)


def local_shape(shape, segments):
    """A board shape's wireframe end points in its body's own space, built once (shape_lines through no transform)."""
    key = (shape, segments)
    points = LOCAL_SHAPES.get(key)
    if points is None:
        flat = array("f")
        shape_lines(shape, lambda p: p, flat, segments)
        if len(LOCAL_SHAPES) > 32:
            LOCAL_SHAPES.clear()
        points = LOCAL_SHAPES[key] = (flat[0::3], flat[1::3], flat[2::3])
    return points


LABEL_HUES = (0.0, 0.045, -0.045)       # hue steps (of a full turn) for labels sharing a line colour
_SHADES = {}


def label_shade(rgb, index):
    """Text colour for a label beside a line of colour rgb (0xRRGGBB): 35% toward white, its hue turned by
    LABEL_HUES[index % 3] (grey lines only lighten), opaque."""
    key = (rgb, index % len(LABEL_HUES))
    shade = _SHADES.get(key)
    if shade is None:
        r, g, b = ((rgb >> 16) & 0xFF) / 255.0, ((rgb >> 8) & 0xFF) / 255.0, (rgb & 0xFF) / 255.0
        h, s, v = colorsys.rgb_to_hsv(r, g, b)
        r, g, b = colorsys.hsv_to_rgb((h + LABEL_HUES[key[1]]) % 1.0, s, v)
        r, g, b = (round(255 * (c + (1.0 - c) * 0.35)) for c in (r, g, b))
        shade = _SHADES[key] = 0xFF000000 | (r << 16) | (g << 8) | b
    return shade


def board_lines(board, out, colors, link=None, step=1.0 / 30.0, parts=None, labels=None):
    """The SurfingCharacter rigid body (botw.body.Body.board()) in the world: its collision shape (pink; red while
    the spin is at the cap), its axes at the centre of mass (red X, green Y, blue Z), the angular velocity (orange
    arrow along the spin axis, longer the faster, with an arc showing the way it turns), the shape after one more
    step of that spin (dim pink: where the next snap turns it), the linear velocity (yellow, a quarter second of
    travel), the stored surf pose's up axis (white) and a grey line to Link when the frozen board is away from him.
    `parts`: {BOARD_PARTS key: shown} (missing keys are shown). `labels`: a list that gets (world point, colour, text)
    for the text beside each part (with the "labels" part on)."""
    shown = (lambda key: True) if parts is None else (lambda key: parts.get(key, True))

    def label(point, color, text):
        if labels is not None and shown("labels"):
            labels.append((point, color, text))
    cols, origin, centre = board["columns"], board["position"], board["centre"]

    def place(p):
        return tuple(origin[i] + cols[0][i] * p[0] + cols[1][i] * p[1] + cols[2][i] * p[2] for i in range(3))

    shape = board.get("shape") or ("sphere", board.get("radius") or 0.5)
    spin = board["spin"]
    rate = math.sqrt(sum(v * v for v in spin))
    cap = board.get("cap")
    capped = bool(cap) and rate >= cap * 0.995
    top = place((0.0, max(shape[3][1], shape[2][1]) + shape[1], 0.0) if shape[0] == "capsule" else (0.0, shape[1], 0.0))
    if shown("shape"):                                 # built once, placed in C (actors.transformed)
        points = local_shape(shape, 16)
        out.extend(transformed(points, *cols[0], *cols[1], *cols[2], *origin))
        colors.extend([BOARD_CAPPED if capped else BOARD_SHAPE] * (len(points[0]) // 2))
        text = "SurfingCharacter " + (f"{shape[0]} r {shape[1]:.2f} m" if board.get("shape") else "(shape ?)")
        if cap:
            text += f"  cap {math.degrees(cap * step):.1f}\u00b0/f" + ("  AT CAP" if capped else "")
        label(top, BOARD_CAPPED if capped else BOARD_SHAPE, text)
    if shown("axes"):
        for i, color in enumerate(BOARD_AXES):
            tip = _add(centre, cols[i], 1.0)
            out.extend((*centre, *tip))
            colors.append(color)
            label(tip, color, "XYZ"[i])
    axis = _unit(spin)
    if axis is not None and rate * step > math.radians(0.05):
        if shown("spin"):
            per_frame = math.degrees(rate * step)
            length = min(8.0, 0.6 + per_frame * 0.04)
            count = arrow3d_lines(centre, _add(centre, axis, length), out, head=min(0.45, 0.15 + length * 0.08))
            count += arc_lines(_add(centre, axis, min(length * 0.5, 0.8)), axis, 0.75, out)
            colors.extend([BOARD_CAPPED if capped else BOARD_SPIN] * count)
            direction = math.degrees(math.atan2(-spin[2], spin[0])) if math.hypot(spin[0], spin[2]) > 1e-5 else 0.0
            direction = round(direction, 1) + 0.0          # no "-0.0"
            label(_add(centre, axis, length), BOARD_CAPPED if capped else BOARD_SPIN,
                  f"Skew {per_frame:.1f}\u00b0/f  dir {direction:.1f}\u00b0  ({rate:.1f} rad/s)")
        turn = rate * step

        if shown("ghost"):                             # the spin's turn folded into the body's matrix
            points = local_shape(shape, 12)
            turned = [rotate(axis, turn, column) for column in cols]
            moved = _add(centre, rotate(axis, turn, tuple(origin[i] - centre[i] for i in range(3))))
            out.extend(transformed(points, *turned[0], *turned[1], *turned[2], *moved))
            colors.extend([BOARD_GHOST] * (len(points[0]) // 2))
            ghost_top = _add(centre, rotate(axis, turn, tuple(top[i] - centre[i] for i in range(3))))
            label(ghost_top, BOARD_GHOST, f"next snap +{math.degrees(turn):.1f}\u00b0")
    velocity = board["velocity"]
    speed = math.sqrt(sum(v * v for v in velocity))
    if speed > 0.05 and shown("velocity"):
        scale = min(0.25, 12.0 / speed)
        colors.extend([BOARD_VELOCITY] * arrow3d_lines(centre, _add(centre, velocity, scale), out))
        label(_add(centre, velocity, scale), BOARD_VELOCITY, f"{speed:.2f} m/s")
    up = board.get("pose_up")
    if up and _unit(up) and shown("pose"):
        n = _unit(up)
        out.extend((*origin, *_add(origin, n, 1.8)))
        colors.append(BOARD_POSE)
        tilt = math.degrees(math.acos(max(-1.0, min(1.0, n[1]))))
        toward = math.degrees(math.atan2(n[0], n[2])) if math.hypot(n[0], n[2]) > 1e-5 else 0.0
        label(_add(origin, n, 1.8), BOARD_POSE, f"Tilt {tilt:.1f}\u00b0  dir {round(toward)}\u00b0")
    if link is not None and math.dist(link, origin) > 2.0 and shown("link"):
        out.extend((*link, *origin))
        colors.append(BOARD_LINK)
        label(tuple((a + b) / 2 for a, b in zip(link, origin)), BOARD_LINK, f"board {math.dist(link, origin):.1f} m")


def box_triangles(centre, half, yaw, out):
    cx, cy, cz = centre
    hx, hy, hz = half
    c, s = math.cos(yaw), math.sin(yaw)
    corners = []
    for dx, dy, dz in ((-1, -1, -1), (1, -1, -1), (1, -1, 1), (-1, -1, 1), (-1, 1, -1), (1, 1, -1), (1, 1, 1),
                       (-1, 1, 1)):
        x, z = dx * hx, dz * hz
        corners.append((cx + x * c + z * s, cy + dy * hy, cz - x * s + z * c))
    for face in ((0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):
        p, q, r, t = (corners[i] for i in face)
        out.extend((*p, *q, *r, *p, *r, *t))
    return 12


def cylinder_triangles(centre, radius, bottom, top, out, segments=16):
    """A vertical cylinder's side and end discs."""
    x, _y, z = centre
    for i in range(segments):
        a0, a1 = 2 * math.pi * i / segments, 2 * math.pi * (i + 1) / segments
        p0 = (x + math.cos(a0) * radius, z + math.sin(a0) * radius)
        p1 = (x + math.cos(a1) * radius, z + math.sin(a1) * radius)
        out.extend((p0[0], bottom, p0[1], p1[0], bottom, p1[1], p1[0], top, p1[1],
                    p0[0], bottom, p0[1], p1[0], top, p1[1], p0[0], top, p0[1],
                    x, bottom, z, p0[0], bottom, p0[1], p1[0], bottom, p1[1],
                    x, top, z, p1[0], top, p1[1], p0[0], top, p0[1]))
    return 4 * segments


def sphere_triangles(centre, radius, out, rings=6, segments=12):
    x, y, z = centre

    def point(i, j):
        theta, phi = math.pi * i / rings, 2 * math.pi * j / segments
        return (x + radius * math.sin(theta) * math.cos(phi), y + radius * math.cos(theta),
                z + radius * math.sin(theta) * math.sin(phi))
    for i in range(rings):
        for j in range(segments):
            a, b, c, d = point(i, j), point(i + 1, j), point(i + 1, j + 1), point(i, j + 1)
            out.extend((*a, *b, *c, *a, *c, *d))
    return 2 * rings * segments


def disc_triangles(centre, radius, out, segments=12):
    x, y, z = centre
    for i in range(segments):
        a0, a1 = 2 * math.pi * i / segments, 2 * math.pi * (i + 1) / segments
        out.extend((x, y, z, x + math.cos(a0) * radius, y, z + math.sin(a0) * radius,
                    x + math.cos(a1) * radius, y, z + math.sin(a1) * radius))
    return segments


def tuple_shape_fill(shape, columns, origin, out):
    """Triangles of a board-style shape (("sphere", r), ("capsule", r, a, b) or ("box", r, half)) placed by its
    body's columns and origin. Returns the count."""
    from .actors import box_fill, sphere_fill, tube_fill
    kind, radius = shape[0], shape[1]
    if kind == "box":
        hx, hy, hz = (h + radius for h in shape[2])
        corners = [tuple(origin[i] + columns[0][i] * sx * hx + columns[1][i] * sy * hy + columns[2][i] * sz * hz
                         for i in range(3))
                   for sx, sy, sz in ((-1, -1, -1), (1, -1, -1), (1, -1, 1), (-1, -1, 1),
                                      (-1, 1, -1), (1, 1, -1), (1, 1, 1), (-1, 1, 1))]
        return box_fill(corners, out)
    if kind == "capsule":
        a, b = shape[2], shape[3]
        return (tube_fill(columns, origin, a, b, radius, out, caps=False)
                + sphere_fill(columns, origin, a, radius, out) + sphere_fill(columns, origin, b, radius, out))
    return sphere_fill(columns, origin, (0.0, 0.0, 0.0), radius, out)


def quad_fill(corners, out):
    """Two triangles of a flat quad (corners in order)."""
    p, q, r, t = corners
    out.extend((*p, *q, *r, *p, *r, *t))
    return 2


FILL_ALPHA = 0x58000000            # see-through fills


def scale3(value):
    return list(value) if isinstance(value, list) else [float(value)] * 3


def yaw_of(rotation):
    """A placement's turn about Y in radians (map units keep radians)."""
    return float((rotation[1] if isinstance(rotation, list) else rotation) or 0.0)


def place_local(rotation, centre, point):
    """A point in a shape's own space placed in the world: rotation (3x3 rows) then centre."""
    r = rotation
    return (centre[0] + r[0][0] * point[0] + r[0][1] * point[1] + r[0][2] * point[2],
            centre[1] + r[1][0] * point[0] + r[1][1] * point[1] + r[1][2] * point[2],
            centre[2] + r[2][0] * point[0] + r[2][1] * point[1] + r[2][2] * point[2])


BOX_CORNERS = ((-1, -1, -1), (1, -1, -1), (1, -1, 1), (-1, -1, 1), (-1, 1, -1), (1, 1, -1), (1, 1, 1), (-1, 1, 1))


def area_lines(shape, centre, half, rotation, out, segments=16, verticals=6):
    """An area shape's wireframe, turned by its full rotation. Box: half extents; Cylinder / Capsule: radius half x,
    from -half y to +half y along its own Y (Hemisphere: 0 to +half y); Sphere: radius half x. Returns the count."""
    if shape == "Sphere":
        return ring_lines(centre, half[0], out)
    if shape == "Box":
        corners = [place_local(rotation, centre, (dx * half[0], dy * half[1], dz * half[2]))
                   for dx, dy, dz in BOX_CORNERS]
        for a, b in ((0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4), (0, 4), (1, 5), (2, 6), (3, 7)):
            out.extend(corners[a])
            out.extend(corners[b])
        return 12
    radius, bottom, top = half[0], (0.0 if shape == "Hemisphere" else -half[1]), half[1]
    count = 0
    for height in (bottom, (bottom + top) / 2, top):
        for i in range(segments):
            for k in (i, i + 1):
                angle = 2 * math.pi * k / segments
                out.extend(place_local(rotation, centre, (math.cos(angle) * radius, height,
                                                          math.sin(angle) * radius)))
            count += 1
    for i in range(verticals):
        angle = 2 * math.pi * i / verticals
        x, z = math.cos(angle) * radius, math.sin(angle) * radius
        out.extend(place_local(rotation, centre, (x, bottom, z)))
        out.extend(place_local(rotation, centre, (x, top, z)))
        count += 1
    return count


def area_triangles(shape, centre, half, rotation, out, segments=16):
    """The filled version of area_lines. Returns the triangle count."""
    if shape == "Sphere":
        return sphere_triangles(centre, half[0], out)
    if shape == "Box":
        corners = [place_local(rotation, centre, (dx * half[0], dy * half[1], dz * half[2]))
                   for dx, dy, dz in BOX_CORNERS]
        for face in ((0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):
            p, q, r, t = (corners[i] for i in face)
            out.extend((*p, *q, *r, *p, *r, *t))
        return 12
    radius, bottom, top = half[0], (0.0 if shape == "Hemisphere" else -half[1]), half[1]
    low, high = place_local(rotation, centre, (0.0, bottom, 0.0)), place_local(rotation, centre, (0.0, top, 0.0))
    for i in range(segments):
        a0, a1 = 2 * math.pi * i / segments, 2 * math.pi * (i + 1) / segments
        p0b = place_local(rotation, centre, (math.cos(a0) * radius, bottom, math.sin(a0) * radius))
        p1b = place_local(rotation, centre, (math.cos(a1) * radius, bottom, math.sin(a1) * radius))
        p0t = place_local(rotation, centre, (math.cos(a0) * radius, top, math.sin(a0) * radius))
        p1t = place_local(rotation, centre, (math.cos(a1) * radius, top, math.sin(a1) * radius))
        out.extend((*p0b, *p1b, *p1t, *p0b, *p1t, *p0t, *low, *p0b, *p1b, *high, *p1t, *p0t))
    return 4 * segments


ACTOR_SHAPES = {}              # actor -> [[shape, centre, size, radius]] from decode/actor_shapes.json (air walls)


def shape_of(row):
    params = row[6] if len(row) > 6 and isinstance(row[6], dict) else {}
    shape = params.get("Shape")
    if shape is None and row[0] in ACTOR_SHAPES:
        shape = {"box": "Box", "sphere": "Sphere", "capsule": "Capsule", "cylinder": "Cylinder"}.get(
            ACTOR_SHAPES[row[0]][0][0])
    return shape


def geometry(row):
    """(shape, centre, (half x, half y, half z), rotation: 3x3 rows, world.rotation_matrix) of a placement's area. Areas and tags give a Shape parameter and
    their Scale is the half size; air walls placed without one (AirWallHorse, ...) take the box of their actor's
    physics (centre translate_0, full size translate_1), scaled by Scale. Capsules: half y is the half length of the
    middle part, half x the radius."""
    shape, scale, rotation, centre = shape_of(row), scale3(row[3]), world.rotation_matrix(row[2]), row[1]
    params = row[6] if len(row) > 6 and isinstance(row[6], dict) else {}
    if shape is None or "Shape" in params or row[0] not in ACTOR_SHAPES:
        return shape, centre, scale, rotation
    _kind, offset, size, radius = ACTOR_SHAPES[row[0]][0]
    ox, oy, oz = (offset[i] * scale[i] for i in range(3))
    if shape == "Capsule":                 # translate_0 / translate_1: the ends of its middle part
        ends = [offset, size]
        mid = [(ends[0][i] + ends[1][i]) / 2 * scale[i] for i in range(3)]
        length = math.dist(ends[0], ends[1]) / 2 * scale[1]
        ox, oy, oz = mid
        half = (float(radius or 0.0) * scale[0], length, float(radius or 0.0) * scale[0])
    elif shape == "Sphere":
        half = (float(radius or 0.0) * scale[0],) * 3
    else:
        half = tuple(size[i] / 2 * scale[i] for i in range(3))
    return shape, place_local(rotation, centre, (ox, oy, oz)), half, rotation


def inside(row, point):
    """True if `point` is inside the area shape of a placement row (its full rotation)."""
    shape, (cx, cy, cz), (sx, sy, sz), r = geometry(row)
    if not shape:
        return False
    dx, dy, dz = point[0] - cx, point[1] - cy, point[2] - cz
    lx = r[0][0] * dx + r[1][0] * dy + r[2][0] * dz          # into the shape's own space: R transposed
    ly = r[0][1] * dx + r[1][1] * dy + r[2][1] * dz
    lz = r[0][2] * dx + r[1][2] * dy + r[2][2] * dz
    dy = ly
    if shape == "Sphere":
        return dx * dx + dy * dy + dz * dz <= sx * sx
    if shape == "Box":
        return abs(lx) <= sx and abs(dy) <= sy and abs(lz) <= sz
    if shape in ("Cylinder", "Hemisphere"):
        return lx * lx + lz * lz <= sx * sx and (0 <= dy <= sy if shape == "Hemisphere" else abs(dy) <= sy)
    if shape == "Capsule":
        clamped = max(-sy, min(sy, dy))
        return lx * lx + (dy - clamped) ** 2 + lz * lz <= sx * sx
    return False


def shape_size(row):
    shape, _centre, (sx, sy, sz), _yaw = geometry(row)
    if shape == "Sphere":
        return f"sphere r {sx:g}"
    if shape == "Box":
        return f"box {2 * sx:g} x {2 * sy:g} x {2 * sz:g}"
    if shape:
        return f"{shape.lower()} r {sx:g} h {2 * sy:g}"
    return ""


class WorldView:
    def __init__(self, decode, actors):
        self.decode, self.actors = decode, actors
        SHOWING.clear()                           # a new script run starts with no meshes up: the overlay keeps the
        if hasattr(overlay, "clear_mesh"):        # last run's, which this one would never take down
            overlay.clear_mesh()
        try:
            with open(os.path.join(decode, "actor_shapes.json"), encoding="utf-8") as source:
                ACTOR_SHAPES.update({name: shapes for name, shapes in json.load(source).items()
                                     if isinstance(shapes, list) and shapes and len(shapes[0]) == 4})
        except (OSError, ValueError, AttributeError):
            pass                                  # older or unbuilt game data: air walls without shapes
        self.collision = False                 # map collision (its parts and shape kinds below)
        self.colliders = False                 # (old switch of the map's non-mesh shapes: now collision_shapes)
        self.collision_other = True            # (old name, kept for saved settings)
        self.collision_filled = False
        self.collision_parts = {key: True for key, *_rest in COLLISION_PARTS}
        self.collision_shapes = {kind: True for kind, _label in COLLISION_SHAPES}
        self.collision_colors = "shape"        # COLOR_MODES
        self.collision_legend = True           # material colours: the legend and what is under Link, on screen
        self.legend = []                       # [(label, colour, triangles)] of the materials drawn
        self.live_static = None                # botw.livecollision.LiveStatic while it is in use
        self.live_quarters = None              # the quarters it reads (MainField: within 250 m of Link)
        self.live_terrain = None               # botw.livecollision.LiveTerrain: the ground heightfield around Link
        self.collision_building = None         # generator: amortised map-collision mesh rebuild
        self.origins = False
        self.labels = True
        self.areas = False
        self.inspect = True
        self.behind_terrain = True             # draw through terrain; off: hidden behind decoded terrain
        self.respawn = False
        self.save_point = False
        self.horses = False
        self.shrine_radius = False
        self.elevator_unload = False
        self.unload_radius = False             # of the centre object (combo)
        self.area_pick = False                 # trigger / area of the centre object (combo)
        self.isolate = False                   # only the centre object's generation group (combo)
        self.object_panel = True               # the centre object's info panel (bottom right)
        self.live_panel = True                 # (old setting: the info panel now shows live actors too)
        self.panels_hidden = False             # set while the menu is open: no info panels
        self.focused = None                    # the object kept shown and inspected alone (combo), even off screen
        self.focused_live = None               # the same for a live actor that is no map object: its address
        self.focus_mover = None                # the Actor viewer moving the focused object (X in the focus camera)
        self.isolated_live = None              # frozenset of live actor addresses shown alone (isolate on one)
        self.trigger_contact = True
        self.soul = False                      # Link's "soul" (main physics body) against his model's skeleton
        self.load_mode = "radius"              # "radius": objects around Link; "unit": the whole current map unit
        self.loaded_check = False              # colour objects by whether a live actor exists for them
        self.loaded_only = False               # origins (and names) only of the objects with a live actor
        self.areas_loaded = True               # trigger areas only of the objects with a live actor (own switch)
        self.live_actors = False               # every live actor (process lists), moving ones included
        self.live_colliders = False            # their Havok rigid body shapes, every frame
        self.live_labels = True
        self.debug_rows = False                   # World view page: actor search and timings
        self.live = None                       # botw.actors.Actors
        self.state = None                      # botw.state.GameState
        self.loaded_hashes = frozenset()
        self.live_picked, self.live_near, self.live_kinds = None, [], {}
        self.ground_link = False               # circle at Link's last valid ground (where a save puts him)
        self.ground_horse = False              # the same for horses
        self.ground_triangle = False           # the static collision triangle under Link, coloured by material
        self.body_arrows = False               # arrows at Link: where his body faces (white) and moves (cyan)
        self.surf_board = False                # the shield-surf board's rigid body (SurfingCharacter): shape, spin
        self.board_parts = {key: True for key, *_rest in BOARD_PARTS}   # which of its parts are drawn
        self.board_labels = []                 # (world point, colour, text) beside the board's parts this frame
        self.surf_impulse = False              # the queued shield-surf ragdoll impulse: point, arrows, bone spins
        from .surfimpulse import IMPULSE_PARTS, SurfImpulse
        self.impulse_parts = {key: True for key, *_rest in IMPULSE_PARTS}
        self.impulse = SurfImpulse()
        self.horse_slide = False               # the ledge guard's armed push-back plane (Horse Slide): target, speed
        self.ledge_guard = False               # Link on a ledge as the game sees it, and whether the guard protects him
        from .horseslide import HorseSlide
        self.slide = HorseSlide()
        self.locked_state = False              # Link's ride link and physics body: riding, armed, locked (Locked State)
        from .lockedstate import LockedState
        self.locked = LockedState()
        from .soul import Soul
        self.soul_parts = Soul()               # his physics body, position and model (`soul`: drawn)
        self.attention = False                 # Link's attention point and the targets measured from it
        from .attention import ATTENTION_PARTS, AttentionPoint
        self.attention_point = AttentionPoint()
        self.attention_parts = {key: True for key, *_rest in ATTENTION_PARTS}
        self.prompt_triggers = False           # the button prompt checks of the actors near Link (botw.prompttriggers)
        from .prompttriggers import PromptTriggers, TRIGGER_PARTS
        self.triggers = PromptTriggers()
        self.trigger_parts = {key: key != "fill" for key, *_rest in TRIGGER_PARTS}
        self.view_proj = None                  # this frame's (view, projection), for the Screen check
        self.link_normal = self.link_ragdoll = self.link_controller = False   # Link's own Havok bodies
        self.link_labels = True                # their names beside them
        from .linkphysics import PARTS as LINK_PARTS
        self.link_parts = {name: True for names in LINK_PARTS.values() for name in names}   # each body's switch
        from .linkphysics import LinkPhysics
        self.link_physics = LinkPhysics()
        self.ground_uploaded = None            # (lines, colors) last sent to GROUP_GROUND
        from .body import Body
        self.body = Body()
        self.ground_info = None                # botw.groundinfo.Ground
        self.grounds = None                    # botw.ground.Grounds
        self.fast_labels = True                # names in Cemu's own font (one draw call each, not one per letter)
        self.timings = {}                      # stage -> [average ms, worst ms over the last 60 frames, count]
        self.radius = 1000000.0                       # object visibility radius in meters
        self.max_label_distance = 1000000.0        # maximum screen-space distance from center to draw labels (pixels)
        self.draw_distance = DRAW["distance"]  # map collision and actor colliders: in view, up to this far (m)
        self.fovy_degrees = 50.0
        self.auto_fovy = True
        self.opacity = 0.6
        self.types_on = {key: True for key, *_rest in ORIGIN_TYPES}
        self.area_on = {key: True for key, *_rest in AREA_KINDS}     # trigger kinds drawn
        from .hardcoded_triggers import HARDCODED_TRIGGERS
        self.hardcoded_triggers = True         # hard-coded Plateau / Obliterator volumes under Trigger areas
        self.hardcoded_on = {key: True for key, *_rest in HARDCODED_TRIGGERS}
        self.trigger_opacity = 0.40            # shared wall/fill opacity for Trigger areas + hard-coded (0–1)
        self.live_roles = {key: True for key, *_rest in BODY_ROLES}  # live collider roles drawn
        self.colliders_by_shape = False        # live colliders coloured by shape kind instead of role
        self.fill_areas = False                # trigger areas and object bounds drawn filled (see-through) too
        self.fill_colliders = False            # actor colliders drawn filled (see-through) too
        self.fill_player = False               # Link physics, surf board, ledge / slide planes, ground triangle filled
        self.fill_shrines = False              # shrine entrance cylinders filled
        self.disc_fill = self.player_fill = self.shrine_fill = None
        self.collider_labels = False           # each actor collider named: owner, body, layer, what it stops
        self.collider_names = []               # [(point, colour, text)] from LiveActors.collider_names
        self.area_fill = self.live_fill = None
        self.pick_distance = self.live_distance = None
        self.found_fovy = None
        self.fovy_address = None               # where the live field of view is read from every frame
        self.searched_at = None
        self.projections = {}                  # camera -> (field of view address, matrix offset before it or None)
        self.projection_camera = None
        self.loaded_key = None
        self.objects, self.by_hash, self._groups, self.near_rows = [], {}, None, []
        self.building = None                   # generator still building the origin markers
        self.contact_key = None
        self.spots_key = None
        self.drew = self.ground_drawn = self.triangle_drawn = False   # meshes are up (cleared when all goes off)
        self.save_address, self.save_found_at = None, -999   # PlayerSavePos in RAM, looked up again every 2 s
        self.pick_key = None
        self.subject = (None, None)            # (map object row, live actor) the info panel shows this frame
        self.picked = None
        self.isolated = None
        self.problem = ""
        self.frames = 0
        self.world = world.World(decode, {})

    @property
    def enabled(self):
        return (self.collision or self.origins or self.areas or self.respawn or self.save_point
                or self.horses or self.shrine_radius or self.elevator_unload or self.unload_radius or self.area_pick
                or self.live_actors or self.live_colliders or self.ground_link or self.ground_horse
                or self.ground_triangle or self.body_arrows or self.surf_board or self.surf_impulse
                or self.horse_slide or self.ledge_guard or self.locked_state or self.soul or self.attention
                or self.prompt_triggers or self.link_groups())

    @property
    def any_type(self):
        return any(self.types_on.values())

    @property
    def object_layer(self):
        """Map objects are shown (origins of at least one type, or trigger areas): only then do names and the centre
        inspect apply."""
        return (self.origins and self.any_type) or self.areas

    @property
    def objects_needed(self):
        """Something that needs the decoded objects or the static collision loaded."""
        return (self.object_layer or self.collision or self.shrine_radius or self.elevator_unload
                or (self.checking_loaded and self.origins and self.any_type) or self.unload_radius or self.area_pick)

    @property
    def checking_loaded(self):
        """The loaded objects are needed: to dim the others (loaded check) or to hide them (loaded only)."""
        return self.loaded_check or self.loaded_only or (self.areas and self.areas_loaded)

    def unload(self):
        """Take down what load() put up, when only other layers (ground circles, markers) are left on."""
        empty = array("f")
        for group in (GROUP_MESH, GROUP_COLLIDERS, GROUP_ORIGINS, GROUP_AREAS, GROUP_PICK, GROUP_SHRINES):
            upload(group, empty, array("I", [0xFFFFFFFF]), lines=True)
        if GROUP_TRIGGER_FILL in SHOWING or getattr(self, "area_fill", None):
            self.area_fill = None
            self.upload_trigger_fill(0.05)
        if GROUP_TERRAIN in SHOWING:
            upload(GROUP_TERRAIN, empty, array("I", [0xFFFFFFFF]), lines=True)
        if hasattr(overlay, "mesh_occluder"):
            overlay.mesh_occluder(empty)
        self.objects, self.loaded_key, self.contact_key, self.pick_key = [], None, None, None
        self.picked, self.building, self.near_rows, self._groups = None, None, [], None
        self.area_rows, self.contact = [], frozenset()     # else load_areas puts them back

    @property
    def wants_live(self):
        return self.live is not None and (self.live_actors or self.live_colliders or self.ground_horse
                                          or self.prompt_triggers or self.areas   # areas follow moved actors
                                          or (self.checking_loaded and self.objects_needed))   # nothing to dim

    def reset(self, _state=None):
        """A new stage: everything loaded for the old one goes."""
        self.loaded_key = self.contact_key = self.spots_key = self.pick_key = None
        self.isolated, self.picked, self.loaded_hashes, self.focused = None, None, frozenset(), None
        self.focused_live = self.isolated_live = None
        self.objects, self.area_rows, self.building = [], [], None
        self.live_near = []
        overlay.clear_mesh()                      # the old stage's colliders, triggers and markers go now
        self.ground_uploaded = None
        SHOWING.clear()
        LAST_UPLOAD.clear()
        self.drew = self.ground_drawn = self.triangle_drawn = False
        if self.live is not None:
            self.live.reset()

    def wanted_groups(self):
        """The mesh groups the switched-on features draw into; sweep() empties every other one."""
        origins = self.origins and self.any_type
        wanted = {
            GROUP_MESH: self.collision, GROUP_COLLIDERS: self.collision, GROUP_ORIGINS: origins,
            GROUP_TERRAIN: self.collision and TERRAIN["own"],
            GROUP_AREAS: self.areas,                       # area shapes: only Trigger areas draws them
            GROUP_PICK: self.unload_radius or (self.areas and self.area_pick) or self.focused is not None
            or self.focused_live is not None,
            GROUP_SPOTS: self.respawn or self.horses,
            GROUP_DISCS: self.respawn or self.horses or (self.fill_player and self.player_views())
            or (self.prompt_triggers and self.trigger_parts.get("fill", False)),
            GROUP_SHRINES: self.shrine_radius or self.elevator_unload,
            GROUP_LIVE: self.live_actors, GROUP_LIVE_COLLIDERS: self.live_colliders,
            GROUP_GROUND: self.ground_link or self.ground_horse or self.save_point or self.ground_triangle
            or self.body_arrows or self.surf_board or self.surf_impulse or self.horse_slide or self.ledge_guard
            or self.locked_state or self.soul or self.attention or self.prompt_triggers or bool(self.link_groups()),
            GROUP_FILL: (self.fill_colliders and self.live_colliders) or (self.fill_shrines and self.shrine_radius),
            GROUP_TRIGGER_FILL: self.areas and (
                self.fill_areas or (self.hardcoded_triggers and any(self.hardcoded_on.values())))}
        return {group for group, on in wanted.items() if on}

    def sweep(self):
        """Whatever a switched-off feature left on screen goes, whichever path switched it off."""
        clear_groups(SHOWING - self.wanted_groups())

    # ------------------------------------------------------------------ data
    def step_live_static(self, position, budget=None):
        """A few milliseconds of decoding the loaded static collision (MainField: the quarters within 250 m of Link,
        so the drawing does not stop at a section's edge; shrines and dungeons: all of it)."""
        from .livecollision import KEEP, LiveStatic, LiveTerrain, quarters_near
        if self.live_static is None:
            self.live_static = LiveStatic()
        field = self.in_field()
        if field:
            self.live_quarters = quarters_near(position[0], position[2])
            keep = quarters_near(position[0], position[2], KEEP)
        else:
            self.live_quarters = keep = None
        # Catch up faster while Map collision is on and bodies are still pending; stay light once idle.
        if budget is None:
            busy = self.live_static.busy or self.collision_building is not None
            budget = 0.010 if (self.collision and busy) else 0.004
        self.live_static.step(self.live_quarters, budget, keep)
        if field and (self.collision or not self.behind_terrain):     # the ground heightfield (guest calls)
            if self.live_terrain is None:
                self.live_terrain = LiveTerrain()
            terrain = self.live_terrain
            terrain.want_water = self.collision and self.collision_parts.get("water", True)
            terrain.want_materials = self.collision and self.collision_colors == "material"
            terrain.want_under = self.collision and self.collision_colors == "material" and self.collision_legend
            terrain.step(position)

    def refetch_collision(self):
        """Forget the map collision read so far and read it again from the game."""
        self.live_static = self.live_terrain = None
        self.loaded_key = None
        self.legend = []
        self.problem = ""
        self.collision_building = None
        self.static_key = self.terrain_key = None

    def live_static_progress(self):
        """'12 / 28 bodies' while the live static collision is being read, '' otherwise (and the terrain materials
        while they are being asked for)."""
        live = self.live_static
        if live is None:
            return ""
        done, total = live.progress()
        text = f"{done} / {total} bodies" if live.busy else f"{total} bodies"
        terrain = self.live_terrain
        if terrain is not None and terrain.want_materials:
            known, wanted = terrain.material_progress()
            if known < wanted:
                text += f", materials {known} / {wanted}"
        return text

    def collision_groups(self):
        """{(part, kind): (array('f') triangles, array('I') material words or None)}: the map collision read from the
        game (MainField: the quarters within 250 m of Link, the terrain and water around him; shrines and dungeons:
        every loaded body), or {} while nothing is read yet."""
        from .livecollision import HEIGHTFIELD, WATER
        groups = self.live_static.groups(self.live_quarters) if self.live_static is not None else {}
        terrain = self.live_terrain
        if terrain is not None and terrain.triangles and self.in_field():
            material = self.collision_colors == "material"
            groups[("heightmap", HEIGHTFIELD)] = (array("f", terrain.triangles),
                                                  terrain.material_words() if material else None)
            if terrain.has_water and terrain.water_triangles:
                groups[("water", WATER)] = (array("f", terrain.water_triangles),
                                            terrain.material_words(water=True) if material else None)
        return groups

    def surface_colors(self, pieces, counts=None):
        """(array('f') triangles, array('I') a colour per triangle) of [(part, kind, triangles, material words or
        None)] in the chosen colouring; each piece is trimmed to whole pairs of triangles. Colouring by material, the
        triangles of each material label are added up in counts {label: [colour, triangles]}."""
        values, colors = array("f"), array("I")
        mode = self.collision_colors
        counts = {} if counts is None else counts
        for part, kind, triangles, words in pieces:
            count = len(triangles) // 9
            count -= count % 2
            if not count:
                continue
            values.extend(triangles[:9 * count] if 9 * count < len(triangles) else triangles)
            if mode == "material" and words is not None and len(words) >= count:
                used = words[:count] if count < len(words) else words
                tally = Counter(used)                     # C loops only: a Python call per triangle would cost
                labels = {word: material_label(word) for word in tally}         # the script's frame budget
                colors.extend(array("I", map({word: color for word, (_label, color) in labels.items()}.__getitem__,
                                             used)))
                for word, n in tally.items():
                    label, color = labels[word]
                    counts.setdefault(label, [color, 0])[1] += n
            elif mode == "part" and part is not None:
                colors.extend(array("I", [PART_COLORS.get(part, PART_COLORS["other"])]) * count)
            else:
                colors.extend(array("I", [COLLISION_COLORS.get(kind, 0xFFFFFFFF)]) * count)
        return values, colors

    def under_rows(self):
        """[(name, value, colour)]: the terrain and the water at Link, read from the game twice a second while
        colouring by material (empty otherwise or outside MainField)."""
        terrain = self.live_terrain
        under = terrain.under if terrain is not None else None
        if not under:
            return []
        from .groundinfo import describe
        rows = []
        if under["ground"]:
            names = describe(under["ground"])
            rows.append(("Terrain at Link", f"{names['material']} / {names['sub']}", material_label(under["ground"])[1]))
        if under["water"]:
            names = describe(under["water"])
            text = names["sub"]
            if under["ground_height"] is not None:
                text += f", {under['water_height'] - under['ground_height']:.1f} m deep"
            below = under["water_height"] - under["at"][1]
            if below > 0.0:
                text += f", Link {below:.1f} m under"
            rows.append(("Water at Link", text, material_label(under["water"])[1]))
        else:
            rows.append(("Water at Link", "none", theme.DIM))
        return rows

    def draw_legend(self, style):
        """Bottom left: what is under Link and the colours of the materials drawn (most triangles first)."""
        under = self.under_rows()
        rows = [(f"{name}: {value}", color) for name, value, color in under]
        rows += [(label, color) for label, color, _n in self.legend[:10]]
        if not rows:
            return
        height = 20 * len(rows)
        x, y = 22, 720 - 18 - height
        overlay.rect_filled((x - 10, y - 8), (x + 330, y + height + 4), 0xC0060709, 6)
        for i, (text, color) in enumerate(rows):
            top = y + 20 * i
            if i >= len(under):
                overlay.rect_filled((x, top + 4), (x + 12, top + 16), color, 2)
            style.text((x + (18 if i >= len(under) else 0), top), color if i < len(under) else theme.TEXT,
                       style.fit(text, 300, 15), 15, shadow=theme.SHADOW)

    @staticmethod
    def line_colors(colors):
        """Unfilled, a pair of triangles (A B C, D E F) is drawn as three lines A-B, C-D, E-F: a colour per line from
        a colour per triangle (the first triangle's for the first two)."""
        first, second = colors[0::2], colors[1::2]
        out = array("I", [0]) * (3 * len(first))
        out[0::3] = first
        out[1::3] = first
        out[2::3] = second
        return out

    def generation_groups(self, rows):
        """{hash id: frozenset of hash ids}: objects joined by links (either way) load and unload together."""
        parent = {row[4]: row[4] for row in rows}

        def find(item):
            while parent[item] != item:
                parent[item] = parent[parent[item]]
                item = parent[item]
            return item
        for row in rows:
            for _kind, target in (row[7] if len(row) > 7 else []):
                if target in parent:
                    a, b = find(row[4]), find(target)
                    if a != b:
                        parent[a] = b
        members = {}
        for key in parent:
            members.setdefault(find(key), set()).add(key)
        return {key: frozenset(members[find(key)]) for key in parent}

    @property
    def groups(self):
        if self._groups is None:
            self._groups = self.generation_groups(self.near_rows)
        return self._groups

    def group_unload(self, row):
        """(distance or None, the member that sets it) for the generation group of a row."""
        best, who = None, None
        for member in self.groups.get(row[4], (row[4],)):
            other = self.by_hash.get(member)
            if other is None:
                continue
            distance = unload_distance(other[0], self.actors)
            if distance is not None and (best is None or distance > best):
                best, who = distance, other[0]
        return best, who

    def visible(self, row):
        if self.isolated is not None and row[4] not in self.isolated:
            return False
        return self.types_on.get(origin_type(row[0]), True)

    def unit(self):
        return self.state.unit if self.state is not None else None

    def scene(self):
        """The current map folder (MainField without a game state, as in tests)."""
        return self.state.scene if self.state is not None else "MainField"

    def in_field(self):
        """In a sectioned field (MainField, AocField): objects, shrines and collision are read around Link."""
        return self.scene() in world.FIELDS

    def source_rows(self, position):
        """(rows for generation groups, rows shown): the objects around Link in a field (MainField, AocField), the
        whole map unit elsewhere (a shrine, a Divine Beast, the Final Trial), nothing while the map is unknown."""
        x, _y, z = position
        unit = self.unit()
        if self.load_mode == "unit" and unit is not None:
            rows = list(self.world.unit(*unit))
            return rows, rows
        if self.in_field():
            near = self.world.objects_near(x, z, max(self.radius, 600.0), 4000, self.scene())
        elif unit is not None:
            near = list(self.world.unit(*unit))
        else:
            near = []
        shown = [row for row in near if world.near_xz(row, x, z, self.radius)]
        return near, shown

    def load(self, position):
        section = world.section_of(position[0], position[2])
        unit = self.unit()
        moved = (None, None) if self.load_mode == "unit" else (int(position[0] // 40), int(position[2] // 40))
        # The map objects and the collision load apart: the collision changes on its own (the game streams it, the
        # terrain grid follows Link), and in a dense place (Hyrule Castle) rebuilding everything cost 30+ ms a frame.
        force = self.loaded_key is None
        key = (section, unit, self.load_mode, moved, self.origins, self.areas, self.radius,
               tuple(sorted(self.types_on.items())), self.isolated, self.behind_terrain, self.shrine_radius,
               self.elevator_unload, self.loaded_check, self.loaded_only, self.fill_shrines)
        started = time.perf_counter()
        if self.collision or not self.behind_terrain:
            self.load_collision(force)
            self.lap("objects (load): collision", started)
        elif self.collision_building is not None or getattr(self, "static_key", None) is not None:
            # Map collision just switched off: drop in-flight rebuilds / uploads; do not keep decoding.
            self.collision_building = None
            self.static_key = self.terrain_key = None
            empty = array("f")
            for group in (GROUP_MESH, GROUP_COLLIDERS, GROUP_TERRAIN):
                if group in SHOWING:
                    upload(group, empty, array("I", [0xFFFFFFFF]), lines=True)
            self.lap("objects (load): collision off", started)
        if key == self.loaded_key:
            return
        started = time.perf_counter()
        self.loaded_key, self.contact_key = key, None
        x, _y, z = position
        near, shown = self.source_rows(position)
        self.by_hash = {row[4]: row for row in near}
        self.near_rows, self._groups = near, None          # generation groups: built when first asked for
        self.area_rows = [row for row in shown if shape_of(row) and (self.isolated is None or row[4] in self.isolated)] \
            if (self.areas or self.area_pick) else []
        # Air walls / Areas shown as origins: all their shapes as well, not only the one looked at.
        if self.origins and self.any_type:
            shown = [row for row in shown if self.visible(row)]
            shown.sort(key=lambda row: (row[1][0] - x) ** 2 + (row[1][2] - z) ** 2)
        else:
            shown = []                                           # nothing to draw: skip the sort and the markers
        self.objects = shown
        self.building = self.build_origins(shown) if shown else None
        if self.building is None:
            self.origin_lines, self.origin_spans, self.coloured_with = array("f"), [], None
            self.colour_origins()
        self.load_shrines(near, position)
        if self.problem not in COLLISION_PROBLEMS:
            self.problem = ""
        self.lap("objects (load): map objects", started)

    def static_groups(self):
        """{(part, kind): (triangles, material words)} of the map collision bodies read from the game (MainField: the
        quarters within 250 m of Link; shrines and dungeons: every loaded body)."""
        return self.live_static.groups(self.live_quarters) if self.live_static is not None else {}

    def terrain_groups(self):
        """The terrain heightmap and water sampled around Link (MainField only), as static_groups."""
        from .livecollision import HEIGHTFIELD, WATER
        groups, terrain = {}, self.live_terrain
        if terrain is not None and terrain.triangles and self.in_field():
            material = self.collision_colors == "material"
            groups[("heightmap", HEIGHTFIELD)] = (array("f", terrain.triangles),
                                                  terrain.material_words() if material else None)
            if terrain.has_water and terrain.water_triangles:
                groups[("water", WATER)] = (array("f", terrain.water_triangles),
                                            terrain.material_words(water=True) if material else None)
        return groups

    def collision_groups(self):
        """{(part, kind): (array('f') triangles, array('I') material words or None)}: all of the map collision read
        from the game, or {} while nothing is read yet."""
        groups = self.static_groups()
        groups.update(self.terrain_groups())
        return groups

    def split_collision(self, groups):
        """([(part, kind, triangles, words)] surfaces, the same of other shapes, {part: occluder triangles}): the
        switched-on parts and shape kinds of these groups, and the ground for the occluder."""
        surfaces, others, occluder = [], [], {"heightmap": array("f"), "ground": array("f")}
        for (part, kind), (triangles, words) in sorted(groups.items(), key=lambda item: (str(item[0][0]), item[0][1])):
            if not self.behind_terrain and kind in SURFACE_KINDS[:2] and part in occluder:
                whole = len(triangles) - len(triangles) % 9
                occluder[part].extend(triangles[:whole] if whole < len(triangles) else triangles)
            if not self.collision or not self.collision_parts.get(part, True):
                continue
            if kind in self.collision_shapes and not self.collision_shapes[kind]:
                continue
            (surfaces if kind in SURFACE_KINDS else others).append((part, kind, triangles, words))
        return surfaces, others, occluder

    def coloured(self, pieces, counts):
        values, colors = self.surface_colors(pieces, counts) if pieces else (array("f"), array("I"))
        if not self.collision_filled:               # a colour per line (three lines a pair of triangles)
            colors = self.line_colors(colors)
        return values, colors

    def _finish_collision_legend(self, on, started):
        parts = getattr(self, "occluder_parts", {})
        # Only build/upload the occluder when something is actually hidden behind terrain; otherwise this was a
        # full ChunkBounds pass for geometry that mesh_camera never used (behind_terrain on).
        if hasattr(overlay, "mesh_occluder"):
            occluder = array("f")
            if on and not self.behind_terrain:
                occluder.extend(parts.get("heightmap", ()))
                occluder.extend(parts.get("ground", ()))
                del occluder[min(len(occluder) - len(occluder) % 9, 9 * MAX_PRIMITIVES):]
            overlay.mesh_occluder(occluder)
        counts = {}
        for part in (getattr(self, "static_counts", {}), getattr(self, "terrain_counts", {}) if TERRAIN["own"] else {}):
            for label, (color, n) in part.items():
                counts.setdefault(label, [color, 0])[1] += n
        self.legend = sorted(((label, color, n) for label, (color, n) in counts.items()),
                             key=lambda row: (-row[2], row[0]))
        if on and not getattr(self, "static_any", False) and not getattr(self, "terrain_any", False):
            self.problem = COLLISION_PROBLEMS[0 if self.live_static is not None and self.live_static.busy else 1]
        elif self.problem in COLLISION_PROBLEMS:
            self.problem = ""
        self.lap("collision: occluder + legend", started)

    def _rebuild_static_collision(self, on):
        """Merge + colour + upload static collision in small steps so toggling Map collision cannot burn 250 ms."""
        started = time.perf_counter()
        ends = started + COLLISION_BUILD_BUDGET
        groups = self.static_groups() if on else {}
        if time.perf_counter() > ends:
            yield
            ends = time.perf_counter() + COLLISION_BUILD_BUDGET
        if not TERRAIN["own"]:
            groups.update(self.terrain_groups() if on else {})
        surfaces, others, occluder = self.split_collision(groups)
        if time.perf_counter() > ends:
            yield
            ends = time.perf_counter() + COLLISION_BUILD_BUDGET
        counts = {}
        mesh, mesh_colors = self.coloured(surfaces, counts)
        if time.perf_counter() > ends:
            yield
            ends = time.perf_counter() + COLLISION_BUILD_BUDGET
        other, other_colors = self.coloured(others, counts)
        if time.perf_counter() > ends:
            yield
            ends = time.perf_counter() + COLLISION_BUILD_BUDGET
        upload(GROUP_MESH, mesh, mesh_colors if mesh else array("I", [COLLISION_COLORS["hkpBvCompressedMeshShape"]]),
               lines=not self.collision_filled)
        if time.perf_counter() > ends:
            yield
            ends = time.perf_counter() + COLLISION_BUILD_BUDGET
        upload(GROUP_COLLIDERS, other, other_colors if other else array("I", [COLLISION_COLORS["hkpCapsuleShape"]]),
               lines=not self.collision_filled)
        self.static_counts, self.static_any = counts, bool(groups)
        self.occluder_parts = dict(getattr(self, "occluder_parts", {}), ground=occluder["ground"])
        if not TERRAIN["own"]:
            self.occluder_parts["heightmap"] = occluder["heightmap"]
        self.lap("collision: static rebuild", started)
        self._finish_collision_legend(on, time.perf_counter())

    def _rebuild_terrain_collision(self, on):
        started = time.perf_counter()
        groups = self.terrain_groups() if on else {}
        surfaces, _others, occluder = self.split_collision(groups)
        counts = {}
        mesh, mesh_colors = self.coloured(surfaces, counts)
        try:
            upload(GROUP_TERRAIN, mesh, mesh_colors if mesh else array("I", [COLLISION_COLORS["TerrainHeightField"]]),
                   lines=not self.collision_filled)
        except ValueError:                      # an older Cemu: 12 mesh groups; the terrain joins GROUP_MESH
            TERRAIN["own"] = False
            LAST_UPLOAD.pop(GROUP_TERRAIN, None)
            self.static_key = self.terrain_key = None
            self.collision_building = None
            return
        self.terrain_counts, self.terrain_any = counts, bool(groups)
        self.occluder_parts = dict(getattr(self, "occluder_parts", {}), heightmap=occluder["heightmap"])
        self.lap("collision: terrain rebuild", started)
        self._finish_collision_legend(on, time.perf_counter())

    def load_collision(self, force=False):
        """The map collision's switched-on parts and shape kinds in their colours: surfaces (meshes) in GROUP_MESH,
        the other shapes in GROUP_COLLIDERS, the terrain heightmap and water in GROUP_TERRAIN; the ground (meshes of
        the ground layer and the heightmap) is the occluder when lines behind the terrain are hidden. Each part is
        built and uploaded only when it changed, spread across frames so enabling Map collision cannot freeze the
        script (the old path rebuilt ~250 ms of triangles in one frame)."""
        on = self.collision or not self.behind_terrain
        style = (self.collision, self.collision_colors, tuple(sorted(self.collision_parts.items())),
                 tuple(sorted(self.collision_shapes.items())), self.collision_filled, self.behind_terrain, on)
        terrain_version = (self.live_terrain.version if self.live_terrain is not None else None, self.in_field())
        static_key = (style, self.live_static.version if self.live_static is not None else None) + \
            (() if TERRAIN["own"] else (terrain_version,))
        terrain_key = (style, terrain_version) if TERRAIN["own"] else None
        if force:
            self.static_key = self.terrain_key = None
            self.collision_building = None
        if self.collision_building is not None:
            if static_key != getattr(self, "static_key", None):
                self.collision_building = None          # version/style changed mid-build: start over
            else:
                try:
                    next(self.collision_building)
                    return None                        # still working
                except StopIteration:
                    self.collision_building = None     # fall through: terrain may need a rebuild too
        if static_key != getattr(self, "static_key", None):
            self.static_key = static_key
            self.collision_building = self._rebuild_static_collision(on)
            try:
                next(self.collision_building)
                return None
            except StopIteration:
                self.collision_building = None
        if TERRAIN["own"] and terrain_key != getattr(self, "terrain_key", None):
            self.terrain_key = terrain_key
            self._rebuild_terrain_collision(on)
            if not TERRAIN["own"]:
                return self.load_collision()
        return None

    def build_origins(self, shown, budget=0.006):
        """Origin markers, a few milliseconds of work per frame (thousands at once would cost the script's frame
        budget: Cemu stops a script that runs 250 ms or a million trace events in one frame)."""
        if self.collision and (self.collision_building is not None
                               or (self.live_static is not None and self.live_static.busy)):
            budget = min(budget, 0.003)
        origins, spans = array("f"), []
        simple = len(shown) > 800 or (self.collision and self.collision_building is not None)
        rows = shown[:2500]
        index, ends = 0, time.perf_counter() + budget
        while index < len(rows):
            row = rows[index]
            index += 1
            if simple:
                px, py, pz = row[1]
                origins.extend((px - 0.5, py, pz, px + 0.5, py, pz, px, py - 0.5, pz, px, py + 0.5, pz,
                                px, py, pz - 0.5, px, py, pz + 0.5))
                count = 3
            else:
                count = ring_lines(row[1], 0.4, origins, segments=8)
            spans.append((row[4], TYPE_COLOR[origin_type(row[0])], count))
            if index % 50 == 0 and time.perf_counter() > ends:
                yield
                ends = time.perf_counter() + budget
        self.origin_lines, self.origin_spans, self.coloured_with = origins, spans, None
        self.colour_origins()

    def step_build(self):
        if self.building is not None:
            try:
                next(self.building)
            except StopIteration:
                self.building = None

    def colour_origins(self):
        """Upload the origins with colours for the current loaded set (geometry is kept from load())."""
        mode = "only" if self.loaded_only else "dim" if self.loaded_check else None
        key = (mode, self.loaded_hashes if mode else None)
        if self.coloured_with is not None and key[0] == self.coloured_with[0] and key[1] is self.coloured_with[1]:
            return
        loaded, hidden = key[1], 0x00000000 if mode == "only" else 0x50000000
        colors = array("I")
        for hash_id, color, count in self.origin_spans:
            if loaded is not None and hash_id not in loaded:
                color = (color & 0xFFFFFF) | hidden            # loaded only: fully transparent
            colors.extend([color] * count)
        upload(GROUP_ORIGINS, self.origin_lines, colors or array("I", [0xFFFFE27A]), lines=True, on_top=True)
        self.coloured_with = key

    def load_areas(self, link):
        """Area shapes, coloured by trigger kind, green while Link is inside (re-uploaded when that changes).
        Also the hard-coded Plateau / One-Hit Obliterator volumes when that switch is on."""
        rows = getattr(self, "area_rows", []) if self.areas else []     # only Trigger areas draws area shapes
        if self.areas_loaded and self.loaded_known():    # loaded only: no shape of an object without a live actor
            rows = [row for row in rows if row[4] in self.loaded_hashes]
        kinds = self.area_on
        if not all(kinds.values()):
            rows = [row for row in rows if kinds.get(area_kind(row[0]), True)]
        hard = self.areas and self.hardcoded_triggers and any(self.hardcoded_on.values())
        if rows and not hard and self.contact_key is not None and self.frames % 3:
            return                                                # contact is tested every third frame
        rows, moved = self.live_placed(rows)
        x, _y, z = link
        contact = frozenset(row[4] for row in rows if self.trigger_contact and abs(row[1][0] - x) < 300
                            and abs(row[1][2] - z) < 300 and inside(row, link))
        hard_key = None
        if hard:
            from . import hardcoded_triggers as hardmod
            hard_key = hardmod.state_key(link, self.hardcoded_on)
        opacity = max(0.05, min(1.0, float(self.trigger_opacity)))
        key = (self.loaded_key, contact, self.loaded_hashes if self.areas_loaded else None,
               tuple(self.area_on.values()), self.fill_areas, moved, hard, tuple(self.hardcoded_on.values()),
               hard_key, round(opacity, 3))
        if key == self.contact_key:
            return
        self.contact_key = key
        lines, colors = array("f"), array("I")
        fill, fill_colors = array("f"), array("I")
        # Vertex alpha full; GROUP_TRIGGER_FILL uses trigger_opacity as mesh opacity (can go fully opaque).
        fill_alpha = 0xFF000000
        for row in rows:
            count = self.shape_lines(row, lines)
            color = CONTACT if row[4] in contact else area_color(row[0])
            colors.extend([color] * count)
            if self.fill_areas:
                fill_colors.extend([(color & 0xFFFFFF) | fill_alpha] * self.shape_triangles(row, fill))
        if hard:
            from . import hardcoded_triggers as hardmod
            # Always wall faces (sides only), not the solid fill_areas volume path.
            hardmod.draw(lines, colors, fill, fill_colors, link, self.hardcoded_on, fill_alpha=fill_alpha)
        upload(GROUP_AREAS, lines, colors or array("I", [0xFFFF8FB1]), lines=True, on_top=False)
        self.area_fill = (fill, fill_colors) if fill else None
        self.upload_trigger_fill(opacity)
        self.contact = contact

    def live_placed(self, rows):
        """The area rows with any that were moved (the Actor viewer, the focus camera's X, or the game itself) at
        their live actor's position, so the shape drawn and the contact test follow it; and a key of those moves.
        The map row keeps its rotation and size."""
        by_hash = self.live.by_hash if self.live is not None else None
        if not by_hash:
            return rows, ()
        placed, moved = [], []
        for row in rows:
            item = by_hash.get(row[4])
            at = item.position if item is not None else None
            if at is not None and max(abs(at[i] - row[1][i]) for i in range(3)) > MOVED_AREA:
                row = list(row)
                row[1] = tuple(float(v) for v in at)
                moved.append((row[4], tuple(round(v, 2) for v in at)))
            placed.append(row)
        return placed, tuple(moved)

    @staticmethod
    def shape_triangles(row, out):
        """The filled version of shape_lines. Returns the triangle count."""
        shape, centre, scale, rotation = geometry(row)
        return area_triangles(shape if shape in ("Sphere", "Cylinder", "Capsule", "Hemisphere") else "Box", centre,
                              scale, rotation, out)

    def upload_trigger_fill(self, opacity=None):
        """Map trigger + hard-coded wall fills: own mesh group so opacity is independent of other fills."""
        empty = (array("f"), array("I"))
        fill, colors = getattr(self, "area_fill", None) or empty
        if opacity is None:
            opacity = max(0.05, min(1.0, float(self.trigger_opacity)))
        try:
            upload(GROUP_TRIGGER_FILL, fill, colors or array("I", [0x40FFFFFF]), lines=False, on_top=False,
                   opacity=opacity)
        except (TypeError, ValueError):
            # Older Cemu without group 13 / opacity: fall back into GROUP_FILL with baked alpha.
            alpha = max(0x10, min(0xF0, int(round(opacity * 255)))) << 24
            baked = array("I", [(c & 0xFFFFFF) | alpha for c in colors]) if colors else array("I", [0x40FFFFFF])
            live, shrine = getattr(self, "live_fill", None) or empty, getattr(self, "shrine_fill", None) or empty
            upload(GROUP_FILL, fill + live[0] + shrine[0],
                   (baked + live[1] + shrine[1]) or array("I", [0x40FFFFFF]), lines=False, on_top=False)

    def upload_fill(self):
        """Filled live colliders and shrine cylinders in GROUP_FILL (trigger fills use upload_trigger_fill)."""
        empty = (array("f"), array("I"))
        parts = [getattr(self, name, None) or empty for name in ("live_fill", "shrine_fill")]
        upload(GROUP_FILL, sum((p[0] for p in parts), array("f")), sum((p[1] for p in parts), array("I"))
               or array("I", [0x40FFFFFF]), lines=False, on_top=False)

    def upload_discs(self):
        """Respawn / horse discs and the player page's fills share GROUP_DISCS (see-through, on top)."""
        empty = (array("f"), array("I"))
        discs, player = self.disc_fill or empty, self.player_fill or empty
        upload(GROUP_DISCS, discs[0] + player[0], (discs[1] + player[1]) or array("I", [0x808CD6EE]), lines=False,
               on_top=True)

    @staticmethod
    def shape_lines(row, out):
        shape, centre, scale, rotation = geometry(row)
        return area_lines(shape if shape in ("Sphere", "Cylinder", "Capsule", "Hemisphere") else "Box", centre,
                          scale, rotation, out)

    def load_shrines(self, near, link):
        lines, colors = array("f"), array("I")
        shrine = (array("f"), array("I"))
        if (self.shrine_radius or self.elevator_unload) and self.in_field():    # shrine entrances: fields only
            x, y, z = link
            for row in self.world.objects_near(x, z, 1600.0, 20000, self.scene()):
                name = row[0]
                if not (name in SHRINE_ENTRANCES or name.startswith("DgnObj_DLC") and "Entrance" in name):
                    continue
                if self.shrine_radius:
                    count = cylinder_lines(row[1], SHRINE_RADIUS, y - 300.0, y + 300.0, lines, 48, 12)
                    color = 0xFF5BE36B if math.hypot(x - row[1][0], z - row[1][2]) <= SHRINE_RADIUS else 0xFFC08CF0
                    colors.extend([color] * count)
                    if self.fill_shrines:
                        filled = cylinder_triangles(row[1], SHRINE_RADIUS, y - 300.0, y + 300.0, shrine[0], 48)
                        shrine[1].extend(array("I", [(color & 0xFFFFFF) | 0x30000000]) * filled)
                if self.elevator_unload:
                    distance = unload_distance(name, self.actors)
                    if distance:
                        count = ring_lines(row[1], distance, lines, (1,), 64)
                        colors.extend([0xFFFF9F40] * count)
        upload(GROUP_SHRINES, lines, colors or array("I", [0xFFC08CF0]), lines=True, on_top=True)
        if shrine[0] or self.shrine_fill:
            self.shrine_fill = shrine if shrine[0] else None
            self.upload_fill()

    def load_spots(self):
        """Respawn points (valid ground Link was on), the save position and horse positions as discs and pillars."""
        spots = []
        if self.respawn:
            _count, rows, override, _state = game.reset_positions()
            spots += [(tuple(row[1:4]), theme.MARK_RESPAWN) for row in rows]
            if override:
                spots.append((tuple(override[:3]), theme.MARK_OVERRIDE))
        if self.horses:
            spots += [(tuple(position), theme.MARK_HORSE) for _label, position in world.horse_positions()]
        key = tuple((tuple(round(v, 1) for v in p), c) for p, c in spots)
        if key == self.spots_key:
            return
        self.spots_key = key
        lines, line_colors, discs, disc_colors = array("f"), array("I"), array("f"), array("I")
        for position, color in spots:
            x, y, z = position
            count = ring_lines((x, y + 0.05, z), 0.9, lines, (1,), 16)
            lines.extend((x, y, z, x, y + 2.2, z))
            line_colors.extend([color] * (count + 1))
            disc_colors.extend([(color & 0xFFFFFF) | 0x80000000] * disc_triangles((x, y + 0.04, z), 0.9, discs))
        upload(GROUP_SPOTS, lines, line_colors or array("I", [0xFF8CD6EE]), lines=True, on_top=True)
        self.disc_fill = (discs, disc_colors)
        self.upload_discs()

    def load_pick(self, link):
        """The info panel's subject's unload radius (its generation group's) and its trigger shape, when switched on.
        A live actor that is no map object gets its own unload distance (ActorInfo traverseDist) around where it is
        now, following it as it moves."""
        row, item = getattr(self, "subject", (None, None))
        live_only = item is not None and row is None
        where = tuple(round(v * 2) for v in item.position) if live_only else None
        key = (row[4] if row else None, item.address if live_only else None, where, self.unload_radius,
               self.area_pick, self.focused is not None)
        if key == self.pick_key:
            return
        self.pick_key = key
        lines, colors = array("f"), array("I")
        if row is not None and self.unload_radius:
            distance, _who = self.group_unload(row)
            if distance:
                count = ring_lines(row[1], distance, lines, (1,), 64)
                colors.extend([0xFFFF9F40] * count)
            for member in self.groups.get(row[4], ()):
                other = self.by_hash.get(member)
                if other is not None and other is not row:
                    lines.extend((*row[1], *other[1]))
                    colors.append(0xFFFFD45A)
        elif live_only and self.unload_radius:
            distance = unload_distance(item.name or "", self.actors)
            if distance:
                count = ring_lines(item.position, distance, lines, (1,), 64)
                colors.extend([0xFFFF9F40] * count)
        if row is not None and self.areas and (self.area_pick or self.focused is not None) and shape_of(row):
            count = self.shape_lines(row, lines)
            colors.extend([CONTACT if inside(row, link) else area_color(row[0])] * count)
        upload(GROUP_PICK, lines, colors or array("I", [0xFFFF9F40]), lines=True, on_top=True)

    # ------------------------------------------------------------------ last valid ground
    def draw_grounds(self, position):
        """A circle at Link's last valid ground: it follows him on the ground and stays behind (orange, with a line
        down from Link) while he is in the air. The same for horses."""
        lines, colors = array("f"), array("I")
        fill = (array("f"), array("I")) if self.fill_player else None     # the player page's shapes, filled
        if self.save_point:
            saved = self.save_position()
            if saved:
                x, y, z = saved            # a diamond on the ground and a post with a diamond on top (the
                count = ring_lines((x, y + 0.05, z), 0.75, lines, (1,), 4)     # ground circle is round)
                count += ring_lines((x, y + 2.4, z), 0.3, lines, (1,), 4) + ring_lines((x, y + 2.4, z), 0.3, lines,
                                                                                       (0, 2), 4)
                lines.extend((x, y, z, x, y + 2.1, z))
                colors.extend([SAVE_COLOR] * (count + 1))
                from .world import save_angle
                angle = save_angle()
                if angle is not None:              # an arrow on the ground the way Link will face
                    colors.extend([SAVE_COLOR] * arrow_lines((x, y + 0.08, z), angle, 1.6, lines))
        if self.grounds is not None and (self.ground_link or self.ground_horse):
            self.grounds.update(self.frames)
            if self.ground_link and self.grounds.link:
                ground = self.grounds.link
                color = GROUND_LINK_AIR if self.grounds.link_airborne else GROUND_LINK
                count = ring_lines(ground, 1.1, lines, (1,), 32) + ring_lines(ground, 0.25, lines, (1,), 8)
                if self.grounds.link_yaw is not None:  # the way he faced there (what a save keeps)
                    count += arrow_lines((ground[0], ground[1] + 0.06, ground[2]), self.grounds.link_yaw, 1.4, lines)
                colors.extend([color] * count)
                if self.grounds.link_airborne:
                    lines.extend((*position, *ground))
                    colors.append(color)
            if self.ground_horse:
                for entry in self.grounds.horses.values():
                    ground = entry.get("ground")
                    if not ground:
                        continue
                    count = ring_lines(ground, 1.8, lines, (1,), 32)
                    colors.extend([GROUND_HORSE] * count)
                    current = entry.get("position")
                    if current and math.dist(current, ground) > 0.6:
                        lines.extend((*current, *ground))
                        colors.append(GROUND_HORSE)
        if self.ground_triangle:
            self.draw_triangle(position, lines, colors, fill)
        if self.body_arrows:
            self.body.update(self.frames)
            x, y, z = position
            for angle, color, length in ((self.body.facing, 0xFFFFFFFF, 2.2), (self.body.moving, 0xFF3FD8FF, 3.0)):
                if angle is not None:
                    colors.extend([color] * arrow_lines((x, y + 0.15, z), angle, length, lines))
        start = time.perf_counter()
        self.board_labels = []
        if self.surf_board:
            board = self.body.board()
            if board:
                if fill is not None and self.board_parts.get("shape", True):
                    shape = board.get("shape") or ("sphere", board.get("radius") or 0.5)
                    fill[1].extend(array("I", [(BOARD_SHAPE & 0xFFFFFF) | FILL_ALPHA])
                                   * tuple_shape_fill(shape, board["columns"], board["position"], fill[0]))
                board_lines(board, lines, colors, link=tuple(position), parts=self.board_parts,
                            labels=self.board_labels)
            start = self.lap("surf board", start)
        groups = self.link_groups()
        if groups:
            self.link_physics.search(self.frames, need_groups=groups)
            self.link_physics.lines(groups, lines, colors, labels=self.board_labels if self.link_labels else None,
                                    fill=fill,
                                    parts=self.link_parts)
            start = self.lap("link physics", start)
        if self.surf_impulse:
            self.impulse.lines(lines, colors, link=tuple(position), parts=self.impulse_parts,
                               labels=self.board_labels)
            start = self.lap("surf impulse", start)
        if self.horse_slide or self.ledge_guard:
            self.slide.frame = self.frames
            if self.horse_slide:
                self.slide.lines(lines, colors, labels=self.board_labels, fill=fill)
            if self.ledge_guard:
                self.slide.ledge_lines(lines, colors, labels=self.board_labels, fill=fill)
            start = self.lap("horse slide + ledge", start)
        if self.locked_state:
            self.locked.lines(lines, colors, labels=self.board_labels)
            start = self.lap("locked state", start)
        if self.soul:
            self.soul_parts.lines(lines, colors, labels=self.board_labels, fill=fill)
            start = self.lap("soul", start)
        if self.attention:
            self.attention_point.update()
            self.attention_point.lines(lines, colors, labels=self.board_labels, parts=self.attention_parts)
            start = self.lap("attention point", start)
        if self.prompt_triggers:
            self.update_triggers(position)
            if fill is None and self.trigger_parts.get("fill", False):
                fill = (array("f"), array("I"))                 # only the trigger areas filled
            self.triggers.lines(lines, colors, labels=self.board_labels, parts=self.trigger_parts, fill=fill)
            start = self.lap("prompt triggers", start)
        colors = colors or array("I", [GROUND_LINK])
        if self.ground_uploaded is None or self.ground_uploaded[0] != lines or self.ground_uploaded[1] != colors:
            upload(GROUP_GROUND, lines, colors, lines=True, on_top=True, thickness=2.0, opacity=1.0)
            self.ground_uploaded = (lines, colors)          # the same lines next frame (parked bodies): no upload
        if fill is not None or self.player_fill is not None:
            fill = fill if fill is not None and fill[0] else None
            if fill != self.player_fill:
                self.player_fill = fill
                self.upload_discs()

    def update_triggers(self, position):
        """The prompt checks of the live actors near Link (botw.prompttriggers), once a frame. Line of sight uses the
        map collision this view decoded; it is read here too (a few ms a frame) when Map collision is off."""
        from .prompttriggers import RANGE
        if self.triggers.frame == self.frames and self.triggers.clients is not None:
            return
        sight = self.trigger_parts.get("sight", True)
        start = time.perf_counter()
        if sight and not (self.objects_needed and (self.collision or not self.behind_terrain)):
            self.step_live_static(position, 0.004)
        start = self.lap("prompts: collision read", start)
        items = [(item.address, item.name) for item in self.live.near(position, RANGE, 200)] if self.live else []
        view_proj = self.view_proj

        def on_screen(point):
            found = self.project(view_proj[0], view_proj[1], point) if view_proj else None
            return found is not None and 0.0 <= found[0] <= 1280.0 and 0.0 <= found[1] <= 720.0
        done = self.live_static.done if sight and self.live_static is not None else None
        self.triggers.lap = self.lap
        parts = self.trigger_parts
        self.triggers.update(items, self.frames, on_screen if view_proj else None, done, sight,
                             prompts=parts.get("prompts", True), targets=parts.get("targets", True))

    def save_position(self):
        """PlayerSavePos, read every frame (the game rewrites it every frame saving is allowed); its address is
        looked up again every 120 frames, or when it stops being readable."""
        if self.save_address is None or self.frames - self.save_found_at >= 120 \
                or not memory.is_valid_address(self.save_address, 12):
            found = game.flag_address("PlayerSavePos", "vector3f")
            self.save_address, self.save_found_at = (found[0] if found else None), self.frames
        if self.save_address is None:
            return None
        value = game.floats(self.save_address, 3)
        return value if any(value) and all(math.isfinite(v) for v in value) else None

    def draw_triangle(self, position, lines, colors, fill=None):
        """The static collision triangle Link stands on (outline in its material's colour) and its normal, added to
        the ground markers' lines."""
        info = self.ground_info.under(position) if self.ground_info is not None else None
        if info:
            a, b, c = info["triangle"]
            color = MATERIAL_COLORS.get(info["material"], 0xFFFFFFFF)
            lifted = [(v[0], v[1] + 0.03, v[2]) for v in (a, b, c)]
            for p, q in ((0, 1), (1, 2), (2, 0)):
                lines.extend((*lifted[p], *lifted[q]))
            centre = tuple(sum(v[i] for v in (a, b, c)) / 3 for i in range(3))
            n = info["normal"]
            lines.extend((*centre, *(centre[i] + n[i] * 1.5 for i in range(3))))
            colors.extend([color] * 3 + [0xFFFFFFFF])
            if fill is not None:
                fill[0].extend((*lifted[0], *lifted[1], *lifted[2]))
                fill[1].append((color & 0xFFFFFF) | FILL_ALPHA)

    # ------------------------------------------------------------------ timing
    def lap(self, stage, start):
        """Time spent in a stage since `start` (perf_counter): a running average and the recent worst, in ms."""
        now = time.perf_counter()
        spent = (now - start) * 1000.0
        entry = self.timings.setdefault(stage, [spent, spent, 0])
        entry[0] += (spent - entry[0]) * 0.1
        entry[2] += 1
        entry[1] = spent if spent > entry[1] or entry[2] % 60 == 0 else entry[1]
        return now

    def timing_rows(self):
        return [(stage, f"{avg:.2f} ms  (worst {worst:.1f})") for stage, (avg, worst, _n) in self.timings.items()]

    # ------------------------------------------------------------------ live actors
    def update_live(self, position):
        """Refresh the live actor list (every 20 frames), the loaded objects, and upload the live meshes."""
        nearby = {}
        if self.live.hash_path is None:              # every placement near Link votes, not only the origins shown
            for row in self.near_rows or self.objects:   # (trigger areas alone need the loaded set too)
                nearby.setdefault(row[0], []).append(row)
        start = time.perf_counter()
        self.live.update(nearby)
        start = self.lap("live list + search", start)
        hiding = self.loaded_only or (self.areas and self.areas_loaded)
        if self.checking_loaded and (self.frames % 60 == 0 or (hiding and not self.loaded_hashes
                                                                and self.frames % 10 == 0)):
            loaded = frozenset(h for h in self.live.by_hash if h in self.by_hash)
            if loaded != self.loaded_hashes:
                self.loaded_hashes = loaded
                if getattr(self, "origin_spans", None) is not None and self.building is None:
                    self.colour_origins()
        # While map collision is catching up, keep live lists smaller so Windows stays under the script budget.
        busy = self.collision and (self.collision_building is not None
                                   or (self.live_static is not None and self.live_static.busy))
        live_cap, collider_cap = (96, 24) if busy else (160, 48)
        near = self.live.near(position, self.radius, 300) if (self.live_actors or self.live_colliders) else []
        near = [item for item in near if item.name not in HIDDEN_ACTORS]
        if self.focused_live is not None or self.isolated_live is not None or self.isolated is not None:
            near = [item for item in near if self.live_shown(item)]
        self.live_near = near
        if self.live_actors and self.frames % 2 == 1:
            self.live.track(near[:live_cap])                   # moving actors: positions every other frame
            lines, colors = array("f"), array("I")
            origins = self.origins and self.any_type
            for item in near[:live_cap]:
                x, y, z = item.position
                color = TYPE_COLOR[origin_type(item.name)] if item.name else 0xFFB0A898
                row = self.by_hash.get(item.hash) if (origins and item.hash) else None
                if row is not None:                      # a map object's own actor: its origin is the marker;
                    ox, oy, oz = row[1]                  # a line shows where it went
                    if (x - ox) ** 2 + (y - oy) ** 2 + (z - oz) ** 2 > 0.25:
                        lines.extend((ox, oy, oz, x, y, z, x, y, z, x, y + 1.2, z))
                        colors.extend([color] * 2)
                    continue
                lines.extend((x, y, z, x, y + 1.6, z, x - 0.4, y, z, x + 0.4, y, z, x, y, z - 0.4, x, y, z + 0.4))
                colors.extend([color] * 3)
            upload(GROUP_LIVE, lines, colors or array("I", [0xFFFFFFFF]), lines=True, on_top=True)
        elif not self.live_actors:
            upload(GROUP_LIVE, array("f"), array("I", [0xFFFFFFFF]), lines=True)
        start = self.lap("live markers", start)
        lines, colors = array("f"), array("I")
        self.live_kinds = {}
        if self.live_colliders and self.frames % 2 == 0:
            roles = None if all(self.live_roles.values()) else {k for k, on in self.live_roles.items() if on}
            fill = (array("f"), array("I")) if self.fill_colliders else None
            reach = (getattr(self, "eye", None), self.draw_distance) if fill is not None and DRAW["supported"] else None
            self.live_kinds = self.live.collider_lines(near[:collider_cap], lines, colors, roles,
                                                       self.colliders_by_shape, fill, fill_reach=reach)
            if fill is not None or getattr(self, "live_fill", None):
                self.live_fill = fill
                self.upload_fill()
            self.role_counts = dict(getattr(self.live, "role_counts", {}))
            if self.collider_labels and getattr(self, "eye", None) is not None:
                from . import physlayers
                physlayers.load(self.decode)
                self.collider_names = self.live.collider_names(self.eye)
            else:
                self.collider_names = []
            upload(GROUP_LIVE_COLLIDERS, lines, colors or array("I", [0xFF6FCF7F]),
                         lines=True, on_top=not self.behind_terrain)
            self.lap("live colliders", start)
        elif not self.live_colliders:
            self.collider_names = []
            upload(GROUP_LIVE_COLLIDERS, lines, array("I", [0xFF6FCF7F]), lines=True)
            if self.live_fill:
                self.live_fill = None
                self.upload_fill()

    # ------------------------------------------------------------------ combos
    def release(self):
        self.focused = self.isolated = self.focused_live = self.isolated_live = None
        return "Showing every object again"

    def aimed(self):
        """(map object row, live actor) the combos act on: what the info panel shows."""
        row, item = self.panel_subject()
        if row is None and item is None:
            raise RuntimeError("aim at a map object or live actor first (Map objects or Live actors on)")
        return row, item

    def toggle_focus(self):
        """Keep the centre object or live actor: only it is shown (other map objects and live actors hidden), its
        shape and details stay up when the camera turns away."""
        if self.focused is not None or self.focused_live is not None:
            return self.release()
        row, item = self.aimed()
        if row is not None:
            self.focused = row
            self.isolated = frozenset((row[4],))
            return f"Focused on {row[0]}: only it is shown (again to release)"
        self.focused_live, self.isolated = item.address, frozenset()
        return f"Focused on live actor {item.name or '?'}: only it is shown (again to release)"

    def focus_point(self):
        """Where the focused map object or live actor is now, or None."""
        if self.focused_live is not None:
            item = self.focused_item()
            if item is None:
                return None
            self.live.track([item])
            return tuple(item.position) if item.position is not None else None
        return tuple(self.focused[1]) if self.focused is not None else None

    def toggle_focus_camera(self, freecam, mover=None):
        """Inspect only this object: only it is shown and the free camera circles it (right stick turns, left stick
        zooms, ZR / ZL aim up / down); X switches to moving it (toggle_focus_move). Again: focus, moving and free
        camera all off."""
        if self.focused is not None or self.focused_live is not None:
            self.release()
            self.stop_focus_move(mover)
            if freecam.on:
                freecam.stop()
            return "Focus and free camera off"
        message = self.toggle_focus()
        point = self.focus_point()
        if point is None:
            self.release()
            raise RuntimeError("its position is not known")
        try:
            freecam.look_at(point, distance=8.0)
        except RuntimeError:
            self.release()
            raise
        return message.split(":")[0] + ": the free camera circles it (right stick turns, left stick zooms, " \
                                        "X moves it); the combination again to stop"

    def focus_camera_on(self, freecam):
        """The focus camera of toggle_focus_camera is on (something focused, the free camera circling)."""
        return (self.focused is not None or self.focused_live is not None) and freecam.on \
            and freecam.orbit is not None

    def toggle_focus_move(self, freecam, mover):
        """X in the focus camera: switch between observing the object (the sticks circle it) and moving it (the
        sticks move it, as the Actor viewer's Move: left stick relative to the camera, ZR / ZL up / down, hold Y
        faster, right stick still turns the camera). A map object is moved through its live actor, so it must be
        loaded. None when the focus camera is off."""
        if not self.focus_camera_on(freecam):
            return None
        if mover.driving:
            self.stop_focus_move(mover)
            return "Observing it: the sticks circle it (X moves it)"
        _row, item = self.panel_subject()
        if item is None:
            raise RuntimeError("it is not loaded: only a live actor can be moved")
        mover.target = (item.address, item.name)
        message = mover.start_drive(camera=False)
        self.focus_mover = mover
        return message.replace("B stops", "X observes it again")

    def stop_focus_move(self, mover=None):
        mover = mover or self.focus_mover
        if self.focus_mover is not None and mover is not None and mover.driving:
            mover.stop_drive()
        self.focus_mover = None

    def follow_focus(self, freecam):
        """Every frame: the focus lasts only while the free camera is on, which keeps circling a moving actor."""
        if self.focused is None and self.focused_live is None:
            return
        if not freecam.on:
            self.release()
            self.stop_focus_move()
            return
        if self.focus_mover is not None:
            if self.focus_mover.driving:
                return                              # the mover keeps the camera on the point it moves
            self.focus_mover = None                 # B stopped it: observing again
        if self.focused_live is not None and freecam.orbit is not None:
            point = self.focus_point()
            if point is not None:
                freecam.orbit = point

    def toggle_isolate(self):
        if self.isolated is not None or self.isolated_live is not None:
            return self.release()
        row, item = self.aimed()
        if row is not None:
            self.isolated = self.groups.get(row[4], frozenset((row[4],)))
            return f"Only the generation group of {row[0]} ({len(self.isolated)} objects)"
        self.isolated, self.isolated_live = frozenset(), frozenset((item.address,))
        return f"Only {item.name or '?'}: a live actor that is no map object has no generation group"

    def despawn_aimed(self):
        """Delete the live actor of what the info panel shows, through the game's BaseProc::deleteLater (the map
        object may come back when its area loads again)."""
        row, item = self.aimed()
        if item is None:
            raise RuntimeError(f"{row[0]} is not loaded: no live actor to despawn")
        if item.name in PROTECTED_ACTORS or (item.name or "").startswith(("GameRom", "GameROM")):
            raise RuntimeError(f"{item.name} cannot be despawned (the game needs it)")
        if not hasattr(memory, "call"):
            raise RuntimeError("This Cemu build cannot call game functions")
        address, opcode = DELETE_LATER
        memory.call(address, (item.address, 0), expected_opcode=opcode)
        return f"Despawning {item.name}"

    def spawn_aimed(self, spawner):
        """Create the map object the info panel shows at its map place (position, its whole rotation and scale, and
        the weapons it carries), through the game's ActorCreator (botw.calls.Spawner). The new actor is not tied to the
        placement: it has no map hash and is not saved."""
        row, _item = self.aimed()
        if row is None:
            raise RuntimeError("aim at a map object (a live actor alone has no map place to spawn from)")
        scale = tuple(scale3(row[3]))
        if all(abs(float(v) - 1.0) < 1e-6 for v in scale):
            scale = None
        params = row[6] if len(row) > 6 and isinstance(row[6], dict) else {}
        carried = [(key, value) for key, value in params.items()
                   if (key.startswith("EquipItem") or key == "ArrowName") and isinstance(value, str) and value
                   and value != "Default"]
        rotation = tuple(row[2]) if isinstance(row[2], list) else (0.0, float(row[2] or 0.0), 0.0)
        problem = spawner.spawn(row[0], tuple(float(v) for v in row[1]), rotation, scale=scale,
                                params=carried)
        if problem:
            raise RuntimeError(problem if problem != "busy" else "a spawn is still running; try again")
        loaded = self.live is not None and row[4] in self.live.by_hash
        return f"Spawning {row[0]} at its map place" + (" (it is loaded already: a second one)" if loaded else "")

    def live_shown(self, item):
        """Whether a live actor is drawn while something is focused or isolated: only the chosen one(s)."""
        if self.focused_live is not None:
            return item.address == self.focused_live
        if self.isolated_live is not None:
            return item.address in self.isolated_live
        if self.isolated is not None:
            return bool(item.hash) and item.hash in self.isolated
        return True

    def focused_item(self):
        address = self.focused_live
        return next((item for item in self.live.items if item.address == address), None) if self.live else None

    # ------------------------------------------------------------------ frame
    def hide(self):
        """Stop drawing for now (a full-screen page is open); the meshes stay uploaded."""
        if self.loaded_key is not None:
            overlay.mesh_camera([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0], projection(1.0), enabled=False)

    def draw(self, style):
        """Every frame (also while the menu is closed). Returns the picked object row or None."""
        self.frames += 1
        if not self.enabled:
            if self.loaded_key is not None or self.drew:     # the last layer was switched off: nothing stays on screen
                overlay.clear_mesh()
                self.ground_uploaded = None
                SHOWING.clear()
                self.loaded_key = self.contact_key = self.spots_key = self.pick_key = None
                self.drew = self.ground_drawn = self.triangle_drawn = False
            return None
        self.drew = True
        if self.state is not None and self.state.loading:
            self.problem = "loading"
            self.hide()                                   # the old camera must not keep old shapes up
            return None
        camera = look_at_camera()
        position = game.player_position()
        if camera is None or position is None:
            self.problem = "camera or Link not loaded"
            return None
        view = view_matrix(camera)
        if view is None:
            self.problem = "the camera matrix does not look right"
            return None
        proj = self.game_projection(camera)
        self.eye = eye_of(view)
        begin = time.perf_counter()
        # Apply draw distance before collision uploads this frame (cheap mesh_set_distance when available).
        set_draw_distance(self.draw_distance)
        if self.wants_live:
            self.update_live(position)
        start = time.perf_counter()
        # Live Havok decode/upload only when Map collision is on, or when "show through terrain" is off (occluder).
        # Defaults: collision off + behind_terrain on → no live collision work (offline gamedata collision files are
        # separate and must not run automatically either — they hitch the GIL every few seconds).
        need_live_collision = self.collision or (self.objects_needed and not self.behind_terrain)
        if need_live_collision:
            self.step_live_static(position)
            start = self.lap("static collision (memory)", start)
        elif self.live_static is not None or self.collision_building is not None:
            self.collision_building = None
            if not self.collision:
                self.live_static = None
                self.live_terrain = None
                self.static_key = self.terrain_key = None
        if self.objects_needed:
            self.load(position)
            self.step_build()
        elif self.loaded_key is not None:
            self.unload()
        start = self.lap("objects (load)", start)
        self.load_areas(position)
        if self.frames % 15 == 0 or self.spots_key is None:
            self.load_spots()
        wanted = self.ground_link or self.ground_horse or self.save_point or self.ground_triangle or self.body_arrows \
            or self.surf_board or self.surf_impulse or self.horse_slide or self.ledge_guard or self.locked_state \
            or self.soul or self.attention or self.prompt_triggers or bool(self.link_groups())
        self.view_proj = (view, proj)
        if wanted:
            self.draw_grounds(position)
        elif self.ground_drawn:                        # just switched off: take the last drawing away
            upload(GROUP_GROUND, array("f"), array("I", [0]), lines=True, on_top=True)
            self.ground_uploaded = None
            if self.player_fill is not None:
                self.player_fill = None
                self.upload_discs()
        self.ground_drawn = wanted
        start = self.lap("areas + points + grounds", start)
        flush_draw_distance(0.004)
        # Object Radius can be huge (selection); camera depth cull stays capped so Windows projection stays cheap.
        camera_distance = max(_finite_distance(self.draw_distance, 300.0),
                              min(_finite_distance(self.radius, 2800.0), CAMERA_DISTANCE_CAP), 2800.0)
        camera = dict(fill_opacity=self.opacity * 0.5, line_opacity=self.opacity, max_distance=camera_distance,
                      line_thickness=1.0, max_triangles=self.triangle_budget(), occlude=not self.behind_terrain)
        flat = [v for row in view for v in row]
        if DRAW["occluder"]:          # the terrain hides lines only up to the collision draw distance (cheaper)
            try:
                overlay.mesh_camera(flat, proj, occluder_distance=self.draw_distance, **camera)
            except TypeError:         # an older Cemu: the occluder is used to the farthest group's distance
                DRAW["occluder"] = False
        if not DRAW["occluder"]:
            overlay.mesh_camera(flat, proj, **camera)
        start = self.lap("mesh camera", start)
        picked = None
        self.label_cells, self.labelled = set(), set()     # screen space taken by names this frame
        if self.object_layer and (self.labels or self.inspect):
            picked = self.draw_labels(view, proj, style, position)
        else:
            self.picked = self.focused
            self.pick_distance = 0.0 if self.focused is not None else None
        start = self.lap("object labels", start)
        if self.board_labels and (self.surf_board or self.surf_impulse or self.horse_slide or self.ledge_guard
                                  or self.locked_state or self.soul or self.attention or self.prompt_triggers
                                  or self.link_groups()):
            label_start = time.perf_counter()
            self.draw_board_labels(view, proj, style)
            self.lap("board + link labels", label_start)
        if self.collider_labels and self.live_colliders and self.collider_names:
            self.draw_collider_names(view, proj, style)
        if self.live_actors:
            self.draw_live(view, proj, style)
        else:
            self.live_picked = None
        start = self.lap("live labels", start)
        self.subject = (None, None)
        if self.inspect:
            self.draw_panel(style, position)
        if self.collision and self.collision_colors == "material" and self.collision_legend and not self.panels_hidden:
            self.draw_legend(style)
        start = self.lap("inspect panel", start)
        self.load_pick(position)
        self.sweep()
        self.lap("world view total", begin)
        return picked

    def game_projection(self, camera):
        """The projection the game draws with this frame (16 floats, row major).

        Field of view: read every frame from the sead projection found near the camera (an angle followed by the
        sine, cosine and tangent of its half). Once found it is kept while it still reads as a projection, down to
        NARROW (the scope zooms far below the 0.3 a search takes), and kept across camera switches: a camera the
        game switches to uses it too unless it stops reading, and only then is one searched for. Aspect and frustum
        offset: the screen's, so they do not change with zooming. They are learned from the game's own projection
        matrix the first time it matches the live field of view exactly (a neighbouring projection's matrix, with
        another aspect, can sit close by) and kept; until then 16:9. While the matrix matches the live angle it is
        used as is; while the game is zooming and has not rebuilt it, the matrix is rebuilt from the live angle with
        the learned aspect. Off (auto_fovy False) or nothing found: the page's field of view at 16:9."""
        self.found_fovy = None
        if not self.auto_fovy:
            self._shape = (None, self.frames, (16 / 9, 0.0, 0.0, "manual"), None)
            return projection(math.radians(self.fovy_degrees))
        known = self.projections.get(camera)
        shared = getattr(self, "_render_projection", None)
        if known is None and shared is not None and projection_angle(shared[0], NARROW) is not None:
            known = self.projections[camera] = shared        # a new camera: the projection in use goes on
        if known is None or projection_angle(known[0], NARROW) is None:
            wait = 10 if known is not None else 60          # a lost projection soon, a missing one now and then
            if camera != self.projection_camera or self.searched_at is None or self.frames - self.searched_at >= wait:
                self.searched_at = self.frames
                address = find_fovy_address(camera)
                found = game_projection_shape(address, exact=True) if address else None
                known = (address, found[3] if found else None) if address else None
                print(f"botw_menu: camera {camera:08X}: projection at {address:08X}, matrix "
                      f"{'-0x%X, aspect %.4f' % (found[3], found[0]) if found else 'not found yet'}"
                      if address else f"botw_menu: camera {camera:08X}: no projection found near it")
                if known is None:
                    self.projections.pop(camera, None)
                else:
                    self.projections[camera] = known
                    if len(self.projections) > 16:
                        self.projections.pop(next(iter(self.projections)))
        self.projection_camera = camera
        address, offset = known if known is not None else (None, None)
        angle = projection_angle(address, NARROW)
        if angle is None:
            last = getattr(self, "_last_proj", None)
            self._shape = (None, self.frames, (16 / 9, 0.0, 0.0, "not found, last kept" if last else "16:9 (assumed)"),
                           None)
            return last or projection(math.radians(self.fovy_degrees))
        self._render_projection = known
        self.fovy_address, self.found_fovy = address, angle
        f = 1.0 / math.tan(angle / 2)
        matrix = game_matrix(address, offset) if offset is not None else None
        if matrix is None and (self.frames - getattr(self, "_matrix_search", -999) >= 30 or offset is not None):
            self._matrix_search = self.frames             # not known yet (or moved): look for an exact one now and then
            found = game_projection_shape(address, offset, NARROW, exact=True)
            offset = found[3] if found else None
            self.projections[camera] = known = (address, offset)
            self._render_projection = known
            matrix = game_matrix(address, offset) if offset is not None else None
        near_far = game_near_far(address)
        near, far = near_far if near_far else (0.1, 30000.0)
        if matrix is not None and abs(matrix[5] - f) <= 1e-3 * f:
            proj, source = matrix, "game matrix"
            shape = (matrix[5] / matrix[0], -matrix[2], -matrix[6])
            if 1.3 <= shape[0] <= 4.0:
                self.learned_shape = shape
        else:
            learned = getattr(self, "learned_shape", None)
            aspect, sx, sy = learned if learned else (16 / 9, 0.0, 0.0)
            proj = projection(angle, aspect, near, far, (sx, sy))
            source = "game matrix, live angle" if learned else "16:9 (assumed)"
        aspect, sx, sy = proj[5] / proj[0], -proj[2], -proj[6]
        self._shape = (address, self.frames, (aspect, sx, sy, source), offset)
        self._near_far = (near, far) if near_far else None
        key = (round(aspect, 3), round(sx, 3), round(sy, 3))
        if key != getattr(self, "_shape_reported", None) and \
                (abs(aspect - 16 / 9) > 0.005 or abs(sx) > 0.002 or abs(sy) > 0.002):
            self._shape_reported = key
            print(f"botw_menu: the game's projection is aspect {aspect:.4f}, shifted ({sx:.4f}, {sy:.4f}) "
                  f"({source}); the world view follows it")
        self._last_proj = proj
        return proj

    def triangle_budget(self):
        """Filled triangles Cemu draws a frame (the nearest; lines get three times as many). Every fill shares the
        one budget, so with fills on it is raised: at 35,000 filled map collision ran out well inside the collision
        draw distance (its lines went on) and the edge moved as Link did. Cemu takes at most 200,000."""
        if not self.fill_volumes:
            return 35000
        return 200000 if self.collision_filled and self.collision else 120000

    def loaded_known(self):
        """Whether the loaded objects can be told yet: the live actor list is there and has found where actors keep
        their map object hash. Until then trigger areas are not hidden as unloaded (nothing would show)."""
        return self.live is not None and self.live.hash_path is not None

    def player_views(self):
        """A player page shape that can be filled is on (Link physics, soul, surf board, ledge / slide, ground triangle)."""
        return bool(self.surf_board or self.horse_slide or self.ledge_guard or self.ground_triangle or self.soul
                    or self.link_groups())

    @property
    def fill_volumes(self):
        """Every world view drawn filled (see-through) where it can be: map collision, actor colliders, trigger areas
        and object bounds, the player page's shapes and shrine cylinders. Setting it sets them all."""
        return self.collision_filled or self.fill_areas or self.fill_colliders or self.fill_player or self.fill_shrines

    @fill_volumes.setter
    def fill_volumes(self, on):
        self.collision_filled = self.fill_areas = self.fill_colliders = self.fill_player = self.fill_shrines = bool(on)

    def link_groups(self):
        """The groups of Link's own physics that are switched on (botw.linkphysics.GROUPS keys)."""
        return {key for key, on in (("normal", self.link_normal), ("ragdoll", self.link_ragdoll),
                                    ("controller", self.link_controller)) if on}

    def draw_board_labels(self, view, proj, style):
        """The shield-surf board's values, Link's body names and the surf impulse's values, written beside them
        (board_lines / LinkPhysics.lines / SurfImpulse.lines labels). The text is a lighter shade of its line's
        colour, and labels sharing a colour step through slightly different hues, so text stands out from the
        lines and from its neighbours; each has a dark shadow."""
        seen = {}
        for point, color, text in self.board_labels:
            at = self.project(view, proj, point)
            if at is None:
                continue
            base = color & 0xFFFFFF
            index = seen.get(base, 0)
            seen[base] = index + 1
            color = label_shade(base, index)
            where = (at[0] + 6, at[1] - 8)
            if self.fast_labels:
                overlay.text((where[0] + 1, where[1] + 1), theme.SHADOW, text, 13.0)
                overlay.text(where, color, text, 13.0)
            else:
                style.text(where, color, text, 14, shadow=theme.SHADOW)

    def draw_collider_names(self, view, proj, style):
        """Actor collider names (owner / body: layer, what it collides with), nearest the camera first; one that
        would overlap a name already drawn this frame is skipped."""
        for point, color, text in self.collider_names:
            at = self.project(view, proj, point)
            if at is None or math.hypot(at[0] - 640, at[1] - 360) > self.max_label_distance:
                continue
            where = (at[0] + 6, at[1] - 8)
            if not self.take_place(where[0], where[1], text, 12):
                continue
            color = label_shade(color & 0xFFFFFF, 0)
            if self.fast_labels:
                overlay.text((where[0] + 1, where[1] + 1), theme.SHADOW, text, 12.0)
                overlay.text(where, color, text, 12.0)
            else:
                style.text(where, color, text, 13, shadow=theme.SHADOW)

    def take_place(self, x, y, text, size):
        """True (and the place is taken) when a name at (x, y) overlaps no name drawn before it this frame; names are
        drawn nearest first, so a far one behind a near one is skipped instead of piling up."""
        cells = getattr(self, "label_cells", None)
        if cells is None:
            return True
        width = len(text) * size * 0.5
        wanted = {(cx, cy) for cx in range(int(x // 40), int((x + width) // 40) + 1)
                  for cy in range(int(y // 16), int((y + size) // 16) + 1)}
        if wanted & cells:
            return False
        cells |= wanted
        return True

    def project(self, view, proj, point):
        vx, vy, vz = (row[0] * point[0] + row[1] * point[1] + row[2] * point[2] + row[3] for row in view)
        cx = proj[0] * vx + proj[2] * vz
        cy = proj[5] * vy + proj[6] * vz
        w = -vz
        if w <= 0.1:
            return None
        sx, sy = (cx / w + 1) * 640, (1 - cy / w) * 360
        return (sx, sy, w) if -50 < sx < 1330 and -50 < sy < 770 else None

    def near_camera(self, rows, key, where=lambda row: row[1], limit=LABEL_CANDIDATES):
        """The `limit` rows nearest the camera (names and the centre pick follow the camera, the free camera too, not
        Link). Re-chosen when the camera moved 4 m, the list changed, or every 30 frames."""
        eye = getattr(self, "eye", None)
        if eye is None or len(rows) <= limit:
            return rows[:limit]
        cache = self.__dict__.setdefault("_near_cache", {})
        old = cache.get(key)
        if old is not None and old[1] is rows and self.frames - old[2] < 30 and \
                (old[0][0] - eye[0]) ** 2 + (old[0][1] - eye[1]) ** 2 + (old[0][2] - eye[2]) ** 2 < 16.0:
            return old[3]
        x, y, z = eye

        def distance(row):
            px, py, pz = where(row)
            return (px - x) ** 2 + (py - y) ** 2 + (pz - z) ** 2
        chosen = heapq.nsmallest(limit, rows, key=distance)
        cache[key] = (eye, rows, self.frames, chosen)
        return chosen

    def draw_live(self, view, proj, style):
        """Names of the nearest live actors (moving ones included), and the one nearest the screen centre (for the
        info panel)."""
        self.live_picked = self.live_at = self.live_distance = None
        if not self.live_actors or self.live is None:
            return
        shown, best = [], 80.0
        items = [item for item in self.live.items if item.name not in HIDDEN_ACTORS]
        if self.focused_live is not None or self.isolated_live is not None or self.isolated is not None:
            items = [item for item in items if self.live_shown(item)]
        items = self.near_camera(items, "live", lambda item: item.position, 150)
        points = [(item.position[0], item.position[1] + 1.8, item.position[2]) for item in items]
        for item, at in zip(items, self.project_many(view, proj, points)):
            if at is None:
                continue
            shown.append((at[2], at, item))
            distance = abs(at[0] - 640) + abs(at[1] - 360)      # the same measure as the map object pick
            if distance < best:
                best, self.live_picked, self.live_at = distance, item, at
        if self.live_picked is not None:
            self.live_distance = best
        if not self.live_labels:
            return
        labelled = getattr(self, "labelled", set())
        for _depth, at, item in sorted(shown, key=lambda entry: entry[0])[:35]:
            if item.hash and item.hash in labelled:      # its map object's name is already up (merged)
                continue
            if math.hypot(at[0] - 640, at[1] - 360) > self.max_label_distance:
                continue
            name = "* " + (item.name or "?")
            if not self.take_place(at[0] - 4, at[1] - 16, name, 13):
                continue
            color = (TYPE_COLOR[origin_type(item.name)] if item.name else 0xFFB0A898) & 0xFFFFFF | 0xF0000000
            if self.fast_labels:
                overlay.text((at[0] - 4, at[1] - 16), color, name, 12.0)
            else:
                style.text((at[0] - 4, at[1] - 16), color, name, 13, shadow=theme.SHADOW)

    def panel_subject(self):
        """(map object row or None, live actor or None) the info panel shows: the one nearer the screen centre, a map
        object and its own actor together."""
        row, item = self.picked, self.live_picked
        if self.focused_live is not None:
            item = self.focused_item()
            return (self.by_hash.get(item.hash) if item is not None and item.hash else None), item
        if self.focused is not None:
            row, item = self.focused, None
        elif item is not None:
            own = self.by_hash.get(item.hash) if item.hash else None
            if row is not None and own is row:
                pass
            elif row is None or (self.live_distance if self.live_distance is not None else 1e9) < \
                    (self.pick_distance if self.pick_distance is not None else 1e9):
                row = own
            else:
                item = None
        if row is not None and item is None and self.live is not None:
            item = self.live.by_hash.get(row[4])
        return row, item

    def info_lines(self, row, item, link):
        """[(text, colour)] for the info panel: the same rows for a map object, its live actor, or a live actor that
        is no map object."""
        grey, white = 0xFFA39C8D, 0xFFF2EADB
        name = row[0] if row is not None else (item.name or "?")
        kind = origin_type(name)
        labels = {k: l for k, l, *_r in ORIGIN_TYPES}
        lines = [(name + ("   (live)" if item is not None else ""), TYPE_COLOR[kind])]
        here = item.position if item is not None else row[1]
        lines.append(("  ".join(f"{v:.1f}" for v in here) + f"    {math.dist(here, link):.0f} m away", white))
        if row is not None:
            moved = math.dist(here, row[1]) if item is not None else 0.0
            lines.append((f"hash 0x{row[4]:08X}  links {row[5]}  {labels[kind]}"
                          + (f"  (moved {moved:.1f} m from its map place)" if moved > 0.5 else ""), grey))
        else:
            lines.append((f"{labels[kind]}, not a map object" + (f"  hash 0x{item.hash:08X}" if item.hash else ""),
                          grey))
        own = unload_distance(name, self.actors)
        if row is not None and (self.unload_radius or self.isolated is not None or self._groups is not None):
            group, who = self.group_unload(row)
            members = len(self.groups.get(row[4], ()))
        else:                                                     # generation groups are built only when used
            group, who, members = own, name, 1
        if group is not None:
            lines.append((f"unload {group:g} m (group of {members}; set by {who})" if who != name or members > 1
                          else f"unload {group:g} m", 0xFFFF9F40))
        elif own is None:
            lines.append(("unload: no traverseDist", grey))
        if row is not None and shape_of(row):
            state = "Link inside" if inside(row, link) else "Link outside"
            lines.append((f"{shape_size(row)}  -  {state}", CONTACT if inside(row, link) else area_color(row[0])))
        if row is not None and (row[0] in SHRINE_ENTRANCES or row[0].startswith("DgnObj_DLC")):
            flat = math.hypot(link[0] - row[1][0], link[2] - row[1][2])
            lines.append((f"entrance radius {SHRINE_RADIUS:g} m: Link at {flat:.1f} m on XZ",
                          CONTACT if flat <= SHRINE_RADIUS else 0xFFC08CF0))
        if item is not None:
            lines.append((f"actor 0x{item.address:08X}  vtable 0x{item.vtable:08X}", grey))
            roles = self.live.roles_of(item) if hasattr(self.live, "roles_of") else []
            if roles:
                order = [key for key, *_r in BODY_ROLES]
                main = min((role for _n, role in roles), key=order.index)
                counts = {}
                for body, _role in roles:
                    counts[body or "unnamed"] = counts.get(body or "unnamed", 0) + 1
                lines.append((f"{len(roles)} bodies: " + ", ".join(n + (f" x{c}" if c > 1 else "")
                                                                  for n, c in counts.items()), ROLE_COLOR[main]))
            else:
                lines.append(("no rigid bodies found (yet)", grey))
        elif row is not None and (self.checking_loaded or self.live_actors):
            lines.append(("not loaded (no live actor with its hash)", grey))
        params = row[6] if row is not None and len(row) > 6 and isinstance(row[6], dict) else {}
        lines += [(f"{k}: {v}", white) for k, v in list(params.items())[:3]]
        if row is None:
            profile = self.actors.get(name, {}).get("profile")
            if profile:
                lines.append((f"profile {profile}", white))
        return lines[:9]

    def draw_panel(self, style, link):
        """One info panel (bottom right) for whatever is nearest the screen centre: map object, live actor or both."""
        row, item = self.subject = self.panel_subject()
        if row is None and item is None:
            return
        if row is None or row is not self.picked:                 # a live actor was chosen: mark it
            at = self.live_at if item is self.live_picked else None
            if at is not None:
                color = TYPE_COLOR[origin_type(item.name)] if item.name else 0xFFB0A898
                overlay.circle((at[0], at[1]), 10, color, 2.0)
        if not self.object_panel or self.panels_hidden:
            return
        lines = self.info_lines(row, item, link)
        x, y = 860, 720 - 16 - 22 * len(lines)
        overlay.rect_filled((x - 10, y - 8), (1270, y + 22 * len(lines) + 4), 0xC0060709, 6)
        for i, (line, color) in enumerate(lines):
            style.text((x, y + 22 * i), color, style.fit(line, 400, 16), 16, shadow=theme.SHADOW)

    def project_many(self, view, proj, points):
        """Screen positions [(x, y, depth) or None] of many points (one pass, no generator per point)."""
        (a0, a1, a2, a3), (b0, b1, b2, b3), (c0, c1, c2, c3) = view
        p0, p2, p5, p6 = proj[0], proj[2], proj[5], proj[6]
        found = []
        for x, y, z in points:
            vz = c0 * x + c1 * y + c2 * z + c3
            w = -vz
            if w <= 0.1:
                found.append(None)
                continue
            vx = a0 * x + a1 * y + a2 * z + a3
            sx = ((p0 * vx + p2 * vz) / w + 1) * 640
            sy = (1 - (p5 * (b0 * x + b1 * y + b2 * z + b3) + p6 * vz) / w) * 360
            found.append((sx, sy, w) if -50 < sx < 1330 and -50 < sy < 770 else None)
        return found

    def draw_labels(self, view, proj, style, link):
        shown, best, picked = [], 90.0, None
        if self.loaded_only:
            token = (id(self.objects), self.loaded_hashes)
            if getattr(self, "_loaded_rows", (None,))[0] != token:
                self._loaded_rows = (token, [row for row in self.objects if row[4] in self.loaded_hashes])
            rows = self.near_camera(self._loaded_rows[1], "loaded")
        else:
            rows = self.near_camera(self.objects, "objects")
        areas = []
        if self.areas:                                         # trigger areas are named with the map objects too
            token = (id(getattr(self, "area_rows", None)), self.loaded_hashes if self.areas_loaded else None,
                     tuple(self.area_on.values()))
            if getattr(self, "_area_label_rows", (None,))[0] != token:
                self._area_label_rows = (token, [row for row in getattr(self, "area_rows", [])
                                                 if (not (self.areas_loaded and self.loaded_known())
                                                     or row[4] in self.loaded_hashes)
                                                 and self.area_on.get(area_kind(row[0]), True)])
            areas = self.near_camera(self._area_label_rows[1], "areas")
        if areas:
            seen = {row[4] for row in rows}
            area_hashes = {row[4] for row in areas}
            rows = rows + [row for row in areas if row[4] not in seen]
        else:
            area_hashes = frozenset()
        for row, at in zip(rows, self.project_many(view, proj, [row[1] for row in rows])):
            if at is None:
                continue
            shown.append((at[2], at, row))
            distance = abs(at[0] - 640) + abs(at[1] - 360)
            if distance < best:
                best, picked = distance, (row, at)
        if self.labels:
            contact = getattr(self, "contact", ())
            text = overlay.text if self.fast_labels else None
            for _depth, at, row in sorted(shown, key=lambda item: item[0])[:45]:
                # only names within max_label_distance pixels of the screen centre (nearest first)
                if math.hypot(at[0] - 640, at[1] - 360) > self.max_label_distance:
                    continue
                color = CONTACT if row[4] in contact else \
                    area_color(row[0]) if row[4] in area_hashes else TYPE_COLOR[origin_type(row[0])]
                alpha = 0x70000000 if self.checking_loaded and row[4] not in self.loaded_hashes else 0xE0000000
                live = self.live is not None and self.live_actors and row[4] in self.live.by_hash
                name = row[0] + ("  *" if live else "")          # *: its actor is loaded (one name for both)
                if not self.take_place(at[0] + 6, at[1] - 8, name, 14):
                    continue
                self.labelled.add(row[4])
                if text is not None:
                    text((at[0] + 6, at[1] - 8), (color & 0xFFFFFF) | alpha, name, 13.0)
                else:
                    style.text((at[0] + 6, at[1] - 8), (color & 0xFFFFFF) | alpha, name, 14, shadow=theme.SHADOW)
        if self.focused is not None:                             # kept, wherever the camera looks
            at = next((item[1] for item in shown if item[2][4] == self.focused[4]), None)
            picked = (self.focused, at)
        self.picked = picked[0] if picked else None
        self.pick_distance = 0.0 if self.focused is not None else (best if picked else None)
        if self.inspect and picked and picked[1] is not None:
            at = picked[1]
            overlay.circle((at[0], at[1]), 10, TYPE_COLOR[origin_type(picked[0][0])], 2.0)
        return self.picked
