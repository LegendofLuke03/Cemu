"""The shield-surf ragdoll impulse (USA v208): what is queued, where it acts and what it will do to Link's bodies.

Shield surfing (the surf action FUN_02CCCFA8, through FUN_0335D254) stores an impulse and a world-space point on
Link's physics controller (player +0x1328): +0xB4 impulse (N s), +0xC0 the point it acts at. Only the ragdoll start
(FUN_0335C990) reads it: it applies the impulse at that point to the rolling body (controller +0x10) and to all 15
ragdoll bones (controller +0x14, 0x2B0 apart) with applyImpulseAt (FUN_0348C8FC -> FUN_034A00E0, Havok's
applyPointImpulse on each body's cached hkpMotion), then zeroes it. A surf that ends without a ragdoll (unequipping)
leaves it queued; after a warp the point is kilometres away and the next ragdoll gets 1e5 - 1e6 rad/s spins
(docs/BotW/Glitches/RagdollGlitch.md).

Predicted here for every body, from its cached hkpMotion (ksys RigidBody +0xA8 accessor +0x48, normally +0x190):
  dv = P * invMass                       (+0xCC: inverse mass, w of +0xC0)
  dw = R diag(invI) R^T ((p - c) x P)    (+0x10 rotation columns, +0x60 centre of mass, +0xC0 inverse inertia)
The ragdoll start sets the bones' angular velocity to zero first, so dw is the spin each bone starts with; Havok then
clamps it at the bones' max angular velocity (hkUFloat8 0x7F: 202.81 rad/s) when it steps.

Between ragdolls the bones' cached centres stay where the last ragdoll ended (seen 13 m from Link). A ragdoll starts
from Link's pose, so while the root is outside the physics world all 15 bones are moved together (their shape kept) to
put the root 0.9 m above Link's feet, and a parked rolling body is put there too; only bodies in the world (a ragdoll
going on) are drawn where they are. Distances are measured from that point. (A distance threshold here made the bones
jump back to the old ragdoll spot whenever Link walked near it.)"""
import math
import struct

from cemu import memory
from .actors import valid
from .linkphysics import entity_name

PLAYER_INFO = 0x10463F38
CONTROLLER = 0x1328                    # player -> physics controller
ROLLING, BONES = 0x10, 0x14            # controller -> rolling body / first ragdoll bone (ksys RigidBody pointers)
PENDING = 0xB4                         # controller -> impulse (vec3), then the point (vec3) at +0xC0
BONE_SIZE, BONE_COUNT = 0x2B0, 15
ENTITY, MOTION_POINTER, MOTION_CACHE = 0x5C, 0xF0, 0x190    # in a ksys RigidBody
MOTION_SIZE = 0xF0                     # cached hkpMotion: rotation +0x10, com +0x60, inertia/mass inv +0xC0
SPIN_CAP = 202.81                      # rad/s: the bones' Havok max angular velocity (byte 0x7F)
STALE_DISTANCE = 10.0                  # m: a point further than this from Link's root is not from this surf
STEP = 1.0 / 30.0
ROOT_HEIGHT = 0.9                      # m: Ragdoll_Skl_Root (the pelvis) above Link's position

POINT_COLOR, LINE_COLOR, IMPULSE_COLOR = 0xFFC77DFF, 0xFF8E5BB8, 0xFFFF6BE6
LINEAR_COLOR, SPIN_COLOR, CAPPED_COLOR = 0xFFFFF04A, 0xFFFFA126, 0xFFFF3030
IMPULSE_PARTS = (                      # (key, Player page label, swatch, note)
    ("point", "Impulse point", POINT_COLOR, "Where the queued impulse acts (controller +0xC0): a marker with its "
                                            "distance from Link"),
    ("line", "Line to the point", LINE_COLOR, "From Link's ragdoll root to the point (the lever arm), and a 2 m "
                                              "arrow at Link pointing at it when it is far"),
    ("impulse", "Impulse arrow", IMPULSE_COLOR, "The impulse (controller +0xB4) at the point and at Link's root"),
    ("linear", "Bone velocity change", LINEAR_COLOR, "Each body's predicted dv = P / mass: a quarter second of travel"),
    ("angular", "Bone spin", SPIN_COLOR, "Each body's predicted spin dw = I^-1 ((p - c) x P) along its axis, longer the "
                                         "faster (log scale), with an arc the way it turns; red above Havok's "
                                         "202.8 rad/s cap"),
    ("labels", "Text labels", 0xFFE8E8E8, "Values beside the parts: distance, impulse, each bone's spin and the "
                                          "root's velocity change"))


def u32(address):
    return memory.read_u32(address) if valid(address) else 0


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _length(v):
    return math.sqrt(_dot(v, v))


def _finite(values):
    return all(math.isfinite(v) for v in values)


def short(name):
    return name[8:] if name.startswith("Ragdoll_") else name


def fmt_vec(v, digits=2):
    return " ".join(f"{x:.{digits}f}" for x in v)


def fmt_big(value):
    return f"{value:.3g}" if abs(value) >= 1e5 else f"{value:.1f}"


class SurfImpulse:
    """Reads the queued impulse every frame (track) and the predicted body velocities when asked (predict)."""
    ROW_NAMES = frozenset(("Surf impulse", "Surf impulse point", "Impulse point distance", "Impulse queued",
                           "Ragdoll bones", "Predicted root dv", "Predicted root spin", "Predicted max spin",
                           "Bones over spin cap"))       # = ROW_ORDER

    def __init__(self):
        self.frame = 0
        self.raw = None                    # the 24 bytes last seen at controller +0xB4
        self.set_frame = None              # our frame count when it last changed to non-zero
        self.set_link = None               # Link's position then
        self.cache = (None, None)          # (frame, predict() result)

    @staticmethod
    def controller():
        link = u32(u32(PLAYER_INFO) + 0x30)
        return (link, u32(link + CONTROLLER)) if link else (0, 0)

    @staticmethod
    def link_position(link):
        if not valid(link + 0x1F8, 48):
            return None
        m = struct.unpack(">12f", memory.read_bytes(link + 0x1F8, 48))
        return (m[3], m[7], m[11])

    def track(self):
        """Every frame (botw_menu): notices when the game stores a new impulse."""
        self.frame += 1
        link, ctrl = self.controller()
        if not ctrl or not valid(ctrl + PENDING, 24):
            return
        raw = memory.read_bytes(ctrl + PENDING, 24)
        if raw != self.raw:
            if any(raw[:12]) and self.raw is not None:          # not one already queued when the script started
                self.set_frame, self.set_link = self.frame, self.link_position(link)
            else:
                self.set_frame = self.set_link = None
            self.raw = raw

    def pending(self):
        """(impulse, point) or None when nothing is queued."""
        _link, ctrl = self.controller()
        if not ctrl or not valid(ctrl + PENDING, 24):
            return None
        values = struct.unpack(">6f", memory.read_bytes(ctrl + PENDING, 24))
        impulse, point = values[:3], values[3:]
        if not _finite(values) or not any(impulse):
            return None
        return impulse, point

    @staticmethod
    def body(ksys, impulse, point, name=None, anchor=None, shift=None):
        """One body's predicted velocity change, or None. `shift` moves its cached centre; without one, a body
        outside the physics world is moved onto `anchor` (where a ragdoll start puts it)."""
        if not valid(ksys + MOTION_CACHE, 4):
            return None
        motion = u32(ksys + MOTION_POINTER)
        if not valid(motion, MOTION_SIZE):
            motion = ksys + MOTION_CACHE
        if not valid(motion, MOTION_SIZE):
            return None
        data = memory.read_bytes(motion, MOTION_SIZE)
        cols = [struct.unpack_from(">3f", data, 0x10 + 0x10 * i) for i in range(3)]
        cached = struct.unpack_from(">3f", data, 0x60)
        inertia = struct.unpack_from(">4f", data, 0xC0)
        if not (_finite(cached) and _finite(inertia) and all(_finite(c) for c in cols)) or not 0.0 < inertia[3] < 100.0:
            return None
        entity = u32(ksys + ENTITY)
        in_world = bool(entity and u32(entity + 0x8))
        if shift is None:
            shift = _sub(anchor, cached) if anchor is not None and not in_world else (0.0, 0.0, 0.0)
        centre = (cached[0] + shift[0], cached[1] + shift[1], cached[2] + shift[2])
        torque = _cross(_sub(point, centre), impulse)
        local = [_dot(cols[k], torque) * inertia[k] for k in range(3)]          # diag(invI) R^T torque
        spin = tuple(sum(cols[k][i] * local[k] for k in range(3)) for i in range(3))
        if name is None:
            name = entity_name(entity) if entity else ""
        return dict(name=name or "?", centre=centre, cached=cached, shift=shift, mass=1.0 / inertia[3], inv_inertia=inertia[:3],
                    linear=tuple(v * inertia[3] for v in impulse), spin=spin, rate=_length(spin),
                    lever=_length(_sub(point, centre)), in_world=in_world)

    def predict(self):
        """{impulse, point, link, bodies: [...], root, worst, distance, ...} or None; once a frame."""
        if self.cache[0] == self.frame and self.frame:
            return self.cache[1]
        result = self._predict()
        self.cache = (self.frame, result)
        return result

    def _predict(self):
        queued = self.pending()
        if queued is None:
            return None
        impulse, point = queued
        link, ctrl = self.controller()
        position = self.link_position(link)
        anchor = (position[0], position[1] + ROOT_HEIGHT, position[2]) if position else None
        bodies = []
        rolling = u32(ctrl + ROLLING)
        if rolling:
            body = self.body(rolling, impulse, point, "RollingBody", anchor=anchor)
            if body:
                bodies.append(body)
        first = u32(ctrl + BONES)
        shift = None                       # the root's, for every bone
        for index in range(BONE_COUNT if first else 0):
            body = self.body(first + index * BONE_SIZE, impulse, point, anchor=anchor, shift=shift)
            if body:
                body["bone"] = index
                bodies.append(body)
                shift = body["shift"] if shift is None else shift
        bones = [b for b in bodies if "bone" in b]
        root = bones[0] if bones else None
        parked = _length(shift) if shift else 0.0
        anchor = anchor or (root["centre"] if root else None)
        size = _length(impulse)
        lever = _sub(point, anchor) if anchor else (0.0, 0.0, 0.0)
        along = _dot(lever, impulse) / size if size else 0.0
        perpendicular = math.sqrt(max(0.0, _dot(lever, lever) - along * along))
        distance = _length(lever) if anchor else None
        return dict(impulse=impulse, point=point, size=size, link=position, bodies=bodies, root=root,
                    worst=max(bodies, key=lambda b: b["rate"]) if bodies else None,
                    parked=parked, over_cap=sum(1 for b in bones if b["rate"] > SPIN_CAP), bones=len(bones),
                    distance=distance, perpendicular=perpendicular,
                    stale=distance is not None and distance > STALE_DISTANCE,
                    age=self.frame - self.set_frame if self.set_frame is not None else None,
                    moved=_length(_sub(position, self.set_link)) if position and self.set_link else None)

    # ---------------------------------------------------------------- watches (Player page live rows)
    def rows(self, bad, text, dim):
        """[(name, value, colour)] for the Player page; each can be watched (R held). Once a frame."""
        cached = getattr(self, "_rows", None)
        if cached is not None and cached[0] == self.frame and self.frame:
            return cached[1]
        rows = self.build_rows(bad, text, dim)
        self._rows = (self.frame, rows)
        return rows

    ROW_ORDER = ("Surf impulse", "Surf impulse point", "Impulse point distance", "Impulse queued", "Ragdoll bones",
                 "Predicted root dv", "Predicted root spin", "Predicted max spin", "Bones over spin cap")

    def build_rows(self, bad, text, dim):
        """Every row, always in the same order: with nothing queued (or a value not readable) a dim placeholder,
        so watched rows stay in the Watches panel between surfs."""
        values = {}
        p = self.predict()
        if p is not None:
            warn = bad if p["stale"] else text
            values["Surf impulse"] = (f"{fmt_vec(p['impulse'])}  |P| {p['size']:.2f} N s", warn)
            values["Surf impulse point"] = (fmt_vec(p["point"]), warn)
            if p["distance"] is not None:
                values["Impulse point distance"] = (f"{p['distance']:.1f} m from Link, {p['perpendicular']:.1f} m "
                                                    "lever" + ("  STALE" if p["stale"] else ""), warn)
            moved = f", Link moved {p['moved']:.1f} m since" if p["moved"] is not None else ""
            values["Impulse queued"] = (f"{p['age']} frames ago{moved}" if p["age"] is not None
                                        else "before the script started", warn)
            root, worst = p["root"], p["worst"]
            if root:
                values["Ragdoll bones"] = ("in the world (ragdoll on): drawn where they are" if root["in_world"]
                                           else f"parked {p['parked']:.1f} m away: predicted at Link", dim)
                values["Predicted root dv"] = (f"{_length(root['linear']):.2f} m/s  ({fmt_vec(root['linear'])})",
                                               text)
                values["Predicted root spin"] = (f"{fmt_big(root['rate'])} rad/s  "
                                                 f"({fmt_big(math.degrees(root['rate'] * STEP))} deg/f)",
                                                 bad if root["rate"] > SPIN_CAP else text)
            if worst:
                values["Predicted max spin"] = (f"{short(worst['name'])} {fmt_big(worst['rate'])} rad/s",
                                                bad if worst["rate"] > SPIN_CAP else text)
            if p["bones"]:
                values["Bones over spin cap"] = (f"{p['over_cap']} / {p['bones']}  (cap {SPIN_CAP} rad/s)",
                                                 bad if p["over_cap"] else text)
        empty = ("none queued", dim) if p is None else ("n/a", dim)
        return [(name, *values.get(name, ("none queued", dim) if name == "Surf impulse" or p is None else empty))
                for name in self.ROW_ORDER]

    # ---------------------------------------------------------------- world view
    def lines(self, out, colors, link=None, parts=None, labels=None):
        """The point, the lever arm, the impulse and each body's predicted dv / dw as 3D lines (worldview helpers)."""
        from .worldview import _add, _unit, arc_lines, arrow3d_lines, ring_lines
        p = self.predict()
        if p is None:
            return
        shown = (lambda key: True) if parts is None else (lambda key: parts.get(key, True))

        def label(at, color, text):
            if labels is not None and shown("labels"):
                labels.append((at, color, text))
        point, impulse, root = p["point"], p["impulse"], p["root"]
        anchor = (p["link"][0], p["link"][1] + ROOT_HEIGHT, p["link"][2]) if p["link"] else link
        color = CAPPED_COLOR if p["stale"] else POINT_COLOR
        if shown("point"):
            colors.extend([color] * (ring_lines(point, 0.5, out, (0, 1, 2), 16) + 3))
            for axis in range(3):
                a, b = list(point), list(point)
                a[axis] -= 1.0
                b[axis] += 1.0
                out.extend((*a, *b))
            label(_add(point, (0.0, 1.0, 0.0)), color, f"impulse point  {p['distance']:.1f} m from Link"
                  if p["distance"] is not None else "impulse point")
        if anchor and shown("line"):
            out.extend((*anchor, *point))
            colors.append(LINE_COLOR)
            direction = _unit(_sub(point, anchor))
            if direction and p["distance"] and p["distance"] > 3.0:
                colors.extend([color] * arrow3d_lines(anchor, _add(anchor, direction, 2.0), out, head=0.3))
                label(_add(anchor, direction, 2.0), color, f"to impulse point {p['distance']:.1f} m"
                      + ("  STALE" if p["stale"] else ""))
        unit = _unit(impulse)
        if unit and shown("impulse"):
            length = max(0.4, min(4.0, p["size"] * 0.04))
            for at in (point, anchor) if anchor else (point,):
                colors.extend([IMPULSE_COLOR] * arrow3d_lines(at, _add(at, unit, length), out, head=0.3))
            label(_add(anchor or point, unit, length), IMPULSE_COLOR, f"P {p['size']:.1f} N s")
        for body in p["bodies"]:
            centre = body["centre"]
            if shown("linear"):
                dv = body["linear"]
                speed = _length(dv)
                if speed > 0.05:
                    scale = min(0.25, 3.0 / speed)
                    colors.extend([LINEAR_COLOR] * arrow3d_lines(centre, _add(centre, dv, scale), out, head=0.12))
                    if body is root:
                        label(_add(centre, dv, scale), LINEAR_COLOR, f"dv {speed:.2f} m/s")
            axis = _unit(body["spin"])
            if axis and shown("angular") and body["rate"] > 0.01:
                rate = body["rate"]
                capped = rate > SPIN_CAP
                length = 0.3 + 0.35 * math.log10(1.0 + rate)
                tint = CAPPED_COLOR if capped else SPIN_COLOR
                count = arrow3d_lines(centre, _add(centre, axis, length), out, head=0.12)
                count += arc_lines(_add(centre, axis, length * 0.5), axis, 0.15, out, segments=10)
                colors.extend([tint] * count)
                label(_add(centre, axis, length), tint, f"{short(body['name'])} {fmt_big(rate)} rad/s")
