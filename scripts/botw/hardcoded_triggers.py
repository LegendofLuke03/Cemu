"""Hard-coded BotW trigger volumes (zeldamods wiki), drawn in the world-view Trigger areas layer.

Great Plateau barrier — https://zeldamods.org/wiki/The_Great_Plateau_barrier
  PlayerNormal voids Link when IsGet_PlayerStole2 is unset and (x, z) leaves the box
  x in [-1600, -350], z in [1400, 2400] (infinitely tall in the game).

One-Hit Obliterator — https://zeldamods.org/wiki/One-Hit_Obliterator
  While BalladOfHeroes_Step02 is set and BalladOfHeroes_Step03 is unset, leaving the
  soft outer box x in [-1900, 0], z in [1100, 3000] (or y < 150) fires Demo605_0.

Visualization: wire edges plus see-through filled wall faces (vertical sides only — no solid
volume / no top-bottom caps on tall bounds). The Obliterator floor is a single horizontal face.
"""

# (key, label, colour, note) — world-view Trigger areas switches
HARDCODED_TRIGGERS = (
    ("plateau_barrier", "Great Plateau barrier", 0xFFFFB040,
     "Hard-coded PlayerNormal void-out until the paraglider (IsGet_PlayerStole2). "
     "Box x [-1600, -350], z [1400, 2400]; filled wall faces; green while Link is inside and it is active"),
    ("obliterator", "One-Hit Obliterator trial", 0xFFE040FF,
     "Soft Demo605 bound while BalladOfHeroes_Step02 is set and Step03 is unset. "
     "Box x [-1900, 0], z [1100, 3000] as wall faces, floor y = 150; green while Link is inside and it is active"),
)

# Wiki AABBs: (x0, x1, z0, z1). Y is visualization only (game boxes are infinite / floor-checked).
PLATEAU_XZ = (-1600.0, -350.0, 1400.0, 2400.0)
OBLITERATOR_XZ = (-1900.0, 0.0, 1100.0, 3000.0)
OBLITERATOR_FLOOR_Y = 150.0
CONTACT = 0xFF5BE36B
INACTIVE = 0xFF6A6A6A
UNKNOWN = 0xFF9E9E9E
WALL_ALPHA = 0xFF000000                       # full vertex alpha; mesh opacity comes from trigger_opacity


def flag_bool(name):
    """True / False / None (not loaded) for a bool GameData flag."""
    try:
        from cemu import memory
        from . import game
        found = game.flag_address(name, "bool")
    except Exception:                                   # noqa: BLE001 — flags / cemu not ready
        return None
    if not found:
        return None
    address = found[0]
    if not (0 < address and address + 1 <= 0x100000000 and memory.is_valid_address(address, 1)):
        return None
    return memory.read_u8(address) != 0


def plateau_active():
    """Barrier is active while Link does not have the paraglider."""
    got = flag_bool("IsGet_PlayerStole2")
    if got is None:
        return None
    return not got


def obliterator_active():
    """Trial soft bound is active during Ballad of the Champions step 2."""
    step02, step03 = flag_bool("BalladOfHeroes_Step02"), flag_bool("BalladOfHeroes_Step03")
    if step02 is None or step03 is None:
        return None
    return bool(step02) and not bool(step03)


def _inside_xz(link, x0, x1, z0, z1):
    x, _y, z = link
    return x0 <= x <= x1 and z0 <= z <= z1


def _box_from_xz(x0, x1, z0, z1, y0, y1):
    """Centre + half-extents for box helpers (yaw 0)."""
    cx, cz = (x0 + x1) * 0.5, (z0 + z1) * 0.5
    cy = (y0 + y1) * 0.5
    return (cx, cy, cz), ((x1 - x0) * 0.5, (y1 - y0) * 0.5, (z1 - z0) * 0.5)


def _corners(centre, half):
    cx, cy, cz = centre
    hx, hy, hz = half
    return [(cx + dx * hx, cy + dy * hy, cz + dz * hz)
            for dx, dy, dz in ((-1, -1, -1), (1, -1, -1), (1, -1, 1), (-1, -1, 1),
                               (-1, 1, -1), (1, 1, -1), (1, 1, 1), (-1, 1, 1))]


def _box_lines(centre, half, out):
    """Axis-aligned wire box (yaw 0); same layout as worldview.box_lines."""
    corners = _corners(centre, half)
    for a, b in ((0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4), (0, 4), (1, 5), (2, 6), (3, 7)):
        out.extend(corners[a])
        out.extend(corners[b])
    return 12


def _wall_triangles(centre, half, out):
    """Four vertical wall faces only — no top/bottom caps (not a solid filled volume)."""
    corners = _corners(centre, half)
    # Indices: 0-3 bottom, 4-7 top. Vertical sides only.
    for face in ((0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):
        p, q, r, t = (corners[i] for i in face)
        out.extend((*p, *q, *r, *p, *r, *t))
    return 8


def _floor_triangles(x0, x1, z0, z1, y, out):
    """One horizontal face at y (Obliterator escape floor)."""
    p = (x0, y, z0)
    q = (x1, y, z0)
    r = (x1, y, z1)
    t = (x0, y, z1)
    out.extend((*p, *q, *r, *p, *r, *t))
    return 2


def _append_walls(lines, colors, fill, fill_colors, centre, half, color, fill_alpha):
    """Wire edges plus see-through filled wall faces (sides only)."""
    count = _box_lines(centre, half, lines)
    colors.extend([color] * count)
    wall_color = (color & 0xFFFFFF) | (fill_alpha & 0xFF000000)
    fill_colors.extend([wall_color] * _wall_triangles(centre, half, fill))


def color_for(active, inside):
    if active is None:
        return UNKNOWN
    if not active:
        return INACTIVE
    return CONTACT if inside else None          # None: use the trigger's own colour


def state_key(link, on):
    """Cache fragment: flag activation and whether Link is inside each switched-on volume."""
    _x, y, _z = link
    parts = []
    if on.get("plateau_barrier", True):
        parts.append(("plateau_barrier", plateau_active(), _inside_xz(link, *PLATEAU_XZ), round(y, 0)))
    if on.get("obliterator", True):
        x0, x1, z0, z1 = OBLITERATOR_XZ
        inside = _inside_xz(link, x0, x1, z0, z1) and y >= OBLITERATOR_FLOOR_Y
        parts.append(("obliterator", obliterator_active(), inside, round(y, 0)))
    return tuple(parts)


def draw(lines, colors, fill, fill_colors, link, on, fill_alpha=WALL_ALPHA):
    """Append hard-coded bounds: wire edges + filled wall faces (never a solid volume).
    `fill_alpha` is the ARGB alpha mask (mesh opacity comes from WorldView.trigger_opacity)."""
    _x, y, _z = link
    # Tall visualization around Link's height (game check is XZ-only / infinite).
    y0, y1 = y - 400.0, y + 400.0
    alpha = fill_alpha & 0xFF000000

    if on.get("plateau_barrier", True):
        active = plateau_active()
        inside = _inside_xz(link, *PLATEAU_XZ)
        color = color_for(active, inside) or HARDCODED_TRIGGERS[0][2]
        centre, half = _box_from_xz(*PLATEAU_XZ, y0, y1)
        _append_walls(lines, colors, fill, fill_colors, centre, half, color, alpha)

    if on.get("obliterator", True):
        active = obliterator_active()
        x0, x1, z0, z1 = OBLITERATOR_XZ
        inside = _inside_xz(link, x0, x1, z0, z1) and y >= OBLITERATOR_FLOOR_Y
        color = color_for(active, inside) or HARDCODED_TRIGGERS[1][2]
        centre, half = _box_from_xz(x0, x1, z0, z1, y0, y1)
        _append_walls(lines, colors, fill, fill_colors, centre, half, color, alpha)
        floor_color = CONTACT if (active and y < OBLITERATOR_FLOOR_Y) else color
        fill_colors.extend([(floor_color & 0xFFFFFF) | alpha] *
                           _floor_triangles(x0, x1, z0, z1, OBLITERATOR_FLOOR_Y, fill))
        # Floor outline (thin ring as a flat wire box of height 0 keeps edges readable).
        floor_centre = ((x0 + x1) * 0.5, OBLITERATOR_FLOOR_Y, (z0 + z1) * 0.5)
        floor_half = ((x1 - x0) * 0.5, 0.0, (z1 - z0) * 0.5)
        count = _box_lines(floor_centre, floor_half, lines)
        colors.extend([floor_color] * count)
