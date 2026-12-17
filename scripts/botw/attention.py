"""Link's attention point (USA v208): the place the game measures from for the lock-on and the button prompts.

It is a point, not a body. Every actor has one at +0x28C. Link's own routine for it (FUN_02D4EFE4, in his vtable) only copies
his camera point (player +0x1268, worked out by FUN_02D4E254): so the two are always the same, and in a ragdoll it trails
RollingBody with the eased offset +0x1B34 (docs/BotW/Glitches/RagdollLock.md). Normally it is 1.5 m above his position, not to the side.

The attention manager (*0x1046CE48, 0x810 bytes) weighs targets by the distance between that point and theirs (FUN_03170428):
  +0x434 + 0x2C * kind  a list {count, room, array of target pointers}; a target's first word is its actor.
                        kind 0 = Action (talk, pick up, open ...), 1 = Lock
  +0x80C                0 = not locked on; else the first of the Lock list is the target (FUN_031724B4)"""
import math

from cemu import memory
from . import game
from .actors import read_name, valid
from .lockedstate import DELETED, u32

POINT, CAMERA_POINT, EASED = 0x28C, 0x1268, 0x1B34
MANAGER, LISTS, LIST_SIZE, LOCKED_ON = 0x1046CE48, 0x434, 0x2C, 0x80C
ACTION, LOCK = 0, 1
MOST = 5                                 # targets shown of each kind
AWAY = 1.0                               # metres to the side of Link worth pointing out
POINT_COLOR, AWAY_COLOR, LOCK_COLOR, CAN_LOCK_COLOR, ACTION_COLOR, DIM_COLOR = (
    0xFFFF80AB, 0xFFFF5252, 0xFFFF9800, 0xFFFFD54F, 0xFF69F0AE, 0xFF9E9E9E)
ATTENTION_PARTS = (("line", "Line to Link", POINT_COLOR,
                    "From Link's position to his attention point, with the distance once it is off to his side"),
                   ("lock", "Lock-on targets", CAN_LOCK_COLOR,
                    "What ZL can lock on to, at each target's own attention point. Orange with a line: locked on now"),
                   ("action", "Button prompt targets", ACTION_COLOR,
                    "What a button prompt can be for (talk, pick up, open ...), at each target's own attention point"))


def vector(address, limit=1e6):
    values = game.floats(address, 3) if valid(address, 12) else None
    return tuple(values) if values and all(math.isfinite(v) and abs(v) < limit for v in values) else None


def targets(manager, kind):
    """[(name, attention point)] of one of the manager's lists, in its order."""
    at, found = manager + LISTS + LIST_SIZE * kind, []
    array = u32(at + 8)
    for index in range(min(u32(at), MOST) if array else 0):
        actor = u32(u32(array + 4 * index))
        if valid(actor, 0x300) and memory.read_u8(actor + 0x54) != DELETED:
            point = vector(actor + POINT)
            if point:
                found.append((read_name(actor) or "?", point))
    return found


class AttentionPoint:
    def __init__(self):
        self.now = None

    def update(self):
        """{position, point, side (metres), locked, lock, action}, or None while Link is not there."""
        self.now = None
        info = game.pointer(game.PLAYER_INFO)
        link = u32(info + 0x30) if info else 0
        if not valid(link, 0x2000):
            return None
        place = [game.floats(link + offset, 1)[0] for offset in (0x204, 0x214, 0x224)]
        if not all(math.isfinite(v) and abs(v) < 1e6 for v in place):
            return None
        point, manager = vector(link + POINT), u32(MANAGER)
        manager = manager if valid(manager, 0x810) else 0
        locked = bool(manager and memory.read_u8(manager + LOCKED_ON))
        self.now = dict(position=tuple(place), point=point,
                        side=math.hypot(point[0] - place[0], point[2] - place[2]) if point else None, locked=locked,
                        lock=targets(manager, LOCK) if manager else [], action=targets(manager, ACTION) if manager else [])
        return self.now

    def rows(self):
        """[(name, value, colour)] for the Player page's live column."""
        now = self.now
        if now is None or now["point"] is None:
            return [("Attention Point", "n/a" if now is None else "not a usable number", DIM_COLOR)]
        point, place, away = now["point"], now["position"], now["side"] > AWAY
        names = lambda found: ", ".join(name for name, _point in found) or "none"              # noqa: E731
        return [("Attention Point", "  ".join(f"{v:.2f}" for v in point), POINT_COLOR),
                ("  From Link", f"{now['side']:.2f} m to the side, {point[1] - place[1]:+.2f} m up",
                 AWAY_COLOR if away else DIM_COLOR),
                ("  Locked on to" if now["locked"] else "  Can lock on to",
                 names(now["lock"][:1] if now["locked"] else now["lock"]), LOCK_COLOR if now["locked"] else CAN_LOCK_COLOR),
                ("  Button prompts", names(now["action"]), ACTION_COLOR)]

    def lines(self, out, colors, labels=None, parts=None):
        """World view: the point as a lozenge with a cross through it, and the targets the game weighs against it."""
        from .worldview import _add, ring_lines
        now, parts = self.now, parts or {}
        if now is None or now["point"] is None:
            return
        point, away = now["point"], now["side"] > AWAY

        def lozenge(at, size, color):
            colors.extend([color] * sum(ring_lines(at, size, out, (axis,), 4) for axis in (0, 1, 2)))

        color = AWAY_COLOR if away else POINT_COLOR
        lozenge(point, 0.16, color)
        for axis in ((0.3, 0.0, 0.0), (0.0, 0.3, 0.0), (0.0, 0.0, 0.3)):
            out.extend((*_add(point, axis, -1.0), *_add(point, axis)))
            colors.append(color)
        if parts.get("line", True):
            out.extend((*now["position"], *point))
            colors.append(color)
        if labels is not None:
            labels.append((_add(point, (0.0, 0.4, 0.0)), color, "attention point"
                           + (f", {now['side']:.1f} m to Link's side" if away else "")))
        for kind, hue, text in (("lock", CAN_LOCK_COLOR, "can lock on"), ("action", ACTION_COLOR, "button prompt")):
            if not parts.get(kind, True):
                continue
            for index, (name, at) in enumerate(now[kind]):
                held = kind == "lock" and now["locked"] and index == 0
                tint = LOCK_COLOR if held else hue
                lozenge(at, 0.28 if held else 0.14 if kind == "lock" else 0.2, tint)
                if held:
                    out.extend((*point, *at))
                    colors.append(tint)
                if labels is not None:
                    up = 0.35 if kind == "lock" else 0.6                # one actor can be both
                    labels.append((_add(at, (0.0, up, 0.0)), tint,
                                   f"{name}: " + (f"LOCKED ON, {math.dist(point, at):.1f} m" if held else text)))
