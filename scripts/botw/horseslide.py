"""Horse Slide (USA v208): the ledge guard's push-back plane, where it will push Link and how fast.

Each frame the player update FUN_02D61180 lets the ledge guard (ZL guard among others, FUN_02D60824) call
FUN_0335A008, which, with Link's ground contact flagged as an edge (and the floor code not NoPreventFall), arms a plane
in his character controller (cc = [player +0x1328] +8) through FUN_0344F078: [cc +0x1C] +0x28 armed byte, +0x2C point,
+0x38 normal (the contact normal reversed, pointing back onto the ground). The controller step FUN_0344CECC then sets
his velocity to normal x (radius - distance) per second when his capsule (radius: cc +0x18 shape list, entry cc +0x1E0,
+0xC) is past the plane, and FUN_0344DF94 clears the armed byte, but only at the end of a step that runs. While Link
rides his controller does not step, so a plane armed as he got on stays armed for the whole ride and is used on the
first step after he gets off: the push (m/s) is how far past the plane he is (m). Seen in game: 57.3 m past, he left
at 58.9 m/s along the normal and friction stopped him after ~34 m (docs/BotW/MenuTool/botw-port.md, Round 32).

Ledge protection, every frame (the same inputs FUN_0335A008 uses): Link is on a ledge when the ground check object
[controller +0x74] has +0x1B8 bit 0x2 (edge contact) or 0x800 (the cliff rays, FUN_0334BA7C) set; its edge point is
+0x170 and the edge's normal +0x17C. He is protected when, as well, the controller flags +0xB0 have bit 0 and the
guard bit 0x400 (FUN_02D60824 said yes this frame) and the floor code under him (cc +0x20 -> +0x10 material word,
bits 10-14) is not NoPreventFall (12): that frame a plane through the edge point, facing back onto the ground, is
armed and he is pushed back by however far his capsule is past it.

Drawn while a plane is armed: the point where it was armed, a patch of the plane around the spot Link is pushed
toward (his position moved along the normal onto it), the push arrow from Link with its speed, and labels."""
import math
import struct

from cemu import memory
from .actors import valid

PLAYER_INFO = 0x10463F38
CONTROLLER = 0x1328                    # player -> physics controller; +8 -> character controller (cc)
PLANE = 0x1C                           # cc -> plane block: +0x28 armed, +0x2C point, +0x38 normal
SHAPES, SHAPE_INDEX = 0x18, 0x1E0      # cc -> {count, entries 0x24 apart}; the entry in use; radius at +0xC
RIDE_LINK = 0x1F74                     # player -> ride link; u16 +0x18 bit 0 = riding
DEFAULT_RADIUS = 0.35

POINT_COLOR, PLANE_COLOR, PUSH_COLOR, SAFE_COLOR = 0xFFFFD54F, 0xFF4FC3F7, 0xFFFF5252, 0xFF9E9E9E
GROUND_CHECK, EDGE_FLAGS, EDGE_POINT, EDGE_NORMAL = 0x74, 0x1B8, 0x170, 0x17C     # controller -> ground check object
EDGE_CONTACT, CLIFF_RAYS = 0x2, 0x800
FLAGS, ENABLED, GUARD = 0xB0, 0x1, 0x400                                          # controller flags
MATERIAL, NO_PREVENT_FALL = 0x20, 12                                              # cc -> +0x10 material word
PROTECTED_COLOR, LEDGE_COLOR = 0xFF5CE65C, 0xFFFFA040


def u32(address):
    return memory.read_u32(address) if valid(address) else 0


def _vec(address):
    return struct.unpack(">3f", memory.read_bytes(address, 12))


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _finite(values):
    return all(math.isfinite(v) for v in values)


class HorseSlide:
    """Reads the armed plane and predicts the push (predict, once a frame) and draws it (lines)."""

    def __init__(self):
        self.frame = 0
        self.cache = (None, None)

    @staticmethod
    def pointers():
        link = u32(u32(PLAYER_INFO) + 0x30)
        ctrl = u32(link + CONTROLLER) if link else 0
        cc = u32(ctrl + 8) if ctrl else 0
        return link, cc, (u32(cc + PLANE) if cc else 0)

    @staticmethod
    def link_position(link):
        m = struct.unpack(">12f", memory.read_bytes(link + 0x1F8, 48))
        return (m[3], m[7], m[11])

    def ledge(self):
        """{point, normal, flags, guard, enabled, floor, protected, why, link, radius, distance, push} while Link's
        ground check says he is on a ledge, else None (once a frame)."""
        cached = getattr(self, "_ledge", None)
        if cached is not None and cached[0] == self.frame and self.frame:
            return cached[1]
        result = self._ledge_now()
        self._ledge = (self.frame, result)
        return result

    def _ledge_now(self):
        link = u32(u32(PLAYER_INFO) + 0x30)
        ctrl = u32(link + CONTROLLER) if link else 0
        check = u32(ctrl + GROUND_CHECK) if ctrl else 0
        if not check or not valid(check + EDGE_POINT, 0x4C) or not valid(ctrl + FLAGS) or not valid(link + 0x1F8, 48):
            return None
        flags = u32(check + EDGE_FLAGS)
        if not flags & (EDGE_CONTACT | CLIFF_RAYS):
            return None
        point, normal = _vec(check + EDGE_POINT), _vec(check + EDGE_NORMAL)
        size = math.sqrt(_dot(normal, normal))
        if not (_finite(point) and _finite(normal)) or size < 1e-6:
            return None
        normal = tuple(-v / size for v in normal)                  # the plane's normal: back onto the ground
        bits = u32(ctrl + FLAGS)
        cc = u32(ctrl + 8)
        word = u32(u32(cc + MATERIAL) + 0x10) if cc and valid(u32(cc + MATERIAL) + 0x10) else None
        floor = (word >> 10) & 0x1F if word is not None else None
        why = []
        if not bits & ENABLED:
            why.append("controller off")
        if not bits & GUARD:
            why.append("guard off")
        if floor == NO_PREVENT_FALL:
            why.append("NoPreventFall ground")
        position = self.link_position(link)
        radius = self.radius(cc) if cc else DEFAULT_RADIUS
        distance = _dot(tuple(p - q for p, q in zip(position, point)), normal)
        return dict(point=point, normal=normal, flags=flags, guard=bool(bits & GUARD), enabled=bool(bits & ENABLED),
                    floor=floor, protected=not why, why=why, link=position, radius=radius, distance=distance,
                    push=max(0.0, radius - distance))

    @staticmethod
    def radius(cc):
        shapes = u32(cc + SHAPES)
        if not valid(shapes, 8) or not valid(cc + SHAPE_INDEX):
            return DEFAULT_RADIUS
        count, entries = u32(shapes), u32(shapes + 4)
        index = u32(cc + SHAPE_INDEX)
        entry = entries + index * 0x24 if index < count else entries
        if not valid(entry + 0xC):
            return DEFAULT_RADIUS
        value = struct.unpack(">f", memory.read_bytes(entry + 0xC, 4))[0]
        return value if math.isfinite(value) and 0.0 < value < 5.0 else DEFAULT_RADIUS

    def predict(self):
        """{point, normal, link, riding, radius, distance, push, target} while a plane is armed, else None."""
        if self.cache[0] == self.frame and self.frame:
            return self.cache[1]
        result = self._predict()
        self.cache = (self.frame, result)
        return result

    def _predict(self):
        link, cc, plane = self.pointers()
        if not plane or not valid(plane + 0x28, 0x1C) or not valid(link + 0x1F8, 48):
            return None
        if not memory.read_u8(plane + 0x28):
            return None
        point, normal = _vec(plane + 0x2C), _vec(plane + 0x38)
        size = math.sqrt(_dot(normal, normal))
        if not (_finite(point) and _finite(normal)) or size < 1e-6:
            return None
        normal = tuple(v / size for v in normal)
        m = struct.unpack(">12f", memory.read_bytes(link + 0x1F8, 48))
        position = (m[3], m[7], m[11])
        riding = valid(link + RIDE_LINK + 0x18, 2) and bool(memory.read_u16(link + RIDE_LINK + 0x18) & 1)
        radius = self.radius(cc)
        distance = _dot(tuple(p - q for p, q in zip(position, point)), normal)   # < 0: past the plane
        push = max(0.0, radius - distance)
        target = tuple(p + n * push for p, n in zip(position, normal))
        return dict(point=point, normal=normal, link=position, riding=riding, radius=radius, distance=distance,
                    push=push, target=target)

    def lines(self, out, colors, labels=None, fill=None):
        """The armed plane, the push and its speed as 3D lines (worldview helpers); labels get (point, colour, text);
        fill: (triangles, colours) that get the plane patch filled."""
        from .worldview import _add, _cross, _unit, arrow3d_lines, ring_lines
        p = self.predict()
        if p is None:
            return
        point, normal, link, target = p["point"], p["normal"], p["link"], p["target"]
        pushing = p["push"] > 0.0

        def label(at, color, text):
            if labels is not None:
                labels.append((at, color, text))
        # the point where the plane was armed (where Link got on): a cross in a ring
        count = ring_lines(point, 0.6, out, (1,), 16)
        for axis in range(3):
            a, b = list(point), list(point)
            a[axis] -= 0.8
            b[axis] += 0.8
            out.extend((*a, *b))
            count += 1
        colors.extend([POINT_COLOR] * count)
        label(_add(point, (0.0, 1.2, 0.0)), POINT_COLOR, "ledge guard plane armed here")
        # a patch of the plane (8 m wide, 3 m tall) around the spot Link is pushed toward, and the ledge line on it
        side = _unit(_cross((0.0, 1.0, 0.0), normal)) or (1.0, 0.0, 0.0)
        up = _unit(_cross(normal, side)) or (0.0, 1.0, 0.0)
        centre = target if pushing else _add(link, normal, -p["distance"])   # Link's spot on the plane
        tint = PLANE_COLOR if pushing else SAFE_COLOR
        corners = [_add(_add(centre, side, sx * 4.0), up, sy * 1.5) for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        count = 0
        for i in range(4):
            out.extend((*corners[i], *corners[(i + 1) % 4]))
            count += 1
        for step in (-2.0, 0.0, 2.0):                      # a few lines across, so the patch reads as a surface
            out.extend((*_add(_add(centre, side, step), up, -1.5), *_add(_add(centre, side, step), up, 1.5)))
            count += 1
        out.extend((*_add(centre, up, -1.5), *_add(point, up, -1.5)))   # along the plane back to the armed point
        count += 1
        colors.extend([tint] * count)
        if fill is not None:
            from array import array
            from .worldview import FILL_ALPHA, quad_fill
            fill[1].extend(array("I", [(tint & 0xFFFFFF) | FILL_ALPHA]) * quad_fill(corners, fill[0]))
        if pushing:
            colors.extend([PUSH_COLOR] * arrow3d_lines(link, target, out, head=min(1.0, 0.2 + p["push"] * 0.05)))
            colors.extend([PUSH_COLOR] * ring_lines(target, 0.5, out, (1,), 16))
            when = "when Link gets off" if p["riding"] else "next step"
            label(_add(link, (0.0, 1.8, 0.0)), PUSH_COLOR, f"push {p['push']:.1f} m/s toward the plane ({when})")
            label(_add(target, (0.0, 0.8, 0.0)), PLANE_COLOR, f"slide target {p['push']:.1f} m away")
        else:
            label(_add(centre, (0.0, 1.8, 0.0)), SAFE_COLOR,
                  f"plane armed, Link {p['distance']:.1f} m on the safe side: no push")

    def ledge_lines(self, out, colors, labels=None, fill=None):
        """Link's ledge as the game sees it: the edge point, a patch of the plane the guard would arm there and its
        normal (green while protected, orange on a ledge without protection), with why not."""
        from .worldview import _add, _cross, _unit, arrow3d_lines, ring_lines
        e = self.ledge()
        if e is None:
            return
        point, normal = e["point"], e["normal"]
        tint = PROTECTED_COLOR if e["protected"] else LEDGE_COLOR
        side = _unit(_cross((0.0, 1.0, 0.0), normal)) or (1.0, 0.0, 0.0)
        up = _unit(_cross(normal, side)) or (0.0, 1.0, 0.0)
        corners = [_add(_add(point, side, sx * 1.5), up, sy * 0.6) for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        count = 0
        for i in range(4):
            out.extend((*corners[i], *corners[(i + 1) % 4]))
            count += 1
        out.extend((*corners[0], *corners[2], *corners[1], *corners[3]))    # crossed, so it reads as a surface
        count += 2
        count += ring_lines(point, 0.15, out, (1,), 12)
        count += arrow3d_lines(point, _add(point, normal, 0.8), out, head=0.15)   # the way the guard pushes
        colors.extend([tint] * count)
        if fill is not None:
            from array import array
            from .worldview import FILL_ALPHA, quad_fill
            fill[1].extend(array("I", [(tint & 0xFFFFFF) | FILL_ALPHA]) * quad_fill(corners, fill[0]))
        if e["push"] > 0.0 and e["protected"]:
            target = _add(e["link"], normal, e["push"])
            colors.extend([PUSH_COLOR] * arrow3d_lines(e["link"], target, out, head=0.1))
        if labels is not None:
            kinds = " + ".join(name for bit, name in ((EDGE_CONTACT, "edge contact"), (CLIFF_RAYS, "cliff rays"))
                               if e["flags"] & bit)
            if e["protected"]:
                text = f"ledge protected ({kinds})"
                if e["push"] > 0.0:
                    text += f"  pushing back {e['push']:.2f} m/s"
            else:
                text = f"on a ledge ({kinds}), not protected: {', '.join(e['why'])}"
            labels.append((_add(point, (0.0, 0.9, 0.0)), tint, text))
