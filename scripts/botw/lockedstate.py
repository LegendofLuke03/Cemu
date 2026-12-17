"""Locked State (USA v208): Link stuck on a mount, because the "get off" step was skipped. docs/BotW/Glitches/LockedState.md.

Mounting (the AI PlayerRideHorse, enter FUN_02D225F4) takes Link's physics body out of the world (FUN_0344A078 ->
FUN_03485F68) and the ride link (player +0x1F74) ties him to the mount. Getting off undoes both in the same AI's leave,
FUN_02D29AFC: FUN_0330556C unties the ride link, FUN_0344A064 puts the body back. But leave skips both while an event
is active (EventMgr +0x175B0 != 0, FUN_02DDF554) and Link is alive: it takes for granted that the event is the reason he
leaves, and that he will be riding again afterwards. A freeze (PlayerIce), shock (PlayerElectric) or knock-down
(PlayerLargeDamage) in those frames also makes him leave, and those only untie him when he is dead. So he is off the
mount for the AI, still tied to it, and has no body in the physics world: his character controller never steps.

Seen in game (locked_state_probe, sign + ice jelly on the Master Cycle): event and freeze on the same frame, the event
gone on the next. While tied, his position (actor +0x1F8) stays on the mount, also while he shield surfs away from it,
and the mount still answers his controller: MotorcycleRiddenByPlayer's calc (0x02084F30) reads the rider's stick and
buttons itself (player +0x1298), whatever state Link is in. The camera fades Link out by how far in front of it that
position is (FUN_02C06E80 -> FUN_02C06680), not by where his model is: opacity = +0x334 x +0x338 x +0x33C.

If the mount goes away, the ride link's own update (FUN_03305818) clears the riding bit but does not put the body back.

Read here: ride link {player, constraint, link to the mount {unit, id, ..}, .., u16 +0x18 bit 0 riding}; the controller
[player +0x3A0] +0x50 (FUN_037966A8): +0x4 its rigid body, whose +0x50 bit 3 = in the world (FUN_03485C18) and +0x54
bit 0 / 1 = waiting to be added / removed; +0xE8 bit 16 = the body at +0x230 is used instead. The AI tree: player +0x390
the root AI; an AI's +0x10 u16 current child, +0x18 count, +0x1C children; +0x8 s16 index in the AI program ([player
+0x39C] +0x74: AIs {count, array} +0x24C, actions +0x254, 0x68 each: +0x24 class name, +0x28 name)."""
import math
import struct

from cemu import memory
from . import eventpanel, game
from .actors import read_name, valid

RIDE_LINK, RIDE_FLAGS, RIDING = 0x1F74, 0x18, 0x1
PHYSICS, MAIN_BODY = 0x3A0, 0x50               # player -> physics -> character controller
BODY, ALT_BODY, FLAGS, ALT = 0x4, 0x230, 0xE8, 0x10000
BODY_FLAGS, IN_WORLD, BODY_REQUESTS, ADDING = 0x50, 0x8, 0x54, 0x1
ROOT_AI, AI_PARAMS, AI_PROGRAM, AI_DEFS, ACTION_DEFS, DEF_SIZE = 0x390, 0x39C, 0x74, 0x24C, 0x254, 0x68
CLASS_NAME, STATE_NAME = 0x24, 0x28
CURRENT_CHILD, AI_CURRENT_CHILD = 0xD4, 0x037B8DB4     # vtable slot; its function in every AI (actions have others)
CHEMICAL, FROZEN, SHOCKED = 0x1E7C, 0x8, 0x10  # player u16: the bits PlayerNormal turns into PlayerIce / PlayerElectric
OPACITY = 0x334                                # three factors (FUN_037B1394)
SURFING, APART = "PlayerShieldRide", 2.0       # state names starting so; metres between board and Link's position
DELETED = 3                                    # process +0x54: being deleted

NORMAL, SAFE, ARMED, TIED, LOOSE, LOADING = "normal", "riding", "armed", "tied", "loose", "n/a"
LOCKED = (TIED, LOOSE)
WAITS = ("PlayerEventStartWait", "PlayerHellStartWait")      # PlayerNormal sends him back to riding after these
SETTLE = 3                                     # frames the signs must hold (the body is added back a step later)
OK_COLOR, ARMED_COLOR, LOCKED_COLOR, TIE_COLOR, DIM_COLOR = 0xFF5CE65C, 0xFFFFD54F, 0xFFFF5252, 0xFF4FC3F7, 0xFF9E9E9E


def u32(address):
    return memory.read_u32(address) if valid(address) else 0


def u16(address):
    return memory.read_u16(address) if valid(address & ~3) else 0


def text_at(address):
    """A C string from a pointer, or ""."""
    if not address or not memory.is_valid_address(address, 4):
        return ""
    size = 64 if memory.is_valid_address(address, 64) else 4
    return memory.read_bytes(address, size).split(b"\0", 1)[0].decode("utf-8", "replace")


def ai_path(link):
    """[(class, state name)] of Link's AI tree from the root down to the action running now."""
    found, node = [], u32(link + ROOT_AI)
    program = u32(u32(link + AI_PARAMS) + AI_PROGRAM)
    for depth in range(10):
        if not valid(node, 0x20):
            break
        vtable = u32(node + 0xC)
        is_ai = depth == 0 or u32(vtable + CURRENT_CHILD) == AI_CURRENT_CHILD
        index = struct.unpack(">h", memory.read_bytes(node + 8, 2))[0]
        table = program + (AI_DEFS if is_ai else ACTION_DEFS)
        if program and 0 <= index < min(u32(table), 4096):
            row = u32(table + 4) + index * DEF_SIZE
            found.append((text_at(u32(row + CLASS_NAME)), text_at(u32(row + STATE_NAME))))
        if not is_ai:
            break
        child = u16(node + 0x10)
        if child >= min(u32(node + 0x18), 4096):
            break
        node = u32(u32(node + 0x1C) + 4 * child)
    return found


def body_state(controller):
    """(in the world, waiting to be added) of the rigid body Link's character controller uses."""
    alternative = bool(u32(controller + FLAGS) & ALT)
    body = u32(controller + (ALT_BODY if alternative else BODY))
    if not valid(body + BODY_FLAGS, 8):
        return None, False
    return bool(u32(body + BODY_FLAGS) & IN_WORLD), bool(u32(body + BODY_REQUESTS) & ADDING)


def mount_of(link):
    """(address, name) of the actor the ride link points to, or (0, "")."""
    unit, identity = u32(link + RIDE_LINK + 8), u32(link + RIDE_LINK + 0xC)
    if not unit or identity == 0xFFFFFFFF or not valid(unit + 0x3C, 8) or u32(unit + 0x3C) != identity:
        return 0, ""
    actor = u32(unit + 0x40)
    if not valid(actor, 0x228) or memory.read_u8(actor + 0x54) == DELETED:
        return 0, ""
    return actor, read_name(actor)


def position_of(actor):
    m = struct.unpack(">12f", memory.read_bytes(actor + 0x1F8, 48))
    position = (m[3], m[7], m[11])
    return position if all(math.isfinite(v) for v in position) else None


def opacity_of(link):
    factors = struct.unpack(">3f", memory.read_bytes(link + OPACITY, 12))
    value = factors[0] * factors[1] * factors[2]
    return value if math.isfinite(value) else None


def camera_depth(position):
    """Metres `position` is in front of the camera; negative behind it. None without a camera."""
    from . import calls
    view = calls.camera()
    if view is None or position is None:
        return None
    forward = tuple(b - a for a, b in zip(*view))
    length = math.sqrt(sum(v * v for v in forward))
    if not length > 1e-6:
        return None
    return sum((p - e) * f for p, e, f in zip(position, view[0], forward)) / length


def board_position(classes):
    """Where the shield-surf board is while Link surfs, or None."""
    if not classes or not classes[-1].startswith(SURFING):
        return None
    from .body import Body
    board = Body().board()
    return tuple(board["position"]) if board else None


def event_text(event):
    if event is None:
        return ""
    flow = event["flows"][-1] if event["flows"] else None
    name = f"{flow[0]}<{flow[1]}>" if flow else event["file"] or "?"
    return f"{name} {flow[3]}".strip() if flow else name


def read():
    """What decides the glitch, read now; None while Link is not loaded."""
    from . import player
    info = game.pointer(game.PLAYER_INFO)
    link = u32(info + 0x30) if info else 0
    controller = u32(u32(link + PHYSICS) + MAIN_BODY) if valid(link, 0x2000) else 0
    if not controller or not valid(controller + 0xE4, 0x18):
        return None
    in_world, adding = body_state(controller)
    path = ai_path(link)
    mount, mount_name = mount_of(link)
    chemical, event = u16(link + CHEMICAL), eventpanel.running()
    position, classes = position_of(link), tuple(row[0] for row in path)
    return dict(link=link, controller=controller, position=position, opacity=opacity_of(link),
                depth=camera_depth(position), board=board_position(classes), in_world=in_world, adding=adding,
                ride_flags=u16(link + RIDE_LINK + RIDE_FLAGS), riding=bool(u16(link + RIDE_LINK + RIDE_FLAGS) & RIDING),
                mount=mount, mount_name=mount_name, mount_position=position_of(mount) if mount else None,
                path=path, classes=classes, event=event, event_text=event_text(event),
                frozen=bool(chemical & FROZEN), shocked=bool(chemical & SHOCKED), life=player.life(),
                step=(u16(controller + 0xE4), u32(controller + 0xE8), memory.read_u8(controller + 0xFC)))


class LockedState:
    """Follows Link once a frame (update) and tells when he is locked, since when, and what did it."""

    def __init__(self):
        self.now, self.state, self.frame, self.held = None, LOADING, None, 0
        self.locked_at = self.cause = self.release = None      # frame and place of the last lock; what did it / undid it
        self.ticks, self.before, self.handed = 0, None, False

    def update(self, frame=None):
        """The state now: NORMAL, SAFE (riding), ARMED (riding with an event active), TIED (locked, the mount is still
        there), LOOSE (locked, the mount is gone). `frame`: the same number again reads nothing."""
        if frame is not None and frame == self.frame:
            return self.state
        self.frame, self.ticks = frame, self.ticks + 1
        now = read()
        if now is None or (self.now is not None and now["link"] != self.now["link"]):
            if self.state in LOCKED:
                self.release = "Link was loaded again"
            self.locked_at = self.cause = self.before = self.now = None
            self.state, self.held, self.handed = NORMAL, 0, False
        if now is None:
            self.now, self.state, self.before = None, LOADING, None
            return self.state
        mounted = "PlayerRideHorse" in now["classes"]
        if not mounted and self.before is not None and self.before["mounted"] and now["riding"] \
                and "PlayerNormal" in now["classes"]:
            self.cause = dict(by=now["classes"][now["classes"].index("PlayerNormal"):][:2][-1],
                              event=now["event_text"] or self.before["event_text"], frame=self.ticks)
        was, self.state = self.state, self.judge(now, mounted)
        if self.state in LOCKED and was not in LOCKED:
            self.locked_at, self.release, self.handed = (self.ticks, now["position"]), None, False
        elif was in LOCKED and self.state not in LOCKED:
            self.release = ("riding again" if mounted else "his body is back in the world") \
                + (", after an event took him over" if self.handed else "")
            self.locked_at = None
        self.handed = self.handed or "PlayerDemoRoot" in now["classes"]
        self.now, self.before = now, dict(mounted=mounted, event_text=now["event_text"])
        return self.state

    def judge(self, now, mounted):
        if mounted:
            self.held = 0
            return ARMED if now["event"] is not None and now["in_world"] is False else SAFE
        out = now["in_world"] is False and not now["adding"]
        if self.state in LOCKED:                                # until the body is back
            stays = out
        else:                                                   # an event's (PlayerDemoRoot) ends with riding again
            on_his_own = "PlayerNormal" in now["classes"] and not any(name in now["classes"] for name in WAITS)
            self.held = self.held + 1 if out and on_his_own and now["riding"] else 0
            stays = self.held >= SETTLE
        if not stays:
            return NORMAL
        return TIED if now["riding"] else LOOSE

    def apart(self):
        """Metres from the surf board to Link's own position (which stays on the mount while tied), or None."""
        now = self.now
        return math.dist(now["board"], now["position"]) if now and now["board"] and now["position"] else None

    def seconds(self):
        return (self.ticks - self.locked_at[0]) / 30.0 if self.locked_at else 0.0

    def summary(self):
        """(text, colour) for one row."""
        now = self.now
        if now is None:
            return "n/a", DIM_COLOR
        mount = now["mount_name"] or "the mount"
        if self.state == SAFE:
            return f"no: riding {mount}", OK_COLOR
        if self.state == ARMED:
            return f"can happen NOW: event active on {mount}", ARMED_COLOR
        if self.state == TIED:
            return f"LOCKED to {mount}, {self.seconds():.0f} s", LOCKED_COLOR
        if self.state == LOOSE:
            return f"LOCKED, mount gone, {self.seconds():.0f} s", LOCKED_COLOR
        return "no", DIM_COLOR

    def rows(self, always=False):
        """[(name, value, colour)] of the Player page's live column: one row, and the links of the chain while they
        matter (riding, locked) or with `always`."""
        text, color = self.summary()
        rows = [("Locked state", text, color)]
        now = self.now
        if now is None or (self.state == NORMAL and not always):
            return rows
        locked = self.state in LOCKED
        odd = LOCKED_COLOR if locked else OK_COLOR
        rows += [("  Ride link", f"tied to {now['mount_name'] or '?'}" if now["riding"] else "not tied",
                  odd if now["riding"] else DIM_COLOR),
                 ("  Physics body", {True: "in the world", False: "OUT of the world", None: "n/a"}[now["in_world"]],
                  DIM_COLOR if now["in_world"] else odd),
                 ("  Link's AI", " > ".join(now["classes"][-2:]) or "n/a", odd),
                 ("  Event active", now["event_text"] or "no", ARMED_COLOR if now["event"] is not None else DIM_COLOR)]
        if locked and now["opacity"] is not None:
            hidden = now["opacity"] < 0.5
            where = "" if now["depth"] is None else f", position {abs(now['depth']):.1f} m " \
                + ("in front of" if now["depth"] >= 0 else "BEHIND") + " the camera"
            rows.append(("  Link's model", f"{now['opacity'] * 100:.0f}% visible{where}",
                         LOCKED_COLOR if hidden else DIM_COLOR))
        apart = self.apart()
        if locked and apart is not None:
            rows.append(("  Surf board", f"{apart:.1f} m from Link's position", LOCKED_COLOR if apart > APART
                         else DIM_COLOR))
        if locked and self.cause is not None:
            rows.append(("  Locked by", f"{self.cause['by']} during {self.cause['event'] or 'an event'}", LOCKED_COLOR))
        return rows

    def lines(self, out, colors, labels=None):
        """World view: Link's state as a ring and a label, the tie to the mount, and the place he was locked."""
        from .worldview import _add, ring_lines
        now = self.now
        if now is None or now["position"] is None or self.state in (NORMAL, LOADING):
            return
        link, locked = now["position"], self.state in LOCKED
        color = {SAFE: OK_COLOR, ARMED: ARMED_COLOR}.get(self.state, LOCKED_COLOR)
        count = ring_lines(link, 0.6, out, (1,), 24)
        count += ring_lines(_add(link, (0.0, 1.8, 0.0)), 0.6, out, (1,), 24)
        for x, z in ((0.6, 0.0), (-0.6, 0.0), (0.0, 0.6), (0.0, -0.6)):     # a cage: the capsule's place
            out.extend((*_add(link, (x, 0.0, z)), *_add(link, (x, 1.8, z))))
            count += 1
        if locked:                                                          # crossed out: no body in the world
            for x in (0.6, -0.6):
                out.extend((*_add(link, (-x, 0.0, 0.0)), *_add(link, (x, 1.8, 0.0))))
                out.extend((*_add(link, (0.0, 0.0, -x)), *_add(link, (0.0, 1.8, x))))
                count += 2
        colors.extend([color] * count)
        mount = now["mount_position"]
        if now["riding"] and mount is not None:
            count = ring_lines(mount, 1.0, out, (1,), 24)
            out.extend((*_add(link, (0.0, 0.9, 0.0)), *_add(mount, (0.0, 0.5, 0.0))))
            colors.extend([LOCKED_COLOR if locked else TIE_COLOR] * (count + 1))
        if locked and self.locked_at is not None and self.locked_at[1] is not None \
                and math.dist(self.locked_at[1], link) > 1.0:
            start = self.locked_at[1]
            count = ring_lines(start, 0.4, out, (1,), 16)
            out.extend((*start, *link))
            colors.extend([DIM_COLOR] * (count + 1))
            if labels is not None:
                labels.append((_add(start, (0.0, 0.5, 0.0)), DIM_COLOR, "locked here"))
        if locked and (self.apart() or 0.0) > APART:                        # he surfs away, his position does not
            board = now["board"]
            count = ring_lines(board, 0.6, out, (1,), 24)
            out.extend((*board, *_add(link, (0.0, 0.9, 0.0))))
            colors.extend([ARMED_COLOR] * (count + 1))
            if labels is not None:
                labels.append((_add(board, (0.0, 1.6, 0.0)), ARMED_COLOR,
                               f"surfing here, {self.apart():.0f} m from his position"))
        if labels is None:
            return
        head = _add(link, (0.0, 2.3, 0.0))
        texts = {SAFE: "riding: body out of the world, tied to the mount",
                 ARMED: "event active: a freeze, shock or knock-down NOW locks Link",
                 TIED: f"LOCKED {self.seconds():.0f} s: no physics body, still tied to {now['mount_name'] or 'the mount'}",
                 LOOSE: f"LOCKED {self.seconds():.0f} s: no physics body; mount anything, then get off"}
        labels.append((head, color, texts[self.state]))
        if locked and self.cause is not None:
            labels.append((_add(head, (0.0, 0.35, 0.0)), DIM_COLOR,
                           f"by {self.cause['by']} during {self.cause['event'] or 'an event'}"))
