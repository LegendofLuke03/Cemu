"""Live helpers for finding Link's other positions and his shield surf state (USA v208).

Static analysis has not pinned these down yet, so this module finds them in the running game instead of naming
offsets it cannot back up:

- PositionScan: every float triple in Link's actor (PlayerInfo +0x30, first SCAN_BYTES) and in the objects it points
  to (one level) that lies within RANGE of the position PlayerInfo caches (+0x4C). The actor matrix, the physics
  (Havok) body, the character controller and the ragdoll root show up here; the one players call the "soul" is the
  one that stays apart from the model after a desync. Rows show offset chains, so a find can be confirmed in Ghidra.
- SURF_FIELDS: fields of the player actor that the shield surf start state (FUN_02CCC830) writes; which of them
  keeps the last surf angle is not confirmed. Watching them (R in the list) while surfing settles it.
"""
import math
import struct

from cemu import event, memory
from . import game

SCAN_BYTES, POINTED_BYTES, RANGE, MAX_POINTERS = 0x2400, 0x200, 3.0, 48   # kept small: the frame budget
# From the surf start state FUN_02CCC830 (player = *param, offsets on the player actor)
SURF_FIELDS = (("Surf triple A", 0x12FC, 3), ("Surf triple B", 0x18B0, 3), ("Surf speed", 0x1AE4, 2),
               ("State flags 8DC", 0x8DC, -3))


def player_actor():
    info = game.pointer(game.PLAYER_INFO)
    return info and game.pointer(info + 0x30)


def surf_rows():
    """[(label, text, address)] of the surf candidate fields, or [] without Link."""
    actor = player_actor()
    if actor is None:
        return []
    rows = []
    for label, offset, count in SURF_FIELDS:
        address = actor + offset
        if count < 0:
            words = struct.unpack(f">{-count}I", memory.read_bytes(address, -4 * count))
            text = " ".join(f"{w:08X}" for w in words)
        else:
            values = game.floats(address, count)
            text = "  ".join(f"{v:.3f}" for v in values)
            if count >= 2:
                text += f"   ({math.degrees(math.atan2(values[0], values[-1])):.1f} deg)"
        rows.append((f"{label} (+0x{offset:X})", text, address))
    return rows


class PositionScan:
    """Float triples near Link's cached position: [(chain, (x, y, z), distance, address)], refreshed every
    `every` frames."""

    def __init__(self, every=30):
        self.every, self.frame, self.found = every, None, []

    def _triples(self, base, data, chain, centre, found):
        for at in range(0, len(data) - 11, 4):
            x, y, z = struct.unpack_from(">3f", data, at)
            if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)):
                continue
            distance = math.dist((x, y, z), centre)
            if distance <= RANGE and (x or y or z):
                found.append((chain + f"+0x{at:X}", (x, y, z), distance, base + at))

    def scan(self):
        frame = event.get_frame_count()
        if self.frame is not None and 0 <= frame - self.frame < self.every:
            return self.found
        self.frame = frame
        actor, centre = player_actor(), game.player_position()
        if actor is None or centre is None or not memory.is_valid_address(actor, SCAN_BYTES):
            self.found = []
            return self.found
        found = []
        data = memory.read_bytes(actor, SCAN_BYTES)
        self._triples(actor, data, "actor", centre, found)
        seen = set()
        for at in range(0, SCAN_BYTES, 4):
            target = struct.unpack_from(">I", data, at)[0]
            if (target in seen or len(seen) >= MAX_POINTERS or not 0x10000000 <= target < 0x50000000 or target & 3
                    or abs(target - actor) < SCAN_BYTES or not memory.is_valid_address(target, POINTED_BYTES)):
                continue
            seen.add(target)
            self._triples(target, memory.read_bytes(target, POINTED_BYTES), f"[actor+0x{at:X}]", centre, found)
        found.sort(key=lambda row: (row[0].startswith("["), row[2]))
        self.found = found[:60]
        return self.found


LIFE_GETTER_SLOT = 0x2BC          # actor vtable slot used by PlayerInfo get/setLifeForPlayerActor (0x02D49A54 / A0C)
SET_LIFE = (0x02D49A0C, None)


def life_offset():
    """Offset of Link's life (quarter hearts, s32) in his actor, read from the vtable getter the game itself uses:
    `addi r3, r3, imm; blr`. None when the getter is anything else (then setting goes through the game)."""
    actor = player_actor()
    vtable = actor and game.pointer(actor + 0xE8)
    if not vtable or not memory.is_valid_address(vtable + LIFE_GETTER_SLOT, 4):
        return None
    function = memory.read_u32(vtable + LIFE_GETTER_SLOT)
    if not memory.is_valid_address(function, 8):
        return None
    first, second = memory.read_u32(function), memory.read_u32(function + 4)
    if first >> 16 == 0x3863 and second == 0x4E800020:          # addi r3, r3, imm ; blr
        offset = first & 0xFFFF
        return offset - 0x10000 if offset & 0x8000 else offset
    return None


def life():
    actor, offset = player_actor(), life_offset()
    return memory.read_s32(actor + offset) if actor and offset is not None else None


def set_life(quarters):
    quarters = max(0, min(160, int(quarters)))
    actor, offset = player_actor(), life_offset()
    if actor and offset is not None:
        memory.write_s32(actor + offset, quarters)
        return f"Hearts set to {quarters / 4:g}"
    info = game.pointer(game.PLAYER_INFO)
    if info is None or not hasattr(memory, "call"):
        raise RuntimeError("Link is not loaded")
    memory.call(SET_LIFE[0], (info, quarters))
    return f"Hearts set to {quarters / 4:g} (through the game)"


# Stamina (the per-frame update FUN_02D90A74): the current value is PlayerInfo +0x68 (float, 1000 = one wheel), read
# with 0x02D49DC0 and written back with 0x02D49D70 (which also sets a game data flag); the maximum it is clamped to is
# the player actor's +0x1324 (PlayerInfo get / setStamina 0x02D49E9C / 0x02D49E88). PlayerInfo +0x6C is set the same
# way (0x02D49DFC): most likely the extra (yellow) stamina, not confirmed. PlayerInfo +0x74 caches the int vtable
# +0xA0C returns (+0x1A24, set through 0x02D381D8 via +0xCF4), kept and restored with life: most likely the extra
# (yellow) hearts, not confirmed.
STAMINA_NOW, STAMINA_EXTRA, STAMINA_MAX, EXTRA_HEARTS, MATRIX = 0x68, 0x6C, 0x1324, 0x1A24, 0x1F8


def _info():
    return game.pointer(game.PLAYER_INFO)


def stamina():
    info = _info()
    return round(memory.read_f32(info + STAMINA_NOW), 1) if info and player_actor() else None


def set_stamina(value):
    info = _info()
    if not info or not player_actor():
        raise RuntimeError("Link is not loaded")
    memory.write_f32(info + STAMINA_NOW, max(0.0, min(3000.0, float(value))))
    return None


def stamina_max():
    actor = player_actor()
    return round(memory.read_f32(actor + STAMINA_MAX), 1) if actor else None


def set_stamina_max(value):
    actor = player_actor()
    if not actor:
        raise RuntimeError("Link is not loaded")
    memory.write_f32(actor + STAMINA_MAX, max(0.0, min(3000.0, float(value))))
    return f"Stamina maximum {value:g}"


def stamina_extra():
    info = _info()
    return round(memory.read_f32(info + STAMINA_EXTRA), 1) if info and player_actor() else None


def extra_hearts():
    actor = player_actor()
    return memory.read_s32(actor + EXTRA_HEARTS) if actor else None


def yaw_degrees():
    actor = player_actor()
    if not actor:
        return None
    m = game.floats(actor + MATRIX, 12)
    return round(math.degrees(math.atan2(m[2], m[0])), 1)


def flags_word(offset):
    actor = player_actor()
    return memory.read_u32(actor + offset) if actor else None
