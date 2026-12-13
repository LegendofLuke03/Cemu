"""Actor viewer of the BotW menu: every live actor (the game's process lists, botw.actors) by distance from Link,
with its position, scale and rigid bodies; the free camera can be put on it and follow it, and its position and scale
can be written.

List: D-pad picks an actor, ZL / ZR a page, Plus searches by name, Y puts the camera on it: the free camera circles
it like the game's camera circles Link (right stick turns around it, left stick zooms, ZR / ZL aim up / down) and
follows it while "Follow" is on, X moves it with the sticks (the menu closes, the camera stays on it: left stick moves
it relative to the camera, ZR / ZL up / down, hold Y faster, right stick turns the camera around it, B stops), A edits
it (the form on the right; B back to the list), StickR copies the name, B leaves.

Writes (USA v208): the game's Actor::setTransform (0x03798AE8, called by events to place actors: matrix +0x1F8,
home matrix +0x22C), plus the matrix translation (+0x0C / +0x1C / +0x2C) and each rigid body's translation
(body + 0x120) directly, so the page shows the change at once. Scale: actor + 0x274 / 0x278 / 0x27C (set from the @S map parameter when the actor
is created; models that read it only then keep their size). "Hold here" writes the position again every frame.
"""
import math
import struct

from cemu import memory, overlay
from . import form as forms, game, theme
from .pages import BOTTOM, LEFT, RIGHT, SPLIT, TOP, Grid
from .theme import BLUE, DIM, GOLD, RULE_FAINT, TEXT

SCALE = 0x274
SET_TRANSFORM = (0x03798AE8, 0x7C0802A6)   # Actor::setTransform(actor, Matrix34f*, scale or 0)
BODY_TRANSLATION = 0x120
VISIBLE = 17
ORDER_FRAMES = 60                       # the list is re-sorted by distance this often


class ActorViewer:
    """What the page works on, kept while the menu is closed (Follow, Hold here)."""

    def __init__(self, live, freecam):
        self.live, self.freecam = live, freecam
        self.target = None                     # (address, name) of the chosen actor
        self.follow, self.hold, self.held = True, False, None
        self.last = None                       # the actor's position last frame (Follow)
        self.block, self.call = None, None     # scratch matrix and the pending setTransform call
        self.driving, self.armed, self.speed = False, False, 0.1   # moved with the sticks (drive)
        self.point = None                       # where the driven actor is kept
        self.close_menu = self.stop_others = None   # set by the menu

    def actor(self):
        """The chosen actor if it is still in the live list (same address and name), else None."""
        if self.target is None:
            return None
        address, name = self.target
        return next((item for item in self.live.items if item.address == address and item.name == name), None)

    def position(self, item):
        self.live.track([item])
        return item.position

    def scale(self, item):
        at = item.address + SCALE
        return game.floats(at, 3) if memory.is_valid_address(at, 12) else None

    def move(self, item, position):
        """The game's own Actor::setTransform (0x03798AE8: matrix +0x1F8 and home matrix +0x22C, as events place
        actors) at the end of this frame, with the actor's rotation kept; the fields are also written now so the
        page shows the new place at once."""
        offset = self.live.matrix_offset
        if offset is None or not memory.is_valid_address(item.address + offset, 48):
            raise RuntimeError("the actor's matrix is not readable")
        from . import calls
        if calls.available():
            if self.block is None:
                self.block = memory.scratch(0x40)
            values = list(struct.unpack(">12f", memory.read_bytes(item.address + offset, 48)))
            values[3], values[7], values[11] = (float(v) for v in position)
            memory.write_bytes(self.block, struct.pack(">12f", *values))
            if self.call is None or self.call.done:
                self.call = memory.call(SET_TRANSFORM[0], (item.address, self.block, 0),
                                        expected_opcode=SET_TRANSFORM[1])
        for axis, value in enumerate(position):
            memory.write_f32(item.address + offset + 0x0C + 0x10 * axis, float(value))
        for body in item.bodies:
            if memory.is_valid_address(body + BODY_TRANSLATION, 12):
                for axis, value in enumerate(position):
                    memory.write_f32(body + BODY_TRANSLATION + 4 * axis, float(value))
        item.position = tuple(float(v) for v in position)
        if self.hold:
            self.held = item.position

    def set_axis(self, axis, value):
        item = self.need()
        position = list(self.position(item))
        position[axis] = float(value)
        self.move(item, position)

    def set_scale(self, axis, value):
        item = self.need()
        if not memory.is_valid_address(item.address + SCALE, 12):
            raise RuntimeError("the actor's scale is not readable")
        memory.write_f32(item.address + SCALE + 4 * axis, max(0.01, float(value)))

    def need(self):
        item = self.actor()
        if item is None:
            raise RuntimeError("the actor is gone (unloaded); pick it again")
        return item

    def set_hold(self, on):
        self.hold = on
        item = self.actor()
        self.held = self.position(item) if on and item is not None else None

    def camera_on(self):
        item = self.need()
        self.last = self.position(item)
        return self.freecam.look_at(self.last)

    def bring_link(self):
        """Link to the actor (the game's teleport, as Move Link does it)."""
        from . import calls
        item = self.need()
        x, y, z = self.position(item)
        calls.teleport_link((x, y + 1.0, z))
        return f"Link to {item.name}"

    def start_drive(self, camera=True):
        """Move the chosen actor with the sticks, the free camera locked on it (camera=False: the free camera is
        already circling it and keeps its distance)."""
        item = self.need()
        if self.stop_others is not None:
            self.stop_others(self)
        self.point, self.driving, self.armed = list(self.position(item)), True, False
        message = f"Moving {item.name} with the sticks: left stick, ZR / ZL up / down, B stops"
        try:
            if camera or not self.freecam.on:
                self.freecam.look_at(self.point, distance=6.0)
            else:
                self.freecam.orbit = tuple(self.point)
        except RuntimeError as error:
            message += f" (no camera: {error})"
        if self.close_menu is not None:
            self.close_menu()
        return message

    def stop_drive(self):
        self.driving, self.point = False, None
        if self.hold:                          # Hold here keeps it where the sticks left it
            item = self.actor()
            self.held = self.position(item) if item is not None else None

    def toggle_drive(self):
        if self.driving:
            self.stop_drive()
            return "Stopped moving the actor"
        return self.start_drive()

    def drive(self, state, held, pad=None):
        """While driving (menu closed): the sticks move the actor. Returns (message or None, state, held) with what
        it used taken out, for the free camera."""
        if not self.driving:
            return None, state, held
        from .selectmove import for_camera, stick_step
        item = self.actor()
        if item is None:
            self.stop_drive()
            return "The actor is gone (unloaded)", state, held
        message = None
        if not self.armed:                     # the button that closed the menu is still down
            if pad is None or not pad.held:
                self.armed = True
            return message, *for_camera(state, held)
        if pad is not None and pad.hit("B"):
            self.stop_drive()
            return "Stopped moving the actor", *for_camera(state, held)
        step = stick_step(state, held, self.speed)
        for axis in range(3):
            self.point[axis] += step[axis]
        self.move(item, self.point)            # every frame: physics or AI would move it back
        if self.freecam.on:
            self.freecam.orbit = tuple(self.point)
        return message, *for_camera(state, held)

    def update(self):
        """Every frame: hold the position, and keep the free camera on a moving actor."""
        if self.target is None:
            return
        item = self.actor()
        if item is None:
            self.last = self.held = None
            return
        if self.hold and self.held is not None and not self.driving:
            self.move(item, self.held)
        if self.freecam.on and self.freecam.orbit is not None:
            if self.follow:
                self.freecam.orbit = self.position(item)    # the camera keeps circling it as it moves


class ActorViewerPage(Grid):
    title, tabs = "Actor viewer", ("Nearby",)

    def __init__(self, style, assets, viewer):
        super().__init__(style, assets)
        self.viewer, self.form, self.cursor, self.query = viewer, None, 0, ""
        self.rows = []

    def entries(self):
        """Live actors by distance. The order is kept for ORDER_FRAMES (actors at the same distance would swap
        places every frame and the cursor could not move past them)."""
        from cemu import event
        live = self.viewer.live
        frame = event.get_frame_count()
        cached = getattr(self, "_order", None)
        if cached is None or not 0 <= frame - cached[1] < ORDER_FRAMES or cached[2] != self.query:
            position = game.player_position()
            if position is None:
                return []
            rows = live.near(position, 1.0e9, 400)
            if self.query:
                needle = self.query.lower()
                rows = [item for item in rows if needle in (item.name or "").lower()]
            self._order = cached = (None, frame, self.query, rows)
        return cached[3]

    def fields(self):
        v = self.viewer

        def axis_field(label, axis):
            return forms.Number(label, lambda: round(v.position(v.need())[axis], 2),
                                lambda value: v.set_axis(axis, value), -1e5, 1e5, 0.5, 10.0)

        def scale_field(label, axis):
            return forms.Number(label, lambda: round((v.scale(v.need()) or (1.0, 1.0, 1.0))[axis], 3),
                                lambda value: v.set_scale(axis, value), 0.01, 100.0, 0.1, 1.0,
                                note="Scale +0x274: models that read it only when created keep their size")
        return [axis_field("X", 0), axis_field("Y", 1), axis_field("Z", 2),
                forms.Toggle("Move with the sticks (X in the list)", lambda: v.driving,
                             lambda on: v.driving != on and v.toggle_drive(),
                             "The menu closes and the camera stays on the actor: left stick moves it (relative to "
                             "the camera), ZR / ZL up / down, hold Y faster, right stick turns the camera around it, "
                             "B stops"),
                forms.Number("Stick speed", lambda: round(v.speed, 2), lambda value: setattr(v, "speed", float(value)),
                             0.01, 5.0, 0.01, 10, fmt=lambda value: f"{value:.2f} m/frame"),
                forms.Toggle("Hold here", lambda: v.hold, v.set_hold,
                             "Writes the position again every frame (physics or AI would move it back)"),
                scale_field("Scale X", 0), scale_field("Scale Y", 1), scale_field("Scale Z", 2),
                forms.Button("Camera on it", v.camera_on, "The free camera, looking at the actor (Y in the list)"),
                forms.Toggle("Follow with the camera", lambda: v.follow, lambda on: setattr(v, "follow", on),
                             "The camera keeps circling the actor while it moves"),
                forms.Button("Free camera (stop circling)", lambda: (setattr(v.freecam, "orbit", None),
                                                                     "Free camera: left stick flies again")[1]),
                forms.Button("Camera back to Link", lambda: (v.freecam.stop(), "Free camera off")[1]),
                forms.Button("Bring Link to it", v.bring_link, "The game's teleport (Link stands on top of it)")]

    def opened(self):
        self.form = None

    def handle(self, menu):
        pad, live = menu.pad, self.viewer.live
        live.update({})                                    # the page drives the list while it is open
        if self.form is None:
            self.form = forms.Form(menu, self.style, self.assets)
        if self.form.overlay is not None or self.form.active:
            if self.viewer.actor() is None:
                self.form.active = False
                menu.toast("The actor is gone (unloaded)", theme.BAD)
            else:
                self.form.set_fields(self.fields())
                self.form.handle(pad)
                return
        if pad.hit("B"):
            menu.leave()
            return
        if pad.hit("Plus"):
            def search(text):
                self.query, self.cursor = text.strip(), 0
            self.form.open_keyboard("Search actors", self.query, 40, search)
            return
        rows = self.rows = self.entries()
        if not rows:
            return
        target = self.viewer.target                    # the list re-sorts by distance: stay on the same actor
        if target is not None:
            self.cursor = next((i for i, item in enumerate(rows) if (item.address, item.name) == target), self.cursor)
        place = max(0, min(self.cursor, len(rows) - 1))
        if pad.hit("Down", True):
            place = (place + 1) % len(rows)
        if pad.hit("Up", True):
            place = (place - 1) % len(rows)
        if pad.hit("ZR", True):
            place = min(len(rows) - 1, place + VISIBLE)
        if pad.hit("ZL", True):
            place = max(0, place - VISIBLE)
        self.cursor = place
        item = rows[place]
        self.viewer.target = (item.address, item.name)
        if pad.hit("A"):
            self.form.set_fields(self.fields())
            self.form.active, self.form.index = True, 0
        elif pad.hit("Y") or pad.hit("X"):
            try:
                menu.toast(self.viewer.camera_on() if pad.hit("Y") else self.viewer.start_drive(), theme.OK)
            except RuntimeError as error:
                menu.toast(str(error), theme.BAD)
        elif pad.hit("StickR"):
            menu.copy(item.name)

    def draw(self, menu):
        live, viewer = self.viewer.live, self.viewer
        rows = self.rows = self.entries()
        target = viewer.target
        if target is not None:
            self.cursor = next((i for i, item in enumerate(rows) if (item.address, item.name) == target), self.cursor)
        editing = self.form is not None and self.form.active
        prompts = ([("Pad", "Field / change"), ("A", "Press"), ("B", "List")] if editing else
                   [("A", "Edit"), ("Y", "Camera on it"), ("X", "Move with sticks"), ("Plus", "Search"),
                    ("StickR", "Copy"),
                    (("ZL", "ZR"), "Page"), ("B", "Back")])
        status = f"{len(rows)} actors" + (f"   '{self.query}'" if self.query else "")
        self.frame(menu, status, prompts, live.problem if not rows else "")
        position = game.player_position()
        if not rows:
            self.draw_note(self.style.wrap(live.problem or "No live actors yet (the list fills in a moment)", 700, 20))
            self.finish(menu)
            return
        place = max(0, min(self.cursor, len(rows) - 1))
        first = max(0, min(place - VISIBLE // 2, len(rows) - VISIBLE))
        style, left, right = self.style, LEFT + 20, SPLIT - 28
        for index, item in enumerate(rows[first:first + VISIBLE]):
            y = TOP + 14 + index * 29
            selected = first + index == place
            if selected:
                theme.fill(left - 8, y - 3, right + 8, y + 25, 4, theme.fade(GOLD, 0.14 + 0.06 * menu.pulse))
                theme.outline(left - 8, y - 3, right + 8, y + 25, 4, GOLD, 1.2)
            distance = math.dist(item.position, position) if position else 0.0
            style.text((left, y), GOLD if selected else TEXT, style.fit(item.name or "?", (right - left) * 0.7, 17), 17)
            style.text((right, y), DIM, f"{distance:.1f} m", 15, align=1.0)
            overlay.line((left, y + 26), (right, y + 26), RULE_FAINT, 1.0)
        if len(rows) > VISIBLE:
            menu.scroll_bar(SPLIT - 15, TOP + 14, BOTTOM - 14, first, VISIBLE, len(rows))
        item = rows[place]
        middle = (SPLIT + 4 + RIGHT) / 2
        style.text((middle, TOP + 18), TEXT, style.fit(item.name or "?", RIGHT - SPLIT - 40, 22), 22, align=0.5)
        theme.rule(SPLIT + 22, RIGHT - 18, TOP + 52)
        if editing:
            self.form.set_fields(self.fields())
            self.form.draw(SPLIT + 24, TOP + 66, RIGHT - 20, BOTTOM - 44, "Change")
        else:
            here = viewer.position(item)
            scale = viewer.scale(item)
            self.draw_rows([("Address", f"0x{item.address:08X}", TEXT),
                            ("Position", "  ".join(f"{v:.2f}" for v in here), BLUE),
                            ("Scale", "  ".join(f"{v:.2f}" for v in scale) if scale else "n/a", TEXT),
                            ("Map hash", f"0x{item.hash:08X}" if item.hash else "-", TEXT),
                            ("Rigid bodies", str(len(item.bodies)), TEXT),
                            ("Vtable", f"0x{item.vtable:08X}", DIM),
                            ("Free camera", "on" + (" (following)" if viewer.follow else "") if viewer.freecam.on
                             else "off (Y: on this actor)", DIM)], TOP + 66, BOTTOM - 20)
        if self.form is not None:
            self.form.draw_overlay(menu.pulse)
        self.finish(menu)
