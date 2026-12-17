"""The true shape of Link's physics body (USA v208): the character_prism of his character controller.

18 points: one at the bottom, a ring of 8, a second ring of 8 and one at the top, so an eight-sided post with a pointed
foot and a nearly flat roof (ksys::phys::CharacterPrismShape; ring points at radius * (sin, cos) of 45 degree steps).
Player_Link.bphysics gives him three, all 0.7 m wide: Standing, Crouching and Climbing (docs/BotW/Systems/PlayerSoul.md).

Read live from the character controller: +0x1E0 the form in use, +0x18 -> {count, pointer to forms of 0x24 bytes}, each
form +0x4 -> the shape: +0x8 radius, +0xC lower ring, +0x10 upper ring, +0x14 top. Numbers that make no sense fall back to the
file's. Havok keeps the points a little inside and adds a rounding margin, so its own box reads 0.66 x 1.74 m."""
import math
import struct

from cemu import memory
from .actors import apply, valid

CC_FORM, CC_FORMS, FORM_SIZE = 0x1E0, 0x18, 0x24
NAMES = ("Standing", "Crouching", "Climbing")
FILE = ((0.35, 0.5, 1.6, 1.8), (0.35, 0.5, 1.0, 1.1), (0.35, 0.5, 1.2, 1.3))     # radius, lower ring, upper ring, top
SIDES = 8


def size(cc, index):
    """(radius, lower ring, upper ring, top) of a form: live, or the file's."""
    listed = memory.read_u32(cc + CC_FORMS) if cc and valid(cc + CC_FORMS) else 0
    count, forms = struct.unpack(">2I", memory.read_bytes(listed, 8)) if valid(listed, 8) else (0, 0)
    shape = (memory.read_u32(forms + FORM_SIZE * index + 4)
             if index < count < 16 and valid(forms, FORM_SIZE * count) else 0)
    if valid(shape, 0x18):
        radius, low, high, top = values = struct.unpack(">4f", memory.read_bytes(shape + 8, 16))
        if all(math.isfinite(v) for v in values) and 0.05 < radius < 3.0 and 0.0 < low < high <= top < 10.0:
            return values
    return FILE[index]


def in_use(cc):
    """(form name, its size) of the form in use; Standing when it cannot be read."""
    index = memory.read_u32(cc + CC_FORM) if cc and valid(cc + CC_FORM) else 0
    index = index if index < len(NAMES) else 0
    return NAMES[index], size(cc, index)


def points(dims):
    """(bottom, [lower ring], [upper ring], top) in the body's own space (feet at 0)."""
    radius, low, high, top = dims
    ring = [(radius * math.sin(i * math.pi / 4), radius * math.cos(i * math.pi / 4)) for i in range(SIDES)]
    return (0.0, 0.0, 0.0), [(x, low, z) for x, z in ring], [(x, high, z) for x, z in ring], (0.0, top, 0.0)


def placed(dims, columns, translation):
    bottom, low, high, top = points(dims)
    return (apply(columns, translation, bottom), [apply(columns, translation, p) for p in low],
            [apply(columns, translation, p) for p in high], apply(columns, translation, top))


def lines(dims, columns, translation, out):
    """Its 40 edges in world space. Returns the count."""
    bottom, low, high, top = placed(dims, columns, translation)
    for i in range(SIDES):
        j = (i + 1) % SIDES
        out.extend((*bottom, *low[i], *low[i], *low[j], *low[i], *high[i], *high[i], *high[j], *high[i], *top))
    return 5 * SIDES


def fill(dims, columns, translation, out):
    """Its faces as 32 triangles. Returns the count."""
    bottom, low, high, top = placed(dims, columns, translation)
    for i in range(SIDES):
        j = (i + 1) % SIDES
        out.extend((*bottom, *low[j], *low[i], *low[i], *low[j], *high[j], *low[i], *high[j], *high[i],
                    *high[i], *high[j], *top))
    return 4 * SIDES
