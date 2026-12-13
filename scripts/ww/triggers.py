"""Trigger volumes for the Collision Viewer: authored tag actors decoded into boxes/cylinders.

Ported from the Dolphin Collision Viewer's _read_actor_triggers. The GameCube script keyed
these by d_procname.h ids; HD renumbers processes, so the HD port looks each one up by its
stage object name in the executable's name table (ww.actor.proc_id), using the names
d_stage.cpp registers for the same procs:

  load   ScnChg (fpcNm_SCENECHG_e)            box, half extents |scale| * 100 (at least 25)
  switch Evsw (TAG_EVSW)                      cylinder, radius |scale.x| * 100, half height |scale.y| * 100
  event  TagEv, TagHt, TagMsg, TagMd, TagKf1, TagKk1, TagKb, TagMk, TagMd1, TagBa1, TagPo
  other  TagSo, TagIsl (TagIsl uses * 10000 instead of * 100)

Actor scale (fopAc_ac_c::mScale) is at +0x330 in HD (fopAc_Create 0x025D4C70 stores the three
placement bytes / 10 there), GameCube +0x214. The GameCube viewer read Evsw's own cylinder
collider at +0x2D8; that class layout is not verified on HD, so Evsw uses the scale fallback
the original also used.
"""

import math

from . import memory
from .actor import iter_actors, proc_id

CATEGORY_NAMES = {
    "load": ("ScnChg",),
    "switch": ("Evsw",),
    "event": ("TagEv", "TagHt", "TagMsg", "TagMd", "TagKf1", "TagKk1", "TagKb", "TagMk", "TagMd1",
              "TagBa1", "TagPo"),
    "other": ("TagSo", "TagIsl"),
}
COLORS = {"load": 0xFFFF4DFF, "event": 0xFFFFD33D, "switch": 0xFF438CFF, "other": 0xFF9BFF5A}
CYLINDER_SEGMENTS = 16
_cache = {}


def category_ids():
    """{process id: category}, resolved once from the executable's name table."""
    if not _cache:
        for category, names in CATEGORY_NAMES.items():
            for name in names:
                pid = proc_id(name)
                if pid is not None:
                    _cache[pid] = category
        _cache.setdefault(-1, None)          # marks the table as resolved even if nothing matched
    return _cache


def _finite(values):
    return all(math.isfinite(v) for v in values)


def read_triggers(enabled=("load", "event", "switch", "other")):
    """[(kind, category, position, value, extra, actor)]: ("box", cat, center, half, 0) or
    ("cylinder", cat, bottom, radius, height)."""
    ids, island = category_ids(), proc_id("TagIsl")
    out = []
    for actor in iter_actors():
        category = ids.get(actor.pid)
        if category is None or category not in enabled:
            continue
        position = actor.pos3d()
        scale = tuple(memory.read_f32(actor.base + actor.profile.actor_scale + 4 * axis) for axis in range(3))
        if not _finite(position) or not _finite(scale):
            continue
        if category == "load":
            half = tuple(max(25.0, abs(value) * 100.0) for value in scale)
            out.append(("box", category, position, half, 0.0, actor.base))
            continue
        factor = 10000.0 if actor.pid == island else 100.0
        radius, half_height = abs(scale[0]) * factor, abs(scale[1]) * factor
        if radius >= 1.0 and half_height >= 1.0:
            bottom = (position[0], position[1] - half_height, position[2])
            out.append(("cylinder", category, bottom, radius, half_height * 2.0, actor.base))
    return out


def _box_points(center, half):
    (x, y, z), (hx, hy, hz) = center, half
    return ((x - hx, y - hy, z - hz), (x + hx, y - hy, z - hz), (x + hx, y - hy, z + hz), (x - hx, y - hy, z + hz),
            (x - hx, y + hy, z - hz), (x + hx, y + hy, z - hz), (x + hx, y + hy, z + hz), (x - hx, y + hy, z + hz))


BOX_EDGES = ((0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4), (0, 4), (1, 5), (2, 6), (3, 7))
BOX_FACES = ((0, 1, 2, 3), (7, 6, 5, 4), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0))


def geometry(trigger):
    """(triangles, segments) for one trigger, as lists of point tuples."""
    kind, _category, position, value, extra = trigger[:5]
    triangles, segments = [], []
    if kind == "box":
        points = _box_points(position, value)
        for a, b, c, d in BOX_FACES:
            triangles += [(points[a], points[b], points[c]), (points[a], points[c], points[d])]
        segments = [(points[a], points[b]) for a, b in BOX_EDGES]
        return triangles, segments
    bottom, radius, height = position, value, extra
    rings = [[(bottom[0] + math.cos(i * math.tau / CYLINDER_SEGMENTS) * radius, bottom[1] + y,
               bottom[2] + math.sin(i * math.tau / CYLINDER_SEGMENTS) * radius) for i in range(CYLINDER_SEGMENTS)]
             for y in (0.0, height)]
    top = (bottom[0], bottom[1] + height, bottom[2])
    for i in range(CYLINDER_SEGMENTS):
        n = (i + 1) % CYLINDER_SEGMENTS
        triangles += [(rings[0][i], rings[0][n], rings[1][n]), (rings[0][i], rings[1][n], rings[1][i]),
                      (bottom, rings[0][n], rings[0][i]), (top, rings[1][i], rings[1][n])]
        segments += [(rings[0][i], rings[0][n]), (rings[1][i], rings[1][n])]
        if i % 2 == 0:
            segments.append((rings[0][i], rings[1][i]))
    return triangles, segments
