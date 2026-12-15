"""Link's own Havok physics (USA v208), found around his physics controller (player +0x1328) and drawn in the world
view: his normal rigid bodies, his ragdoll and his character controller's forms, each body on its own switch.

Found with scripts/probes/link_bodies_probe.py, charcon_probe.py and link_motion_probe.py (every hkpRigidBody near Link,
named by hkpWorldObject m_name: an hkStringPtr at entity +0x78, low bit = owned) and Player_Link.bphysics (GameROMPlayer's
actor pack in TitleBG.pack):
  normal      the rigid bodies of Player_Link.bphysics (sets Player, Tgt, Atk, Chemical, AreaCheck): Body (his target
              capsule), Head, InDoorSensor, SensorForArea, TgtChemical, AtkPlayerBody, ClimbBody, ClimbEndCheck(S),
              ClimbMoveCheck(Back), Riding, RollingBody, Cleaning, SurfingBody, SurfingCharacter; plus his
              ExtendEmitterSensor bodies. Most sit outside the physics world (entity +0x8 = 0) until their action needs
              them, frozen where they were last used.
  ragdoll     Link.hkrg: 15 capsules Ragdoll_Skl_Root, Spine_1, Head, Arm_1/2, Wrist, Leg_1/2, Ankle (L / R), moved with
              his animation; all 15 enter the physics world together for a while in some states (seen with
              scripts/probes/glide_probe.py: while gliding and at other times, 11 - 260 frames) and are parked otherwise
              (player +0x330 -> +0x4 -> +0x118: the bodies at +0x30 - +0x68; also under the physics controller +0x14).
  controller  the character controller (controller +0x8): his normal movement. Not a Havok body that moves: its three
              forms (CharacterController Form_0 - 2) are "CCFixedBody" entities inside it at +0x788 / +0xE58 /
              +0x1528, convex prisms kept at the origin - Standing (0.66 x 1.74 x 0.66 m), Crouching (0.66 x 1.04) and
              Climbing; drawn at Link's matrix. +0x1E0 is the form in use (u32: 0 Standing, 1 Crouching, 2 Climbing;
              scripts/probes/form_probe.py: 0 -> 1 when he crouches) and its velocity (m/s, world) follows at +0x1E4 (a copy
              at +0x538). The byte at +0x290 is 1 while the controller moves him and 0 while he holds onto a wall
              (ClimbBody, a dynamic body, takes over; the index reads 0 then).
Paragliding (PlayerParashawlGlide in the decomp) is an action of the player that moves him with this character
controller; the paraglider actor (PlayerStole2) has no physics, and no glide-only body was found (glide_probe:
Link's own bodies were the same on foot and gliding; only the ragdoll entered the world).

Speeds (link_motion_probe): every one of these bodies, ragdoll included, has Havok max linear velocity byte 0x7F =
202.81 m/s and max angular 0x7F = 202.81 rad/s (hkUFloat8 of the file's 200 m/s / 198.97 rad/s), except RollingBody
(0x75 = 104.38 m/s, 0x68 = 44.00 rad/s: the file's 100 / 43.63) and the surf bodies (0x5A = 17.36 m/s, set by the
game). The character controller's own body, the one that carries him, is capped too: its init (0x03448D34) asks for
maxLinearVelocity 100, stored as the byte 0x75 = 104.375 m/s (3.48 m a frame). Below that, how fast he walks, runs,
glides or falls is up to his actions.

The search reads the memory around the controller (from the lowest to the highest address it points at, +-256 KB:
about 1.8 MB in Link's heap) for hkpRigidBody's vtable, 512 KB a frame. An entity is accepted when its collidable
(+0x10: shape, key, motion, parent) points its motion at +0xF0 with no parent and a valid shape, and kept when it is
named in the file or belongs to Link (the first word of its ksys RigidBody, userData +0xC, is Body's or the ragdoll's).
Transform: rotation columns +0xF0 / +0x100 / +0x110, translation +0x120; linear velocity +0x1B0 (m/s).
"""
import math
import struct
from array import array

from cemu import memory
from . import charprism, game
from .actors import shape_lines, transformed, valid

RIGID_VTABLE = 0x10409FA8
VTABLE_BYTES = struct.pack(">I", RIGID_VTABLE)
CONTROLLER = 0x1328                    # player -> his physics controller
RAGDOLL_PATH = (0x330, 0x4, 0x118)     # player -> ... -> the ragdoll's body pointers (+0x30 - +0x68)
CHAR_CONTROLLER = 0x8                  # physics controller -> character controller
CC_FORM = 0x1E0                        # character controller -> the form in use (u32, FORMS index)
CC_ACTIVE = 0x290                      # character controller -> 1 while it moves him, 0 while climbing a wall
CC_VELOCITY = 0x1E4                    # character controller -> velocity (m/s, world)
MOVED = 0x25C                          # player -> how far he moved last frame (m, world)
VELOCITY = 0x1B0                       # entity -> linear velocity (m/s, world)
SCAN_MARGIN, SCAN_LIMIT, CHUNK = 0x40000, 0x400000, 0x80000
ENTITY_SIZE = 0x1C0                    # read once a frame a body: up to its linear velocity
IDENTITY, ORIGIN = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)), (0.0, 0.0, 0.0)
FORMS = ("Standing", "Crouching", "Climbing")      # CharacterController Form_0 - 2, by address
NORMAL_PARTS = (
    "Body", "Head", "InDoorSensor", "SensorForArea", "TgtChemical", "AtkPlayerBody", "ClimbBody", "ClimbEndCheck",
    "ClimbEndCheckS", "ClimbMoveCheck", "ClimbMoveCheckBack", "Riding", "RollingBody", "Cleaning", "SurfingBody",
    "SurfingCharacter", "ExtendEmitterSensor")
# Names from Player_Link.bphysics (ExtendEmitterSensor is Havok-only, not in that file).
FILE_BODIES = frozenset(NORMAL_PARTS[:-1])
# Keep every known normal switch by Havok name — emitters used to rely only on owner() matching Body,
# which drops them when Body's userData is missing or the emitter's owner word differs.
KNOWN_NORMAL = frozenset(NORMAL_PARTS)
OTHER = "Other"                        # a body of his not named above
RAGDOLL_PARTS = tuple(f"Ragdoll_{bone}" for bone in (
    "Skl_Root", "Spine_1", "Head", "Arm_1_L", "Arm_2_L", "Wrist_L", "Arm_1_R", "Arm_2_R", "Wrist_R",
    "Leg_1_L", "Leg_2_L", "Ankle_L", "Leg_1_R", "Leg_2_R", "Ankle_R"))
PARTS = {"normal": NORMAL_PARTS + (OTHER,), "ragdoll": RAGDOLL_PARTS, "controller": FORMS}
GROUPS = (                             # (key, Player page label, colour, note)
    ("normal", "Link normal physics", 0xFF3FD8FF,
     "His rigid bodies from Player_Link.bphysics (Body, Head, sensors, climb checks, Riding, RollingBody, Surfing...): "
     "bright while in the physics world, dim while parked (frozen where last used). Each has its own switch"),
    ("ragdoll", "Link ragdoll", 0xFFFF9E3D,
     "The 15 Ragdoll_ capsules (Link.hkrg), following his animation: bright while the game has them in the physics "
     "world (some states, gliding among them), dim while parked. Each bone has its own switch"),
    ("controller", "Link character controller", 0xFF7CFF6B,
     "The character controller's forms (CCFixedBody prisms) at Link: Standing, Crouching, Climbing; the one in use "
     "bright, with his controller velocity (all dim while he holds a wall: the controller is off). Paragliding moves him with this controller (the glider has no body)"))
GROUP_COLOR = {key: color for key, _label, color, _note in GROUPS}
NOTES = {
    "Body": "His target capsule (Tgt set, follows Spine_1)", "Head": "Target sphere at his head",
    "InDoorSensor": "Tiny sensor that tells indoors", "SensorForArea": "4 spheres up his height: area checks",
    "TgtChemical": "Cylinder for fire / ice / shock", "AtkPlayerBody": "Attack capsule (Spine_1)",
    "ClimbBody": "Climbing body (2 capsules)", "ClimbEndCheck": "Ledge check while climbing",
    "ClimbEndCheckS": "Short ledge check", "ClimbMoveCheck": "Climb move check (front)",
    "ClimbMoveCheckBack": "Climb move check (back)", "Riding": "Capsule used while riding",
    "RollingBody": "Rolling capsule (rolling down slopes)", "Cleaning": "2 m sphere (cleaning)",
    "SurfingBody": "Shield surf sphere", "SurfingCharacter": "Shield surf board capsule",
    "ExtendEmitterSensor": "His emitter sensors (spheres)", OTHER: "Any other body of his",
    "Standing": "Standing form, 1.8 m prism", "Crouching": "Crouching form, 1.1 m prism",
    "Climbing": "Climbing form, 1.3 m prism"}


def dim(color):
    """The same colour at 45 % brightness (inactive bodies)."""
    r, g, b = (color >> 16) & 0xFF, (color >> 8) & 0xFF, color & 0xFF
    return 0xFF000000 | (r * 45 // 100) << 16 | (g * 45 // 100) << 8 | (b * 45 // 100)


def is_entity(address):
    if not valid(address, 0x1C0) or memory.read_u32(address) != RIGID_VTABLE:
        return False
    shape, _key, motion, parent = struct.unpack(">4I", memory.read_bytes(address + 0x10, 16))
    return motion == address + 0xF0 and parent == 0 and valid(shape, 0x40)


def entity_name(entity):
    """hkpWorldObject m_name, or ""."""
    text = memory.read_u32(entity + 0x78) & ~1 if valid(entity + 0x78) else 0
    if not valid(text, 0x20):
        return ""
    raw = memory.read_bytes(text, 0x20).split(b"\0", 1)[0]
    return raw.decode("ascii") if raw and all(32 < c < 127 for c in raw) else ""


def owner(entity):
    """The first word of the entity's ksys RigidBody (userData +0xC): shared by an actor's bodies."""
    user = memory.read_u32(entity + 0xC) if valid(entity + 0xC) else 0
    return memory.read_u32(user) if valid(user) else 0


def transform(entity):
    values = struct.unpack(">16f", memory.read_bytes(entity + 0xF0, 64))
    return (values[0:3], values[4:7], values[8:11]), values[12:15]


def speed(vector):
    value = math.sqrt(sum(v * v for v in vector))
    return value if math.isfinite(value) else None


def part_of(group, name):
    """The switch a body is drawn under."""
    return name if group != "normal" or name in NORMAL_PARTS else OTHER


def local_points(shape):
    """A shape's line end points in its body's own space: (xs, ys, zs) arrays (two points a line), built once."""
    flat = array("f")
    shape_lines(shape, IDENTITY, ORIGIN, flat, array("I"), {})
    return flat[0::3], flat[1::3], flat[2::3]


def find_entities(data, base):
    """Entity addresses in a block read at base (hkpRigidBody's vtable, 4-aligned)."""
    found, index = [], data.find(VTABLE_BYTES)
    while index >= 0:
        if not index & 3 and is_entity(base + index):
            found.append(base + index)
        index = data.find(VTABLE_BYTES, index + 1)
    return found


class LinkPhysics:
    """Finds Link's bodies in a few frames (search()), then draws the chosen groups every frame (lines())."""

    def __init__(self, chunk=CHUNK, every=None):
        self.chunk, self.every = chunk, every   # every: search again after that many frames (None: only when a
        self.shapes, self.placed = {}, {}       # body goes away or Link changes); shape -> points, entity -> lines
        self.bodies = {}                       # entity -> (group, name)
        self.scan = None
        self.searched_at = None
        self.link = None
        self.char_controller = None

    def reset(self):
        self.bodies, self.scan, self.searched_at, self.char_controller = {}, None, None, None
        self.shapes, self.placed = {}, {}

    def player(self):
        info = game.pointer(game.PLAYER_INFO)
        return game.pointer(info + 0x30) if info else None

    def start(self, link):
        controller = game.pointer(link + CONTROLLER)
        if not controller or not valid(controller, 0x400):
            return
        anchors = [controller]
        at = link                              # the ragdoll's body list
        for offset in RAGDOLL_PATH:
            at = game.pointer(at + offset) if at else None
        if at and valid(at + 0x30, 0x3C):
            anchors += struct.unpack(">15I", memory.read_bytes(at + 0x30, 0x3C))
        anchors += struct.unpack(">256I", memory.read_bytes(controller, 0x400))
        anchors = [a for a in anchors if abs(a - controller) < SCAN_LIMIT and valid(a)]
        low = (min(anchors) - SCAN_MARGIN) & ~3
        high = (max(anchors) + SCAN_MARGIN) & ~3
        self.scan = dict(at=low, high=high, found=[], cc=game.pointer(controller + CHAR_CONTROLLER) or 0)

    def search(self, frame, need_groups=None):
        """One step of the search (call every frame while a group is on).

        need_groups: GROUPS keys that are switched on. When a finished search left one of them empty (e.g. Body /
        emitters found but the ragdoll capsules were outside the first window), scan again after a short wait —
        otherwise `every is None` would never retry and Link ragdoll would stay blank after a normal-only find."""
        link = self.player()
        if link != self.link:                  # a new Link (a load): start again
            self.link = link
            self.reset()
        if not link:
            return
        if self.scan is None:
            if self.searched_at is not None:
                have = {group for _entity, (group, _name) in self.bodies.items()}
                missing = bool(need_groups and (set(need_groups) - have))
                if missing:
                    wait = 45                  # switched-on group still empty: look again
                elif not self.bodies:
                    wait = 60                  # nothing found (still loading)
                else:
                    wait = self.every          # None: keep this find until a body goes away
                if wait is None or frame - self.searched_at < wait:
                    return
            self.start(link)
            if self.scan is None:
                return
        scan = self.scan
        at, end = scan["at"], min(scan["at"] + self.chunk, scan["high"])
        if valid(at, end - at):
            scan["found"] += find_entities(memory.read_bytes(at, end - at), at)
        else:                                  # part of it unmapped: page by page
            for page in range(at, end, 0x1000):
                size = min(0x1000, end - page)
                if valid(page, size):
                    scan["found"] += find_entities(memory.read_bytes(page, size), page)
        scan["at"] = end
        if end >= scan["high"]:
            self.finish(scan, frame)

    def finish(self, scan, frame):
        found, cc = scan["found"], scan["cc"]
        names = {e: entity_name(e) for e in found}
        owners = {owner(e) for e, n in names.items() if n == "Body" or n.startswith("Ragdoll_")} - {0}
        forms = sorted(e for e, n in names.items() if n == "CCFixedBody" and cc and cc <= e < cc + 0x2000)
        bodies = {}
        for index, entity in enumerate(forms[:len(FORMS)]):
            bodies[entity] = ("controller", FORMS[index])
        for entity, name in names.items():
            if entity in bodies:
                continue
            if name.startswith("Ragdoll_"):
                bodies[entity] = ("ragdoll", name)
            elif name in KNOWN_NORMAL or owner(entity) in owners:
                bodies[entity] = ("normal", name or "?")
        self.bodies, self.scan, self.searched_at, self.char_controller = bodies, None, frame, cc or None
        self.shapes, self.placed = {}, {}

    def current_form(self):
        """(form in use as a FORMS name or None, controller moving him), or (None, None) when unknown."""
        cc = self.char_controller
        if not cc or not valid(cc + CC_FORM) or not valid(cc + CC_ACTIVE):
            return None, None
        index = memory.read_u32(cc + CC_FORM)
        return (FORMS[index] if index < len(FORMS) else None), memory.read_u8(cc + CC_ACTIVE) != 0

    def controller_velocity(self):
        """The character controller's velocity (m/s, world), or None."""
        cc = self.char_controller
        if not cc or not valid(cc + CC_VELOCITY, 12):
            return None
        value = struct.unpack(">3f", memory.read_bytes(cc + CC_VELOCITY, 12))
        return value if all(math.isfinite(v) and abs(v) < 1e5 for v in value) else None

    def moved(self):
        """Link's own movement last frame as m/s (player +0x25C x 30), or None."""
        link = self.player()
        if not link or not valid(link + MOVED, 12):
            return None
        value = struct.unpack(">3f", memory.read_bytes(link + MOVED, 12))
        return tuple(v * 30.0 for v in value) if all(math.isfinite(v) and abs(v) < 1e4 for v in value) else None

    def lines(self, groups, out, colors, labels=None, parts=None, fill=None):
        """Lines (world space) of the bodies in `groups` (a set of GROUPS keys) whose switch in `parts` (name ->
        on) is not off; labels gets (point, colour, text); fill: (triangles, colours) that get each body's shape
        filled (see-through, kept with its lines). Returns {group: bodies drawn}.

        Cheap every frame: one read per body (ENTITY_SIZE bytes: vtable, world, collidable, transform, velocity);
        a shape's lines are built once in its body's space (local_points) and a body's world lines are kept until
        its transform (or, for the controller forms, Link's matrix) changes, so parked bodies cost a compare."""
        counts = {}
        link_matrix = None
        in_use, moving = None, None
        for entity, (group, name) in list(self.bodies.items()):
            if group not in groups or (parts is not None and not parts.get(part_of(group, name), True)):
                continue
            data = memory.read_bytes(entity, ENTITY_SIZE) if valid(entity, ENTITY_SIZE) else b""
            if data[:4] != VTABLE_BYTES or data[0x18:0x20] != struct.pack(">II", entity + 0xF0, 0):
                self.bodies.pop(entity, None)          # freed or reused: look again soon
                self.placed.pop(entity, None)
                self.searched_at = None
                continue
            shape = struct.unpack_from(">I", data, 0x10)[0]
            active = data[8:12] != b"\0\0\0\0"
            color = GROUP_COLOR[group]
            if group == "controller":              # kept at the origin: drawn at Link
                if link_matrix is None:
                    link = self.player()
                    raw = memory.read_bytes(link + 0x1F8, 48) if link and valid(link + 0x1F8, 48) else b""
                    link_matrix = raw
                    in_use, moving = self.current_form()
                if not link_matrix:
                    continue
                key = link_matrix
                if in_use is not None:
                    active = name == in_use and moving
                else:                              # not known: the Standing prism (the tallest)
                    height = memory.read_bytes(shape + 0x24, 4) if valid(shape + 0x24, 4) else b"\0" * 4
                    active = struct.unpack(">f", height)[0] > 0.7
            else:
                key = data[0xF0:0x130]
            cached = self.placed.get(entity)
            if cached is None or cached[0] != key or cached[1] != shape:
                cached = self.placed[entity] = (key, shape) + self.place(shape, group, key, name)
            world, translation = cached[2], cached[3]
            if translation is None:                # far off or not a transform: not drawn
                continue
            if fill is not None:
                if len(cached) < 5:                # filled once per placement, only when asked
                    cached = self.placed[entity] = cached + (self.place_fill(shape, group, key, self.form_size(name)),)
                triangles = cached[4]
                fill[0].extend(triangles)
                fill[1].extend(array("I", [((color if active else dim(color)) & 0xFFFFFF) | 0x58000000])
                               * (len(triangles) // 9))
            out.extend(world)
            count = len(world) // 6
            colors.extend([color if active else dim(color)] * count)
            if labels is not None and count:
                labels.append(self.label(entity, group, name, active, color, translation,
                                         off=group == "controller" and name == in_use and moving is False,
                                         velocity=struct.unpack_from(">3f", data, VELOCITY)))
            counts[group] = counts.get(group, 0) + 1
        return counts

    def form_size(self, name):
        """The prism of a controller form (charprism), or None for any other body."""
        return charprism.size(self.char_controller, FORMS.index(name)) if name in FORMS else None

    def place(self, shape, group, key, name=""):
        """(world lines, translation) of a shape placed by a body's transform bytes (+0xF0: 3 columns of 4 and the
        translation) or, for the controller forms, Link's matrix rows (+0x1F8)."""
        points = self.shapes.get(shape)
        if points is None:
            size = self.form_size(name) if group == "controller" else None
            if size:                           # its real edges, not the box around them
                flat = array("f")
                charprism.lines(size, IDENTITY, ORIGIN, flat)
                points = flat[0::3], flat[1::3], flat[2::3]
            else:
                points = local_points(shape)
            self.shapes[shape] = points
        if group == "controller":
            m = struct.unpack(">12f", key)
            a, b, c, d, e, f, g, h, i = m[0], m[4], m[8], m[1], m[5], m[9], m[2], m[6], m[10]
            x0, y0, z0 = m[3], m[7], m[11]
        else:
            m = struct.unpack(">16f", key)
            a, b, c, d, e, f, g, h, i = m[0], m[1], m[2], m[4], m[5], m[6], m[8], m[9], m[10]
            x0, y0, z0 = m[12], m[13], m[14]
        if not all(math.isfinite(v) and abs(v) < 20000.0 for v in (x0, y0, z0)):
            return array("f"), None
        return transformed(points, a, b, c, d, e, f, g, h, i, x0, y0, z0), (x0, y0, z0)

    @staticmethod
    def place_fill(shape, group, key, size=None):
        """The shape's triangles placed like place() places its lines (actors.shape_fill)."""
        from .actors import shape_fill
        if group == "controller":
            m = struct.unpack(">12f", key)
            columns, translation = ((m[0], m[4], m[8]), (m[1], m[5], m[9]), (m[2], m[6], m[10])), (m[3], m[7], m[11])
        else:
            m = struct.unpack(">16f", key)
            columns, translation = (m[0:3], m[4:7], m[8:11]), m[12:15]
        triangles = array("f")
        if size:
            charprism.fill(size, columns, translation, triangles)
        else:
            shape_fill(shape, columns, translation, triangles)
        return triangles

    def label(self, entity, group, name, active, color, translation, off=False, velocity=None):
        """(point, colour, text) for one body: its name, its speed while it moves, parked / in use (off: the form
        in use while the controller is not moving him)."""
        if group == "controller":
            step = 0.25 * FORMS.index(name) if name in FORMS else 0.0
            point = (translation[0], translation[1] + 1.9 + step, translation[2])
            text = name + ("  (controller off: climbing)" if off else "")
            if active:
                velocity = self.controller_velocity()
                value = speed(velocity) if velocity else None
                text += f"  {value:.2f} m/s" if value is not None else ""
            return point, color if active else dim(color), text
        text = name
        if active:
            value = speed(velocity if velocity is not None else
                          struct.unpack(">3f", memory.read_bytes(entity + VELOCITY, 12)))
            if value is not None and value >= 0.05:
                text += f"  {value:.2f} m/s"
        elif group == "normal":
            text += " (parked)"
        return translation, color if active else dim(color), text
