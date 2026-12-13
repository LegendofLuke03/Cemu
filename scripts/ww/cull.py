"""Actor culling volumes and the game's own draw verdict (the Collision Viewer's culling overlay).

Verified in the USA v0 executable (fopAc_Draw 0x025D4654, its cull check FUN_025D6CE8,
fopAcM_setCullSizeBox 0x025D674C); every offset is the GameCube one + 0x11C:

  fopAc_ac_c +0x2DB cull type     +0x2E0 status (0x100 = cull before drawing)
             +0x2E4 condition (0x4 = not drawn this frame)
             +0x348 cull matrix*  +0x34C box min / sphere centre  +0x358 box max / sphere radius
             +0x364 cull far scale
  types 0x00..0x0D: box from the table at 0x101F30F0 (min, max; 0x18 each)
  type  0x0E: custom box (+0x34C / +0x358)
  types 0x0F..0x16: sphere from the table at 0x101F3150 + type * 0x10 (centre, radius)
  type  0x17: custom sphere (+0x34C centre, +0x358 radius)

The cull matrix (when set) places the volume in the world; otherwise it is already in world
space. The verdict shown is the game's (the condition bit fopAc_Draw sets when it skips an
actor). That bit also covers other reasons to skip drawing, so "culled" means "not drawn".
The GameCube viewer recomputed the clip test itself; that needs HD's J3DUClipper layout,
which is not verified, so this port reports the game's result only.
"""

import math

from . import memory
from .actor import iter_actors

STATUS, CONDITION, CULL_TYPE = 0x2E0, 0x2E4, 0x2DB
CULL_MTX, CULL_A, CULL_B, CULL_FAR = 0x348, 0x34C, 0x358, 0x364
STATUS_CULL, CONDITION_NODRAW = 0x100, 0x4
BOX_TABLE, SPHERE_TABLE = 0x101F30F0, 0x101F3150
CUSTOM_BOX, CUSTOM_SPHERE, LAST_SPHERE = 0x0E, 0x17, 0x16
BOX_EDGES = ((0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4), (0, 4), (1, 5), (2, 6), (3, 7))


def _vec(address):
    return tuple(memory.read_f32(address + 4 * axis) for axis in range(3))


def _matrix(pointer):
    if not memory.is_valid_address(pointer, 48):
        return None
    values = [memory.read_f32(pointer + 4 * i) for i in range(12)]
    return [values[0:4], values[4:8], values[8:12]]


def _apply(m, p):
    if m is None:
        return p
    return tuple(m[r][0] * p[0] + m[r][1] * p[1] + m[r][2] * p[2] + m[r][3] for r in range(3))


def _finite(values):
    return all(math.isfinite(v) and abs(v) < 1e7 for v in values)


def read_volumes():
    """[dict(actor, label, kind 'box'|'sphere', corners|centre+radius, culled, type, far)]."""
    out = []
    for actor in iter_actors():
        base = actor.base
        if not memory.read_u32(base + STATUS) & STATUS_CULL:
            continue
        cull_type = memory.read_u8(base + CULL_TYPE)
        matrix = _matrix(memory.read_u32(base + CULL_MTX))
        culled = bool(memory.read_u32(base + CONDITION) & CONDITION_NODRAW)
        record = dict(actor=base, label=actor.label, type=cull_type, culled=culled,
                      far=memory.read_f32(base + CULL_FAR), position=actor.pos3d())
        if cull_type <= CUSTOM_BOX:
            if cull_type == CUSTOM_BOX:
                low, high = _vec(base + CULL_A), _vec(base + CULL_B)
            else:
                low, high = _vec(BOX_TABLE + cull_type * 0x18), _vec(BOX_TABLE + cull_type * 0x18 + 12)
            corners = [(high[0], high[1], low[2]), (high[0], high[1], high[2]), (low[0], high[1], high[2]),
                       (low[0], high[1], low[2]), (high[0], low[1], low[2]), (high[0], low[1], high[2]),
                       (low[0], low[1], high[2]), (low[0], low[1], low[2])]
            corners = [_apply(matrix, c) for c in corners]
            if not all(_finite(c) for c in corners):
                continue
            record.update(kind="box", corners=corners)
        elif cull_type <= CUSTOM_SPHERE:
            if cull_type == CUSTOM_SPHERE:
                centre, radius = _vec(base + CULL_A), memory.read_f32(base + CULL_B)
            else:
                centre = _vec(SPHERE_TABLE + cull_type * 0x10)
                radius = memory.read_f32(SPHERE_TABLE + cull_type * 0x10 + 12)
            centre = _apply(matrix, centre)
            if not _finite(centre) or not (math.isfinite(radius) and 0 < radius < 1e6):
                continue
            record.update(kind="sphere", centre=centre, radius=radius)
        else:
            continue
        out.append(record)
    return out


def segments(volume, steps=16):
    """Line segments outlining one volume: box edges, or three great circles for a sphere."""
    if volume["kind"] == "box":
        c = volume["corners"]
        return [(c[a], c[b]) for a, b in BOX_EDGES]
    (x, y, z), r = volume["centre"], volume["radius"]
    out = []
    for plane in range(3):
        points = []
        for i in range(steps + 1):
            a, b = math.cos(i * math.tau / steps) * r, math.sin(i * math.tau / steps) * r
            points.append(((x + a, y + b, z), (x + a, y, z + b), (x, y + a, z + b))[plane])
        out += [(points[i], points[i + 1]) for i in range(steps)]
    return out


def fill_triangles(volume):
    """The volume as filled triangles: the box's six faces, or a sphere."""
    from . import solids
    if volume["kind"] == "box":
        return solids.box(volume["corners"])
    return solids.sphere(volume["centre"], volume["radius"])


def centre(volume):
    if volume["kind"] == "sphere":
        return volume["centre"]
    c = volume["corners"]
    return tuple(sum(p[axis] for p in c) / 8.0 for axis in range(3))
