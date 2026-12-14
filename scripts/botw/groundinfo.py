"""The ground under Link: the static collision triangle he stands on (MainField StaticCompound), its Havok material
word decoded into material, sub-material, floor code and wall code, its normal and slope.

Data: decode/collision/MainField/<quarter>/ground.z (decode.py --collision; format in decode.ground_file).
Material word (ksys::phys MaterialMask, checked against the decoded collision: trees are Wood with floor
TopBroadleafTree / TopConiferousTree): bits 0-5 material, 6-9 sub-material, 10-14 floor code, 15-19 wall code,
bit 23 and bit 28 flags. Names: the enum strings in U-King.rpx (0x102B29D0, 0x102B2B64, 0x102B2BF4) and the
sub-material table Physics/System/PhysicsSubMaterialTable.bphyssubmat (Bootup.pack), in game order.

Only static collision is known here: actors (bridges, platforms, boxes) Link stands on are not in these files.
"""
import math
import os
import struct
import zlib
from array import array

from . import world

MATERIALS = ("Undefined", "Soil", "Stone", "Sand", "Metal", "WireNet", "Grass", "Wood", "Water", "Snow", "Ice", "Lava",
             "Bog", "HeavySand", "Cloth", "Glass", "Bone", "Rope", "CharControl", "Ragdoll", "Surfing", "GuardianFoot",
             "HeavySnow", "Unused0", "LaunchPad", "Conveyer", "Rail", "Grudge", "Meat", "Vegetable", "Bomb", "MagicBall",
             "Barrier", "AirWall", "Misc", "GrudgeSlow")
SUB_MATERIAL_NAMES = (
    "Undefined", "Soil", "Soil_Soft", "Soil_Hard", "Stone", "Stone_Light", "Stone_Heavy", "Stone_Marble",
    "Stone_DgnLight", "Stone_DgnHeavy", "Sand", "Sand_Shallow", "Sand_Deep", "Metal", "Metal_Light", "Metal_Heavy",
    "WireNet", "Grass", "Grass_Moss", "Grass_Long", "Grass_WithMud", "Grass_Leaf", "Grass_Straw", "Grass_Thatch", "Wood",
    "Wood_Thin", "Wood_Thick", "Water", "Water_Ice", "Water_Hot", "Water_Poison", "Water_StoneBottom", "Snow",
    "Snow_Shallow", "Snow_Deep", "Ice", "Ice_Sherbet", "Ice_Hard", "Lava", "Bog", "Bog_Poison", "HeavySand", "Cloth",
    "Cloth_Carpet", "Cloth_Leather", "Glass", "Bone", "Bone_Pile", "Rope", "CharControl", "Ragdoll", "Surfing",
    "GuardianFoot", "HeavySnow", "Unused0_Default", "LaunchPad", "Conveyer", "Rail", "Grudge", "Grudge_Solid", "Meat",
    "Vegetable", "Bomb", "MagicBall", "Barrier", "HolyWall", "PriestWall", "RemainsWind", "DungeonAirWall", "AirWall",
    "Misc", "GrudgeSlow_Default")
FLOORS = ("None", "Return", "FlowStraight", "FlowLeft", "FlowRight", "Slip", "NarrowPlace", "TopBroadleafTree",
          "TopConiferousTree", "Fall", "Attach", "NoImpulseUpperMove", "NoPreventFall")
WALLS = ("None", "NoClimb", "Hang", "LadderUp", "Ladder", "Slip", "LadderSide", "NoSlipRain", "NoDashUpAndNoClimb",
         "IceMakerBlock")
KINDS = ("mesh", "capsule", "cylinder", "box", "convex", "sphere")


def sub_materials():
    """{material index: [sub-material names]}: the table lists each material's entries in order, starting a new
    material at its own name (or its name + "_")."""
    table, index = {i: [] for i in range(len(MATERIALS))}, 0
    for name in SUB_MATERIAL_NAMES:
        while index + 1 < len(MATERIALS) and (name == MATERIALS[index + 1]
                                             or name.startswith(MATERIALS[index + 1] + "_")):
            index += 1
        table[index].append(name)
    return table


SUBS = sub_materials()


def name_of(table, index):
    return table[index] if 0 <= index < len(table) else f"#{index}"


def describe(word):
    """The fields of a material word as names."""
    material, sub = word & 0x3F, word >> 6 & 0xF
    subs = SUBS.get(material, [])
    flags = [f"bit {b}" for b in (20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31) if word >> b & 1]
    return dict(material=name_of(MATERIALS, material), sub=subs[sub] if sub < len(subs) else f"#{sub}",
                floor=name_of(FLOORS, word >> 10 & 0x1F), wall=name_of(WALLS, word >> 15 & 0x1F),
                flags=", ".join(flags) or "none")


class Quarter:
    """One quarter's ground.z, read once."""

    def __init__(self, path):
        with open(path, "rb") as stream:
            raw = zlib.decompress(stream.read())
        magic, self.count, self.cell, self.min_x, self.min_z, self.columns, self.rows = \
            struct.unpack_from("<4sIfffII", raw)
        if magic != b"GRD1":
            raise ValueError(f"{path}: not a ground file")
        at, n = 28, self.count

        def take(code, length, size):
            nonlocal at
            values = array(code)
            values.frombytes(raw[at:at + length * size])
            at += length * size
            return values
        self.vertices = take("f", 9 * n, 4)
        self.materials = take("I", n, 4)
        self.filters = take("I", n, 4)
        self.kinds = raw[at:at + n]
        at += n
        self.starts = take("I", self.columns * self.rows + 1, 4)
        self.indices = take("I", (len(raw) - at) // 4, 4)
        for part in (self.vertices, self.materials, self.filters, self.starts, self.indices):
            if struct.pack("=I", 1) != struct.pack("<I", 1):
                part.byteswap()
        self.max_x = self.min_x + self.columns * self.cell
        self.max_z = self.min_z + self.rows * self.cell

    def contains(self, x, z):
        return self.min_x <= x < self.max_x and self.min_z <= z < self.max_z

    def candidates(self, x, z):
        column, row = int((x - self.min_x) // self.cell), int((z - self.min_z) // self.cell)
        if not (0 <= column < self.columns and 0 <= row < self.rows):
            return []
        cell = row * self.columns + column
        return self.indices[self.starts[cell]:self.starts[cell + 1]]

    def triangle(self, index):
        v = self.vertices[9 * index:9 * index + 9]
        return (v[0], v[1], v[2]), (v[3], v[4], v[5]), (v[6], v[7], v[8])


def height_on(triangle, x, z):
    """The triangle's height at (x, z) if (x, z) is inside it seen from above, else None."""
    (ax, ay, az), (bx, by, bz), (cx, cy, cz) = triangle
    d = (bz - cz) * (ax - cx) + (cx - bx) * (az - cz)
    if abs(d) < 1e-9:
        return None
    u = ((bz - cz) * (x - cx) + (cx - bx) * (z - cz)) / d
    v = ((cz - az) * (x - cx) + (ax - cx) * (z - cz)) / d
    w = 1.0 - u - v
    if u < -1e-4 or v < -1e-4 or w < -1e-4:
        return None
    return u * ay + v * by + w * cy


def normal_of(triangle):
    (ax, ay, az), (bx, by, bz), (cx, cy, cz) = triangle
    ux, uy, uz, vx, vy, vz = bx - ax, by - ay, bz - az, cx - ax, cy - ay, cz - az
    n = (uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx)
    length = math.sqrt(sum(c * c for c in n)) or 1.0
    n = tuple(c / length for c in n)
    return n if n[1] >= 0 else tuple(-c for c in n)


class Ground:
    """The triangle under a point, from the decoded static collision of the MainField quarters around it."""

    def __init__(self, decode):
        self.decode, self.quarters, self.loaded, self.problem, self.last = decode, {}, {}, "", None

    def quarters_of(self, section):
        """[(name, path, bounds)] of a section's quarters, from their headers only (the files are 1-2 MiB each)."""
        if section not in self.quarters:
            if len(self.quarters) > 8:
                self.quarters.pop(next(iter(self.quarters)))
            found = []
            from .assets import DEV_DECODE
            for q in range(4):
                for folder in (self.decode, DEV_DECODE):           # the game build makes no collision files
                    path = os.path.join(folder or "", "collision", "MainField", f"{section}-{q}", "ground.z")
                    if folder and os.path.isfile(path):
                        break
                if os.path.isfile(path):
                    with open(path, "rb") as stream:
                        head = zlib.decompressobj().decompress(stream.read(4096), 28)
                    if len(head) == 28 and head[:4] == b"GRD1":
                        _m, _n, cell, min_x, min_z, columns, rows = struct.unpack("<4sIfffII", head)
                        found.append((f"{section}-{q}", path, (min_x, min_z, min_x + columns * cell,
                                                               min_z + rows * cell)))
            self.quarters[section] = found
        return self.quarters[section]

    def quarter(self, name, path):
        """A whole quarter, loaded on first use (four kept: quarters overlap at their edges)."""
        if name not in self.loaded:
            if len(self.loaded) > 3:
                self.loaded.pop(next(iter(self.loaded)))
            self.loaded[name] = Quarter(path)
        return self.loaded[name]

    def under(self, position, reach=1.5, scene="MainField", request=False):
        """The highest static triangle at or below position + reach (the one Link stands on), as a dict, or None.
        The decoded collision is MainField's: in other scenes (AocField, shrines, Divine Beasts) there is none.

        request=True (Ground panel only): may start the offline collision builder. Opening Player / drawing the
        ground triangle must pass request=False — that build holds the GIL for seconds per .shksc and hitchs after
        the page is closed."""
        x, y, z = position
        if scene != "MainField":
            self.problem = "only in MainField (decoded collision)"
            self.last = None
            return None
        section = world.section_of(x, z)
        if section is None:
            self.problem = "outside MainField"
            self.last = None
            return None
        quarters = self.quarters_of(section)
        if not quarters:
            # Offline ground.z is optional; request it only when the Ground panel asks (not on every Player glance).
            from . import gamedata
            if request and gamedata.request_collision():
                self.problem = "building ground data from the game (in the background)"
            elif gamedata.collision_pending():
                self.problem = ("no ground data yet (turn on Ground panel to build it)" if not request
                                else "no ground data yet (the collision part of the game data is built last)")
            else:
                self.problem = "no ground data yet (the collision part of the game data is built last)"
            self.last = None
            return None
        best = None
        for name, path, (x0, z0, x1, z1) in quarters:
            if not (x0 <= x < x1 and z0 <= z < z1):
                continue
            quarter = self.quarter(name, path)
            for index in quarter.candidates(x, z):
                triangle = quarter.triangle(index)
                height = height_on(triangle, x, z)
                if height is None or height > y + reach:
                    continue
                if best is None or height > best[0]:
                    best = (height, name, quarter, index, triangle)
        self.problem = "" if best else "no static ground under Link (an actor, water or the air)"
        if best is None:
            self.last = None
            return None
        height, name, quarter, index, triangle = best
        normal = normal_of(triangle)
        word = quarter.materials[index]
        kind = quarter.kinds[index]
        self.last = dict(quarter=name, index=index, triangle=triangle, height=height, below=y - height,
                         normal=normal, slope=math.degrees(math.acos(max(-1.0, min(1.0, normal[1])))),
                         word=word, filter=quarter.filters[index], kind=KINDS[kind] if kind < len(KINDS) else "?",
                         **describe(word))
        return self.last

    def rows(self):
        info = self.last
        if info is None:
            return [("Ground", self.problem or "-")]
        return [("Ground material", f"{info['material']} / {info['sub']}"),
                ("Floor / wall code", f"{info['floor']} / {info['wall']}"),
                ("Material word", f"0x{info['word']:08X}  flags {info['flags']}"),
                ("Triangle", f"{info['quarter']} #{info['index']} ({info['kind']})  filter 0x{info['filter']:08X}"),
                ("Normal / slope", "  ".join(f"{v:.2f}" for v in info["normal"]) + f"   {info['slope']:.1f} deg"),
                ("Ground height", f"{info['height']:.2f}  (Link {info['below']:+.2f} above)")]
