"""World data for the map page: map sections, decoded object placements and static markers, and the game's respawn
sequence used to move Link.

MainField is 10 x 8 sections of 1000 x 1000 units (A-J west to east, 1-8 north to south) centred on the origin;
decode.py writes each section's objects to decode/objects/MainField_<section>.json as
[name, [x, y, z], rotation, scale, hash id, link count].

respawn_at() uses PlayerResetPosMgr's override (FUN_02c1e504, state machine at +0x434): with +0x418 set, state 3
builds Link's matrix from +0x41C (x, y, z) and +0x428 (yaw in degrees), and the following states reload the area
around him, as after falling into the abyss. Only started when the manager is idle (state 0) and Link is loaded.
"""
import heapq
import json
import math
import os
import struct

from cemu import memory
from . import game

SECTION = 1000.0
COLUMNS = "ABCDEFGHIJ"
FIELDS = ("MainField", "AocField")     # map folders laid out in 10 x 8 sections (AocField: the DLC copy of the field)


def reach(row):
    """(X, Z) distance a placement's shape reaches from its origin: its scale (half extents or a radius) turned by its
    yaw, so a long thin air wall reaches far along itself only."""
    params = row[6] if len(row) > 6 and isinstance(row[6], dict) else {}
    if "Shape" not in params:
        return 0.0, 0.0
    scale = row[3]
    if isinstance(scale, (int, float)):
        return float(scale), float(scale)
    if not (isinstance(scale, list) and len(scale) == 3):
        return 0.0, 0.0
    r = rotation_matrix(row[2])
    return (sum(abs(r[0][j]) * scale[j] for j in range(3)), sum(abs(r[2][j]) * scale[j] for j in range(3)))


def rotation_matrix(rotation):
    """A placement's Rotate as a 3x3 matrix (rows; local -> world). Map units keep radians: a number turns about Y
    only, a list is (x, y, z), applied as sead's Matrix33::makeR does: R = Rz * Ry * Rx."""
    if isinstance(rotation, (list, tuple)) and len(rotation) == 3:
        rx, ry, rz = (float(v or 0.0) for v in rotation)
    else:
        rx, ry, rz = 0.0, float(rotation or 0.0), 0.0
    sx, sy, sz = math.sin(rx), math.sin(ry), math.sin(rz)
    cx, cy, cz = math.cos(rx), math.cos(ry), math.cos(rz)
    return ((cy * cz, sx * sy * cz - cx * sz, cx * sy * cz + sx * sz),
            (cy * sz, sx * sy * sz + cx * cz, cx * sy * sz - sx * cz),
            (-sy, sx * cy, cx * cy))


def facing_degrees(rotation):
    """The way a placement faces (its local +Z turned by its Rotate) as a yaw in degrees: 0 +Z, 90 +X, the game's
    facing convention (Link's yaw, respawn and warp angles)."""
    r = rotation_matrix(rotation)
    fx, fz = r[0][2], r[2][2]
    return math.degrees(math.atan2(fx, fz)) if abs(fx) + abs(fz) > 1e-6 else 0.0


def near_xz(row, x, z, radius):
    """True when the row's shape (or its origin) comes within radius of (x, z) on X and Z."""
    rx, rz = reach(row)
    return abs(row[1][0] - x) <= radius + rx and abs(row[1][2] - z) <= radius + rz


NEIGHBOURS = 600.0     # metres: the sections this near Link are always read (objects can cross a border)


def section_of(x, z):
    column, row = int((x + 5000.0) // SECTION), int((z + 4000.0) // SECTION) + 1
    if 0 <= column < 10 and 1 <= row <= 8:
        return f"{COLUMNS[column]}-{row}"
    return None


class World:
    def __init__(self, decode, static):
        self.decode, self.cache, self.static, self._markers = decode, {}, static, None

    def static_ready(self):
        """True once static.json is fully parsed. Steps one LazyJSON chunk per call so Map open never eats a frame."""
        static = self.static
        if hasattr(static, "loaded") and not static.loaded:
            static.load_step()
            return static.loaded
        return True

    @property
    def markers(self):
        """Map markers from static.json, read when the map first needs them (after static_ready())."""
        if self._markers is None:
            if not self.static_ready():
                return []
            markers = []
            for kind, label in (("StartPos", "PosName"), ("LocationMarker", "MessageID"),
                                ("DLCRestartPos", "UniqueName")):
                for row in self.static.get(kind, []):
                    position = row.get("Translate")
                    if isinstance(position, list) and len(position) == 3:
                        markers.append((kind, str(row.get(label, kind)), tuple(position), row))
            self._markers = markers
        return self._markers

    def section(self, name, folder="MainField"):
        """One section of a field folder (MainField or AocField)."""
        key = name if folder == "MainField" else f"{folder}_{name}"
        if key not in self.cache:
            if len(self.cache) > 11:                    # room for the 4 sections around Link and a few units
                self.cache.pop(next(key for key in self.cache if not key.startswith("_")))
            try:
                with open(os.path.join(self.decode, "objects", f"{folder}_{name}.json"), encoding="utf-8") as stream:
                    self.cache[key] = json.load(stream)
            except (OSError, ValueError):
                self.cache[key] = []
        return self.cache[key]

    def unit(self, folder, name):
        """Every object of one map unit: a MainField / AocField section, or a whole shrine / dungeon map."""
        if folder in ("", "MainField"):
            return self.section(name)
        if folder in FIELDS:
            return self.section(name, folder)
        key = f"{folder}_{name}"
        if key not in self.cache:
            if len(self.cache) > 11:
                self.cache.pop(next(key for key in self.cache if not key.startswith("_")))
            try:
                with open(os.path.join(self.decode, "objects", f"{key}.json"), encoding="utf-8") as stream:
                    self.cache[key] = json.load(stream)
            except (OSError, ValueError):
                self.cache[key] = []
        return self.cache[key]

    def field_wide(self, folder="MainField"):
        """<field>__DistanceView: the map-wide unit (world-edge air walls, big areas, weather tags) that belongs to
        no section; its shapes span kilometres, so a row counts as near when its shape is, not only its origin."""
        key = "_DistanceView" if folder == "MainField" else f"_{folder}_DistanceView"
        rows = self.cache.get(key)
        if rows is None:
            try:
                with open(os.path.join(self.decode, "objects", f"{folder}__DistanceView.json"),
                          encoding="utf-8") as stream:
                    rows = json.load(stream)
            except (OSError, ValueError):
                rows = []
            self.cache[key] = rows                              # kept: never evicted below (key starts with _)
        return rows

    def objects_near(self, x, z, radius, limit=600, folder="MainField"):
        rows = [row for row in self.field_wide(folder) if near_xz(row, x, z, radius)]
        return rows + self.section_rows_near(x, z, radius, limit - len(rows), folder)

    def section_rows_near(self, x, z, radius, limit, folder="MainField"):
        """Rows of the sections around (x, z), nearest first. Every section within NEIGHBOURS metres is read
        whatever the radius (a huge radius used to look only at sections that far away, off the map, so a wall
        placed just over a section border was missing until Link crossed it); rows count when their origin or
        their shape is within the radius."""
        span = min(radius, NEIGHBOURS) if radius > 0 else 0.0
        names = []
        for column in range(int((x - span + 5000.0) // SECTION), int((x + span + 5000.0) // SECTION) + 1):
            for row in range(int((z - span + 4000.0) // SECTION) + 1, int((z + span + 4000.0) // SECTION) + 2):
                if 0 <= column < 10 and 1 <= row <= 8:
                    left, top = column * SECTION - 5000.0, (row - 1) * SECTION - 4000.0
                    gap = math.hypot(max(left - x, 0.0, x - left - SECTION), max(top - z, 0.0, z - top - SECTION))
                    names.append((gap, f"{COLUMNS[column]}-{row}"))
        rows = []
        for _gap, name in sorted(names):
            rows += [row for row in self.section(name, folder)          # the origin first: cheap
                     if (abs(row[1][0] - x) <= radius and abs(row[1][2] - z) <= radius) or near_xz(row, x, z, radius)]
        if len(rows) > limit:
            rows = heapq.nsmallest(limit, rows, key=lambda row: (row[1][0] - x) ** 2 + (row[1][2] - z) ** 2)
        return rows


def horse_positions():
    """[(label, (x, y, z))] of the horse flags that hold positions."""
    found = []
    for label, name in (("Last ridden horse", "Last_Ridden_Horse_Pos"), ("Horse (map)", "Horse_Pos_For_Map")):
        at = game.flag_address(name, "vector3f")
        if at is not None:
            position = game.floats(at[0], 3)
            if any(position):
                found.append((label, position))
    return found


def save_position():
    at = game.flag_address("PlayerSavePos", "vector3f")
    return game.floats(at[0], 3) if at else None


def save_angle():
    """PlayerSavePosAngleYDegree: the way Link faces when the save is loaded (degrees, 0: +Z, 90: +X), or None."""
    at = game.flag_address("PlayerSavePosAngleYDegree", "f32")
    if not at:
        return None
    value = memory.read_f32(at[0])
    return value if math.isfinite(value) else None


def respawn_at(x, y, z, yaw_degrees=0.0):
    """Ask the game to respawn Link at a point (the abyss respawn sequence, which also reloads the area)."""
    manager = game.pointer(game.RESET_POS)
    if manager is None or game.player_position() is None:
        raise RuntimeError("Link is not loaded")
    if memory.read_s32(manager + 0x434) != 0:
        raise RuntimeError("a respawn is already running")
    values = (x, y, z, yaw_degrees)
    if not all(math.isfinite(v) for v in values) or abs(x) > 6000 or abs(z) > 5000 or not -500 < y < 2000:
        raise RuntimeError("that point is outside the map")
    memory.write_bytes(manager + 0x41C, struct.pack(">4f", *values))
    memory.write_u8(manager + 0x418, 1)
    memory.write_s32(manager + 0x434, 1)
    return manager


class Warp:
    """One respawn_at at a time. The game never clears the override flag itself, so it is cleared here once the
    sequence is back at state 0 (or when the script stops), or later abyss respawns would land there too."""

    def __init__(self):
        self.manager, self.target = None, None

    def start(self, x, y, z, yaw=0.0):
        if self.manager is not None:
            raise RuntimeError("a warp is already running")
        self.manager, self.target = respawn_at(x, y, z, yaw), (x, y, z)
        return f"Warping to {x:.0f}, {y:.0f}, {z:.0f}"

    def update(self):
        if self.manager is None:
            return None
        if not memory.is_valid_address(self.manager + 0x434, 4):
            self.manager = None
            return "warp: the respawn manager went away"
        if memory.read_s32(self.manager + 0x434) == 0:
            self.finish()
            return "Warp finished"
        return None

    def finish(self):
        if self.manager is not None and memory.is_valid_address(self.manager + 0x418, 1):
            memory.write_u8(self.manager + 0x418, 0)
        self.manager = None
