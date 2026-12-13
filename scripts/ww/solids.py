"""Triangle meshes for filled debug volumes (colliders, cull volumes): spheres, cylinders,
capsules and boxes, as lists of (a, b, c) world-space point triples."""
import math

BOX_FACES = ((0, 1, 2, 3), (7, 6, 5, 4), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0))


def _quad(a, b, c, d):
    return [(a, b, c), (a, c, d)]


def box(corners):
    """8 corners ordered top face 0-3, bottom face 4-7 (ww.cull's order)."""
    out = []
    for a, b, c, d in BOX_FACES:
        out += _quad(corners[a], corners[b], corners[c], corners[d])
    return out


def _basis(axis):
    length = math.sqrt(sum(v * v for v in axis)) or 1.0
    axis = tuple(v / length for v in axis)
    helper = (0, 1, 0) if abs(axis[1]) < 0.9 else (1, 0, 0)
    u = (axis[1] * helper[2] - axis[2] * helper[1], axis[2] * helper[0] - axis[0] * helper[2],
         axis[0] * helper[1] - axis[1] * helper[0])
    norm = math.sqrt(sum(x * x for x in u)) or 1.0
    u = tuple(x / norm for x in u)
    v = (axis[1] * u[2] - axis[2] * u[1], axis[2] * u[0] - axis[0] * u[2], axis[0] * u[1] - axis[1] * u[0])
    return axis, u, v


def _ring(center, radius, u, v, segments):
    return [tuple(center[i] + radius * (math.cos(t) * u[i] + math.sin(t) * v[i]) for i in range(3))
            for t in (math.tau * k / segments for k in range(segments))]


def tube(a, b, radius, segments=16, caps=True):
    """A cylinder from point a to point b (side quads, plus flat caps)."""
    _axis, u, v = _basis(tuple(b[i] - a[i] for i in range(3)))
    low, high = _ring(a, radius, u, v, segments), _ring(b, radius, u, v, segments)
    out = []
    for k in range(segments):
        n = (k + 1) % segments
        out += _quad(low[k], low[n], high[n], high[k])
        if caps:
            out.append((a, low[n], low[k]))
            out.append((b, high[k], high[n]))
    return out


def cylinder(bottom, radius, height, segments=16):
    """An upright cylinder standing on `bottom` (the game's cCcD_CylAttr layout)."""
    return tube(bottom, (bottom[0], bottom[1] + height, bottom[2]), radius, segments)


def sphere(center, radius, slices=12, stacks=8):
    rings = []
    for s in range(stacks + 1):
        phi = math.pi * s / stacks
        y, r = math.cos(phi) * radius, math.sin(phi) * radius
        rings.append([(center[0] + r * math.cos(math.tau * k / slices), center[1] + y,
                       center[2] + r * math.sin(math.tau * k / slices)) for k in range(slices)])
    out = []
    for s in range(stacks):
        top, bottom = rings[s], rings[s + 1]
        for k in range(slices):
            n = (k + 1) % slices
            if s > 0:
                out.append((top[k], top[n], bottom[n]))
            if s < stacks - 1:
                out.append((top[k], bottom[n], bottom[k]))
    return out


def capsule(a, b, radius, segments=16):
    """A swept sphere from a to b: an open tube plus a sphere at each end."""
    return tube(a, b, radius, segments, caps=False) + sphere(a, radius) + sphere(b, radius)
