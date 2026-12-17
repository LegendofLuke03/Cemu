"""Curse Link: Link carries the Rotation Bug (Boomerang Curse, docs/BotW/Glitches/RotationBug.md) and passes it on by touch.

Run 6 found where the curse is kept: Havok's solver memory for a pair of touching bodies (the contact atom of the
pair's contact manager) holds the not-a-number FFC00000 in the pair's friction data and in the impulse and solver
data of its contact points. Every step the solver then hands both bodies a not-a-number speed, the engine's speed
check (FUN_040CCB88) resets it to 1 m/s east and 1 rad/s, and the cursed body's other pairs break in the same step:
that is how it spreads. It stays until the pair is gone (warping away clears it; lifting with Magnesis does not).

LinkCarrier: while on, each movable body Link touches (a pair with contact points) gets that state written once into
all of its own pairs (with the ground too), the way the curse sits in a cursed chest's ground pairs (runs 6, 7, 9),
and into its pair with Link. From then on it is left to the game: if the curse holds, it shakes and spreads it.

Cursing only Link's own pairs does nothing (decode/curse_link_4.txt: his pairs with a ragdoll's bones held the curse
in their friction data, but every step rewrote the point values and nothing broke): his character body's contacts
are not solved as the curse needs.

Tried and dropped (2026-12-12, decode/curse_link_1..3.txt): Link's character body (Havok "GameROMPlayer", motion 7,
the only body of his found) touches fixed ground. Cursing those pairs left their friction data broken for good but
did nothing to him: the solver rewrites the point values every step. Forcing his speed over the limit with a patch
hook on the speed check (r4 = body + 0x1B0; Havok's integration FUN_040CA114 calls it once per awake body that is
not fixed) did reset him every step, but that only makes him drift east as the elevator did; not what was wanted.

Layout (USA v208, from the probe's runs 4 - 6): hkpRigidBody +0x60 collisionEntries (pointer, count) of
{agent entry, partner collidable}; agent entry +0x8 the contact manager (vtable 0x1040A1A8); manager +0x3C the
contact atom, +0x40 its size; atom +0x4 points in use, +0x6 slots, +0xA property stride, +0x20 friction data (4
floats), +0x30 the slots (32 bytes each), then one property block per slot (+0 impulse, +4 solver data).
"""
import struct

from cemu import memory

CONTACTS, MAX_CONTACTS = 0x60, 32
CONTACT_MGR_VTABLE, MGR_ATOM, MGR_ATOM_SIZE = 0x1040A1A8, 0x3C, 0x40
ATOM_HEAD, FRICTION = 0x30, 0x20
CURSE = 0xFFC00000                 # the not-a-number the game's own broken values have (run 5)
MOTION, FIXED = 0xE8, 5


def _u32(address):
    return memory.read_u32(address) if address and memory.is_valid_address(address, 4) else 0


def pairs(entity):
    """[(partner hkpRigidBody, atom, atom size), ...]: the contact atoms of a body's pairs."""
    array, count = _u32(entity + CONTACTS), _u32(entity + CONTACTS + 4)
    if not (0 < count <= MAX_CONTACTS) or not memory.is_valid_address(array, 8 * count):
        return []
    found = []
    for index in range(count):
        agent, partner = struct.unpack(">2I", memory.read_bytes(array + 8 * index, 8))
        manager = _u32(agent + 8) if agent else 0
        if not manager or _u32(manager) != CONTACT_MGR_VTABLE:
            continue
        atom, size = _u32(manager + MGR_ATOM), _u32(manager + MGR_ATOM_SIZE)
        if atom and ATOM_HEAD <= size <= 0x1000 and memory.is_valid_address(atom, size):
            found.append((partner - 0x10 if partner else 0, atom, size))
    return found


def motion(entity):
    return memory.read_bytes(entity + MOTION, 1)[0] if entity and memory.is_valid_address(entity, 0x100) else -1


def name(entity):
    pointer = _u32(entity + 0x78) & ~1
    if not pointer or not memory.is_valid_address(pointer, 32):
        return "-"
    return memory.read_bytes(pointer, 32).split(b"\0", 1)[0].decode("ascii", "replace") or "-"


def curse(entity, moving_only=False):
    """Write the curse into the pairs of `entity`: friction data, and each contact point's impulse and solver data.
    moving_only: skip pairs with fixed bodies (ground, walls). Returns the partners written to."""
    cursed = []
    for partner, atom, size in pairs(entity):
        if moving_only and motion(partner) in (FIXED, -1):
            continue
        count, slots = struct.unpack(">2H", memory.read_bytes(atom + 4, 4))
        stride = memory.read_bytes(atom + 0xA, 1)[0]
        ends = ATOM_HEAD + 32 * slots
        if not stride or ends + stride * count > size:
            continue
        for at in range(FRICTION, FRICTION + 16, 4):
            memory.write_u32(atom + at, CURSE)
        for point in range(count):
            memory.write_u32(atom + ends + stride * point, CURSE)          # impulse
            memory.write_u32(atom + ends + stride * point + 4, CURSE)      # solver data
        cursed.append(partner)
    return cursed


class LinkCarrier:
    """Curse Link as a switch: while on, every frame, the curse goes into each pair of Link's body with a body that
    can move (update()). Link himself is left alone; what he touches is cursed and spreads it on."""

    def __init__(self, body):
        self.body, self.active, self.touched = body, False, {}

    def on(self):
        entity = self.body.main_body()
        if entity is None:
            raise RuntimeError("Link's physics body was not found")
        self.active = True
        return entity

    def update(self):
        """Every frame while on: curse each movable body newly touched (once). Returns those cursed this frame."""
        if not self.active:
            return []
        entity = self.body.main_body()
        if entity is None:
            return []
        new = []
        for partner, atom, _size in pairs(entity):
            if partner in self.touched or motion(partner) in (FIXED, -1):
                continue
            if not struct.unpack(">H", memory.read_bytes(atom + 4, 2))[0]:
                continue                                           # near, not touching yet
            self.touched[partner] = name(partner)
            curse(partner)                                     # its own pairs: ground, others, and Link
            new.append(partner)
        return new

    def off(self):
        self.active, self.touched = False, {}

