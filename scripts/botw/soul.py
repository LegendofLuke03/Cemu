"""Link's "soul" (USA v208): where the game has him, against where his model is drawn.

Three things that normally stay together:
  body      his main physics body (body.Body.main_body: player +0x3A0 -> +0x50 -> ...; hkpRigidBody, translation +0x120,
            world pointer +0x8, 0 = out of the world). The closest match to what players call the soul. Drawn with its
            true shape (charprism) and its own rotation. Havok stops it at 104.375 m/s (docs/BotW/Systems/PlayerSoul.md).
  position  his actor matrix +0x1F8, copied from the body every frame (Actor::updateMtxFromPhysics, FUN_0379DD70).
  model     his skeleton in world space. player +0x330 = gsys::Model: +0x1C unit count, +0x24 unit infos, whose first
            word is the model unit. Unit +0x9C = skeleton {resource "FSKL", u16 flags, .., +0xC local poses (0x40 each),
            +0x10 world matrices (3x4 rows, 0x30 each)} (getBoneWorldMatrix = the unit's vtable +0x74, 0x039968BC). The
            resource: +0x8 u16 bone count, +0x14 self-relative offset to the bones (0x40 each: +0x0 self-relative name
            offset, +0x6 u16 parent, 0xFFFF none). The model's own root matrix (model +0x34) is only a copy of his
            position (FUN_037A6980), so the bones are read instead.

Separation is measured from his pelvis (Skl_Root) to the line from his feet to his head at his position, so ordinary
animations stay near 0. Not yet checked in game: the skeleton layout, and whether the bones keep updating while he is
off screen."""
import math
import struct

from cemu import memory
from . import charprism, game
from .actors import valid
from .body import ACTOR_PHYSICS, MAIN_BODY, Body

MODEL, UNITS, UNIT_SKELETON, WORLD_MATRICES = 0x330, 0x24, 0x9C, 0x10
BONE_SIZE, MAX_BONES, NO_PARENT = 0x40, 400, 0xFFFF
PELVIS, HEIGHT = "Skl_Root", 1.8
APART, SETTLE = 1.0, 2                   # metres / frames in a row that count as separated
BODY_APART = 0.25                        # metres between the body and his position worth showing
SPEED_LIMIT = 104.375                    # m/s: the controller's maxLinearVelocity 100, as Havok's byte 0x75 stores it
RAGDOLL_LIMIT = 90.0                     # m/s: past 3 m a frame (30 fps) a ragdoll is cancelled at once
ARROW_SECONDS, ARROW_FROM = 0.1, 1.0     # the speed arrow: how far it goes in 0.1 s, from 1 m/s up
COLUMNS = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
SOUL_COLOR, MODEL_COLOR, POSITION_COLOR = 0xFFB388FF, 0xFF4DD0E1, 0xFFFFD54F
PARKED_COLOR, APART_COLOR, OK_COLOR, DIM_COLOR = 0xFF7E57C2, 0xFFFF5252, 0xFF5CE65C, 0xFF9E9E9E


def u32(address):
    return memory.read_u32(address) if valid(address) else 0


def relative(address):
    """A bfres offset: counted from its own place, 0 = none."""
    offset = u32(address)
    return (address + offset) & 0xFFFFFFFF if offset else 0


def finite(values, limit=1e6):
    return all(math.isfinite(v) and abs(v) < limit for v in values)


def to_axis(point, feet, up):
    """Metres from `point` to the line from his feet to his head."""
    along = max(0.0, min(HEIGHT, sum((p - f) * u for p, f, u in zip(point, feet, up))))
    return math.dist(point, tuple(f + u * along for f, u in zip(feet, up)))


class Skeleton:
    """Names and parents of the bones of Link's model, read once per skeleton; their places every time."""

    def __init__(self):
        self.resource, self.names, self.parents = 0, [], []

    def find(self, link):
        """(the skeleton, its bone count), or (0, 0)."""
        model = u32(link + MODEL)
        units = u32(model + UNITS) if model and 0 < u32(model + 0x1C) < 256 else 0
        skeleton = u32(u32(u32(units)) + UNIT_SKELETON) if units else 0
        resource = u32(skeleton)
        if not resource or not valid(resource, 0x20) or memory.read_bytes(resource, 4) != b"FSKL":
            return 0, 0
        if resource != self.resource:
            count, bones = memory.read_u16(resource + 8), relative(resource + 0x14)
            if not 0 < count <= MAX_BONES or not bones or not valid(bones & ~3, count * BONE_SIZE):
                return 0, 0
            names, parents = [], []
            for index in range(count):
                name = relative(bones + BONE_SIZE * index)
                size = 64 if name and memory.is_valid_address(name, 64) else 0
                names.append(memory.read_bytes(name, size).split(b"\0", 1)[0].decode("ascii", "replace"))
                parents.append(memory.read_u16(bones + BONE_SIZE * index + 6))
            self.resource, self.names, self.parents = resource, names, parents
        return skeleton, len(self.names)

    def matrices(self, link):
        """The address of the world matrices and their count, or (0, 0)."""
        skeleton, count = self.find(link)
        array = u32(skeleton + WORLD_MATRICES) if skeleton else 0
        return (array, count) if array and valid(array, count * 0x30) else (0, 0)

    def pelvis(self, link):
        array, count = self.matrices(link)
        if not count:
            return None
        index = self.names.index(PELVIS) if PELVIS in self.names else 0
        row = struct.unpack(">12f", memory.read_bytes(array + 0x30 * index, 0x30))
        place = (row[3], row[7], row[11])
        return place if finite(place) else None

    def places(self, link):
        """[(x, y, z) or None] of every bone."""
        array, count = self.matrices(link)
        if not count:
            return []
        rows = struct.unpack(f">{12 * count}f", memory.read_bytes(array, 0x30 * count))
        places = [(rows[i + 3], rows[i + 7], rows[i + 11]) for i in range(0, 12 * count, 12)]
        return [place if finite(place) else None for place in places]


class Soul:
    """update() once a frame: where the body, his position and his model are, how far apart, and the last time they
    separated."""

    def __init__(self):
        self.body, self.skeleton = Body(), Skeleton()
        self.now, self.frame, self.held = None, None, 0
        self.last = None                  # the last separation: {"most", "frames", "state", "on"}

    def update(self, frame=None, state=""):
        """`state`: what Link is doing (his AI state), kept with a separation."""
        if frame is not None and frame == self.frame:
            return self.now
        self.frame = frame
        info = game.pointer(game.PLAYER_INFO)
        link = u32(info + 0x30) if info else 0
        if not valid(link, 0x2000):
            self.now, self.held = None, 0
            return None
        m = struct.unpack(">12f", memory.read_bytes(link + 0x1F8, 48))
        position, up = (m[3], m[7], m[11]), (m[1], m[5], m[9])
        if not finite(position) or not finite(up, 2.0):
            self.now, self.held = None, 0
            return None
        entity = self.body.main_body()
        body = game.floats(entity + 0x120, 3) if entity else None
        body = tuple(body) if body and finite(body) else None
        columns, velocity = COLUMNS, None
        if body:
            raw = struct.unpack(">12f", memory.read_bytes(entity + 0xF0, 48))
            if finite(raw, 1.5) and all(0.9 < math.hypot(*raw[i:i + 3]) < 1.1 for i in (0, 4, 8)):
                columns = (raw[0:3], raw[4:7], raw[8:11])
            velocity = tuple(game.floats(entity + 0x1B0, 3))
            velocity = velocity if finite(velocity, 1e4) else None
        form, size = charprism.in_use(u32(u32(link + ACTOR_PHYSICS) + MAIN_BODY))
        model = self.skeleton.pelvis(link)
        self.now = dict(link=link, position=position, up=up, body=body, model=model,
                        active=bool(u32(entity + 8)) if entity else None, columns=columns, form=form, size=size,
                        velocity=velocity, speed=math.hypot(*velocity) if velocity else None,
                        apart=to_axis(model, body or position, up) if model else None,
                        drift=math.dist(body, position) if body else None)
        if self.now["apart"] is not None and self.now["apart"] > APART:
            self.held += 1
            if self.held == SETTLE:
                self.last = dict(most=0.0, frames=SETTLE - 1, state=state, on=True)
            if self.held >= SETTLE:
                self.last["most"] = max(self.last["most"], self.now["apart"])
                self.last["frames"] += 1
        else:
            self.held = 0
            if self.last is not None:
                self.last["on"] = False
        return self.now

    @property
    def separated(self):
        return self.held >= SETTLE

    def rows(self, always=False):
        """[(name, value, colour)] for the Player page's live column: one row, the rest while separated or `always`."""
        now = self.now
        if now is None or now["apart"] is None:
            return [("Soul", "n/a" if now is None else "model not found", DIM_COLOR)]
        rows = [("Soul", f"{now['apart']:.2f} m from his model" if self.separated else "with his model",
                 APART_COLOR if self.separated else OK_COLOR)]
        speed = now["speed"]
        if speed is not None and (always or self.separated or speed >= RAGDOLL_LIMIT):
            note = (", at the limit" if speed >= SPEED_LIMIT - 0.5 else ", too fast for a ragdoll"
                    if speed >= RAGDOLL_LIMIT else "")
            rows.append(("  Soul speed", f"{speed:.1f} of {SPEED_LIMIT:.1f} m/s{note}",
                         APART_COLOR if note else SOUL_COLOR))
        if not always and not self.separated:
            return rows
        radius, _low, _high, top = now["size"]
        rows.append(("  Soul shape", f"{now['form']}, {2 * radius:.2f} m wide, {top:.2f} m tall", SOUL_COLOR))
        place = lambda p: "  ".join(f"{v:.2f}" for v in p) if p else "n/a"               # noqa: E731
        rows += [("  Soul (physics body)", place(now["body"]), SOUL_COLOR),
                 ("  Body in the world", {True: "yes", False: "NO (parked)", None: "n/a"}[now["active"]],
                  DIM_COLOR if now["active"] else APART_COLOR),
                 ("  Link's position", place(now["position"]) if now["drift"] is None or now["drift"] > BODY_APART
                  else "at the body", POSITION_COLOR),
                 ("  Model (pelvis)", place(now["model"]), MODEL_COLOR)]
        if self.last is not None:
            last = self.last
            rows.append(("  Last separation", f"{last['most']:.2f} m, {last['frames']} frames"
                         + (f", {last['state']}" if last["state"] else ""), DIM_COLOR))
        return rows

    def lines(self, out, colors, labels=None, fill=None):
        """World view: the soul as the eight-sided post it is (dim and crossed out while parked) with an arrow for its
        speed, filled when `fill` = (triangles, colours) is given, the model as a stick figure of its real
        bones, his position where it is not at the body, and lines between what has separated."""
        from .worldview import _add, ring_lines
        now = self.now
        if now is None:
            return
        soul = now["body"] or now["position"]
        parked = now["active"] is False
        color = PARKED_COLOR if parked else SOUL_COLOR
        columns, size, top = now["columns"], now["size"], now["size"][3]
        post = columns[1]                                    # the body's own up, not the actor's
        count = charprism.lines(size, columns, soul, out)
        if fill is not None:
            from .worldview import FILL_ALPHA
            fill[1].extend([(color & 0xFFFFFF) | FILL_ALPHA] * charprism.fill(size, columns, soul, fill[0]))
        if parked:
            for side in (size[0], -size[0]):
                out.extend((*_add(soul, (-side, 0.0, 0.0)), *_add(_add(soul, post, top), (side, 0.0, 0.0))))
                count += 1
        colors.extend([color] * count)
        speed = now["speed"]
        moving = speed is not None and speed >= ARROW_FROM and not parked
        if moving:
            fast = APART_COLOR if speed >= RAGDOLL_LIMIT else color
            start = _add(soul, post, top / 2)
            out.extend((*start, *_add(start, now["velocity"], ARROW_SECONDS)))
            colors.append(fast)
        places, count = self.skeleton.places(now["link"]), 0
        for place, parent in zip(places, self.skeleton.parents):
            if parent != NO_PARENT and 0 < parent < len(places) and place and places[parent]:
                out.extend((*places[parent], *place))
                count += 1
        colors.extend([MODEL_COLOR] * count)
        moved = now["drift"] is not None and now["drift"] > BODY_APART
        if moved:
            count = ring_lines(now["position"], 0.5, out, (1,), 20)
            out.extend((*soul, *now["position"]))
            colors.extend([POSITION_COLOR] * (count + 1))
        if self.separated:
            out.extend((*_add(soul, post, top / 2), *now["model"]))
            colors.append(APART_COLOR)
        if labels is None:
            return
        labels.append((_add(soul, post, top + 0.25), fast if moving else color,
                       f"soul (physics body), {now['form']} {top:.1f} m"
                       + (", parked: out of the world" if parked else f", {speed:.1f} m/s" if moving else "")
                       + (" (its limit)" if moving and speed >= SPEED_LIMIT - 0.5 else "")))
        if moved:
            labels.append((_add(now["position"], (0.0, 0.3, 0.0)), POSITION_COLOR,
                           f"his position, {now['drift']:.2f} m from the soul"))
        if self.separated:
            labels.append((_add(now["model"], (0.0, 1.1, 0.0)), APART_COLOR, f"model, {now['apart']:.2f} m away"))
