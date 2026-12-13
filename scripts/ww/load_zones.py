"""Load zones from background collision: DZB triangles whose Ti record names an exit.

Ported from the Dolphin Collision Viewer's _queue_load_zones. A triangle's exit id is bits 13-18
of its Ti record's first word (0x3F = no exit); touching such a floor sends Link through that
SCLS exit (dLib_setNextStageBySclsNum 0x02587EFC). Like the original, each exit's triangles are
drawn as a volume LOAD_ZONE_HEIGHT units tall: the floor patch, the same patch raised, and walls
along the patch's outer edges. Unlike the original it does not need the patch to be a single
simple loop: it extrudes the triangles themselves, so branched or split patches still show.
"""

HEIGHT = 400.0
NO_EXIT = 0x3F


def zones(meshes):
    """[dict(slot, exit_id, movable, triangles=[(a, b, c)], edges=[(a, b)], center)] per mesh and exit
    id; points are world (x, y, z) tuples on the floor, `edges` the patch's outer edges."""
    out = []
    for mesh in meshes:
        exit_ids = mesh.get("exit_ids") or ()
        groups = {}
        for index, tri in enumerate(mesh["tris"]):
            exit_id = exit_ids[index] if index < len(exit_ids) else NO_EXIT
            if exit_id != NO_EXIT:
                groups.setdefault(exit_id, []).append(tri[:3])
        verts = mesh["verts"]
        for exit_id, tris in sorted(groups.items()):
            boundary = {}
            for tri in tris:
                for first, second in ((tri[0], tri[1]), (tri[1], tri[2]), (tri[2], tri[0])):
                    key = (min(first, second), max(first, second))
                    boundary[key] = None if key in boundary else (first, second)
            edges = [(verts[a], verts[b]) for a, b in (e for e in boundary.values() if e)]
            points = [verts[v] for tri in tris for v in tri]
            center = tuple(sum(p[axis] for p in points) / len(points) for axis in range(3))
            out.append(dict(slot=mesh["slot"], exit_id=exit_id, movable=mesh["is_movebg"], edges=edges,
                            triangles=[tuple(verts[v] for v in tri) for tri in tris], center=center))
    return out


def _raise(point, height):
    return (point[0], point[1] + height, point[2])


def geometry(zone, height=HEIGHT):
    """(fill triangles, line segments) for one zone's volume."""
    fills, segments = [], []
    for a, b, c in zone["triangles"]:
        fills.append((a, b, c))
        fills.append((_raise(c, height), _raise(b, height), _raise(a, height)))
    for a, b in zone["edges"]:
        top_a, top_b = _raise(a, height), _raise(b, height)
        fills.append((a, b, top_b))
        fills.append((a, top_b, top_a))
        segments += [(a, b), (top_a, top_b), (a, top_a)]
    return fills, segments
