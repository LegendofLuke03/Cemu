"""How fast Link is in each state, and what is limiting him (USA v208). The write-up: docs/BotW/Systems/SpeedCap.md.

Which of his physics bodies leads is the physics controller's job for the frame (ctrl = player +0x1328, FUN_0335C590, in
this order): climbing (ctrl +0x68, +0x34 bit 1), shield surfing (ctrl +0x6C, +0x5C bit 0), sand seal (ctrl +0x70, u16
+0x44 bit 0), ragdoll (ctrl +0xB0 0x2000), else normal.

Limits:
  Havok's      each body's max linear / angular velocity, one hkUFloat8 byte each at Havok body +0x19A / +0x19B. The
               game changes the surf and seal ones while playing, so they are read every frame.
  falling      the character controller's own: at most cc +0xD4 (m/s) along cc +0x4C (down), not in state 3 (FUN_0344CECC).
  ragdoll 3 m  the ragdoll ends when RollingBody (ctrl +0x10) is more than 3.0 m from the soul + 0.5 m (FUN_0335B9F0). The
               soul is sent to RollingBody - 0.35 m, one frame late, so this is a speed limit: 3 m a frame. Measured falling: 86 m/s.
  ragdoll spin it ends, and every speed is set to 0, when the slowest-turning bone passes 80 rad/s, or one picked bone 120
               (FUN_03359ABC; the 120 looks meant for the slowest bone's speed in m/s, but the code keeps its spin)."""
import math
import struct

from cemu import memory
from . import body as link_body
from . import game, lockedstate
from .actors import valid
from .lockedstate import u16, u32
from .surfimpulse import BONE_COUNT, BONE_SIZE, BONES, ENTITY, ROLLING

CONTROLLER, TIMER = 0x1328, 0x1047C3D8                  # TIMER -> +0x44: seconds in this step
CLIMB, SURF, SEAL, FLAGS = 0x68, 0x6C, 0x70, 0xB0
RAGDOLL, OVER, BROKEN = 0x2000, 0x80, 0x400000          # ctrl +0xB0
END = dict(slow=0xD8, slow_limit=0x174, water=0xDC, water_limit=0x178)     # ctrl: seconds so far / needed
CC_DOWN, CC_FALL, CC_STATE, FLYING = 0x4C, 0xD4, 0x14, 3
MAX_LINEAR, MAX_ANGULAR, LINEAR, ANGULAR, PLACE = 0x19A, 0x19B, 0x1B0, 0x1C0, 0x120
TEAR, CHECK_UP, PULL_DOWN = 3.0, 0.5, 0.35              # the 3 m rule, in metres
SPIN_ALL, SPIN_ONE = 80.0, 120.0                        # rad/s
INSIDE = 0x21C                                          # Havok block -> the hkpRigidBody in it
AT = 0.995                                              # this much of a limit counts as reaching it


def decode(code):
    """m/s or rad/s of an hkUFloat8 byte, through the game's own table."""
    at = link_body.UFLOAT8_TABLE + 2 * code
    entry = memory.read_u16(at) if memory.is_valid_address(at, 2) else 0
    return struct.unpack(">f", struct.pack(">I", entry * 0x1000 + 0x3B800000))[0] if entry else 0.0


def size(vector):
    return math.sqrt(sum(v * v for v in vector))


def f32(address):
    return struct.unpack(">f", memory.read_bytes(address, 4))[0] if valid(address) else 0.0


def motion(entity):
    """{place, velocity, speed, spin, cap, spin_cap, in_world} of a Havok body, or None."""
    if not valid(entity, 0x1CC) or memory.read_u32(entity) != link_body.HK_ENTITY_VTABLE:
        return None
    read = lambda offset: struct.unpack(">3f", memory.read_bytes(entity + offset, 12))        # noqa: E731
    place, velocity, turn = read(PLACE), read(LINEAR), read(ANGULAR)
    if not all(math.isfinite(v) and abs(v) < 1e6 for v in (*place, *velocity, *turn)):
        return None
    return dict(place=place, velocity=velocity, speed=size(velocity), spin=size(turn),
                cap=decode(memory.read_u8(entity + MAX_LINEAR)), spin_cap=decode(memory.read_u8(entity + MAX_ANGULAR)),
                in_world=bool(u32(entity + 8)))


def wrapped(rigid):
    """The same from the game's RigidBody around it: its entity pointer, or the body inside its Havok block."""
    return (motion(u32(rigid + ENTITY)) or motion(u32(rigid + 4) + INSIDE)) if rigid else None


def job(ctrl):
    """What the physics controller does with him this frame."""
    if not ctrl:
        return "?"
    climb, surf, seal = (u32(ctrl + offset) for offset in (CLIMB, SURF, SEAL))
    if climb and u32(climb + 0x34) & 2:
        return "climbing"
    if surf and u32(surf + 0x5C) & 1:
        return "surfing"
    if seal and u16(seal + 0x44) & 1:
        return "sand seal"
    return "ragdoll" if u32(ctrl + FLAGS) & RAGDOLL else "normal"


class SpeedCap:
    """read() once a frame. `bodies`: {name: motion()} of the bodies that matter in this state, the soul always."""

    def __init__(self):
        self.body = link_body.Body()

    def read(self):
        info = game.pointer(game.PLAYER_INFO)
        link = u32(info + 0x30) if info else 0
        if not valid(link, 0x2000):
            return None
        ctrl, cc = u32(link + CONTROLLER), u32(u32(link + link_body.ACTOR_PHYSICS) + link_body.MAIN_BODY)
        soul = motion(self.body.main_body() or 0)
        if soul is None:
            return None
        path, doing = lockedstate.ai_path(link), job(ctrl)
        step = f32(u32(TIMER) + 0x44)
        step = step if 0.001 < step < 0.2 else 1.0 / 30.0
        state = u32(u32(cc + CC_STATE) + 0x10) if cc else None
        now = dict(link=link, action=path[-1][0] if path else "?", job=doing, state=state, step=step, bodies={"soul": soul},
                   fall=None, gap=None, bones=None, flags=u32(ctrl + FLAGS) if ctrl else 0,
                   end={name: f32(ctrl + offset) for name, offset in END.items()} if ctrl else {})
        if cc and state != FLYING:
            down, most = struct.unpack(">3f", memory.read_bytes(cc + CC_DOWN, 12)), f32(cc + CC_FALL)
            if 0.5 < size(down) < 1.5 and 0.0 < most < 1e4:
                now["fall"] = sum(v * d for v, d in zip(soul["velocity"], down)), most
        if doing == "ragdoll":
            rolling, first = wrapped(u32(ctrl + ROLLING)), u32(ctrl + BONES)
            if rolling:
                now["bodies"]["RollingBody"] = rolling
                x, y, z = soul["place"]
                now["gap"] = math.dist(rolling["place"], (x, y + CHECK_UP, z))
            found = [bone for bone in (wrapped(first + BONE_SIZE * i) for i in range(BONE_COUNT if first else 0)) if bone]
            if found:
                now["bodies"]["fastest bone"] = max(found, key=lambda bone: bone["speed"])
                now["bones"] = min(bone["spin"] for bone in found), max(bone["spin"] for bone in found)
        elif doing == "surfing":
            for name, offset in (("SurfingBody", 4), ("SurfingCharacter", 8)):
                now["bodies"][name] = wrapped(u32(u32(ctrl + SURF) + offset))
        elif doing == "sand seal":
            now["bodies"]["sand seal board"] = wrapped(u32(u32(ctrl + SEAL) + 8))
        now["bodies"] = {name: found for name, found in now["bodies"].items() if found}
        return now


def capped(now):
    """{limit: text} of every limit he is at right now."""
    found = {}
    for name, part in now["bodies"].items():
        if part["cap"] and part["speed"] >= AT * part["cap"]:
            found[f"{name} speed"] = f"{part['speed']:.1f} of {part['cap']:.1f} m/s"
        if part["spin_cap"] and part["spin"] >= AT * part["spin_cap"]:
            found[f"{name} spin"] = f"{part['spin']:.1f} of {part['spin_cap']:.1f} rad/s"
    if now["fall"] and now["fall"][0] >= AT * now["fall"][1]:
        found["falling speed"] = f"{now['fall'][0]:.1f} of {now['fall'][1]:.1f} m/s"
    return found


def snap_speed(velocity, step):
    """The speed at which a ragdoll moving the way `velocity` points is cancelled by the 3 m rule. The soul is sent to
    RollingBody - 0.35 m and the test starts 0.5 m above it: |v * step - 0.15 m up| = 3 m."""
    above, total = CHECK_UP - PULL_DOWN, size(velocity)
    up = velocity[1] / total if total else 0.0
    return (above * up + math.sqrt((above * up) ** 2 - above ** 2 + TEAR ** 2)) / step


def split(velocity):
    """(sideways, up) m/s."""
    return math.hypot(velocity[0], velocity[2]), velocity[1]


def ragdoll_end(before, after):
    """Why the ragdoll of `before` (its last frame) is over in `after`, as far as memory shows."""
    if before is None:
        return "?"
    flags = before["flags"] | (after["flags"] if after else 0)
    if flags & BROKEN:
        slowest, fastest = before["bones"] or (0.0, 0.0)
        return f"SPUN TOO FAST: slowest bone {slowest:.0f}, fastest {fastest:.0f} rad/s. Every speed is set to 0"
    if before["gap"] is not None and before["gap"] > TEAR:
        speed = before["bodies"]["RollingBody"]["speed"]
        fast = speed >= 0.9 * snap_speed(before["bodies"]["RollingBody"]["velocity"], before["step"])
        return (f"3 M RULE: {before['gap']:.2f} m from the soul at {speed:.1f} m/s"
                + ("" if fast else ". Not from speed alone: the soul was somewhere else"))
    end = before["end"]
    margin = 2 * before["step"]
    if 0 < end.get("slow_limit", 0) <= end.get("slow", 0) + margin:
        return f"normal: slow for {end['slow']:.1f} s"
    if 0 < end.get("water_limit", 0) <= end.get("water", 0) + margin:
        return f"normal: in water for {end['water']:.1f} s"
    action = after["action"] if after else "?"
    if "Glide" in action:
        return "he opened the paraglider"
    if action == before["action"]:
        return "switched off while the action goes on, reason unknown"
    return f"other: a wall between him and the soul, or {action} took over"
