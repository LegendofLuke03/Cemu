"""Select Part Move (Player page): pick one of Link's parts - his attention point, his main physics body (the soul) or one
of his other rigid bodies - and move it on its own with the sticks, the free camera circling it as the Actor viewer
does with an actor. Each part moved stays where it was put (written every frame) until it is let go, so several can be
moved apart from each other and from Link.

Writes (USA v208):
  attention point  player +0x28C / +0x290 / +0x294 through a patch hook on the blr of Link's attention routine
                   (FUN_02D4EFE4 at 0x02D4EFFC, r3 = Link): the routine copies his camera point (+0x1268) there every
                   frame, so the hook puts the moved point back right after it, before the lock-on and the button
                   prompts measure from it (botw.prompttriggers shows them)
  rigid bodies     the hkpRigidBody's translation +0x120 and its swept transform's centres of mass +0x130 / +0x140
                   (hkMotionState at +0xF0) moved together, linear velocity +0x1B0 set to 0, every frame (after the
                   game's frame: the next physics step starts from there). The main body is the one Link's position is
                   copied from, so he follows it; the other bodies are named as in botw.linkphysics (found by its
                   search; parked bodies, out of the physics world, only show the move)
With the menu closed: left stick moves the part (relative to the camera), ZR / ZL up / down, hold Y faster, right
stick turns the camera around it, D-pad Left / Right the previous / next part, X locks the part where it is (X again
unlocks it), D-pad Down lets the part go (the game has it again), B stops (every part let go but the locked ones: they
stay held, written every frame, while Link is played normally, until unlocked or the stage changes).
"""
import math
import struct

from cemu import memory
from . import game

ATTENTION_HOOK = (0x02D4EFFC, 0x4E800020)       # blr of FUN_02D4EFE4 (Link's attention point = his camera point)
POINT = 0x28C
TRANSLATION, CENTRES, VELOCITY = 0x120, (0x130, 0x140), 0x1B0
ATTENTION, MAIN = "attention", "main"
GROUPS = ("normal", "ragdoll")                   # botw.linkphysics groups offered (the controller forms sit at 0)


def stick_step(state, held, speed):
    """(dx, dy, dz) this frame from the left stick (relative to the camera's yaw), ZR / ZL (up / down) and Y (x4)."""
    from cemu import controller
    from .calls import camera_yaw
    fast = 4.0 if held & controller.BUTTONS["Y"] else 1.0
    lx, ly = float(state.get("left_x", 0.0)), float(state.get("left_y", 0.0))
    lx, ly = (lx if abs(lx) > 0.15 else 0.0), (ly if abs(ly) > 0.15 else 0.0)
    up = (1 if held & controller.BUTTONS["ZR"] else 0) - (1 if held & controller.BUTTONS["ZL"] else 0)
    if not (lx or ly or up):
        return 0.0, 0.0, 0.0
    yaw, step = camera_yaw(), speed * fast
    fx, fz = math.sin(yaw), math.cos(yaw)
    return (fx * ly - fz * lx) * step, up * step, (fz * ly + fx * lx) * step


def for_camera(state, held):
    """The pad state left for the free camera once a mover has taken the left stick, ZR, ZL and Y."""
    from cemu import controller
    held &= ~(controller.BUTTONS["ZR"] | controller.BUTTONS["ZL"] | controller.BUTTONS["Y"])
    return dict(state, left_x=0.0, left_y=0.0), held


def link_actor():
    info = game.pointer(game.PLAYER_INFO)
    return game.pointer(info + 0x30) if info else None


def vector(address):
    if not address or not memory.is_valid_address(address, 12):
        return None
    values = struct.unpack(">3f", memory.read_bytes(address, 12))
    return values if all(math.isfinite(v) and abs(v) < 1e6 for v in values) else None


class SelectMove:
    def __init__(self, freecam=None, view=None):
        self.freecam, self.view = freecam, view
        self.on, self.selected, self.follow, self.speed = False, ATTENTION, True, 0.1
        self.armed = False                       # the pad is read only once every button is up after the menu
        self.close_menu = self.stop_others = None  # set by the menu: close it / stop the Actor viewer's mover
        self.holds = {}                          # key -> [x, y, z] where the part is kept
        self.locked = set()                      # keys held even after Select Part Move stops (X)
        self.hook, self.link = None, None
        self.started_camera = False
        self.targets_cache, self.targets_at = None, -999
        self.frame = 0
        self.main = None                          # botw.body.Body, for the main body

    # ---------------------------------------------------------------- the parts
    def main_body(self):
        if self.main is None:
            from .body import Body
            self.main = Body()
        return self.main.main_body()

    def targets(self):
        """[(key, label, entity or None)]: the attention point, the main body, then Link's other bodies."""
        if self.targets_cache is not None and self.frame - self.targets_at < 30:
            return self.targets_cache
        found = [(ATTENTION, "Attention point", None)]
        main = self.main_body()
        if main:
            found.append((MAIN, "Main body (soul)", main))
        physics = getattr(self.view, "link_physics", None)
        if physics is not None:
            names = {}
            for entity, (group, name) in sorted(physics.bodies.items(), key=lambda item: (item[1], item[0])):
                if group in GROUPS and entity != main:
                    label = name if group == "normal" else f"{name} (ragdoll)"
                    names[label] = names.get(label, 0) + 1
                    if names[label] > 1:
                        label = f"{label} #{names[label]}"
                    found.append((entity, label, entity))
        self.targets_cache, self.targets_at = found, self.frame
        return found

    def entity(self, key):
        return self.main_body() if key == MAIN else key if isinstance(key, int) else None

    def label(self, key=None):
        key = self.selected if key is None else key
        return next((label for k, label, _e in self.targets() if k == key), "?")

    def where(self, key):
        """Where the part is now (held or not)."""
        if key == ATTENTION:
            link = link_actor()
            return vector(link + POINT) if link else None
        return vector(self.entity(key) + TRANSLATION) if self.entity(key) else None

    # ---------------------------------------------------------------- switching
    def toggle(self):
        if self.on:
            self.stop()
            return "Select Part Move off: every part back to the game"
        if link_actor() is None:
            raise RuntimeError("Link is not loaded")
        if self.stop_others is not None:
            self.stop_others(self)
        self.on, self.armed = True, False
        message = f"Select Part Move on: {self.label()} - left stick moves it"
        try:
            self.look()
        except RuntimeError as error:
            message += f" (no camera: {error})"
        if self.close_menu is not None:                    # the sticks work with the menu closed
            self.close_menu()
        return message

    def look(self):
        """The free camera on the selected part, circling it."""
        if self.freecam is None:
            return
        point = self.where(self.selected)
        if point is None:
            return
        if not self.freecam.on:
            self.started_camera = True
        self.freecam.look_at(point, distance=4.0)
        self.freecam.lift = 0.0

    def select(self, key):
        self.selected = key
        if self.on and self.freecam is not None and self.freecam.on and self.follow:
            point = self.where(key)
            if point is not None:
                self.freecam.orbit = point
        return f"Select Part Move: {self.label(key)}"

    def cycle(self, step):
        keys = [key for key, _label, _entity in self.targets()]
        index = keys.index(self.selected) if self.selected in keys else 0
        return self.select(keys[(index + step) % len(keys)])

    def toggle_lock(self, key=None):
        """X: lock the part where it is now (it is taken from the game at once and stays held after Select Part Move
        stops, so Link can be played with it held), or unlock a locked one (the game has it again)."""
        key = self.selected if key is None else key
        if key in self.locked:
            self.let_go(key)
            return f"{self.label(key)} unlocked: back to the game"
        point = self.holds.get(key) or self.where(key)
        if point is None:
            raise RuntimeError(f"{self.label(key)} is not there to lock")
        self.holds[key] = list(point)
        self.locked.add(key)
        return f"{self.label(key)} locked where it is: it stays held after Select Part Move stops (X again unlocks)"

    def let_go(self, key=None):
        key = self.selected if key is None else key
        self.holds.pop(key, None)
        self.locked.discard(key)
        if key == ATTENTION:
            self.unhook()
        return f"{self.label(key)}: back to the game"

    def let_all_go(self):
        self.holds.clear()
        self.locked.clear()
        self.unhook()
        return "Every moved part is back to the game"

    def stop(self, keep_locks=True):
        """Off: every part back to the game but the locked ones (keep_locks=False: those too, as on a new stage)."""
        self.on = False
        if keep_locks and self.locked:
            for key in [key for key in self.holds if key not in self.locked]:
                self.holds.pop(key)
            if ATTENTION not in self.locked:
                self.unhook()
        else:
            self.let_all_go()
        if self.freecam is not None and self.freecam.on:
            if self.started_camera:
                self.freecam.stop()
            else:
                self.freecam.orbit = None
        self.started_camera = False

    def unhook(self):
        """Stop holding the attention point. The hook itself stays: adding or removing one makes Cemu drop its
        compiled code (a stutter)."""
        if self.hook is not None and self.link is not None:
            try:
                self.hook.set(self.link, None)
            except (RuntimeError, ValueError):
                self.hook = None
        self.link = None

    def prepare(self):
        """Make the hook now (during a loading screen, where the stutter is not seen). True once it is there."""
        if self.hook is None and hasattr(memory, "add_patch_hook"):
            try:
                self.hook = memory.add_patch_hook(ATTENTION_HOOK[0], 3, expected_opcode=ATTENTION_HOOK[1])
            except (RuntimeError, ValueError):
                return False
        return True

    # ---------------------------------------------------------------- every frame
    def update(self, state, held, pad=None):
        """Move the selected part and keep every held one. Returns (message or None, state, held) with the sticks and
        buttons it used taken out, for the free camera."""
        self.frame += 1
        if not self.on:
            if self.holds:                                 # locked parts stay held while Link is played
                link = link_actor()
                if link is None:
                    self.let_all_go()
                    return "Locked parts let go: Link is gone", state, held
                self.write(link)
            return None, state, held
        link = link_actor()
        if link is None:
            self.stop()
            return "Select Part Move off: Link is gone", state, held
        physics = getattr(self.view, "link_physics", None)
        if physics is not None:
            physics.search(self.frame)                     # finds his bodies in a few frames
        message = None
        if not self.armed:                  # the B (or combination) that closed the menu is still down
            if pad is None or not pad.held:
                self.armed = True
                message = (f"Select Part Move: {self.label()} - left stick moves, ZR / ZL up / down, right stick "
                           "turns the camera, D-pad Left / Right part, X lock, Down give back, B stop")
            state, held = dict(state, left_x=0.0, left_y=0.0), 0
        elif pad is not None:
            if pad.hit("B"):
                self.stop()
                return "Select Part Move off: every part back to the game", state, held
            if pad.hit("Right"):
                message = self.cycle(1)
            elif pad.hit("Left"):
                message = self.cycle(-1)
            elif pad.hit("Down"):
                message = self.let_go()
            elif pad.hit("X"):
                try:
                    message = self.toggle_lock()
                except RuntimeError as error:
                    message = str(error)
        key = self.selected
        step = stick_step(state, held, self.speed)
        point = self.holds.get(key)
        if point is None and any(step):                   # the first move takes the part from the game
            start = self.where(key)
            if start is not None:
                point = self.holds[key] = list(start)
        if point is not None:
            for axis in range(3):
                point[axis] += step[axis]
        self.write(link)
        shown = point if point is not None else self.where(key)
        if self.freecam is not None and self.freecam.on and self.follow and shown is not None:
            self.freecam.orbit = tuple(shown)
        state, held = for_camera(state, held)
        return message, state, held

    def keep(self):
        """While the menu is open: the held parts stay where they are (nothing moves)."""
        self.frame += 1
        self.armed = False
        physics = getattr(self.view, "link_physics", None)
        if physics is not None and not physics.bodies:     # the Part list names his bodies once they are found
            physics.search(self.frame)
        link = link_actor() if self.holds else None
        if link is not None:
            self.write(link)

    def write(self, link):
        """Every held part to where it is kept."""
        for key, point in list(self.holds.items()):
            if key == ATTENTION:
                self.hold_attention(link, point)
                continue
            entity = self.entity(key)
            if not entity or not memory.is_valid_address(entity + VELOCITY, 12):
                self.holds.pop(key)
                continue
            now = vector(entity + TRANSLATION)
            if now is None:
                continue
            delta = [point[i] - now[i] for i in range(3)]
            memory.write_bytes(entity + TRANSLATION, struct.pack(">3f", *point))
            for at in CENTRES:
                centre = vector(entity + at)
                if centre is not None:
                    memory.write_bytes(entity + at, struct.pack(">3f", *(centre[i] + delta[i] for i in range(3))))
            memory.write_bytes(entity + VELOCITY, struct.pack(">3f", 0.0, 0.0, 0.0))

    def hold_attention(self, link, point):
        values = [(POINT + 4 * i, float(point[i])) for i in range(3)]
        if hasattr(memory, "add_patch_hook"):
            if self.link != link:
                self.unhook()
            if self.prepare() and self.hook is not None:
                self.link = link
                self.hook.set(link, values, absolute=True)
        for offset, value in values:                     # now too, so the page and the world view show it at once
            memory.write_f32(link + offset, value)

    def rows(self):
        """[(name, value, colour)] for the Player page's live column while it is on or holds a part."""
        from .theme import BLUE, DIM
        if not self.on and not self.holds:
            return []
        point = self.holds.get(self.selected) or self.where(self.selected)
        rows = [("Select Part Move", f"{self.label()}" + (" (locked)" if self.selected in self.locked else "")
                 + ("" if self.on else " (off)"), BLUE)]
        if point is not None:
            rows.append(("  At", "  ".join(f"{v:.2f}" for v in point), BLUE))
        others = [self.label(key) + (" (locked)" if key in self.locked else "") for key in self.holds
                  if key != self.selected]
        if others:
            rows.append(("  Also held", ", ".join(others), DIM))
        return rows
