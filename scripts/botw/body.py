"""Link's body angles (USA v208), for shield surfing and the rest: where his body faces, where he is actually
moving, the difference (the drift a surf turn makes), how far the body tilts with the slope, and the stored surf tilt
behind the shield-surf snap glitch.

Found in game by recording Link's player object while shield surfing (scripts/probes/research_probe.py):
  player +0x19D4   f32 facing yaw in degrees (0: +Z, 90: +X): always equal to his matrix's yaw; while surfing it
                   turns with the body, separately from the way he slides
  player +0x19E4   f32 degrees, a body lean: it follows slopes whenever Link moves (on foot too); shown, not the glitch
  matrix +0x1F8    the body tilts with the slope while surfing (pitch / roll from the matrix; 0 on foot)
The direction he moves is taken from his position, frame to frame (no game field gave it reliably).

The snap glitch (scripts/probes/surf_body_probe.py and surf_store_probe.py recordings, Ghidra): Link's surf physics are their
own object, player +0x1328 (his physics controller, FUN_03359438) +0x6C: 0x148 bytes, vtable 0x102B516C, made by
FUN_0335DCA4 from the "SurfingBody" / "SurfingCharacter" rigid bodies. In it:
  +0x18   3x4 matrix (rows; the axes are its columns, translation in the 4th): the surf body's pose. Identity when made.
          A surf onto a slope left its up axis tilted 44 deg; with the shield unequipped early Link himself stood
          rolled 43.9 deg, and the matrix kept the tilt after he stood straight again and after +0xBC had been reset:
          the stored skew the next surf snaps to.
  +0x70   3x4 matrix, the rigid body's own transform (upright; the same as SurfingBody RigidBody +0x1A0)
  +0xBC   the ground normal under the shield (surf update FUN_0335E468), +0xC8 the board up that follows it. The game
          writes +0xBC as exactly (0, 1, 0) when a surf starts or ends (+0x5C bit 0x1, +0x58 -2 / 1) or an update
          finds no contact, and the touched surface's normal on a contact.
  surf +0x8 the SurfingCharacter RigidBody; its +0x4 the Havok body (scripts/probes/surf_havok_probe.py):
          +0x30C  its rotation (3 columns of 4 floats), +0x36C / +0x37C the swept rotations (quaternions)
          +0x3B0  hkMotionState damping (hkHalf linear 0, angular 0.05), +0x3B4 time factor, +0x3B6 / +0x3B7 max
                  linear / angular velocity (hkUFloat8 bytes 0x5A / 0x7F: the spin is clamped at 202.8 rad/s, 387.3
                  deg a frame; 385.9 measured), +0x3B8 deactivation class. hkUFloat8 decode (FUN_03F76E4C encodes):
                  u16 table at 0x103FEB30, float bits = entry * 0x1000 + 0x3B800000 (0 for entry 0)
          +0x5DC  the saved motion (hkpMaxSizeMotion): Havok swaps it in when the board switches between frozen and
                  active, so its cap byte (+0x697) puts 0x7F back over +0x3B7; both are written
          +0x3DC  its angular velocity (rad/s, world). An early put-away on a slope leaves the board spinning
                  (11.2 rad/s recorded) while the body is frozen (surf object +0x5C bit 0x100); every time it steps
                  again (each surf start / put-away) it turns by that spin times the step (14 - 22 deg) and Link
                  copies the turn: the snap even with the +0x18 pose held upright.
Setting a stored tilt writes the +0x18 matrix's rotation (its yaw kept) and +0xBC / +0xC8 to match. The spin is shown
and set the same way (degrees a frame and the way it tips the board), written at any time (while surfing it changes
that surf's physics; +0x5C bit 0x100 only marks a put-away, not "not surfing"). On the Player page the pose is
"Shield Tilt" and the spin "Shield Skew (Spin)".
"""
import math
import struct

from cemu import memory
from . import game

FACING, LEAN, MATRIX = 0x19D4, 0x19E4, 0x1F8
CONTROLLER_MATRIX = 0x80            # in the physics controller: the same 3x4 as his matrix, written the same frame
# Actor::updateMtxFromPhysics (FUN_0379DD70; the player's override FUN_02D67CF4 calls it) copies the main rigid
# body into his matrix every frame: its Havok transform into +0x1F8, its velocities (x 1/30) into +0x25C / +0x268
# (Actor mVelocity / mAngVelocity in the decomp). The flip lives in that body, so it is what is written.
ACTOR_PHYSICS, MAIN_BODY = 0x3A0, 0x50   # player -> physics -> main ksys RigidBody (FUN_037966A8)
RIGID_FLAGS, RIGID_ALT = 0xE8, 0x230     # RigidBody flags (bit 16: its Havok side is at +0x230, else +0x4)
HK_ENTITY_VTABLE = 0x10409FA8            # hkpRigidBody
# in the hkpRigidBody (its motion state at +0xF0): rotation columns +0xF0 / +0x100 / +0x110, translation +0x120,
# swept centre of mass +0x130 / +0x140, swept rotations (xyzw) +0x150 / +0x160, local centre of mass +0x170, delta
# angle +0x180, linear / angular velocity (per second) +0x1B0 / +0x1C0. The surf board's Havok body has the same
# motion state 0x21C further in (+0x30C ...).
E_ROTATION, E_TRANSLATION, E_MASS_CENTRES, E_ROTATIONS = 0xF0, 0x120, (0x130, 0x140), (0x150, 0x160)
E_LOCAL_MASS_CENTRE, E_DELTA_ANGLE, E_SPIN = 0x170, 0x180, 0x1C0
# The player's override of Actor::updateMtxFromPhysics (FUN_02D67CF4) right after its call of FUN_0379DD70
# (lwz r0,0x14(r1); r31 = the player): a patch hook there rewrites his matrix inside the frame, after the copy from
# his body and before anything draws, so a lock away from 180 does not show the game's turn back for a frame.
HOLD_AT, HOLD_OPCODE, HOLD_REGISTER = 0x02D67D28, 0x80010014, 31
UPSIDE_TOLERANCE = 0.01                  # deg: the game's turn grows away from 180, so keep it exact
FLIP_LIFT = 1.2                          # m: Upside-down Link lifts him this much (turned over about his feet, his
                                         # body would otherwise end up in the ground)
BODY_SPIN = 0x268                   # player: his angular velocity, rad a frame, world axis (x, y, z): his matrix
                                    # turns by it every frame (after a surf put-away; next to +0x25C, the move)
CONTROLLER, SURF_OBJECT, SURF_VTABLE = 0x1328, 0x6C, 0x102B516C
SURF_POSE = 0x18                    # in the surf object: the surf body's pose, 3x4 (the stored skew)
SURF_NORMAL, SURF_UP = 0xBC, 0xC8   # in the surf object: ground normal, board up


SURF_FLAGS = 0x5C                    # in the surf object: bit 0x1 at a surf start / end, 0x100 after a put-away
CHARACTER, HAVOK = 0x8, 0x4          # surf object -> SurfingCharacter RigidBody -> its Havok body
HK_ROTATION, HK_SPIN = 0x30C, 0x3DC  # in the Havok body: rotation (3 columns of 4), angular velocity (rad/s)
HK_SPIN_CAP = 0x3B7                  # in the Havok body: hkMotionState maxAngularVelocity, an hkUFloat8 byte
HK_SAVED_SPIN_CAP = 0x697            # the same in its saved motion (transform at +0x5EC), restored on a motion switch
HK_SPEED_CAP = 0x3B6                 # in the Havok body: hkMotionState maxLinearVelocity byte (game 0x5A: 17.36 m/s)
VELOCITY_LIMIT = 1000.0              # m/s, the Board Velocity row's top
GAME_SPIN_CAP = 0x7F                 # the game's value: 202.8 rad/s, 387.3 deg a frame (measured clamp: 385.9)
UFLOAT8_TABLE = 0x103FEB30           # Havok's hkUFloat8 decode table: 256 u16, float bits = entry * 0x1000 + 0x3B800000
HK_SHAPE = 0x22C                     # in the Havok body: its hkpRigidBody (vtable at +0x21C) collidable's shape pointer
HK_POSITION, HK_MASS_CENTRE = 0x33C, 0x34C   # translation (after the rotation), centre of mass (world)
HK_VELOCITY, HK_RADIUS = 0x3CC, 0x3AC        # linear velocity (m/s, world), object radius
SHAPE_SPHERE, SHAPE_BOX, SHAPE_CAPSULE = 0, 3, 4   # hkcdShapeType (byte at shape +0x8); radius f32 at +0x10
STEP = 1.0 / 30.0                    # a game frame, seconds
SPIN_LIMIT = 3600.0                  # deg a frame: a bullet-time surf on a slope can leave 300+ ("skew bounce")


def tilt_of(normal):
    """(tilt from straight up, yaw it leans toward) in degrees for an up vector."""
    x, y, z = normal
    length = math.sqrt(x * x + y * y + z * z) or 1.0
    tilt = math.degrees(math.acos(max(-1.0, min(1.0, y / length))))
    direction = math.degrees(math.atan2(x, z)) if math.hypot(x, z) > 1e-5 else 0.0
    return tilt, direction


def quaternion(r):
    """(x, y, z, w) of a rotation given as 3x3 rows."""
    trace = r[0][0] + r[1][1] + r[2][2]
    if trace > 0.0:
        k = 0.5 / math.sqrt(trace + 1.0)
        return ((r[2][1] - r[1][2]) * k, (r[0][2] - r[2][0]) * k, (r[1][0] - r[0][1]) * k, 0.25 / k)
    if r[0][0] > r[1][1] and r[0][0] > r[2][2]:
        k = 2.0 * math.sqrt(1.0 + r[0][0] - r[1][1] - r[2][2])
        return (0.25 * k, (r[0][1] + r[1][0]) / k, (r[0][2] + r[2][0]) / k, (r[2][1] - r[1][2]) / k)
    if r[1][1] > r[2][2]:
        k = 2.0 * math.sqrt(1.0 + r[1][1] - r[0][0] - r[2][2])
        return ((r[0][1] + r[1][0]) / k, 0.25 * k, (r[1][2] + r[2][1]) / k, (r[0][2] - r[2][0]) / k)
    k = 2.0 * math.sqrt(1.0 + r[2][2] - r[0][0] - r[1][1])
    return ((r[0][2] + r[2][0]) / k, (r[1][2] + r[2][1]) / k, 0.25 * k, (r[1][0] - r[0][1]) / k)


def wrap(degrees):
    return (degrees + 180.0) % 360.0 - 180.0


class Body:
    def __init__(self):
        self.facing = self.lean = self.pitch = self.roll = None
        self.moving, self.speed, self.drift = None, 0.0, None
        self.last, self.last_frame = None, None

    def player(self):
        info = game.pointer(game.PLAYER_INFO)
        return game.pointer(info + 0x30) if info else None

    def update(self, frame):
        """Read the angles (cheap: a few floats). frame: a counter that goes up by one per game frame."""
        link = self.player()
        if not link or not memory.is_valid_address(link + FACING, 0x14):
            self.facing = None
            return
        self.facing = wrap(memory.read_f32(link + FACING))
        self.lean = memory.read_f32(link + LEAN)
        m = game.floats(link + MATRIX, 12)
        if m and all(math.isfinite(v) for v in m):
            fy = m[6]
            self.pitch = math.degrees(math.asin(max(-1.0, min(1.0, fy))))
            self.roll = math.degrees(math.atan2(m[4], m[5]))
            position = (m[3], m[7], m[11])
        else:
            position = None
        if position and self.last and self.last_frame is not None and frame - self.last_frame >= 4:
            steps = frame - self.last_frame
            dx, dz = position[0] - self.last[0], position[2] - self.last[2]
            self.speed = math.hypot(dx, dz) / steps * 30.0          # m/s at 30 frames a second
            if self.speed > 0.5:
                self.moving = math.degrees(math.atan2(dx, dz))
                self.drift = wrap(self.facing - self.moving)
            else:
                self.moving = self.drift = None
        if position and (self.last_frame is None or not 0 <= frame - self.last_frame < 4):
            self.last, self.last_frame = position, frame

    def body_flip(self):
        """(flip, direction, pitch, roll) of Link's whole body in degrees, from his matrix (player +0x1F8): flip is
        how far his up axis is from straight up (0 upright, 180 upside down), direction the yaw his head leans
        toward (0: +Z, 90: +X), pitch / roll the usual nose-up and lean. None when Link is not found."""
        link = self.player()
        m = game.floats(link + MATRIX, 12) if link else None
        if not m or not all(math.isfinite(v) for v in m):
            return None
        flip, direction = tilt_of((m[1], m[5], m[9]))
        pitch = math.degrees(math.asin(max(-1.0, min(1.0, m[6]))))
        roll = math.degrees(math.atan2(m[4], m[5]))
        return flip, direction, pitch, roll

    def body_spin(self):
        """(deg a frame, the yaw the spin tips his head toward) of Link's own angular velocity (player +0x268), or
        None. 0 / 0 when he does not turn."""
        link = self.player()
        w = game.floats(link + BODY_SPIN, 3) if link else None
        if not w or not all(math.isfinite(v) for v in w):
            return None
        speed = math.sqrt(sum(v * v for v in w))
        if speed < 1e-6:
            return 0.0, 0.0
        # the axis a = (cos d, 0, -sin d) tips the head toward d (set_body_flip): d from the axis' level part
        return math.degrees(speed), (math.degrees(math.atan2(-w[2], w[0])) if math.hypot(w[0], w[2]) > 1e-6
                                     else 0.0)

    def set_body_spin(self, speed=None, direction=None):
        """Set Link's angular velocity (player +0x268) to `speed` deg a frame about the level axis that tips his
        head toward yaw `direction` (left out: the current one, or Flip Direction when he does not spin)."""
        link = self.player()
        current = self.body_spin()
        if not link or current is None:
            raise RuntimeError("Link was not found")
        speed = current[0] if speed is None else float(speed)
        if direction is None:
            direction = current[1] if current[0] > 1e-6 else (self.body_flip() or (0.0, 0.0))[1]
        d, rad = math.radians(float(direction)), math.radians(speed)
        for index, value in enumerate((math.cos(d) * rad, 0.0, -math.sin(d) * rad)):
            memory.write_f32(link + BODY_SPIN + 4 * index, value)

    def main_body(self):
        """Link's main Havok rigid body (the one his matrix is copied from), or None."""
        link = self.player()
        physics = game.pointer(link + ACTOR_PHYSICS) if link else None
        rigid = game.pointer(physics + MAIN_BODY) if physics else None
        if not rigid or not memory.is_valid_address(rigid, RIGID_ALT + 4):
            return None
        side = game.pointer(rigid + (RIGID_ALT if memory.read_u32(rigid + RIGID_FLAGS) >> 16 & 1 else 0x4))
        if not side:
            return None
        for entity in (game.pointer(side + 0x70) if memory.is_valid_address(side + 0x70, 4) else None,
                       side + 0x21C, side):
            if entity and memory.is_valid_address(entity, E_SPIN + 12) and \
                    memory.read_u32(entity) == HK_ENTITY_VTABLE:
                return entity
        return None

    @staticmethod
    def flip_rotation(flip, direction, yaw_degrees):
        """3x3 rows: his facing yaw, then tipped `flip` degrees with his head toward yaw `direction`."""
        yaw = math.radians(yaw_degrees)
        cy, sy = math.cos(yaw), math.sin(yaw)
        facing = ((cy, 0.0, sy), (0.0, 1.0, 0.0), (-sy, 0.0, cy))        # rows: yaw about +Y (0: +Z, 90: +X)
        d, f = math.radians(direction), math.radians(flip)
        ax, az = math.cos(d), -math.sin(d)                               # the level axis his head tips about
        c, s, t = math.cos(f), math.sin(f), 1.0 - math.cos(f)
        tip = ((t * ax * ax + c, -s * az, t * ax * az),
               (s * az, c, -s * ax),
               (t * ax * az, s * ax, t * az * az + c))
        return [[sum(tip[i][k] * facing[k][j] for k in range(3)) for j in range(3)] for i in range(3)]

    def write_rotation(self, r):
        """Write a rotation (3x3 rows) to Link: his main Havok body (transform, swept rotations and centres of
        mass, no spin) so the game carries it on, and his matrix + the physics controller's copy so it shows at
        once. Position kept."""
        link = self.player()
        if not link:
            raise RuntimeError("Link was not found")
        entity = self.main_body()
        if entity is not None:
            for j in range(3):                                           # Havok: columns
                for i in range(3):
                    memory.write_f32(entity + E_ROTATION + 16 * j + 4 * i, r[i][j])
            q = quaternion(r)
            for at in E_ROTATIONS:
                memory.write_bytes(entity + at, struct.pack(">4f", *q))
            t = game.floats(entity + E_TRANSLATION, 3)
            local = game.floats(entity + E_LOCAL_MASS_CENTRE, 3)
            centre = [t[i] + sum(r[i][k] * local[k] for k in range(3)) for i in range(3)]
            for at in E_MASS_CENTRES:
                memory.write_bytes(entity + at, struct.pack(">3f", *centre))
            memory.write_bytes(entity + E_SPIN, struct.pack(">3f", 0.0, 0.0, 0.0))
            memory.write_f32(entity + E_DELTA_ANGLE, 0.0)
        for index in range(3):                       # no spin left to turn him away from it the next frame
            memory.write_f32(link + BODY_SPIN + 4 * index, 0.0)
        controller = game.pointer(link + CONTROLLER)
        for base in (link + MATRIX, (controller + CONTROLLER_MATRIX) if controller else None):
            if base is None or not memory.is_valid_address(base, 48):
                continue
            for i in range(3):
                for j in range(3):
                    memory.write_f32(base + 16 * i + 4 * j, r[i][j])
        return entity is not None

    def set_body_lock(self, angle):
        """Body lock: his main body turned `angle` degrees (90: on his side, 180: upside down; rolled about the way
        he faces) and kept there every frame (update_body_lock). None / 0: off. At 180 the game never turns him
        back; at other angles its pull is undone every frame."""
        angle = float(angle or 0.0)
        self.body_lock = angle if angle > 0.0 else 0.0
        self.upside_down = self.body_lock >= 180.0
        if not self.body_lock:
            self._locked_rotation = None
            self.hold_matrix(None)
            return
        link = self.player()
        if not link:
            self.body_lock, self.upside_down = 0.0, False
            raise RuntimeError("Link was not found")
        yaw = memory.read_f32(link + FACING)
        self._locked_rotation = self.flip_rotation(self.body_lock, yaw - 90.0, yaw)
        found = self.write_rotation(self._locked_rotation)
        self.hold_matrix(self._locked_rotation)
        if not found:
            raise RuntimeError("his physics body was not found: only his matrix was turned")

    def hold_matrix(self, r):
        """Rewrite his matrix (and the physics controller's copy, zero +0x268) to rotation `r` every time the game
        copies his body into it (HOLD_AT), for Link only; None removes the hook. Skipped on a Cemu without patch
        hooks (the body is still put back once a frame)."""
        hook = getattr(self, "_hold", None)
        if r is None:
            if hook is not None:
                try:
                    hook.set(self._hold_player, None)
                    hook.remove()
                except RuntimeError:
                    pass
                self._hold = None
            return
        link = self.player()
        if not link or not hasattr(memory, "add_patch_hook"):
            return
        if hook is None:
            hook = self._hold = memory.add_patch_hook(HOLD_AT, HOLD_REGISTER, expected_opcode=HOLD_OPCODE)
        elif getattr(self, "_hold_player", None) not in (None, link):
            hook.set(self._hold_player, None)
        self._hold_player = link
        entries = [(MATRIX + 16 * i + 4 * j, r[i][j]) for i in range(3) for j in range(3)]
        controller = game.pointer(link + CONTROLLER)
        if controller:
            entries += [((controller + CONTROLLER_MATRIX - link + 16 * i + 4 * j) & 0xFFFFFFFF, r[i][j])
                        for i in range(3) for j in range(3)]
        entries += [(BODY_SPIN + 4 * i, 0.0) for i in range(3)]
        hook.set(link, entries, absolute=True)

    def flip_upside_down(self, lift=FLIP_LIFT):
        """Once: turn Link exactly upside down (rolled about the way he faces) and lift him `lift` m so he does not
        end up in the ground. Not kept: 180 is the angle the game does not turn him back from by itself, and
        anything that turns him (a hit, a climb) is left to work. A body lock is released first."""
        link = self.player()
        if not link:
            raise RuntimeError("Link was not found")
        if getattr(self, "body_lock", 0.0):
            self.set_body_lock(0.0)
        yaw = memory.read_f32(link + FACING)
        entity = self.main_body()
        if entity is not None:
            y = memory.read_f32(entity + E_TRANSLATION + 4)
            memory.write_f32(entity + E_TRANSLATION + 4, y + lift)     # write_rotation moves the mass centres too
        controller = game.pointer(link + CONTROLLER)
        for base in (link + MATRIX, (controller + CONTROLLER_MATRIX) if controller else None):
            if base is not None and memory.is_valid_address(base, 48):
                memory.write_f32(base + 0x1C, memory.read_f32(base + 0x1C) + lift)   # row 1, translation: y
        self.write_rotation(self.flip_rotation(180.0, yaw - 90.0, yaw))
        if entity is None:
            raise RuntimeError("his physics body was not found: only his matrix was turned")

    def set_upside_down(self, on):
        if on:
            self.flip_upside_down()

    def update_body_lock(self):
        """Every frame while locked: put him back if anything turned him or left him a spin."""
        target = getattr(self, "_locked_rotation", None)
        if not getattr(self, "body_lock", 0.0) or target is None:
            return
        if getattr(self, "_hold", None) is not None and getattr(self, "_hold_player", None) != self.player():
            self.hold_matrix(target)                                     # Link was made again (a load)
        want = (target[0][1], target[1][1], target[2][1])                # the locked up axis
        entity = self.main_body()
        if entity is not None:
            m = game.floats(entity + E_ROTATION, 12)
            up = (m[4], m[5], m[6])                                      # Havok column 1
            spin = game.floats(entity + E_SPIN, 3)
            still = not any(abs(v) > 1e-5 for v in spin)
        else:
            link = self.player()
            m = game.floats(link + MATRIX, 12) if link else None
            if not m:
                return
            up, still = (m[1], m[5], m[9]), True
        dot = sum(a * b for a, b in zip(up, want)) / (math.sqrt(sum(v * v for v in up)) or 1.0)
        if still and math.degrees(math.acos(max(-1.0, min(1.0, dot)))) < UPSIDE_TOLERANCE:
            return
        self.write_rotation(target)

    update_upside_down = update_body_lock

    def set_body_flip(self, flip=None, direction=None):
        """Turn Link's whole body: `flip` degrees from upright (0 - 180) with his head toward yaw `direction`, his
        facing yaw (player +0x19D4) kept; either left out keeps the current one. Written to his matrix (player
        +0x1F8), the physics controller's copy (+0x80) and his main Havok body (write_rotation), spin zeroed. The
        game turns him from there (back upright, except from exactly 180), so hold it with X."""
        link = self.player()
        current = self.body_flip()
        if not link or current is None:
            raise RuntimeError("Link was not found")
        flip = current[0] if flip is None else max(0.0, min(180.0, float(flip)))
        direction = current[1] if direction is None else float(direction)
        self.write_rotation(self.flip_rotation(flip, direction, memory.read_f32(link + FACING)))

    def surf_object(self):
        """Link's surf physics object (player +0x1328 -> +0x6C), or None."""
        link = self.player()
        controller = game.pointer(link + CONTROLLER) if link else None
        surf = game.pointer(controller + SURF_OBJECT) if controller else None
        if not surf or not memory.is_valid_address(surf, 0x148) or memory.read_u32(surf) != SURF_VTABLE:
            return None
        return surf

    def character_havok(self):
        """The SurfingCharacter rigid body's Havok body (surf object +0x8 -> +0x4), checked by its rotation's unit
        columns, or None."""
        surf = self.surf_object()
        rigid = game.pointer(surf + CHARACTER) if surf else None
        havok = game.pointer(rigid + HAVOK) if rigid else None
        if not havok or not memory.is_valid_address(havok + HK_ROTATION, HK_SAVED_SPIN_CAP + 1 - HK_ROTATION):
            return None
        m = game.floats(havok + HK_ROTATION, 12)
        columns = (m[0:3], m[4:7], m[8:11])
        if not all(math.isfinite(v) for v in m) or any(abs(sum(c * c for c in col) - 1.0) > 0.02 for col in columns):
            return None
        return havok

    def board(self):
        """Everything the world view draws of the SurfingCharacter rigid body (the shield-surf board), or None:
        rotation columns, position, centre of mass, linear / angular velocity, collision shape, the surf pose's up
        and the spin cap (rad/s)."""
        havok = self.character_havok()
        if not havok:
            return None
        m = game.floats(havok + HK_ROTATION, 12)
        board = dict(columns=(m[0:3], m[4:7], m[8:11]), position=game.floats(havok + HK_POSITION, 3),
                     centre=game.floats(havok + HK_MASS_CENTRE, 3), velocity=game.floats(havok + HK_VELOCITY, 3),
                     spin=game.floats(havok + HK_SPIN, 3), radius=game.floats(havok + HK_RADIUS, 1)[0],
                     shape=self.board_shape(havok), pose_up=self.stored_normal(), cap=None)
        if not all(math.isfinite(v) for key in ("position", "centre", "velocity", "spin") for v in board[key]):
            return None
        degrees = self.cap_degrees(memory.read_u8(havok + HK_SPIN_CAP))
        if degrees is not None:
            board["cap"] = math.radians(degrees) / STEP
        return board

    @staticmethod
    def board_shape(havok):
        """The board's collision shape in its own space: ("capsule", radius, a, b), ("sphere", radius),
        ("box", radius, half extents) or None for another kind."""
        shape = game.pointer(havok + HK_SHAPE)
        if not shape or not memory.is_valid_address(shape, 0x40):
            return None
        kind = memory.read_u8(shape + 0x8)
        radius = game.floats(shape + 0x10, 1)[0]
        if not (math.isfinite(radius) and 0.0 <= radius < 100.0):
            return None
        if kind == SHAPE_SPHERE:
            return ("sphere", radius)
        if kind == SHAPE_CAPSULE:
            a, b = game.floats(shape + 0x20, 3), game.floats(shape + 0x30, 3)
            if all(math.isfinite(v) and abs(v) < 100.0 for v in (*a, *b)):
                return ("capsule", radius, a, b)
        if kind == SHAPE_BOX:
            half = game.floats(shape + 0x20, 3)
            if all(math.isfinite(v) and 0.0 <= v < 100.0 for v in half):
                return ("box", radius, half)
        return None

    def stored_spin(self):
        """(degrees a frame, direction it tips the board toward) of the frozen board's spin, or None."""
        havok = self.character_havok()
        if not havok:
            return None
        x, y, z = game.floats(havok + HK_SPIN, 3)
        if not all(math.isfinite(v) for v in (x, y, z)):
            return None
        speed = math.sqrt(x * x + y * y + z * z)
        direction = math.degrees(math.atan2(-z, x)) if math.hypot(x, z) > 1e-5 else 0.0
        return math.degrees(speed * STEP), direction

    def spin_vector(self):
        """The board's angular velocity (rad/s, world x y z), or None."""
        havok = self.character_havok()
        if not havok:
            return None
        spin = game.floats(havok + HK_SPIN, 3)
        return spin if all(math.isfinite(v) for v in spin) else None

    def write_spin(self, spin):
        """Write the board's spin (rad/s, x y z); False when the board is not loaded. While surfing it changes the
        surf's own physics."""
        havok = self.character_havok()
        if not havok:
            return False
        for axis, value in enumerate(spin):
            memory.write_f32(havok + HK_SPIN + 4 * axis, value)
        return True

    def set_stored_spin(self, speed=None, direction=None):
        """Write the stored spin (either part; the other is kept): degrees it turns the board a frame, and the yaw it
        tips it toward (0: +Z, 90: +X)."""
        if self.character_havok() is None:
            raise RuntimeError("Link's surf board is not loaded")
        current = self.stored_spin() or (0.0, 0.0)
        speed = current[0] if speed is None else max(0.0, min(SPIN_LIMIT, float(speed)))
        direction = current[1] if direction is None else wrap(float(direction))
        rate, d = math.radians(speed) / STEP, math.radians(direction)
        spin = (rate * math.cos(d), 0.0, -rate * math.sin(d))      # turning about this tips up toward (sin d, 0, cos d)
        self.write_spin(spin)
        cap = self.spin_cap()
        capped = cap is not None and speed > cap
        return f"Stored surf spin set to {speed:.1f} deg a frame toward {direction:+.1f} deg" + (
            f" (the spin cap clamps it to {cap:.1f})" if capped else "")

    def board_velocity(self):
        """The board's speed (m/s, its Havok body's linear velocity +0x3CC), or None."""
        havok = self.character_havok()
        if not havok:
            return None
        velocity = game.floats(havok + HK_VELOCITY, 3)
        return math.sqrt(sum(v * v for v in velocity)) if all(math.isfinite(v) for v in velocity) else None

    def speed_cap(self):
        """The board's Havok max linear velocity in m/s (byte +0x3B6; the game's 0x5A: 17.36), or None."""
        havok = self.character_havok()
        degrees = self.cap_degrees(memory.read_u8(havok + HK_SPEED_CAP)) if havok else None
        return None if degrees is None else math.radians(degrees) / STEP

    def set_board_velocity(self, speed):
        """Write the board's speed (m/s), keeping the way it moves; from still it goes the way the board faces
        (its Z axis, level). Written at any time: while surfing it pushes that surf."""
        havok = self.character_havok()
        if havok is None:
            raise RuntimeError("Link's surf board is not loaded")
        speed = max(0.0, min(VELOCITY_LIMIT, float(speed)))
        velocity = game.floats(havok + HK_VELOCITY, 3)
        length = math.sqrt(sum(v * v for v in velocity))
        if length > 1e-4 and math.isfinite(length):
            way = tuple(v / length for v in velocity)
        else:
            m = game.floats(havok + HK_ROTATION, 12)
            flat = math.hypot(m[8], m[10])
            way = (m[8] / flat, 0.0, m[10] / flat) if flat > 1e-4 else (0.0, 0.0, 1.0)
        for axis in range(3):
            memory.write_f32(havok + HK_VELOCITY + 4 * axis, way[axis] * speed)
        cap = self.speed_cap()
        return f"Board velocity set to {speed:.2f} m/s" + (
            f" (Havok's speed cap clamps it to {cap:.2f} when the board steps)" if cap is not None and speed > cap
            else "")

    @staticmethod
    def cap_degrees(code):
        """deg a frame for an hkUFloat8 byte (the game's own decode table), or None when it cannot be read."""
        at = UFLOAT8_TABLE + 2 * code
        if not memory.is_valid_address(at, 2):
            return None
        entry = memory.read_u16(at)
        rate = struct.unpack(">f", struct.pack(">I", entry * 0x1000 + 0x3B800000))[0] if entry else 0.0
        return math.degrees(rate * STEP)

    def spin_cap_byte(self):
        """The board's Havok max angular velocity byte (hkUFloat8), or None."""
        havok = self.character_havok()
        return memory.read_u8(havok + HK_SPIN_CAP) if havok else None

    def spin_cap(self):
        """The board's spin cap in deg a frame (the game's 0x7F: 387.3; the clamp measured 385.9), or None."""
        code = self.spin_cap_byte()
        return None if code is None else self.cap_degrees(code)

    def set_spin_cap(self, degrees):
        """Set the cap in deg a frame: the byte step at or above it when raising, at or below it when lowering (the
        byte steps are ~7.5% apart). Written to the active and the saved motion."""
        havok, code = self.character_havok(), self.spin_cap_byte()
        current = self.spin_cap()
        if not havok or current is None:
            raise RuntimeError("Link's surf board is not loaded")
        degrees = float(degrees)
        steps = [self.cap_degrees(i) for i in range(256)]
        if degrees > current:
            code = next((i for i, v in enumerate(steps) if v >= degrees), 255)
        elif degrees < current:
            code = max((i for i, v in enumerate(steps) if v <= degrees), default=0)
        memory.write_u8(havok + HK_SPIN_CAP, code)
        memory.write_u8(havok + HK_SAVED_SPIN_CAP, code)
        return f"Spin cap set to {steps[code]:.1f} deg a frame (byte 0x{code:02X}" + (
            ", the game's)" if code == GAME_SPIN_CAP else ")")

    def stored_normal(self):
        """The stored surf pose's up axis (surf object +0x18 matrix, 2nd column), or None."""
        surf = self.surf_object()
        if not surf:
            return None
        m = game.floats(surf + SURF_POSE, 12)
        return (m[1], m[5], m[9]) if all(math.isfinite(v) for v in m) else None

    def stored_tilt(self):
        """(tilt, direction) in degrees of the stored surf pose: tilt of its up axis from straight up, direction the
        yaw it leans toward (0: +Z, 90: +X). None when Link's surf object is not there."""
        normal = self.stored_normal()
        return tilt_of(normal) if normal else None

    def write_tilt(self, tilt, direction):
        """Turn the stored pose (+0x18) to this tilt, keeping the way it faces, and point +0xBC / +0xC8 the same."""
        surf = self.surf_object()
        if surf is None:
            raise RuntimeError("Link's surf object is not loaded")
        t, d = math.radians(tilt), math.radians(direction)
        up = (math.sin(t) * math.sin(d), math.cos(t), math.sin(t) * math.cos(d))
        m = list(game.floats(surf + SURF_POSE, 12))
        ahead = (m[2], m[6], m[10])
        dot = sum(a * b for a, b in zip(ahead, up))
        ahead = tuple(a - dot * b for a, b in zip(ahead, up))
        length = math.sqrt(sum(a * a for a in ahead))
        if not math.isfinite(length) or length < 1e-4:        # facing along the tilt: any level way will do
            ahead = (math.cos(d), 0.0, -math.sin(d)) if t else (0.0, 0.0, 1.0)
            dot = sum(a * b for a, b in zip(ahead, up))
            ahead = tuple(a - dot * b for a, b in zip(ahead, up))
            length = math.sqrt(sum(a * a for a in ahead)) or 1.0
        ahead = tuple(a / length for a in ahead)
        side = (up[1] * ahead[2] - up[2] * ahead[1], up[2] * ahead[0] - up[0] * ahead[2],
                up[0] * ahead[1] - up[1] * ahead[0])                         # X = Y x Z
        for row in range(3):
            m[4 * row], m[4 * row + 1], m[4 * row + 2] = side[row], up[row], ahead[row]
        for index in (0, 1, 2, 4, 5, 6, 8, 9, 10):
            memory.write_f32(surf + SURF_POSE + 4 * index, m[index])
        for base in (SURF_NORMAL, SURF_UP):
            for axis, value in enumerate(up):
                memory.write_f32(surf + base + 4 * axis, value)

    def set_stored_tilt(self, tilt=None, direction=None):
        """Write the stored surf tilt (either part; the other is kept): the next surf snaps to it."""
        current = self.stored_tilt() or (0.0, 0.0)
        tilt = current[0] if tilt is None else max(0.0, min(89.0, float(tilt)))
        direction = current[1] if direction is None else wrap(float(direction))
        self.write_tilt(tilt, direction)
        return f"Stored surf tilt set to {tilt:.1f} deg toward {direction:+.1f} deg"

    def reset_stored_tilt(self):
        """Stand the stored pose straight up, as a normal shield put-away leaves it."""
        self.write_tilt(0.0, 0.0)
        stopped = self.write_spin((0.0, 0.0, 0.0))
        return "Stored surf tilt and spin reset" if stopped else "Stored surf tilt reset (the board is not loaded)"

    def rows(self):
        if self.facing is None:
            return [("Body", "n/a (Link not loaded)")]
        rows = [("Body facing", f"{self.facing:.1f} deg")]
        rows.append(("Moving", f"{self.moving:.1f} deg  {self.speed:.1f} m/s" if self.moving is not None
                     else "standing"))
        if self.drift is not None:
            rows.append(("  drift (facing - moving)", f"{self.drift:+.1f} deg"))
        rows.append(("Tilt", f"pitch {self.pitch:+.1f}  roll {self.roll:+.1f} deg" if self.pitch is not None
                     else "n/a"))
        rows.append(("Body lean (+0x19E4)", f"{self.lean:+.1f}"))
        return rows
