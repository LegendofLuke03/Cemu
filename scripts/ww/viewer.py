"""World view for the controller menu: collision mesh, colliders, actor culling and a free camera, drawn over the
game with cemu.overlay meshes. A compact take on collision_viewer.py, driven by plain settings
(see WorldView.settings) instead of a settings window, so the menu can toggle everything from the
pad. Colours and mesh groups follow the Collision Viewer.

Culling: each cull-checked actor's cull box or sphere (ww/cull.py), mint green when the game drew it
this frame and rose red when it did not (the Collision Viewer's green / red, in off shades so they do
not blend with the walls and slopes).

Triggers (the Collision Viewer's trigger view, ww/triggers.py and ww/load_zones.py): load zones
(ScnChg boxes, plus collision floors whose Ti record names an exit, as 400-unit-tall volumes) in
magenta, event areas in yellow, switch areas in blue and other tag areas in lime, with fills, opacity,
"on top" and names.

Draw radius ("radius", 0 = everything): collision triangles, collider labels, culling names and
trigger names are only drawn within this distance of the camera drawing the overlay.

Free camera: left stick moves, right stick looks, ZR / ZL rise / sink, hold R to go faster. While it
is on and the menu is closed, the pad is held neutral for the game (Link stands still) unless
"Free cam: Link keeps control" is set; the camera reads the physical pad, GamePad or Pro Controller.

The free camera moves the GAME's camera: d_camera's draw (camera_draw_maybe 0x024FFC40) builds the
view with a lookAt (0x025F1EAC, called at 0x024FFD78) from the camera process in r30: eye +0xDC,
center +0xE8, up +0xF4, bank s16 +0x100, view matrix out +0x144, which it then copies to j3dSys
(0x104B45F8). An absolute patch hook on 0x024FFD64 (lha r7,0x100(r30), opcode 0xA8FE0100) sets eye,
center and up just before that call, so the picture, culling and the overlay projection all follow.
Builds without absolute patch hooks fall back to moving only the overlay's drawing camera.

Culling at the game camera ("freecam_game_cull"): moving the game camera also moves what the game
culls, since actor culling (fopAc_Draw 0x025D4654 -> its cull check 0x025D6CE8) tests each actor's
cull box / sphere in two stages:
  1. J3DUClipper (0x1048CFF0) against j3dSys's view matrix (0x104B45F8, also the render view);
  2. only when stage 1 says "outside": the shadow layer's agl::sdw::DepthShadow box / sphere test
     (layer *(*(*0x101F95D0 + 0x1024)) + 0x610, member pointers at +0x1CC / +0x1D4 -> 0x027991D0 /
     0x027993A4), which keeps an off-screen actor drawn while it casts into a shadow cascade
     (cascade count: DepthShadow +0x254).
CullFrustum keeps both at the game camera: a patch hook where the cull check has formed the j3dSys
pointer (0x025D6D18, r3 = 0x104B45F8) writes the game camera's view matrix there and sets the cascade
count to 0, and one on each of its eight exits (`lmw r25`, r25 = the clipper 0x1048CFF0) writes the
free camera's view matrix and the cascade count back, so the picture still renders from the free
camera. The game camera's own eye / center / up come from its dCamera_c (camera + 0x248): center
+0x258 + shake +0x7B4, eye +0x264 + shake +0x7C0, up +0x270, which camera execute (FUN_024F8430)
copies to the view fields the free camera overwrites. Cutscene cameras and bank roll are not
followed. Off-screen actors the game would draw only for their shadows count as culled here.
"""
from array import array
import math

from cemu import controller, overlay
from . import collision, colliders, cull, draw, freecam, load_zones, memory, process, triggers
from .actors import Player
from .camera import Projector

C_GROUND, C_WALL, C_WALL_VERTICAL = 0xFF6B6F76, 0xFF45D76B, 0xFF1E6B36
C_SLOPE, C_ROOF, C_MOVEBG = 0xFFFF4D4D, 0xFF4F91FF, 0xFFC77DFF
C_PUSH, C_PUSH_LINK, C_ATTACK, C_TARGET = 0xFF65E6C3, 0xFF8FD3FF, 0xFFFFA347, 0xFF5CA8FF
T_ATTACK, T_TARGET, T_PUSH = 0xFFFF8A00, 0xFF2EB8FF, 0xFF1AFFD1
T_ATTACK_INFO, T_TARGET_INFO = 0xFFFF4D1A, 0xFF5C6BFF          # as in the Collision Viewer
G_GROUND, G_WALL, G_ROOF, G_MOVE, G_WIRE, G_MOVE_WIRE = 0, 1, 2, 3, 5, 6
G_COLLIDERS, G_COLLIDER_FILL = 9, 10
G_CULL, G_CULL_FILL = 7, 11
# Culling: the Collision Viewer's green (drawn) / red (not drawn), in off shades (mint, rose) so they
# stay apart from the green walls and red slopes.
T_CULL_VISIBLE, T_CULL_HIDDEN = 0xFF7DFFB5, 0xFFFF8FAA
C_CULL_VISIBLE, C_CULL_HIDDEN = 0xFF5FFFA0, 0xCCFF7A9C
# Triggers, as in the Collision Viewer: lines in triggers.COLORS, names in these.
T_TRIGGER = {"load": 0xFFFF3DFF, "event": 0xFFFFE01A, "switch": 0xFF3D9BFF, "other": 0xFF7CFF3A}
G_TRIGGER_FILL, G_TRIGGER_LINES = 4, 8
TRIGGER_REFRESH = 6              # frames between re-reading tag actors
EMPTY = array("I", [0])
DEAD = 0.15
CAMERA_HOOK, CAMERA_OPCODE, CAMERA_REGISTER = 0x024FFD64, 0xA8FE0100, 30
EYE, CENTER, UP = 0xDC, 0xE8, 0xF4
BANK = 0x100                     # s16 roll; the free camera holds it at 0
CAMERA_PROCS = (476, 477)        # CAMERA, CAMERA2 (hd_procs.json)
BODY_CENTER, BODY_EYE, BODY_UP = 0x258, 0x264, 0x270
SHAKE_CENTER, SHAKE_EYE = 0x7B4, 0x7C0
CULL_ENTER, CULL_ENTER_OPCODE, CULL_ENTER_REGISTER = 0x025D6D18, 0x40820020, 3
CULL_EXITS = (0x025D6EC4, 0x025D6F10, 0x025D7064, 0x025D70B0, 0x025D721C, 0x025D7268, 0x025D7330, 0x025D742C)
CULL_EXIT_OPCODE, CULL_EXIT_REGISTER = 0xBB2100BC, 25
J3D_VIEW, CLIPPER = 0x104B45F8, 0x1048CFF0
RENDERER, LAYER_BUFFER, DEPTH_SHADOW, CASCADES = 0x101F95D0, 0x1024, 0x610, 0x254
MASK = 0xFFFFFFFF


class GameCamera:
    """Places the game's camera through an absolute patch hook in its draw (see the module notes)."""

    def __init__(self):
        self.hook = None
        self.error = ""
        self.cameras = []
        self.found_at = -1000

    def available(self):
        if self.error:
            return False
        if self.hook is None:
            try:
                self.hook = memory.add_patch_hook(CAMERA_HOOK, CAMERA_REGISTER, expected_opcode=CAMERA_OPCODE)
            except (AttributeError, RuntimeError, ValueError) as error:
                self.error = str(error)
                return False
            try:
                self.hook.set(0, None, absolute=True)        # does this build know absolute writes?
            except TypeError:
                self.error = "this Cemu build has no absolute patch hooks; rebuild Cemu"
                self.release()
                return False
        return True

    def find(self, frame):
        """The live camera processes (re-read every 60 frames: a stage load makes new ones)."""
        if frame - self.found_at >= 60 or not self.cameras:
            self.found_at = frame
            cameras = [p["address"] for p in process.processes()
                       if p["proc"] in CAMERA_PROCS and p["lifecycle"] == "active"]
            for old in set(self.cameras) - set(cameras):
                self._clear(old)
            self.cameras = cameras
        return self.cameras

    def look(self, camera):
        """(eye, center) the game last used for this camera process, or None."""
        if not memory.is_valid_address(camera + EYE, 0x24):
            return None
        eye = tuple(memory.read_f32(camera + EYE + 4 * i) for i in range(3))
        center = tuple(memory.read_f32(camera + CENTER + 4 * i) for i in range(3))
        if not all(math.isfinite(v) and abs(v) < 1e7 for v in eye + center) or eye == center:
            return None
        return eye, center

    def place(self, frame, eye, center):
        """Set every live camera's eye / center / up; False when no camera process is loaded."""
        cameras = self.find(frame)
        values = [(EYE + 4 * i, eye[i]) for i in range(3)] + [(CENTER + 4 * i, center[i]) for i in range(3)]
        values += [(UP, 0.0), (UP + 4, 1.0), (UP + 8, 0.0), (BANK, 0, 2)]
        for camera in cameras:
            self.hook.set(camera, values, absolute=True)
        return bool(cameras)

    def _clear(self, camera):
        try:
            self.hook.set(camera, None)
        except (KeyError, RuntimeError):
            pass

    def release(self):
        if self.hook is not None:
            for camera in self.cameras:
                self._clear(camera)
            try:
                self.hook.remove()
            except (KeyError, RuntimeError):
                pass
        self.hook, self.cameras = None, []


def _vec(address):
    return tuple(memory.read_f32(address + 4 * i) for i in range(3))


def _sane(*vectors):
    return all(math.isfinite(v) and abs(v) < 1e7 for vector in vectors for v in vector)


def look_at(eye, center, up=(0.0, 1.0, 0.0)):
    """The 3x4 view matrix (row-major, 12 floats) C_MTXLookAt / sead::LookAtCamera build, or None."""
    z = [eye[i] - center[i] for i in range(3)]
    length = math.sqrt(sum(c * c for c in z))
    if length < 1e-6:
        return None
    z = [c / length for c in z]
    x = [up[1] * z[2] - up[2] * z[1], up[2] * z[0] - up[0] * z[2], up[0] * z[1] - up[1] * z[0]]
    length = math.sqrt(sum(c * c for c in x))
    if length < 1e-6:
        return None
    x = [c / length for c in x]
    y = [z[1] * x[2] - z[2] * x[1], z[2] * x[0] - z[0] * x[2], z[0] * x[1] - z[1] * x[0]]
    out = []
    for row in (x, y, z):
        out += [row[0], row[1], row[2], -sum(row[i] * eye[i] for i in range(3))]
    return out


def game_look(camera):
    """(eye, center, up) the game camera itself wants, from its dCamera_c (see the module notes)."""
    eye = tuple(a + b for a, b in zip(_vec(camera + BODY_EYE), _vec(camera + SHAKE_EYE)))
    center = tuple(a + b for a, b in zip(_vec(camera + BODY_CENTER), _vec(camera + SHAKE_CENTER)))
    up = _vec(camera + BODY_UP)
    if not _sane(eye, center, up) or eye == center or not any(up):
        return None
    return eye, center, up


class CullFrustum:
    """Keeps actor culling at the game camera while the free camera moves the picture (module notes)."""

    def __init__(self):
        self.enter = None
        self.exits = []
        self.error = ""
        self.cascades = 3
        self.game = None             # last good (eye, center, up) of the game camera
        self.active = False
        self.drain = 0               # frames the exits keep restoring after the entry hook is cleared

    def available(self):
        if self.error:
            return False
        if self.enter is None:
            try:
                self.enter = memory.add_patch_hook(CULL_ENTER, CULL_ENTER_REGISTER, expected_opcode=CULL_ENTER_OPCODE)
                self.exits = [memory.add_patch_hook(a, CULL_EXIT_REGISTER, expected_opcode=CULL_EXIT_OPCODE)
                              for a in CULL_EXITS]
                # a far, wrapping offset (refused by builds that limit patches to +0x10000), keyed on
                # object 0, which r25 never holds there, so nothing is written
                self.exits[0].set(0, [((J3D_VIEW - CLIPPER) & MASK, 1.0)], absolute=True)
                self.exits[0].set(0, None)
            except TypeError:
                self.error = "this Cemu build has no absolute patch hooks; rebuild Cemu"
            except (AttributeError, RuntimeError, ValueError) as error:
                self.error = ("this Cemu build limits patch offsets; rebuild Cemu"
                              if isinstance(error, ValueError) else str(error))
            if self.error:
                self.release()
                return False
        return True

    def _cascade_count(self):
        """Address of the shadow cascade count (DepthShadow +0x254), or None."""
        renderer = memory.read_pointer(RENDERER, LAYER_BUFFER + 4)
        buffer = memory.read_pointer(renderer + LAYER_BUFFER, 4) if renderer else None
        layer = memory.read_pointer(buffer, DEPTH_SHADOW + CASCADES + 4) if buffer else None
        return layer + DEPTH_SHADOW + CASCADES if layer else None

    def apply(self, camera, eye, center):
        """Cull from `camera`'s own view while the picture renders from (eye, center)."""
        look = game_look(camera)
        if look is not None:
            self.game = look
        free = look_at(eye, center)
        game = look_at(*self.game) if self.game else None
        if free is None or game is None:
            self.clear()
            return False
        enter = [(4 * i, game[i]) for i in range(12)]
        leave = [(((J3D_VIEW - CLIPPER) + 4 * i) & MASK, free[i]) for i in range(12)]
        count = self._cascade_count()
        if count is not None:
            current = memory.read_s32(count)
            if 0 < current <= 8:
                self.cascades = current      # the game's own count (never read while ours is 0)
            enter.append(((count + 2 - J3D_VIEW) & MASK, 0, 2))
            leave.append(((count + 2 - CLIPPER) & MASK, self.cascades & 0xFFFF, 2))
        for hook in self.exits:              # restore first, so an entry never runs without its exit
            hook.set(CLIPPER, leave, absolute=True)
        self.enter.set(J3D_VIEW, enter, absolute=True)
        self.active, self.drain = True, 10
        return True

    def clear(self):
        """Back to culling from the rendered view (the exits keep restoring for a few frames)."""
        if self.enter is not None and self.active:
            self.enter.set(J3D_VIEW, None)
        self.active = False
        if self.drain > 0:
            self.drain -= 1
            if self.drain == 0:
                for hook in self.exits:
                    hook.set(CLIPPER, None)

    def release(self):
        for hook in ([self.enter] if self.enter else []) + self.exits:
            try:
                hook.remove()
            except (KeyError, RuntimeError):
                pass
        self.enter, self.exits, self.active, self.drain = None, [], False, 0


def _fill_color(mesh, index, cls):
    if cls == "ground":
        return C_GROUND
    if cls == "slope":
        return C_SLOPE
    if cls == "roof":
        return C_ROOF
    return C_WALL_VERTICAL if abs(mesh["normals"][index][1]) <= 0.001 else C_WALL


class WorldView:
    def __init__(self):
        self.settings = dict(
            collision=False, movebg=True, filled=True, wireframe=True, fill_opacity=0.45, wire_opacity=0.8,
            radius=0.0, max_triangles=20000,
            colliders=False, attack=True, target=True, push=True, collider_fill=True,
            attack_info=True, attack_names=True, target_info=False, target_names=True, push_names=True,
            culling=False, cull_visible=True, cull_hidden=True, cull_names=False, cull_fill=True,
            cull_fill_opacity=0.1,
            triggers=False, trigger_load=True, trigger_load_floors=True, trigger_event=True,
            trigger_switch=False, trigger_other=False, trigger_fill=True, trigger_opacity=0.1,
            trigger_on_top=True, trigger_names=True,
            freecam=False, freecam_speed=40.0, freecam_link_control=False, freecam_game_cull=True,
            hide_game=False, flip_y=False, render_through=True)
        self.snapshot = None
        self.keys = {}
        self.active = False
        self.free = dict(eye=None, yaw=0.0, pitch=0.0)
        self.message = ""
        self.game_camera = GameCamera()
        self.cull_frustum = CullFrustum()
        self.cull = []                  # last read cull volumes
        self.cull_frame = -1000
        self.cull_fill_key = None
        self.cull_info = ""
        self.trigger_list = []          # last read: (kind, category, position, value, extra, actor)
        self.trigger_frame = -1000
        self.trigger_key = None
        self.trigger_info = ""
        self.zones, self.zone_key, self.zone_snapshot, self.zone_frame = [], None, None, -1000
        self.occluder_key, self.occluder_snapshot, self.occluder_frame = None, None, -1000

    # ---------------------------------------------------------------- settings
    def get(self, name):
        return self.settings[name]

    def set(self, name, value):
        self.settings[name] = value
        if name in ("collision", "movebg", "filled", "wireframe"):
            self.keys.clear()                       # rebuild the collision mesh
        if name == "freecam":
            self.free["eye"] = None                 # start from the game camera
            if not value:
                self.game_camera.release()          # the game's own camera again
                self.cull_frustum.clear()

    def reset_freecam(self):
        self.free["eye"] = None
        return "Free cam moved to the game camera"

    def wants_pad(self, menu_open):
        """True while the free cam drives from the pad and the game should not see it."""
        s = self.settings
        return s["freecam"] and not menu_open and not s["freecam_link_control"]

    # ---------------------------------------------------------------- collision mesh
    def _build(self, movable):
        s = self.settings
        fills = {group: (array("f"), array("I")) for group in (G_GROUND, G_WALL, G_ROOF, G_MOVE)}
        wires, wire_colors = array("f"), array("I")
        meshes = self.snapshot["meshes"].values() if s["collision"] and (s["movebg"] or not movable) else ()
        for mesh in meshes:
            if mesh["is_movebg"] != movable:
                continue
            verts = mesh["verts"]
            for index, tri in enumerate(mesh["tris"]):
                cls = collision.surface_class(mesh, index)
                a, b, c = verts[tri[0]], verts[tri[1]], verts[tri[2]]
                color = C_MOVEBG if movable else _fill_color(mesh, index, cls)
                if s["filled"]:
                    group = G_MOVE if movable else {"ground": G_GROUND, "slope": G_GROUND, "wall": G_WALL,
                                                    "roof": G_ROOF}[cls]
                    positions, colors = fills[group]
                    positions.extend(a + b + c)
                    colors.append(color)
                if s["wireframe"]:
                    wires.extend(a + b + b + c + c + a)
                    wire_colors.extend((color, color, color))
        for group in ((G_MOVE,) if movable else (G_GROUND, G_WALL, G_ROOF)):
            positions, colors = fills[group]
            overlay.mesh(group, positions, colors if len(colors) else EMPTY)
        draw.mesh(G_MOVE_WIRE if movable else G_WIRE, wires, wire_colors if len(wire_colors) else EMPTY,
                  lines=True, thickness=1.0, opacity=self.settings["wire_opacity"])

    def _collision(self, frame):
        if not self.settings["collision"]:
            if self.keys.get("static") != "off":
                self.snapshot = self.snapshot or dict(meshes={})
                self._build(False)
                self._build(True)
                self.keys = dict(static="off", move="off")
            return
        if self.snapshot is None or frame % 4 == 0:
            self.snapshot = collision.read_collision(self.snapshot)
        meshes = self.snapshot["meshes"].values()
        static = tuple(sorted((m["slot"], m["bgw"], m["v_tbl"], m["t_num"]) for m in meshes if not m["is_movebg"]))
        moving = tuple(sorted((m["slot"], m["bgw"], m["vertex_probe"]) for m in meshes if m["is_movebg"]))
        if self.keys.get("static") != static:
            self._build(False)
            self.keys["static"] = static
        if self.keys.get("move") != moving:
            self._build(True)
            self.keys["move"] = moving

    # ---------------------------------------------------------------- colliders
    def _colliders(self, camera):
        s = self.settings
        lines, line_colors = array("f"), array("I")
        fills, fill_colors = array("f"), array("I")
        if s["colliders"]:
            roles = (("at", s["attack"], C_ATTACK, T_ATTACK), ("tg", s["target"], C_TARGET, T_TARGET),
                     ("co", s["push"], C_PUSH, T_PUSH))
            try:
                link = Player().base
            except RuntimeError:
                link = 0
            found = colliders.read_colliders()
            for record in found["colliders"].values():
                match = next(((c, t) for role, on, c, t in roles if on and role in record["roles"]), None)
                if match is None:
                    continue
                color, text_color = match
                if color == C_PUSH and record["owner"] == link:
                    color = C_PUSH_LINK
                flat, count = colliders.wire_positions(record)
                lines.extend(flat)
                line_colors.extend([color] * count)
                if s["collider_fill"]:
                    flat, count = colliders.fill_positions(record)
                    fills.extend(flat)
                    fill_colors.extend([color] * count)
                labels = self._collider_labels(record)
                if labels and self._in_radius(camera, record["shape"]["center"]):
                    point = camera.project(*record["shape"]["center"])
                    if point is not None and camera.on_screen(point):
                        for index, (color, text) in enumerate(labels):
                            draw.text((point[0] + 4, point[1] - 15 * (len(labels) - index)), color, text[:60], 13)
        draw.mesh(G_COLLIDERS, lines, line_colors if len(line_colors) else EMPTY, lines=True, on_top=True,
                  thickness=1.5, opacity=1.0)
        if draw.GROUP_STYLE:
            draw.mesh(G_COLLIDER_FILL, fills, fill_colors if len(fill_colors) else EMPTY, on_top=True,
                      opacity=0.12)

    def _in_radius(self, camera, point):
        """Within the draw radius of the camera drawing the overlay (radius 0: everywhere)."""
        radius = self.settings["radius"]
        if radius <= 0:
            return True
        eye = camera.camera_position()
        return sum((point[i] - eye[i]) ** 2 for i in range(3)) <= radius * radius

    def _collider_labels(self, record):
        """Label lines over a collider, as the Collision Viewer draws them: attack info (damage type and
        DMG), attack / target / push owner names and target info, each with its own toggle."""
        s = self.settings
        roles = record["roles"]
        lines = []
        attack = "at" in roles and s["attack"]
        if attack:
            if s["attack_info"]:
                lines.append((T_ATTACK_INFO, ("/".join(colliders.attack_type_names(record["at_type"])) or "NONE")
                              + f"  DMG {record['at_power']}"))
            if s["attack_names"]:
                lines.append((T_ATTACK, colliders.owner_label(record)))
        if "tg" in roles and s["target"]:
            if s["target_info"]:
                lines.append((T_TARGET_INFO, colliders.target_type_name(record["tg_type"])))
            if s["target_names"] and not (attack and s["attack_names"]):
                lines.append((T_TARGET, colliders.owner_label(record)))
        if "co" in roles and s["push"] and s["push_names"] and not lines:
            lines.append((T_PUSH, colliders.owner_label(record)))
        return lines

    # ---------------------------------------------------------------- render through collision
    def _occluder(self, frame):
        """With "render_through" off, the collision triangles hide whatever overlay is behind them
        (colliders, triggers, cull volumes and collision wireframes alike), also while the collision
        view is off. Returns whether the camera should occlude."""
        if self.settings["render_through"] or not draw.OCCLUSION:
            if self.occluder_key is not None and draw.OCCLUSION:
                overlay.mesh_occluder(array("f"))
            self.occluder_key, self.occluder_snapshot = None, None
            return False
        snapshot = self.snapshot if self.settings["collision"] and self.snapshot else None
        if snapshot is None:
            if self.occluder_snapshot is None or frame - self.occluder_frame >= 4:
                self.occluder_frame = frame
                try:
                    self.occluder_snapshot = collision.read_collision(self.occluder_snapshot)
                except (RuntimeError, ValueError):
                    return self.occluder_key is not None
            snapshot = self.occluder_snapshot
        meshes = list(snapshot["meshes"].values())
        key = tuple(sorted((m["slot"], m["bgw"], m.get("v_tbl"), m.get("t_num"), m.get("vertex_probe")) for m in meshes))
        if key != self.occluder_key:
            self.occluder_key = key
            positions = array("f")
            for mesh in meshes:
                verts = mesh["verts"]
                for tri in mesh["tris"]:
                    positions.extend(verts[tri[0]] + verts[tri[1]] + verts[tri[2]])
            overlay.mesh_occluder(positions)
        return True

    # ---------------------------------------------------------------- triggers
    def _load_floors(self, frame):
        """Exit floors from the collision meshes (the collision view's snapshot, or our own while it is off)."""
        s = self.settings
        if not (s["triggers"] and s["trigger_load"] and s["trigger_load_floors"]):
            self.zones, self.zone_key, self.zone_snapshot = [], None, None
            return
        snapshot = self.snapshot if s["collision"] and self.snapshot else None
        if snapshot is None:
            if self.zone_snapshot is None or frame - self.zone_frame >= 30:
                self.zone_frame = frame
                self.zone_snapshot = collision.read_collision(self.zone_snapshot)
            snapshot = self.zone_snapshot
        meshes = snapshot["meshes"].values()
        key = tuple(sorted((m["slot"], m["bgw"], m.get("v_tbl"), m.get("t_num"), m.get("vertex_probe")) for m in meshes))
        if key != self.zone_key:
            self.zones = load_zones.zones(meshes)
            self.zone_key = key

    def _triggers(self, camera, frame):
        """Trigger volumes: tag actors re-read every few frames, meshes rebuilt only when they change."""
        s = self.settings
        enabled = tuple(name for name in ("load", "event", "switch", "other") if s["triggers"] and s["trigger_" + name])
        try:
            self._load_floors(frame)
        except (RuntimeError, ValueError) as error:
            self.zones, self.zone_key = [], None
            self.trigger_info = f"load floors unavailable: {error}"[:60]
        if frame - self.trigger_frame >= TRIGGER_REFRESH or self.trigger_key is None:
            self.trigger_frame = frame
            try:
                self.trigger_list = triggers.read_triggers(enabled) if enabled else []
            except (RuntimeError, ValueError) as error:
                self.trigger_list, self.trigger_info = [], f"unavailable: {error}"[:60]
        options = (enabled, s["trigger_fill"], s["trigger_on_top"], round(s["trigger_opacity"], 3))
        key = (options, tuple(t[:5] for t in self.trigger_list), self.zone_key)
        if key != self.trigger_key:
            self.trigger_key = key
            fills, fill_colors = array("f"), array("I")
            lines, line_colors = array("f"), array("I")
            counts = {}
            shapes = [(triggers.COLORS[t[1]], *triggers.geometry(t)) for t in self.trigger_list]
            shapes += [(triggers.COLORS["load"], *load_zones.geometry(zone)) for zone in self.zones]
            for trigger in self.trigger_list:
                counts[trigger[1]] = counts.get(trigger[1], 0) + 1
            if self.zones:
                counts["load floor"] = len(self.zones)
            for color, tris, segments in shapes:
                if s["trigger_fill"]:
                    for a, b, c in tris:
                        fills.extend(a + b + c)
                    fill_colors.extend([color | 0xFF000000] * len(tris))
                for a, b in segments:
                    lines.extend(a + b)
                    line_colors.append(color)
            on_top = s["trigger_on_top"]
            if draw.GROUP_STYLE:
                draw.mesh(G_TRIGGER_FILL, fills, fill_colors if len(fill_colors) else EMPTY, on_top=on_top,
                          opacity=s["trigger_opacity"])
            draw.mesh(G_TRIGGER_LINES, lines, line_colors if len(line_colors) else EMPTY, lines=True,
                      on_top=on_top, thickness=1.0, opacity=1.0)
            if s["triggers"]:
                self.trigger_info = ", ".join(f"{counts[n]} {n}" for n in sorted(counts)) or "none shown"
            elif not self.trigger_info.startswith("unavailable"):
                self.trigger_info = ""
        if s["triggers"] and s["trigger_names"]:
            self._trigger_names(camera)

    def _trigger_names(self, camera):
        from .actor import Actor
        labels = []
        for kind, category, position, value, extra, base in self.trigger_list:
            center = position if kind == "box" else (position[0], position[1] + extra * 0.5, position[2])
            try:
                name = Actor(base).label
            except (RuntimeError, ValueError):
                name = f"0x{base:08X}"
            labels.append((center, T_TRIGGER[category], f"{category}: {name}"))
        for zone in self.zones:
            c = zone["center"]
            labels.append(((c[0], c[1] + load_zones.HEIGHT * 0.5, c[2]), T_TRIGGER["load"],
                           f"load: exit {zone['exit_id']} (BG {zone['slot']})"))
        for center, color, text in labels:
            if not self._in_radius(camera, center):
                continue
            point = camera.project(*center)
            if point is not None and camera.on_screen(point):
                draw.text((point[0] + 4, point[1] - 14), color, text[:60], 13)

    # ---------------------------------------------------------------- culling
    def _culling(self, camera, frame):
        """Each cull-checked actor's volume, coloured by the game's own draw verdict this frame."""
        s = self.settings
        lines, line_colors = array("f"), array("I")
        shown_volumes = []
        if s["culling"]:
            if frame - self.cull_frame >= 3 or not self.cull:
                self.cull_frame = frame
                try:
                    self.cull = cull.read_volumes()
                except (RuntimeError, ValueError) as error:
                    self.cull, self.cull_info = [], f"unavailable: {error}"[:60]
            for volume in self.cull:
                if not (s["cull_hidden"] if volume["culled"] else s["cull_visible"]):
                    continue
                shown_volumes.append(volume)
                color = C_CULL_HIDDEN if volume["culled"] else C_CULL_VISIBLE
                for a, b in cull.segments(volume):
                    lines.extend(a + b)
                    line_colors.append(color)
                if s["cull_names"] and self._in_radius(camera, cull.centre(volume)):
                    point = camera.project(*cull.centre(volume))
                    if point is not None and camera.on_screen(point):
                        draw.text((point[0] + 4, point[1] - 6),
                                  T_CULL_HIDDEN if volume["culled"] else T_CULL_VISIBLE, volume["label"][:40], 13)
            hidden = sum(1 for v in self.cull if v["culled"])
            self.cull_info = f"{len(self.cull)} checked: {len(self.cull) - hidden} drawn, {hidden} not drawn"
        else:
            self.cull, self.cull_info = [], ""
        draw.mesh(G_CULL, lines, line_colors if len(line_colors) else EMPTY, lines=True, on_top=True,
                  thickness=1.0, opacity=1.0)
        self._cull_fills(shown_volumes if s["cull_fill"] else [])

    def _cull_fills(self, volumes):
        """Filled cull volumes, re-uploaded only when the volumes or the opacity change."""
        if not draw.GROUP_STYLE:
            return                                # older builds: mesh groups 0-8 only
        key = (tuple((v["actor"], v["culled"], v["kind"], tuple(v.get("corners") or ()), v.get("centre"),
                      v.get("radius")) for v in volumes), round(self.settings["cull_fill_opacity"], 3))
        if key == self.cull_fill_key:
            return
        self.cull_fill_key = key
        positions, colors = array("f"), array("I")
        for volume in volumes:
            color = C_CULL_HIDDEN if volume["culled"] else C_CULL_VISIBLE
            tris = cull.fill_triangles(volume)
            for a, b, c in tris:
                positions.extend(a + b + c)
            colors.extend([color | 0xFF000000] * len(tris))
        draw.mesh(G_CULL_FILL, positions, colors if len(colors) else EMPTY, on_top=True,
                  opacity=self.settings["cull_fill_opacity"])

    # ---------------------------------------------------------------- free camera
    def _start(self, game_camera, frame):
        """Start the free cam where the game camera is looking from."""
        look = None
        if self.game_camera.available():
            cameras = self.game_camera.find(frame)
            look = self.game_camera.look(cameras[0]) if cameras else None
        if look is not None:
            eye, center = look
            d = [center[i] - eye[i] for i in range(3)]
            length = math.sqrt(sum(c * c for c in d)) or 1.0
            forward = [c / length for c in d]
        elif game_camera.valid:
            eye = game_camera.camera_position()
            back = game_camera.view[2][:3]
            forward = (-back[0], -back[1], -back[2])
        else:
            self.free.update(eye=(0.0, 1000.0, 3000.0), yaw=0.0, pitch=-15.0)
            return
        self.free.update(eye=tuple(eye), yaw=math.degrees(math.atan2(-forward[0], -forward[2])),
                         pitch=math.degrees(math.asin(max(-1.0, min(1.0, forward[1])))))

    def _freecam(self, game_camera, pad, drive, frame):
        """Move the free cam from the pad; returns (overlay camera, whether the game camera follows)."""
        free = self.free
        if free["eye"] is None:
            self._start(game_camera, frame)
        proj = game_camera.proj if game_camera.valid else None
        camera = freecam.FreeCamera(free["eye"], free["yaw"], free["pitch"], proj, flip_y=self.settings["flip_y"])
        if drive and pad is not None:
            buttons = pad["buttons"]
            speed = self.settings["freecam_speed"] * (3.0 if buttons & controller.BUTTONS["R"] else 1.0)
            lift = ((1.0 if buttons & controller.BUTTONS["ZR"] else 0.0)
                    - (1.0 if buttons & controller.BUTTONS["ZL"] else 0.0))
            lx, ly = (v if abs(v) > DEAD else 0.0 for v in (pad["left_x"], pad["left_y"]))
            move = [camera.forward[i] * ly + camera.right[i] * lx for i in range(3)]
            move[1] += lift
            free["eye"] = tuple(free["eye"][i] + move[i] * speed for i in range(3))
            rx, ry = (v if abs(v) > DEAD else 0.0 for v in (pad["right_x"], pad["right_y"]))
            free["yaw"] -= rx * 3.0
            free["pitch"] = max(-89.0, min(89.0, free["pitch"] + ry * 2.0))
            camera = freecam.FreeCamera(free["eye"], free["yaw"], free["pitch"], proj, flip_y=self.settings["flip_y"])
        if self.game_camera.available():
            eye = camera.eye
            center = tuple(eye[i] + camera.forward[i] * 1000.0 for i in range(3))
            if self.game_camera.place(frame, eye, center):
                self._cull_at_game(eye, center)
                if game_camera.valid:
                    return game_camera, True    # the game's own view (now the free cam's) drives the overlay
                return camera, False
        self.cull_frustum.clear()
        return camera, False

    def _cull_at_game(self, eye, center):
        """Keep actor culling at the game camera (or let it follow the free camera)."""
        cull = self.cull_frustum
        if not self.settings["freecam_game_cull"] or not self.game_camera.cameras or not cull.available():
            cull.clear()
            return
        try:
            cull.apply(self.game_camera.cameras[0], eye, center)
        except (RuntimeError, ValueError):
            cull.clear()

    def cull_status(self):
        s = self.settings
        if not s["freecam"]:
            return "free cam off"
        if not s["freecam_game_cull"]:
            return "follows the free cam"
        if self.cull_frustum.error:
            return "unavailable: " + self.cull_frustum.error
        if self.cull_frustum.active and self.cull_frustum.game:
            x, y, z = self.cull_frustum.game[0]
            return f"game camera ({x:.0f}, {y:.0f}, {z:.0f})"
        return "waiting for the game camera"

    # ---------------------------------------------------------------- frame
    def update(self, frame, pad=None, menu_open=False):
        """Draw this frame. pad: the merged physical pad (ww.menu.read_pad) used by the free cam."""
        s = self.settings
        on = s["collision"] or s["colliders"] or s["culling"] or s["triggers"] or s["freecam"]
        if not s["freecam"]:
            self.cull_frustum.clear()               # culling follows the game's (unmoved) camera
        if not on:
            if self.active:
                overlay.clear_mesh()
                overlay.mesh_camera((0.0,) * 12, (0.0,) * 16, enabled=False)
                self.active, self.keys, self.snapshot = False, {}, None
                self.cull, self.cull_fill_key, self.cull_info = [], None, ""
                self.trigger_list, self.trigger_key, self.trigger_info = [], None, ""
                self.zones, self.zone_key, self.zone_snapshot = [], None, None
                self.occluder_key, self.occluder_snapshot = None, None     # clear_mesh dropped it
            return
        self.active = True
        camera = Projector(flip_y=s["flip_y"])
        moved_game = False
        if s["freecam"]:
            camera, moved_game = self._freecam(camera, pad, not menu_open, frame)
        if not camera.valid:
            overlay.mesh_camera((0.0,) * 12, (0.0,) * 16, enabled=False)
            self.message = camera.problem or "camera unavailable"
            return
        self.message = ""
        background = 0xFF20242A if s["hide_game"] else 0
        occlude = self._occluder(frame)
        draw.mesh_camera([v for row in camera.view for v in row], [v for row in camera.proj for v in row],
                         background=background, occlude=occlude, flip_y=s["flip_y"], fill_opacity=s["fill_opacity"],
                         line_opacity=s["wire_opacity"], max_distance=s["radius"],
                         max_triangles=int(s["max_triangles"]), line_thickness=1.0, enabled=True)
        self._collision(frame)
        self._colliders(camera)
        self._culling(camera, frame)
        self._triggers(camera, frame)
        if s["freecam"]:
            x, y, z = self.free["eye"]
            mode = "" if moved_game else "  (overlay only: " + (self.game_camera.error or "no camera") + ")"
            draw.text((1280 - 330, 690), 0xFFFFE07A, f"FREE CAM  {x:9.1f} {y:9.1f} {z:9.1f}{mode}"[:90], 14)

    def stop(self):
        self.cull_frustum.release()
        self.game_camera.release()
        overlay.clear_mesh()
        if hasattr(controller, "block_pro"):
            controller.block_pro(False)
