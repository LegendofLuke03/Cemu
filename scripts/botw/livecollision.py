"""Static collision of the loaded map read live from the game's Havok world (USA v208), in place of the
decode/collision files (decode.py --collision), for the world view's Map collision: by part, shape kind and material.

Where it is (Ghidra; checked on the running game with scripts/probes/world_bodies_probe.py):
  physics system   *(0x1047C3D8) (FUN_037FF0C8 builds it): +0x14 world count, +0x1C -> holders; holder +0 -> hkpWorld.
                   World 0 holds the rigid bodies, world 1 the sensors.
  hkpWorld         +0x20 the fixed island, +0x28 / +0x34 the active / inactive island arrays (pointer, size).
  island           +0x4C entities (pointer, size): hkpRigidBody (vtable 0x10409FA8); shape at +0x10, transform:
                   rotation columns +0xF0 / +0x100 / +0x110, translation +0x120; name hkStringPtr at +0x78 (low bit set
                   when owned).
  map collision    world 0's fixed island holds one body per loaded StaticCompound layer of a map section quarter,
                   named "<section>-<quarter>_<layer>_0" (E-7-0_EntityGround_0, ..._EntityGroundSmooth / Rough /
                   Object / GroundObject / Tree / WallForClimb), each an hkpStaticCompoundShape (hkcdShapeType 16). The
                   game streams them in and out with the map; between 4 and 9 sections' worth are loaded around Link.

Havok packfiles are loaded in place, so the shapes in memory have their file layout (big endian, 4-byte pointers;
tools/botw-havok-research/hkshape.py), with real addresses in the pointers:
  16 static compound   instances (pointer, count) at +0x20, 0x40 bytes each: translation +0x0, rotation quaternion
                       +0x10, scale +0x20, child shape +0x30, filter +0x34
  17 BV compressed mesh  hkcdStaticMeshTree at +0x50: domain min / max +0x10 / +0x20, arrays (pointer, count) of
                       sections (0x60 bytes) +0x3C, primitives (4 bytes) +0x48, shared vertex indices (u16) +0x54,
                       packed vertices (u32: 11 / 11 / 10 bits of the section's box) +0x60, shared vertices (u64:
                       21 / 21 / 22 bits of the domain) +0x6C
  0 sphere, 1 cylinder, 3 box, 4 capsule, 5 convex vertices, 8 list, 10 convex translate, 11 convex transform: as in
                       botw.actors.

Terrain (the grass and rock ground) is not in the static compounds: world 0's fixed island also holds nine
"TerrainHeightField" bodies (at -5000, 0, -4000), each a game heightfield class (hkcdShapeType 12, vtable 0x1032214C or
0x10322224) over the whole map at 0.5 m whose heights come from the game's terrain tiles (shape +0x80 -> the terrain
system; FUN_03697610(&height, &normal, &xz, terrain, -1, 0)). LiveTerrain samples it around Link with guest calls of
the 0x1032214C class's collideSpheres (0x038187B8: this, {spheres, count}, out): for each sphere (x, y, z, r) in
heightfield space (world - shape +0x88 / +0x90) it writes (normal, (y - height) * (shape +0x44) - r), or normal
(0, 1, 0) and height 0 where no terrain is loaded and inside the circle at shape +0xAC / +0xB0, radius^2 +0xB4 (Hyrule
Castle, -254 / -946, 300 m), which has collision of its own.

Water is a second heightfield class (vtable 0x10322224, five bodies) over the same terrain object: its
collideSpheres (0x03818B44, same arguments) gives the water surface. The water map has a height nearly everywhere (on
dry land it lies just under the ground), so a point is wet where the water is above the terrain.

Materials (Havok material words, decoded by botw.groundinfo.describe: material, sub-material, floor and wall codes):
  meshes           per primitive: the tree's data runs (+0x78: u32 value, u8 first primitive, u8 count; a section's
                   runs at +0x54 as first << 8 | count) pick an entry of the user data palette (shape +0x2C, pointer and
                   count; used when the byte at +0x1E is set): palette[value >> 8 & 0xFF]
  other shapes     the shape's user data (+0xC)
  terrain          0x038161F4(ground heightfield shape, &(x, y, z)) -> r3 (the terrain texture under the point, mapped
                   to a material by the table at env +0x638)
  water            0x0381855C(water heightfield shape, &(x, y, z)) -> r3 (water types: Water, Water_Hot, Water_Poison,
                   Lava, Water_Ice, Bog; table at env +0x30D8), env = *(*(*0x1047BF14 + 0x2C0) + 0x4A4C)
These two are one guest call per point, so LiveTerrain asks for the materials of a coarser grid (MATERIAL_SPACING),
nearest to Link first, a few dozen a frame, and keeps them.

Decoding a section's quarters takes a few seconds of the script's frame time, so LiveStatic.step works a few
milliseconds a frame and publishes what it has; bodies are cached by address until the game drops them or Link
goes too far. Quarters (500 m, named <section>-<n>): 0 at the section's -x -z corner, 1 +x, 2 +z, 3 +x +z. Each body
is one layer of the map (the name's Entity... part), grouped by LAYERS.
"""
import math
import struct
import time
from array import array

from cemu import memory

try:
    from cemu import fast as _fast                  # C++ readers (src/scripting/ScriptFastGuest.cpp)
except ImportError:
    _fast = None


def fast(name):
    """The C++ version of a function when this Cemu build has it, else None (the Python below is used)."""
    return getattr(_fast, name, None) if _fast is not None else None

PHYS_SYSTEM = 0x1047C3D8
RIGID_VTABLE = 0x10409FA8
HEIGHTFIELD_VTABLE = 0x1032214C
WATER_VTABLE = 0x10322224
COLLIDE_SPHERES = (0x038187B8, 0x9421FF88)     # its collideSpheres: (address, first instruction)
WATER_SPHERES = (0x03818B44, 0x9421FF98)       # the water heightfield's collideSpheres
GROUND_MATERIAL = (0x038161F4, 0x7C0802A6)     # (shape, &point) -> material word
WATER_MATERIAL = (0x0381855C, 0x7C0802A6)
HEIGHTFIELD = "TerrainHeightField"             # kind name of the sampled terrain in groups()
WATER = "Water"                                # kind name of the sampled water surface
KINDS = {0: "hkpSphereShape", 1: "hkpCylinderShape", 3: "hkpBoxShape", 4: "hkpCapsuleShape",
         5: "hkpConvexVerticesShape", 17: "hkpBvCompressedMeshShape"}
MESH = "hkpBvCompressedMeshShape"
# (key, the Entity... layers of the body names it groups); every other layer is "other"
LAYERS = (("ground", ("EntityGround", "EntityGroundSmooth", "EntityGroundRough")),
          ("objects", ("EntityObject", "EntityGroundObject")),
          ("trees", ("EntityTree",)),
          ("climb", ("EntityWallForClimb",)))
LAYER_OF = {name: key for key, names in LAYERS for name in names}
RESCAN_FRAMES = 30                      # how often the fixed island is read again for bodies that came or went
PUBLISH_SECONDS = 2.0                   # how often newly decoded triangles are handed to the world view (a reload)
PUBLISH_BUSY_SECONDS = 5.0              # while bodies are still decoding: publish less often (each publish rebuilds meshes)
IDENTITY = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


def valid(address, size=4):
    return bool(address) and address % 4 == 0 and memory.is_valid_address(address, size)


def u32(address):
    return memory.read_u32(address) if valid(address) else 0


def floats(address, count):
    return struct.unpack(f">{count}f", memory.read_bytes(address, 4 * count))


def entity_world():
    """hkpWorld of the rigid bodies (world 0), or 0."""
    system = u32(PHYS_SYSTEM)
    if not system or not 0 < u32(system + 0x14) <= 8:
        return 0
    return u32(u32(u32(system + 0x1C)))


def body_name(body):
    pointer = u32(body + 0x78) & ~1
    if not valid(pointer, 64):
        return ""
    return memory.read_bytes(pointer, 64).split(b"\0", 1)[0].decode("ascii", "replace")


def fixed_bodies(kind):
    """[(body, shape)] of the entity world's fixed island whose shape has this hkcdShapeType."""
    world = entity_world()
    island = u32(world + 0x20) if valid(world, 0x40) else 0
    pointer, count = (u32(island + 0x4C), u32(island + 0x50)) if valid(island, 0x60) else (0, 0)
    if not (0 < count < 100000 and valid(pointer, 4 * count)):
        return []
    found = []
    for body in struct.unpack(f">{count}I", memory.read_bytes(pointer, 4 * count)):
        if not valid(body, 0x130) or u32(body) != RIGID_VTABLE:
            continue
        shape = u32(body + 0x10)
        if valid(shape, 0x30) and memory.read_u8(shape + 0x8) == kind:
            found.append((body, shape))
    return found


def static_bodies():
    """[(body, shape, name)] of the static compound bodies in the entity world's fixed island."""
    return [(body, shape, body_name(body)) for body, shape in fixed_bodies(16)]


def terrain_shape(vtable=HEIGHTFIELD_VTABLE):
    """A TerrainHeightField shape of this class (the ground's; WATER_VTABLE: the water's), or 0."""
    for _body, shape in fixed_bodies(12):
        if u32(shape) == vtable and valid(shape, 0xC0):
            return shape
    return 0


def layer_of(name):
    """LAYERS key of a static compound body's name ('E-7-0_EntityTree_0' -> 'trees'); 'other' if unknown."""
    for part in name.split("_"):
        if part.startswith("Entity"):
            return LAYER_OF.get(part, "other")
    return "other"


# ------------------------------------------------------------------ transforms
def quat_columns(x, y, z, w):
    return ((1 - 2 * (y * y + z * z), 2 * (x * y + z * w), 2 * (x * z - y * w)),
            (2 * (x * y - z * w), 1 - 2 * (x * x + z * z), 2 * (y * z + x * w)),
            (2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y)))


def compose(columns, translation, local_columns, local_translation, scale=(1.0, 1.0, 1.0)):
    """(columns, translation) of parent * local * scale."""
    def apply(v):
        return tuple(columns[0][i] * v[0] + columns[1][i] * v[1] + columns[2][i] * v[2] for i in range(3))
    new_columns = tuple(tuple(c * scale[k] for c in apply(local_columns[k])) for k in range(3))
    moved = apply(local_translation)
    return new_columns, tuple(translation[i] + moved[i] for i in range(3))


def transformer(columns, translation):
    (a, d, g), (b, e, h), (c, f, i) = columns
    x0, y0, z0 = translation

    def go(points):
        return [(a * x + b * y + c * z + x0, d * x + e * y + f * z + y0, g * x + h * y + i * z + z0)
                for x, y, z in points]
    return go


# ------------------------------------------------------------------ primitive shapes (as decode.py's hkshape)
def box_triangles(hx, hy, hz):
    v = [(sx * hx, sy * hy, sz * hz) for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]
    faces = ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3))
    return [t for a, b, c, d in faces for t in ((v[a], v[b], v[c]), (v[a], v[c], v[d]))]


def frame_of(direction):
    length = math.sqrt(sum(c * c for c in direction)) or 1.0
    w = tuple(c / length for c in direction)
    h = (1.0, 0.0, 0.0) if abs(w[0]) < 0.9 else (0.0, 1.0, 0.0)
    u = (w[1] * h[2] - w[2] * h[1], w[2] * h[0] - w[0] * h[2], w[0] * h[1] - w[1] * h[0])
    length = math.sqrt(sum(c * c for c in u))
    u = tuple(c / length for c in u)
    v = (w[1] * u[2] - w[2] * u[1], w[2] * u[0] - w[0] * u[2], w[0] * u[1] - w[1] * u[0])
    return u, v, w


def revolve(a, b, radius, caps, segments=12):
    """Triangles of a capsule (caps) or a cylinder between a and b."""
    u, v, w = frame_of([b[i] - a[i] for i in range(3)])
    angles = [(math.cos(6.283185307 * s / segments), math.sin(6.283185307 * s / segments)) for s in range(segments)]

    def ring(centre, r, along):
        return [tuple(centre[i] + w[i] * along + r * (cs * u[i] + sn * v[i]) for i in range(3)) for cs, sn in angles]
    if caps:
        rings = [ring(a, radius * math.cos(t), -radius * math.sin(t)) for t in (1.5707, 0.9, 0.45, 0.0)]
        rings += [ring(b, radius * math.cos(t), radius * math.sin(t)) for t in (0.0, 0.45, 0.9, 1.5707)]
    else:
        rings = [ring(a, 0.0, 0.0), ring(a, radius, 0.0), ring(b, radius, 0.0), ring(b, 0.0, 0.0)]
    out = []
    for r0, r1 in zip(rings, rings[1:]):
        for i in range(segments):
            j = (i + 1) % segments
            out += [(r0[i], r0[j], r1[j]), (r0[i], r1[j], r1[i])]
    return out


def hull_from_planes(vertices, planes):
    """Triangles of a convex hull, a fan per plane. BotW's plane equations lie a constant distance (about 0.08 m)
    outside the stored vertices, which Havok shrinks by the convex radius: a face is the vertices farthest along its
    plane's normal, not the ones on the plane."""
    triangles = []
    eps = 4 * max(1e-3, 1e-4 * max([abs(c) for v in vertices for c in v] + [1.0]))
    for nx, ny, nz, _dd in planes:
        heights = [nx * v[0] + ny * v[1] + nz * v[2] for v in vertices]
        top = max(heights, default=0.0)
        face = []
        for v, height in zip(vertices, heights):
            if height >= top - eps and \
                    not any((v[0] - f[0]) ** 2 + (v[1] - f[1]) ** 2 + (v[2] - f[2]) ** 2 < 1e-10 for f in face):
                face.append(v)
        if len(face) < 3:
            continue
        c = [sum(v[i] for v in face) / len(face) for i in range(3)]
        a = [face[0][i] - c[i] for i in range(3)]
        b = (ny * a[2] - nz * a[1], nz * a[0] - nx * a[2], nx * a[1] - ny * a[0])
        face.sort(key=lambda v: math.atan2(sum((v[i] - c[i]) * b[i] for i in range(3)),
                                           sum((v[i] - c[i]) * a[i] for i in range(3))))
        triangles += [(face[0], face[i], face[i + 1]) for i in range(1, len(face) - 1)]
    return triangles


def convex_triangles(shape):
    pointer, count, used = u32(shape + 0x40), u32(shape + 0x44), u32(shape + 0x4C)
    planes_at, plane_count = u32(shape + 0x54), u32(shape + 0x58)
    if not (0 < count < 1000 and valid(pointer, 48 * count) and 0 < plane_count < 1000
            and valid(planes_at, 16 * plane_count)):
        return []
    values = floats(pointer, 12 * count)
    vertices = []
    for k in range(count):
        x, y, z = values[12 * k:12 * k + 4], values[12 * k + 4:12 * k + 8], values[12 * k + 8:12 * k + 12]
        vertices += list(zip(x, y, z))
    plane_values = floats(planes_at, 4 * plane_count)
    planes = [plane_values[4 * k:4 * k + 4] for k in range(plane_count)]
    return hull_from_planes(vertices[:used], planes)


# ------------------------------------------------------------------ hkpBvCompressedMeshShape
def even(values, start, materials=None):
    """The world view draws unfilled triangles as pairs of points: a piece with an odd number of triangles would join
    its last point to the next piece's first. Repeating the last triangle keeps every piece whole (and outlines it);
    materials (one word per triangle) gets its last word again."""
    if (len(values) - start) // 9 % 2:
        values.extend(values[len(values) - 9:])
        if materials is not None:
            materials.append(materials[-1] if materials else 0)


def mesh_palette(shape):
    """(user data palette or (), the shape's own user data): the material words of a BV compressed mesh."""
    default = u32(shape + 0xC)
    if not memory.read_u8(shape + 0x1E):                  # no per-primitive user data
        return (), default
    pointer, count = u32(shape + 0x2C), u32(shape + 0x30)
    if not (0 < count <= 256 and valid(pointer, 4 * count)):
        return (), default
    return struct.unpack(f">{count}I", memory.read_bytes(pointer, 4 * count)), default


def mesh_triangles(shape, place, out, materials=None):
    """Appends the mesh's triangles (9 floats each, placed by place()) to out, and with materials (array 'I') each
    triangle's material word; yields every few sections."""
    tree = shape + 0x50
    if not valid(tree, 0x84):
        return
    head = memory.read_bytes(tree, 0x84)
    dom_min = struct.unpack_from(">3f", head, 0x10)
    dom_max = struct.unpack_from(">3f", head, 0x20)
    sections_at, section_count = struct.unpack_from(">2I", head, 0x3C)
    prims_at, prim_count = struct.unpack_from(">2I", head, 0x48)
    shared_index_at, shared_index_count = struct.unpack_from(">2I", head, 0x54)
    packed_at, packed_count = struct.unpack_from(">2I", head, 0x60)
    shared_at, shared_count = struct.unpack_from(">2I", head, 0x6C)
    if not (0 < section_count < 65536 and valid(sections_at, 0x60 * section_count)
            and 0 < prim_count < 0x400000 and valid(prims_at, 4 * prim_count)):
        return
    sections = memory.read_bytes(sections_at, 0x60 * section_count)
    prims = memory.read_bytes(prims_at, 4 * prim_count)
    packed = struct.unpack(f">{packed_count}I", memory.read_bytes(packed_at, 4 * packed_count)) \
        if 0 < packed_count < 0x1000000 and valid(packed_at, 4 * packed_count) else ()
    shared = struct.unpack(f">{shared_count}Q", memory.read_bytes(shared_at, 8 * shared_count)) \
        if 0 < shared_count < 0x1000000 and valid(shared_at, 8 * shared_count) else ()
    shared_index = struct.unpack(f">{shared_index_count}H", memory.read_bytes(shared_index_at, 2 * shared_index_count)) \
        if 0 < shared_index_count < 0x1000000 and valid(shared_index_at, 2 * shared_index_count) else ()
    ex, ey, ez = (dom_max[0] - dom_min[0]) / 0x1FFFFF, (dom_max[1] - dom_min[1]) / 0x1FFFFF, \
        (dom_max[2] - dom_min[2]) / 0x3FFFFF
    mx, my, mz = dom_min
    palette, default = mesh_palette(shape) if materials is not None else ((), 0)
    runs = b""
    if palette:
        runs_at, run_count = struct.unpack_from(">2I", head, 0x78)
        if 0 < run_count < 0x100000 and valid(runs_at, 8 * run_count):
            runs = memory.read_bytes(runs_at, 8 * run_count)
    for index in range(section_count):
        base = 0x60 * index
        ox, oy, oz, sx, sy, sz = struct.unpack_from(">6f", sections, base + 0x30)
        first_packed, shared_word, prim_word, run_word = struct.unpack_from(">4I", sections, base + 0x48)
        packed_n, shared_n = sections[base + 0x58], sections[base + 0x59]
        if materials is not None:
            words = [default] * 256                       # this section's primitives' material words
            for at in range(8 * (run_word >> 8), min(8 * ((run_word >> 8) + (run_word & 0xFF)), len(runs)), 8):
                value, first, count = struct.unpack_from(">IBB", runs, at)
                pick = value >> 8 & 0xFF
                if pick < len(palette):
                    words[first:first + count] = [palette[pick]] * count
                    del words[256:]
        local = [(ox + sx * (v & 0x7FF), oy + sy * (v >> 11 & 0x7FF), oz + sz * (v >> 22))
                 for v in packed[first_packed:first_packed + packed_n]]
        first_shared = shared_word >> 8
        local += [(mx + ex * (v & 0x1FFFFF), my + ey * (v >> 21 & 0x1FFFFF), mz + ez * (v >> 42 & 0x3FFFFF))
                  for v in (shared[k] for k in shared_index[first_shared:first_shared + shared_n])]
        vertices = place(local)
        top = len(vertices)
        start = 4 * (prim_word >> 8)
        for at in range(start, min(start + 4 * (prim_word & 0xFF), len(prims)), 4):
            a, b, c, d = prims[at], prims[at + 1], prims[at + 2], prims[at + 3]
            if a == b or (b == c and c != d) or max(a, b, c, d) >= top or (a == 0xDE and b == 0xAD and c == 0xDE):
                continue                                          # custom, out of range or 0xDEADDEAD (removed)
            va, vb, vc = vertices[a], vertices[b], vertices[c]
            out.extend((va[0], va[1], va[2], vb[0], vb[1], vb[2], vc[0], vc[1], vc[2]))
            if d != c:
                vd = vertices[d]
                out.extend((va[0], va[1], va[2], vc[0], vc[1], vc[2], vd[0], vd[1], vd[2]))
            if materials is not None:
                word = words[(at - start) // 4]
                materials.append(word)
                if d != c:
                    materials.append(word)
        if index % 16 == 15:
            yield


# ------------------------------------------------------------------ any shape
def piece(groups, name):
    """groups[name]: (array('f') of triangles, array('I') with each triangle's material word)."""
    found = groups.get(name)
    if found is None:
        found = groups[name] = (array("f"), array("I"))
    return found


def shape_triangles(shape, columns, translation, groups, depth=0):
    """Adds the shape's triangles and their material words to groups {kind: (array('f'), array('I'))}; a generator
    that yields between pieces of work."""
    if depth > 8 or not valid(shape, 0x60):
        return
    kind = memory.read_u8(shape + 0x8)
    place = transformer(columns, translation)

    def add(name, triangles):
        values, materials = piece(groups, name)
        start = len(values)
        for triangle in triangles:
            for x, y, z in place(triangle):
                values.extend((x, y, z))
        materials.extend([u32(shape + 0xC)] * ((len(values) - start) // 9))
        even(values, start, materials)
    if kind == 17:
        values, materials = piece(groups, MESH)
        start = len(values)
        native = fast("mesh_triangles")
        if native is not None:                    # the whole mesh in one C++ call (thousands of triangles a ms)
            found = native(shape, [v for column in columns for v in column], translation, True)
            if found is not None:
                values.frombytes(found[0])
                materials.frombytes(found[1])
            yield
        else:
            yield from mesh_triangles(shape, place, values, materials)
        even(values, start, materials)
    elif kind == 16:
        pointer, count = u32(shape + 0x20), u32(shape + 0x24)
        if not (0 < count < 100000 and valid(pointer, 0x40 * count)):
            return
        data = memory.read_bytes(pointer, 0x40 * count)
        for i in range(count):
            tx, ty, tz, _flags, qx, qy, qz, qw, sx, sy, sz = struct.unpack_from(">3fI4f3f", data, 0x40 * i)
            child = struct.unpack_from(">I", data, 0x40 * i + 0x30)[0]
            local = compose(columns, translation, quat_columns(qx, qy, qz, qw), (tx, ty, tz), (sx, sy, sz))
            yield from shape_triangles(child, local[0], local[1], groups, depth + 1)
            yield
    elif kind == 3:
        add(KINDS[3], box_triangles(*floats(shape + 0x20, 3)))
    elif kind == 0:
        add(KINDS[0], revolve((0.0, 0.0, -1e-4), (0.0, 0.0, 1e-4), floats(shape + 0x10, 1)[0], True))
    elif kind == 4:
        add(KINDS[4], revolve(floats(shape + 0x20, 3), floats(shape + 0x30, 3), floats(shape + 0x10, 1)[0], True))
    elif kind == 1:
        add(KINDS[1], revolve(floats(shape + 0x20, 3), floats(shape + 0x30, 3), floats(shape + 0x14, 1)[0], False))
    elif kind == 5:
        add(KINDS[5], convex_triangles(shape))
    elif kind == 8:
        pointer, count = u32(shape + 0x18), u32(shape + 0x1C)
        if 0 < count < 4096 and valid(pointer, 16 * count):
            for i in range(count):
                yield from shape_triangles(u32(pointer + 16 * i), columns, translation, groups, depth + 1)
    elif kind == 10:
        local = compose(columns, translation, IDENTITY, floats(shape + 0x20, 3))
        yield from shape_triangles(u32(shape + 0x18), local[0], local[1], groups, depth + 1)
    elif kind == 11:
        tx, ty, tz, _w, qx, qy, qz, qw, sx, sy, sz = floats(shape + 0x20, 11)
        local = compose(columns, translation, quat_columns(qx, qy, qz, qw), (tx, ty, tz), (sx, sy, sz))
        yield from shape_triangles(u32(shape + 0x18), local[0], local[1], groups, depth + 1)


def body_triangles(body, shape, groups):
    values = floats(body + 0xF0, 12)
    columns = (values[0:3], values[4:7], values[8:11])
    translation = floats(body + 0x120, 3)
    yield from shape_triangles(shape, columns, translation, groups)


# ------------------------------------------------------------------ cache
COLUMNS = "ABCDEFGHIJ"
QUARTER = 500.0                         # a map section (1 km) has 4 quarters: 0 -x -z, 1 +x -z, 2 -x +z, 3 +x +z
REACH, KEEP = 250.0, 600.0              # decode the quarters this close to Link; forget those farther than KEEP


def quarter_of_name(name):
    """'E-7-0' of 'E-7-0_EntityGround_0'."""
    return name.split("_", 1)[0]


def quarters_near(x, z, reach=REACH):
    """frozenset of the MainField quarter names ('E-7-0') whose 500 m square is within reach of (x, z)."""
    found = set()
    for qx in range(int((x - reach + 5000.0) // QUARTER), int((x + reach + 5000.0) // QUARTER) + 1):
        for qz in range(int((z - reach + 4000.0) // QUARTER), int((z + reach + 4000.0) // QUARTER) + 1):
            if not (0 <= qx < 20 and 0 <= qz < 16):
                continue
            x0, z0 = qx * QUARTER - 5000.0, qz * QUARTER - 4000.0
            dx = max(x0 - x, 0.0, x - (x0 + QUARTER))
            dz = max(z0 - z, 0.0, z - (z0 + QUARTER))
            if dx * dx + dz * dz <= reach * reach:
                found.add(f"{COLUMNS[qx // 2]}-{qz // 2 + 1}-{qx % 2 + 2 * (qz % 2)}")
    return frozenset(found)


class LiveStatic:
    """The loaded static compound bodies, decoded a few milliseconds a frame and cached by body."""

    def __init__(self):
        self.bodies = []              # [(body, shape, name)] from the last scan
        self.done = {}                # (body, shape, name) -> {kind: array('f')}
        self.job = None               # (key, generator, groups) being decoded
        self.scanned_at = -RESCAN_FRAMES
        self.frames = 0
        self.version = 0              # changes whenever groups() would answer differently
        self.published_at = 0.0
        self.unpublished = False
        self.wanted = None            # quarter names the world view asked for last (None: every loaded body)
        self.keep = None              # quarter names whose decoded bodies stay cached
        self.timing = [0.0, 0]        # seconds spent decoding, triangles made (for the World view page)
        self._groups_key = None       # (version, quarters) of the cached merge
        self._groups_cache = {}

    def keys_for(self, quarters):
        return [key for key in self.bodies if quarters is None or quarter_of_name(key[2]) in quarters]

    def pending(self):
        return [key for key in self.keys_for(self.wanted) if key not in self.done]

    def step(self, quarters, budget=0.008, keep=None):
        """Decode the bodies of these quarters (None: every loaded body) for up to budget seconds; decoded bodies
        outside keep (default: quarters) are forgotten."""
        self.frames += 1
        if quarters != self.wanted:
            self.wanted, self.keep = quarters, keep if keep is not None else quarters
            if self.job is not None and self.wanted is not None and quarter_of_name(self.job[0][2]) not in self.wanted:
                self.job = None
            if self.keep is not None:
                for key in [key for key in self.done if quarter_of_name(key[2]) not in self.keep]:
                    del self.done[key]
            self.version += 1
        if self.frames - self.scanned_at >= RESCAN_FRAMES:
            self.scanned_at = self.frames
            bodies = static_bodies()
            if bodies != self.bodies:
                self.bodies = bodies
                gone = [key for key in self.done if key not in bodies]
                for key in gone:
                    del self.done[key]
                if self.job is not None and self.job[0] not in bodies:
                    self.job = None
                if any(self.wanted is None or quarter_of_name(key[2]) in self.wanted for key in gone):
                    self.version += 1
        started = time.perf_counter()
        ends = started + budget
        while time.perf_counter() < ends:
            if self.job is None:
                pending = self.pending()
                if not pending:
                    break
                key = pending[0]
                groups = {}
                self.job = (key, body_triangles(key[0], key[1], groups), groups)
            key, job, groups = self.job
            try:
                next(job)
            except StopIteration:
                self.done[key] = groups
                self.job = None
                self.unpublished = True
            except (RuntimeError, struct.error, ValueError, IndexError, OverflowError):
                self.done[key] = {}           # unreadable (freed while reading?): skipped until it is rescanned
                self.job = None
        spent = time.perf_counter() - started
        self.timing[0] += spent
        now = time.perf_counter()
        idle = self.job is None and not self.pending()
        wait = PUBLISH_SECONDS if idle else PUBLISH_BUSY_SECONDS
        if self.unpublished and (idle or now - self.published_at > wait):
            self.unpublished = False
            self.published_at = now
            self.version += 1
            self._groups_key = None
        return spent

    @property
    def busy(self):
        return self.job is not None or bool(self.pending())

    def progress(self):
        keys = self.keys_for(self.wanted)
        return sum(1 for key in keys if key in self.done), len(keys)

    def groups(self, quarters):
        """{(layer, kind): (array('f') triangles, array('I') material words)} of the decoded bodies of these
        quarters (None: all loaded); layer: a LAYERS key or 'other'."""
        key = (self.version, quarters)
        if key == self._groups_key:
            return self._groups_cache
        merged = {}
        for body_key in self.keys_for(quarters):
            layer = layer_of(body_key[2])
            for kind, (values, materials) in self.done.get(body_key, {}).items():
                into = piece(merged, (layer, kind))
                into[0].extend(values)
                into[1].extend(materials)
        self._groups_key, self._groups_cache = key, merged
        return merged


def nan_grid(size):
    return array("f", [math.nan]) * size


def sphere_result(values, k):
    """The height a collideSpheres output row k gives for a sphere at y = 0 (radius 0), or nan: (0, 1, 0, 0) means
    no terrain (or water) there."""
    nx, ny, nz, w = values[4 * k:4 * k + 4]
    return math.nan if (w == 0.0 and nx == 0.0 and ny == 1.0 and nz == 0.0) else -w


class LiveTerrain:
    """The terrain heightfield around Link, sampled every SPACING m over a square of 2 * HALF m with batched guest
    calls (one batch a frame, read back on the next), then made into triangles; keeps the last finished grid on screen
    while the next one is sampled. Needs memory.call / memory.scratch. Switched by the world view each frame:
      want_water      the water surface too (the water heightfield, same points): triangles where it is above ground
      want_materials  the materials of a MATERIAL_SPACING grid over it (terrain, and water where there is water): one
                      call per point, MATERIAL_CALLS a frame, nearest to Link first, kept within MATERIAL_KEEP m
      want_under      the terrain and water exactly at Link every UNDER_FRAMES frames (self.under)."""
    SPACING, HALF, BATCH, RECENTRE = 2.0, 96.0, 2048, 40.0
    MATERIAL_SPACING, MATERIAL_CALLS, MATERIAL_KEEP, MATERIAL_PUBLISH = 4.0, 24, 400.0, 1.5
    UNDER_FRAMES = 15
    WET = 0.05                        # water this much above the ground is water

    def __init__(self):
        self.shape = self.water_shape = 0
        self.found_at = -999
        self.frames = 0
        self.blocks = None            # scratch: (header, points, out, water header, water points, water out)
        self.centre = None            # grid centre being sampled (x, z)
        self.heights = None           # array('f') of the grid being sampled (nan: not sampled / no terrain)
        self.water_heights = None     # the same for the water surface while want_water (nan: none)
        self.next = 0                 # next grid index to queue
        self.call = None              # (ground GuestCall, water GuestCall or None, first index, count)
        self.triangles = array("f")   # the last finished grid's terrain: 2 triangles a cell
        self.cells = array("I")       # per triangle: index into cell_keys (its cell's material key)
        self.water_triangles = array("f")
        self.water_cells = array("I")
        self.cell_keys = []           # material grid keys (round(x / MATERIAL_SPACING), round(z / ...))
        self.water_keys = []          # the keys of cells with water
        self.has_water = False        # the finished grid sampled the water too
        self.want_water = self.want_materials = self.want_under = False
        self.materials, self.water_materials = {}, {}    # material key -> material word (0: unknown)
        self.material_calls = []      # [(table, key, GuestCall)] asked last frame
        self.material_slots = None
        self.material_queue = []      # [(table, key)] still to ask, nearest to Link last (popped from the end)
        self.planned = None           # (grid version, water) the queue was made for
        self.materials_changed, self.material_published = False, 0.0
        self.under = None             # dict(ground, water, ground_height, water_height, at) at Link
        self.under_calls = None
        self.under_blocks = None
        self.under_at = -999
        self.grid_version = 0
        self.version = 0              # changes whenever the triangles or their materials change
        self.problem = ""

    @property
    def size(self):
        return int(2 * self.HALF / self.SPACING) + 1

    def available(self):
        return hasattr(memory, "call") and hasattr(memory, "scratch")

    def step(self, position):
        self.frames += 1
        if not self.available():
            self.problem = "this Cemu build has no guest calls (memory.call)"
            return
        if self.frames - self.found_at >= 60 or not (self.shape and u32(self.shape) == HEIGHTFIELD_VTABLE):
            self.found_at = self.frames
            self.shape = terrain_shape()
            self.water_shape = terrain_shape(WATER_VTABLE)
        if not self.shape:
            self.problem = "no terrain heightfield loaded"
            return
        self.step_heights(position)
        if self.want_materials:
            self.step_materials(position)
        if self.want_under:
            self.step_under(position)
        else:
            self.under = None

    # -------------------------------------------------------------- heights
    def step_heights(self, position):
        if self.call is not None:
            ground, water, first, count = self.call
            if not ground.done or (water is not None and not water.done):
                return
            self.call = None
            try:
                ground.result()
                self.read(self.heights, self.blocks[2], first, count)
                if water is not None:
                    water.result()
                    self.read(self.water_heights, self.blocks[5], first, count)
            except RuntimeError as error:
                self.problem = f"terrain sampling failed: {error}"
                self.heights = None
                return
        x, z = position[0], position[2]
        if self.heights is None:          # idle: sample a new grid when none is shown yet, Link moved away, or the
            water = self.want_water and bool(self.water_shape)        # water was switched on or off
            if self.triangles and self.centre is not None and water == self.has_water and \
                    max(abs(x - self.centre[0]), abs(z - self.centre[1])) <= self.RECENTRE:
                return
            self.centre = (round(x / self.SPACING) * self.SPACING, round(z / self.SPACING) * self.SPACING)
            self.heights = nan_grid(self.size * self.size)
            self.water_heights = nan_grid(self.size * self.size) if water else None
            self.next = 0
        if self.next >= len(self.heights):       # every batch has been read back
            self.build()
            self.heights = self.water_heights = None
            self.grid_version += 1
            self.version += 1
            self.problem = ""
            return
        self.queue()

    def queue(self):
        if self.blocks is None:           # hkSphere arrays are 16-byte aligned
            def block():
                return (memory.scratch(16 * self.BATCH + 16) + 15) & ~15
            self.blocks = (memory.scratch(16), block(), block(), memory.scratch(16), block(), block())
        header, points, out, water_header, water_points, water_out = self.blocks
        n, first = self.size, self.next
        count = min(self.BATCH, len(self.heights) - first)
        x0, z0 = self.centre[0] - self.HALF, self.centre[1] - self.HALF

        def write(shape, at, head):
            offset_x, offset_z = floats(shape + 0x88, 1)[0], floats(shape + 0x90, 1)[0]
            values = []
            for index in range(first, first + count):
                values += (x0 + self.SPACING * (index % n) - offset_x, 0.0,
                           z0 + self.SPACING * (index // n) - offset_z, 0.0)
            memory.write_bytes(at, struct.pack(f">{len(values)}f", *values))
            memory.write_bytes(head, struct.pack(">II", at, count))
            return offset_x, offset_z
        offsets = write(self.shape, points, header)
        try:
            ground = memory.call(COLLIDE_SPHERES[0], (self.shape, header, out), expected_opcode=COLLIDE_SPHERES[1])
        except RuntimeError as error:                     # the call queue is full this frame: again on the next
            self.problem = f"terrain sampling: {error}"
            return
        water = None
        if self.water_heights is not None and self.water_shape:
            same = (floats(self.water_shape + 0x88, 1)[0], floats(self.water_shape + 0x90, 1)[0]) == offsets
            if same:
                memory.write_bytes(water_header, struct.pack(">II", points, count))
            else:
                write(self.water_shape, water_points, water_header)
            try:
                water = memory.call(WATER_SPHERES[0], (self.water_shape, water_header, water_out),
                                    expected_opcode=WATER_SPHERES[1])
            except RuntimeError as error:
                self.problem = f"water sampling: {error}"
        self.call = (ground, water, first, count)
        self.next = first + count

    def read(self, heights, out, first, count):
        if heights is None:
            return
        values = struct.unpack(f">{4 * count}f", memory.read_bytes(out, 16 * count))
        for k in range(count):
            heights[first + k] = sphere_result(values, k)

    def build(self):
        """Triangles of the finished grid: terrain cells with all four corners known (A B C / B D C, so each cell is
        three whole lines when drawn unfilled), and water cells where the water is above the ground at a corner; a
        dry corner of a water cell is put on the ground, so the surface meets the shore (the water map goes on under
        dry land, up to a hundred metres down under cliffs)."""
        n, spacing, step, wet = self.size, self.SPACING, self.MATERIAL_SPACING, self.WET
        x0, z0 = self.centre[0] - self.HALF, self.centre[1] - self.HALF
        h, w = self.heights, self.water_heights
        ground, cells, water, water_cells = array("f"), array("I"), array("f"), array("I")
        index_of, keys, wet_keys = {}, [], set()
        for j in range(n - 1):
            za, zb = z0 + spacing * j, z0 + spacing * (j + 1)
            kz = round((za + spacing / 2) / step)
            row, below = j * n, (j + 1) * n
            for i in range(n - 1):
                a, b, c, d = h[row + i], h[row + i + 1], h[below + i], h[below + i + 1]
                if a != a or b != b or c != c or d != d:                         # nan: not all four known
                    continue
                xa, xb = x0 + spacing * i, x0 + spacing * (i + 1)
                key = (round((xa + spacing / 2) / step), kz)
                k = index_of.get(key)
                if k is None:
                    k = index_of[key] = len(keys)
                    keys.append(key)
                ground.extend((xa, a, za, xb, b, za, xa, c, zb, xb, b, za, xb, d, zb, xa, c, zb))
                cells.extend((k, k))
                if w is None:
                    continue
                wa, wb, wc, wd = w[row + i], w[row + i + 1], w[below + i], w[below + i + 1]
                if wa != wa or wb != wb or wc != wc or wd != wd:
                    continue
                if wa > a + wet or wb > b + wet or wc > c + wet or wd > d + wet:
                    wa, wb, wc, wd = max(wa, a), max(wb, b), max(wc, c), max(wd, d)
                    water.extend((xa, wa, za, xb, wb, za, xa, wc, zb, xb, wb, za, xb, wd, zb, xa, wc, zb))
                    water_cells.extend((k, k))
                    wet_keys.add(key)
        self.triangles, self.cells, self.cell_keys = ground, cells, keys
        self.water_triangles, self.water_cells = water, water_cells
        self.water_keys = sorted(wet_keys)
        self.has_water = w is not None

    # -------------------------------------------------------------- materials
    def material_words(self, water=False):
        """array('I'): the material word of each terrain (water) triangle of the finished grid, 0 if not known yet."""
        table, cells = (self.water_materials, self.water_cells) if water else (self.materials, self.cells)
        lookup = [table.get(key, 0) for key in self.cell_keys]
        return array("I", map(lookup.__getitem__, cells))

    def plan_materials(self, position):
        """The material points of the finished grid not asked yet, nearest to Link last; forget far ones."""
        step, keep = self.MATERIAL_SPACING, self.MATERIAL_KEEP ** 2
        x, z = position[0], position[2]

        def far(key):
            return (key[0] * step - x) ** 2 + (key[1] * step - z) ** 2
        for table in (self.materials, self.water_materials):
            for key in [key for key in table if far(key) > keep]:
                del table[key]
        todo = [(self.materials, key) for key in self.cell_keys if key not in self.materials]
        if self.has_water and self.water_shape:
            todo += [(self.water_materials, key) for key in self.water_keys if key not in self.water_materials]
        todo.sort(key=lambda item: -far(item[1]))
        self.material_queue = todo
        self.planned = (self.grid_version, self.has_water)

    def step_materials(self, position):
        now = time.perf_counter()
        if self.material_calls:
            if not all(call.done for _table, _key, call in self.material_calls):
                return
            for table, key, call in self.material_calls:
                try:
                    table[key] = call.result()[0]
                except RuntimeError:
                    table[key] = 0
            self.material_calls = []
            self.materials_changed = True
        if self.materials_changed and (not self.material_queue or now - self.material_published > self.MATERIAL_PUBLISH):
            self.materials_changed = False
            self.material_published = now
            self.version += 1
        if self.planned != (self.grid_version, self.has_water) and self.triangles:
            self.plan_materials(position)
        if not self.material_queue:
            return
        if self.material_slots is None:
            self.material_slots = memory.scratch(16 * self.MATERIAL_CALLS)
        step = self.MATERIAL_SPACING
        for k in range(self.MATERIAL_CALLS):
            if not self.material_queue:
                break
            table, key = self.material_queue.pop()
            if key in table:
                continue
            shape, function = (self.water_shape, WATER_MATERIAL) if table is self.water_materials \
                else (self.shape, GROUND_MATERIAL)
            if not shape:
                continue
            slot = self.material_slots + 16 * k
            memory.write_bytes(slot, struct.pack(">3f", key[0] * step, 0.0, key[1] * step))
            try:
                call = memory.call(function[0], (shape, slot), expected_opcode=function[1])
            except RuntimeError:                          # the call queue is full: the rest on the next frame
                self.material_queue.append((table, key))
                break
            self.material_calls.append((table, key, call))

    def material_progress(self):
        """(known, wanted) material points of the finished grid."""
        wanted = len(self.cell_keys) + (len(self.water_keys) if self.has_water else 0)
        known = sum(1 for key in self.cell_keys if key in self.materials)
        if self.has_water:
            known += sum(1 for key in self.water_keys if key in self.water_materials)
        return known, wanted

    # -------------------------------------------------------------- at Link
    def step_under(self, position):
        if self.under_calls is not None:
            calls, at = self.under_calls
            if not all(call.done for call in calls if call is not None):
                return
            self.under_calls = None
            try:
                results = [call.result()[0] if call is not None else None for call in calls]
                _header, _points, ground_out, _water_header, _water_points, water_out, _slots = self.under_blocks
                ground_height = sphere_result(struct.unpack(">4f", memory.read_bytes(ground_out, 16)), 0)
                water_height = sphere_result(struct.unpack(">4f", memory.read_bytes(water_out, 16)), 0) \
                    if calls[1] is not None else math.nan
            except RuntimeError:
                self.under = None
            else:
                wet = water_height == water_height and (ground_height != ground_height
                                                        or water_height > ground_height + self.WET)
                self.under = dict(ground=results[2], water=results[3] if wet else None, at=at,
                                  ground_height=None if ground_height != ground_height else ground_height,
                                  water_height=water_height if wet else None)
        if self.frames - self.under_at < self.UNDER_FRAMES:
            return
        self.under_at = self.frames
        if self.under_blocks is None:
            self.under_blocks = tuple(((memory.scratch(32) + 15) & ~15) for _ in range(7))
        header, points, ground_out, water_header, water_points, water_out, slots = self.under_blocks
        x, y, z = position
        calls = [None, None, None, None]
        try:
            for index, (shape, function, head, at, out) in enumerate(
                    ((self.shape, COLLIDE_SPHERES, header, points, ground_out),
                     (self.water_shape, WATER_SPHERES, water_header, water_points, water_out))):
                if not shape:
                    continue
                offset_x, offset_z = floats(shape + 0x88, 1)[0], floats(shape + 0x90, 1)[0]
                memory.write_bytes(at, struct.pack(">4f", x - offset_x, 0.0, z - offset_z, 0.0))
                memory.write_bytes(head, struct.pack(">II", at, 1))
                calls[index] = memory.call(function[0], (shape, head, out), expected_opcode=function[1])
            memory.write_bytes(slots, struct.pack(">3f", x, y, z))
            calls[2] = memory.call(GROUND_MATERIAL[0], (self.shape, slots), expected_opcode=GROUND_MATERIAL[1])
            if self.water_shape:
                calls[3] = memory.call(WATER_MATERIAL[0], (self.water_shape, slots),
                                       expected_opcode=WATER_MATERIAL[1])
        except RuntimeError:                              # the call queue is full: again in a few frames
            pass
        if calls[0] is not None and calls[2] is not None:
            self.under_calls = (calls, (x, y, z))
