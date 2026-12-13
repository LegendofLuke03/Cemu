"""Link's floor query as the engine last ran it (the Collision Viewer's "Link floor ray").

Like the Dolphin tool, this reads the saved query instead of recasting a ray: the game's
dBgS_Acch keeps its ground-check origin and result. Verified in the USA v0 executable:

- daPy_lk_c::makeBgWait (0x024131D0) calls dBgS_Acch::CrrPos on Link + 0x80C, so Link's
  mAcch is at +0x80C (daPy_lk_c::execute reaches the same object through a sub-pointer).
- dBgS_Acch (ground step FUN_024EFF50, GroundCheckInit 0x024F034C), same as GameCube:
  flags +0x28 (bit 0 skips CrrPos, bit 1 skips the ground check), ground Y +0x94 (the
  cBgS::GroundCross result), ground plane +0x9C, the dBgS_GndChk at +0xD4 with its triangle
  index +0xE8, BG slot +0xEA and query origin +0xF8.
"""

import math

from . import memory
from .actors import Player

ACCH = 0x80C
NO_GROUND = -1.0e9


def read_link_ground():
    """dict(valid, origin, height, floor=(slot, triangle) or None, plane, flags), or None."""
    try:
        link = Player().base
    except RuntimeError:
        return None
    acch = link + ACCH
    if not memory.is_valid_address(acch, 0x110):
        return None
    flags = memory.read_u32(acch + 0x28)
    height = memory.read_f32(acch + 0x94)
    origin = tuple(memory.read_f32(acch + 0xF8 + 4 * axis) for axis in range(3))
    plane = tuple(memory.read_f32(acch + 0x9C + 4 * axis) for axis in range(4))
    triangle, slot = memory.read_u16(acch + 0xE8), memory.read_u16(acch + 0xEA)
    finite = all(math.isfinite(v) and abs(v) < 1e8 for v in origin)
    has_floor = triangle != 0xFFFF and slot < 256 and math.isfinite(height) and height > NO_GROUND
    return dict(valid=not flags & 3 and finite, origin=origin, height=height,
                floor=(slot, triangle) if has_floor else None, plane=plane, flags=flags)


def describe(query):
    if query is None or not query["valid"]:
        return "Floor query unavailable"
    text = "Floor query"
    if query["floor"]:
        text += " | BG %d / triangle %d | Y %.3f" % (*query["floor"], query["height"])
    else:
        text += " | no accepted floor"
    return text + " | origin %.2f, %.2f, %.2f" % query["origin"]
