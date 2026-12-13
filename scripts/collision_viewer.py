"""TWW Collision Viewer for Wind Waker HD USA (port of the Dolphin collision viewer).

Draws the stage's background collision (DZB) over the game picture with the game's own
camera, the way the Dolphin viewer's "Follow Cam" mode does, coloured like the original:
ground dark grey, slopes red, walls green (dark green when vertical), roofs blue, movable BG
purple. The settings window mirrors the original's "Collision and View" and "Tools" boxes.

Collision draws over the game image (Cemu has no access to the game's depth buffer), so it
always behaves like the original's X-ray mode; lower "Collision opacity" to see the game.
Colliders (attack, target, push) are read from the game's cCcS registry each frame and
outlined on top of the collision, with the original's info and name labels. The collision
wireframe and the collider wireframes have their own toggles, opacity and line thickness.
Name and info labels are bold with a dark outline (on Cemu builds that support it).
Triggers (event, switch and other tag areas) are decoded from the authored tag actors like the
original, in its colours. "Load zones" shows both kinds of load zone: ScnChg scene-change boxes
and the collision floors whose Ti record names an exit, drawn as 400-unit-tall volumes. "Link floor ray" shows the engine's
own last ground query for Link (origin, hit and floor triangle). The culling overlay outlines
each cull-checked actor's cull box or sphere, green when the game drew it and red when not.
Run camera_probe.py first if the mesh does not line up. Read-only: never writes game memory.
"""
from array import array

import math

from cemu import controller, event, gui, overlay
from ww import collision, colliders, cull, draw, floor, freecam, load_zones, memory, triggers
from ww.actor import iter_actors
from ww.actors import Player
from ww.camera import Projector
from ww.profile import require_supported

C_GROUND = 0xFF6B6F76   # dark grey (the original used white; easier to tell from the wireframe)
C_WALL = 0xFF45D76B
C_WALL_VERTICAL = 0xFF1E6B36
C_SLOPE = 0xFFFF4D4D
C_ROOF = 0xFF4F91FF
C_MOVEBG = 0xFFC77DFF
C_WIREFRAME = 0xFFFFFFFF
C_LINK = 0xFF33E6FF
C_PUSH = 0xFF65E6C3
C_PUSH_LINK = 0xFF8FD3FF
C_ATTACK = 0xFFFFA347
C_TARGET = 0xFF5CA8FF
# Label colours: saturated so bold names stand out over the game and the collision fill.
T_ACTOR = 0xFF7CFF3A
T_MOVEBG = 0xFFE07BFF
T_ATTACK = 0xFFFF8A00
T_ATTACK_INFO = 0xFFFF4D1A
T_TARGET = 0xFF2EB8FF
T_TARGET_INFO = 0xFF5C6BFF
T_PUSH = 0xFF1AFFD1
T_TRIGGER = {"load": 0xFFFF3DFF, "event": 0xFFFFE01A, "switch": 0xFF3D9BFF, "other": 0xFF7CFF3A}
T_CULL_VISIBLE, T_CULL_HIDDEN = 0xFF2BFF6E, 0xFFFF3D3D
C_CULL_VISIBLE, C_CULL_HIDDEN = 0xFF37DD6A, 0x99FF5A5A
C_INSPECT = 0xFFFF9F1C
INSPECT_FIELDS = ("ground_code", "wall_code", "special_code", "attribute_code", "exit_id", "camera_id",
                  "material_sound", "poly_color", "link_no", "room_camera_id", "room_path_id")
INSPECT_FLAGS = ("camera_through", "object_through", "link_through", "arrow_through", "hookshot_stick",
                 "bomb_through", "boomerang_through", "rope_through", "shadow_through")

# Mesh groups (see cemu.overlay.mesh): fills 0-4, lines 5-9.
G_GROUND, G_WALL, G_ROOF, G_MOVE, G_WIRE, G_MOVE_WIRE, G_ON_TOP = 0, 1, 2, 3, 5, 6, 7
G_TRIGGER_FILL, G_TRIGGER_LINES, G_COLLIDERS = 4, 8, 9
G_COLLIDER_FILL, G_CULL_FILL = 10, 11          # filled colliders / cull volumes (on top)
LEGACY_NOTE = ("this Cemu build shares one line thickness (the collider thickness while collider wireframes "
               "are on) and draws fills with the triggers; rebuild Cemu for separate settings")
TRIGGER_REFRESH = 6   # frames between re-reading tag actors

profile = require_supported()
panel = gui.window("TWW Collision Viewer")
VIEW = "Collision and View"
cb_mesh = panel.checkbox("Collision mesh", True, group=VIEW)
cb_movebg = panel.checkbox("Movable BG", True, group=VIEW)
cb_ground = panel.checkbox("Ground", True, group=VIEW)
cb_slope = panel.checkbox("Slopes", True, group=VIEW)
cb_wall = panel.checkbox("Walls", True, group=VIEW)
cb_roof = panel.checkbox("Roofs", True, group=VIEW)
cb_filled = panel.checkbox("Filled", False, group=VIEW)
cb_wire = panel.checkbox("Collision wireframe", True, group=VIEW)
cb_wire_types = panel.checkbox("Wireframe coloured by surface (ground/slope/wall/roof)", True, group=VIEW)
cb_flip = panel.checkbox("Flip Y (if camera_probe needed it)", False, group=VIEW)
cb_hide_game = panel.checkbox("Hide game picture", False, group=VIEW)
sl_fill = panel.slider_float("Collision opacity", 0.0, 1.0, group=VIEW)
sl_fill.value = 0.45
sl_wire = panel.slider_float("Collision wireframe opacity", 0.0, 1.0, group=VIEW)
sl_wire.value = 0.8
sl_wire_thickness = panel.slider_float("Collision wireframe thickness", 0.5, 6.0, group=VIEW)
sl_wire_thickness.value = 1.0
sl_radius = panel.slider_float("Draw radius (0 = all)", 0.0, 20000.0, group=VIEW)
sl_radius.value = 2500.0
sl_budget = panel.slider_float("Max triangles", 1000.0, 60000.0, group=VIEW)
sl_budget.value = 20000.0
cb_freecam = panel.checkbox("Free cam", False, group=VIEW)
cb_freecam_pad = panel.checkbox("Gamepad moves free cam (Link holds still)", True, group=VIEW)
sl_freecam_speed = panel.slider_float("Free cam speed", 5.0, 300.0, group=VIEW)
sl_freecam_speed.value = 40.0
btn_freecam_reset = panel.button("Free cam: start from the game camera", group=VIEW)
freecam_help = panel.text("Free cam: right-drag over the game to look; gamepad left stick moves, right stick "
                          "looks, ZR/ZL up/down, hold R for speed.", group=VIEW)
TOOLS = "Tools"
btn_refresh = panel.button("Reset view / refresh static cache", group=TOOLS)
cb_dot = panel.checkbox("Coordinate Dot", True, group=TOOLS)
cb_names = panel.checkbox("Actor Names", True, group=TOOLS)
cb_bg_names = panel.checkbox("Movable BG owner names", True, group=TOOLS)
cb_floor_ray = panel.checkbox("Link floor ray (engine result)", True, group=TOOLS)
cb_tri_inspector = panel.checkbox("Triangle Inspector", False, group=TOOLS)
cb_actor_select = panel.checkbox("Actor Selector", False, group=TOOLS)
btn_actor_lock = panel.button("Lock / unlock selected actor position", group=TOOLS)
btn_actor_to_link = panel.button("Selected actor to Link", group=TOOLS)
btn_link_to_actor = panel.button("Link to selected actor", group=TOOLS)
cb_collider_select = panel.checkbox("Collider Selector", False, group=TOOLS)
btn_collider_reset = panel.button("Reset selected collider offset", group=TOOLS)
btn_collider_reset_all = panel.button("Restore all collider offsets", group=TOOLS)
select_info = panel.text("Selectors: click an actor or collider over the game; drag it to move it.", group=TOOLS)
info = panel.text("Waiting for collision...", group=TOOLS)
CULL = "Culling"
cb_culling = panel.checkbox("Culling overlay", True, group=CULL)
cb_cull_visible = panel.checkbox("Visible cull boxes (green)", True, group=CULL)
cb_cull_hidden = panel.checkbox("Culled boxes (red)", True, group=CULL)
cb_cull_labels = panel.checkbox("Cull box names", False, group=CULL)
cb_cull_filled = panel.checkbox("Filled cull volumes", True, group=CULL)
sl_cull_fill = panel.slider_float("Cull fill opacity", 0.0, 1.0, group=CULL)
sl_cull_fill.value = 0.1
cull_info = panel.text("", group=CULL)
TRIG = "Triggers"
cb_filled_triggers = panel.checkbox("Filled triggers", True, group=TRIG)
sl_trigger = panel.slider_float("Trigger opacity", 0.0, 1.0, group=TRIG)
sl_trigger.value = 0.1
cb_on_top_triggers = panel.checkbox("On Top Triggers", True, group=TRIG)
cb_load = panel.checkbox("Load zones", True, group=TRIG)
cb_load_floors = panel.checkbox("Load zone floors (collision exits)", True, group=TRIG)
cb_event = panel.checkbox("Event areas", True, group=TRIG)
cb_switch = panel.checkbox("Switch areas", False, group=TRIG)
cb_other = panel.checkbox("Other Triggers", False, group=TRIG)
cb_trigger_names = panel.checkbox("Trigger names", True, group=TRIG)
trigger_info = panel.text("", group=TRIG)
COLL = "Colliders"
cb_colliders = panel.checkbox("Collider wireframes", True, group=COLL)
cb_push = panel.checkbox("Push colliders", True, group=COLL)
cb_attack = panel.checkbox("Attack colliders", True, group=COLL)
cb_target = panel.checkbox("Target colliders", True, group=COLL)
sl_collider_opacity = panel.slider_float("Collider wireframe opacity", 0.0, 1.0, group=COLL)
sl_collider_opacity.value = 1.0
sl_collider_thickness = panel.slider_float("Collider wireframe thickness", 0.5, 6.0, group=COLL)
sl_collider_thickness.value = 1.5
cb_collider_filled = panel.checkbox("Filled colliders", True, group=COLL)
sl_collider_fill = panel.slider_float("Collider fill opacity", 0.0, 1.0, group=COLL)
sl_collider_fill.value = 0.1
cb_keep_last = panel.checkbox("Keep last colliders while none register (pause)", True, group=COLL)
cb_freeze = panel.checkbox("Freeze collider list", False, group=COLL)
cb_attack_info = panel.checkbox("Attack Info", True, group=COLL)
cb_target_info = panel.checkbox("Target Info", False, group=COLL)
cb_enemy_hp = panel.checkbox("Enemy HP bars", False, group=COLL)
cb_attack_names = panel.checkbox("Attack Names", True, group=COLL)
cb_target_names = panel.checkbox("Target Names", True, group=COLL)
cb_push_names = panel.checkbox("Push Names", True, group=COLL)
collider_info = panel.text("", group=COLL)
state = dict(snapshot=None, key=None, move_key=None, message="", triggers=[], trigger_key=None, cull=[],
             zones=[], zone_key=None, cull_fill_key=None, collider_fill=(array("f"), array("I")),
             trigger_fill=(array("f"), array("I"), False), legacy_fills={})

EMPTY = array("I", [0])


def _upload_fill(group, positions, colors, opacity):
    """Filled colliders / cull volumes: their own group and opacity on current Cemu builds. Older
    builds (mesh groups 0-8, one fill opacity) get them merged into the trigger fill group by
    _upload_legacy_fills, with the opacity baked into the colours relative to the shared one."""
    if draw.GROUP_STYLE:
        draw.mesh(group, positions, colors if len(colors) else EMPTY, on_top=True, opacity=opacity)
        return
    factor = opacity / sl_fill.value if sl_fill.value > 0 else 0.0
    state["legacy_fills"][group] = (positions, array("I", (draw.scale_alpha(c, factor) for c in colors)))


def _upload_legacy_fills():
    """Older Cemu: trigger fills plus the collider/cull fills in one on-top fill group."""
    positions, colors, on_top = state["trigger_fill"]
    extra = [fill for fill in state["legacy_fills"].values() if len(fill[1])]
    if extra:
        positions, colors, on_top = array("f", positions), array("I", colors), True
        for fill_positions, fill_colors in extra:
            positions.extend(fill_positions)
            colors.extend(fill_colors)
    key = (len(positions), on_top, bool(extra))
    if extra or key != state.get("legacy_key"):
        state["legacy_key"] = key
        overlay.mesh(G_TRIGGER_FILL, positions, colors if len(colors) else EMPTY, on_top=on_top)


def _fill_color(mesh, index, cls):
    if cls == "ground":
        return C_GROUND
    if cls == "slope":
        return C_SLOPE
    if cls == "roof":
        return C_ROOF
    return C_WALL_VERTICAL if abs(mesh["normals"][index][1]) <= 0.001 else C_WALL


def _enabled_classes():
    return {"ground": cb_ground.checked, "slope": cb_slope.checked, "wall": cb_wall.checked,
            "roof": cb_roof.checked}


def _build(meshes, movable):
    """Fill arrays per surface group plus a wireframe line list for the chosen meshes."""
    enabled = _enabled_classes()
    fills = {group: (array("f"), array("I")) for group in (G_GROUND, G_WALL, G_ROOF, G_MOVE)}
    wire_positions, wire_colors = array("f"), array("I")
    for mesh in meshes:
        if mesh["is_movebg"] != movable:
            continue
        verts = mesh["verts"]
        for index, tri in enumerate(mesh["tris"]):
            cls = collision.surface_class(mesh, index)
            if not enabled[cls]:
                continue
            a, b, c = verts[tri[0]], verts[tri[1]], verts[tri[2]]
            if cb_filled.checked:
                if movable:
                    group, color = G_MOVE, C_MOVEBG
                else:
                    group = {"ground": G_GROUND, "slope": G_GROUND, "wall": G_WALL, "roof": G_ROOF}[cls]
                    color = _fill_color(mesh, index, cls)
                positions, colors = fills[group]
                positions.extend(a)
                positions.extend(b)
                positions.extend(c)
                colors.append(color)
            if cb_wire.checked:
                wire_positions.extend(a + b + b + c + c + a)
                if not cb_wire_types.checked:
                    edge = C_WIREFRAME
                elif movable:
                    edge = C_MOVEBG
                else:
                    edge = _fill_color(mesh, index, cls)
                wire_colors.extend((edge, edge, edge))
    return fills, (wire_positions, wire_colors)


def _upload(movable):
    meshes = list(state["snapshot"]["meshes"].values()) if cb_mesh.checked else []
    if movable and not cb_movebg.checked:
        meshes = []
    fills, (wire_positions, wire_colors) = _build(meshes, movable)
    groups = (G_MOVE,) if movable else (G_GROUND, G_WALL, G_ROOF)
    for group in groups:
        positions, colors = fills[group]
        overlay.mesh(group, positions, colors if len(colors) else array("I", [0]))
    draw.mesh(G_MOVE_WIRE if movable else G_WIRE, wire_positions,
              wire_colors if len(wire_colors) else array("I", [0]), lines=True,
              thickness=sl_wire_thickness.value, opacity=sl_wire.value)


def _options():
    return (cb_mesh.checked, cb_movebg.checked, cb_ground.checked, cb_slope.checked, cb_wall.checked,
            cb_roof.checked, cb_filled.checked, cb_wire.checked, cb_wire_types.checked,
            (round(sl_wire.value, 3), round(sl_wire_thickness.value, 2)) if cb_wire.checked else None)


def refresh_collision(force=False):
    snapshot = collision.read_collision(None if force else state["snapshot"])
    state["snapshot"] = snapshot
    meshes = snapshot["meshes"].values()
    static_key = (_options(), tuple(sorted((m["slot"], m["bgw"], m["v_tbl"], m["t_num"])
                                           for m in meshes if not m["is_movebg"])))
    move_key = (_options(), tuple(sorted((m["slot"], m["bgw"], m["vertex_probe"])
                                         for m in meshes if m["is_movebg"])))
    if force or static_key != state["key"]:
        _upload(False)
        state["key"] = static_key
    if force or move_key != state["move_key"]:
        _upload(True)
        state["move_key"] = move_key
    counts = collision.summary(snapshot)
    info.set(f"{counts['meshes']} meshes ({counts['movebg']} movable), {counts['triangles']} triangles")


def _floor_ray(camera, positions, colors):
    """Link floor ray: the engine's query origin, its accepted hit and floor triangle (on top)."""
    if not cb_floor_ray.checked:
        return
    query = floor.read_link_ground()
    draw.text((14, 54), C_LINK, floor.describe(query), 14)
    if query is None or not query["valid"]:
        return
    origin = query["origin"]
    if query["floor"]:
        hit = (origin[0], query["height"], origin[2])
        positions.extend(origin + hit)
        colors.append(C_LINK)
        mesh = (state["snapshot"] or {}).get("meshes", {}).get(query["floor"][0])
        index = query["floor"][1]
        if mesh and index < len(mesh["tris"]):
            points = [mesh["verts"][v] for v in mesh["tris"][index][:3]]
            for i in range(3):
                positions.extend(points[i] + points[(i + 1) % 3])
                colors.append(C_LINK)
        for point, radius, color in ((hit, 5, C_LINK), (origin, 4, 0xFFFFFF33)):
            screen = camera.project(*point)
            if screen is not None and camera.on_screen(screen):
                overlay.circle_filled(screen[:2], radius, color)
    else:
        # No accepted floor: a dashed, visibly truncated diagnostic ray, as in the original.
        length = max(1500.0, sl_radius.value or 12000.0)
        for i in range(16):
            top, bottom = origin[1] - i * length / 16, origin[1] - (i + 0.5) * length / 16
            positions.extend((origin[0], top, origin[2], origin[0], bottom, origin[2]))
            colors.append(C_LINK)


def _triangle_inspector(camera, positions, colors):
    """Triangle Inspector: outline one collision triangle and list its Ti properties on screen."""
    if not cb_tri_inspector.checked or state["snapshot"] is None:
        return
    query = floor.read_link_ground()
    target = query["floor"] if query and query["valid"] else None
    if target is None or len(target) != 2:
        draw.text((14, 76), C_INSPECT, "Triangle Inspector: Link has no accepted floor", 14)
        return
    mesh = state["snapshot"]["meshes"].get(target[0])
    info = collision.triangle_info(mesh, target[1]) if mesh else None
    if info is None:
        draw.text((14, 76), C_INSPECT, f"Triangle Inspector: BG {target[0]} has no triangle {target[1]}", 14)
        return
    points = info["points"]
    for i in range(3):
        positions.extend(points[i] + points[(i + 1) % 3])
        colors.append(C_INSPECT)
    props = info["properties"]
    lines = [f"BG {info['slot']} / triangle {info['index']}  {info['surface']}  ny {info['normal'][1]:.3f}  "
             f"Ti {info['ti']}  group {info['group']}"]
    if props:
        lines.append("  ".join(f"{name} {props[name]}" for name in INSPECT_FIELDS[:6]))
        lines.append("  ".join(f"{name} {props[name]}" for name in INSPECT_FIELDS[6:]))
        through = [name for name in INSPECT_FLAGS if props[name]]
        lines.append("flags: " + (", ".join(through) if through else "none"))
    for index, line in enumerate(lines):
        draw.text((14, 76 + 18 * index), C_INSPECT, line, 14)


def _culling(camera, positions, colors):
    """Culling overlay: each cull-checked actor's volume, coloured by the game's draw verdict."""
    if not cb_culling.checked:
        _cull_fills([])
        return
    if event.get_frame_count() % 3 == 0 or not state["cull"]:
        try:
            state["cull"] = cull.read_volumes()
        except RuntimeError as error:
            cull_info.set(f"Culling unavailable: {error}")
            state["cull"] = []
            return
    shown = 0
    for volume in state["cull"]:
        if not (cb_cull_hidden.checked if volume["culled"] else cb_cull_visible.checked):
            continue
        color = C_CULL_HIDDEN if volume["culled"] else C_CULL_VISIBLE
        shown += 1
        for a, b in cull.segments(volume):
            positions.extend(a + b)
            colors.append(color)
        if cb_cull_labels.checked:
            point = camera.project(*cull.centre(volume))
            if point is not None and camera.on_screen(point) and point[2] < 8000:
                draw.text((point[0] + 4, point[1] - 6), T_CULL_HIDDEN if volume["culled"] else T_CULL_VISIBLE,
                          volume["label"])
    shown_volumes = [v for v in state["cull"]
                     if (cb_cull_hidden.checked if v["culled"] else cb_cull_visible.checked)]
    _cull_fills(shown_volumes if cb_cull_filled.checked else [])
    hidden = sum(1 for v in state["cull"] if v["culled"])
    cull_info.set(f"{len(state['cull'])} cull-checked actors: {len(state['cull']) - hidden} drawn, {hidden} not drawn; "
                  f"{shown} outlined")


def _cull_fills(volumes):
    """Filled cull volumes, re-uploaded only when the volumes or the fill opacity change."""
    key = (tuple((v["actor"], v["culled"], v["kind"], tuple(v.get("corners") or ()), v.get("centre"), v.get("radius"))
                 for v in volumes), round(sl_cull_fill.value, 3))
    if key == state["cull_fill_key"]:
        return
    state["cull_fill_key"] = key
    positions, colors = array("f"), array("I")
    for volume in volumes:
        color = C_CULL_HIDDEN if volume["culled"] else C_CULL_VISIBLE
        tris = cull.fill_triangles(volume)
        for a, b, c in tris:
            positions.extend(a + b + c)
        colors.extend([color | 0xFF000000] * len(tris))
    _upload_fill(G_CULL_FILL, positions, colors, sl_cull_fill.value)


def _colliders(camera):
    """This frame's registered colliders: wireframes in their own on-top group, plus labels."""
    roles = [("at", cb_attack.checked, C_ATTACK), ("tg", cb_target.checked, C_TARGET),
             ("co", cb_push.checked, C_PUSH)]
    positions, colors = array("f"), array("I")
    fill_positions, fill_colors = array("f"), array("I")
    filled = cb_collider_filled.checked
    state["collider_fill"] = (fill_positions, fill_colors)
    if not cb_colliders.checked or not any(enabled for _, enabled, _ in roles):
        state["records"] = []
        collider_info.set("Collider wireframes are off." if not cb_colliders.checked else "")
        return positions, colors
    colliders.set_keep_last(cb_keep_last.checked)
    if cb_freeze.checked != state.get("freeze", False):   # this box changed: (un)freeze the shared list
        state["freeze"] = cb_freeze.checked
        colliders.freeze() if cb_freeze.checked else colliders.unfreeze()
    try:
        snapshot = colliders.read_colliders()
    except (RuntimeError, ValueError) as error:
        collider_info.set(f"Colliders unavailable: {error}")
        return positions, colors
    try:
        link = Player().base
    except RuntimeError:
        link = 0
    state["records"] = list(snapshot["colliders"].values())
    _enemy_hp(camera, state["records"], link)
    for record in snapshot["colliders"].values():
        role_color = next((color for role, enabled, color in roles if enabled and role in record["roles"]), None)
        if role_color is None:
            continue
        if role_color == C_PUSH and record["owner"] == link:
            role_color = C_PUSH_LINK
        flat, count = colliders.wire_positions(record)
        positions.extend(flat)
        colors.extend([role_color] * count)
        if filled:
            flat, count = colliders.fill_positions(record)
            fill_positions.extend(flat)
            fill_colors.extend([role_color] * count)
        point = camera.project(*record["shape"]["center"])
        if point is None or not camera.on_screen(point) or point[2] > 6000:
            continue
        lines = []
        if "at" in record["roles"] and cb_attack.checked:
            if cb_attack_info.checked:
                lines.append((T_ATTACK_INFO, ("/".join(colliders.attack_type_names(record["at_type"])) or "NONE")
                              + f"  DMG {record['at_power']}"))
            if cb_attack_names.checked:
                lines.append((T_ATTACK, colliders.owner_label(record)))
        if "tg" in record["roles"] and cb_target.checked:
            if cb_target_info.checked:
                lines.append((T_TARGET_INFO, colliders.target_type_name(record["tg_type"])))
            if cb_target_names.checked and not ("at" in record["roles"] and cb_attack.checked and cb_attack_names.checked):
                lines.append((T_TARGET, colliders.owner_label(record)))
        if "co" in record["roles"] and cb_push.checked and cb_push_names.checked and not lines:
            lines.append((T_PUSH, colliders.owner_label(record)))
        for index, (color, text) in enumerate(lines):
            draw.text((point[0] + 4, point[1] - 15 * (len(lines) - index)), color, text[:80])
    counts = snapshot["counts"]
    ownerless = sum(1 for r in snapshot["colliders"].values() if not r["owner"])
    source = {"snapshot": "frame snapshot", "live": "live registry", "held": "HELD (none registered now)",
              "frozen": "FROZEN list",
              "arrays": "uncleared arrays (may include stale entries)"}[snapshot["source"]]
    collider_info.set(f"AT {counts['at']}/256, TG {counts['tg']}/768, CO {counts['co']}/256 registered; "
                      f"{ownerless} ownerless, {snapshot['unknown']} unrecognised; from {source}"
                      + (f" ({snapshot['note']})" if snapshot["source"] != "snapshot" and snapshot["note"] else "")
                      + ("" if draw.GROUP_STYLE else "; " + LEGACY_NOTE))
    return positions, colors


def _trigger_options():
    enabled = tuple(name for name, box in (("load", cb_load), ("event", cb_event), ("switch", cb_switch),
                                           ("other", cb_other)) if box.checked)
    # Fills share the global fill opacity, so bake the trigger opacity in relative to it.
    relative = min(1.0, sl_trigger.value / sl_fill.value) if sl_fill.value > 0 else 0.0
    floors = cb_load.checked and cb_load_floors.checked
    return enabled, cb_filled_triggers.checked, cb_on_top_triggers.checked, round(relative, 3), floors


def _load_floors(floors):
    """Exit floors from the collision snapshot, recomputed only when the meshes change."""
    if not floors or state["snapshot"] is None:
        state["zones"], state["zone_key"] = [], None
        return
    key = (state["key"], state["move_key"])
    if key != state["zone_key"]:
        state["zones"] = load_zones.zones(state["snapshot"]["meshes"].values())
        state["zone_key"] = key


def _triggers(camera, force=False):
    """Re-read tag actors every few frames; rebuild the trigger meshes only when they change."""
    options = _trigger_options()
    enabled, filled, on_top, relative, floors = options
    _load_floors(floors)
    if force or event.get_frame_count() % TRIGGER_REFRESH == 0 or state["trigger_key"] is None:
        try:
            state["triggers"] = triggers.read_triggers(enabled) if enabled else []
        except RuntimeError as error:
            trigger_info.set(f"Triggers unavailable: {error}")
            state["triggers"] = []
    key = (options, tuple((t[0], t[1], t[2], t[3], t[4]) for t in state["triggers"]), state["zone_key"])
    if key != state["trigger_key"]:
        state["trigger_key"] = key
        fill_positions, fill_colors = array("f"), array("I")
        line_positions, line_colors = array("f"), array("I")
        alpha = int(round(relative * 255)) << 24
        counts = {}
        for trigger in state["triggers"]:
            color = triggers.COLORS[trigger[1]]
            counts[trigger[1]] = counts.get(trigger[1], 0) + 1
            tris, segments = triggers.geometry(trigger)
            if filled:
                for a, b, c in tris:
                    fill_positions.extend(a + b + c)
                    fill_colors.append((color & 0xFFFFFF) | alpha)
            for a, b in segments:
                line_positions.extend(a + b)
                line_colors.append(color)
        load = triggers.COLORS["load"]
        for zone in state["zones"]:
            tris, segments = load_zones.geometry(zone)
            if filled:
                for a, b, c in tris:
                    fill_positions.extend(a + b + c)
                    fill_colors.append((load & 0xFFFFFF) | alpha)
            for a, b in segments:
                line_positions.extend(a + b)
                line_colors.append(load)
        if state["zones"]:
            counts["load floor"] = len(state["zones"])
        state["trigger_fill"] = (fill_positions, fill_colors, on_top)
        state["legacy_key"] = None
        if draw.GROUP_STYLE:
            overlay.mesh(G_TRIGGER_FILL, fill_positions, fill_colors if len(fill_colors) else EMPTY, on_top=on_top)
        overlay.mesh(G_TRIGGER_LINES, line_positions, line_colors if len(line_colors) else array("I", [0]),
                     lines=True, on_top=on_top)
        trigger_info.set(", ".join(f"{counts[name]} {name}" for name in sorted(counts)) or "No triggers shown.")
    if cb_trigger_names.checked:
        from ww.actor import Actor
        for trigger in state["triggers"]:
            kind, _category, position, value, extra, base = trigger
            center = position if kind == "box" else (position[0], position[1] + extra * 0.5, position[2])
            point = camera.project(*center)
            if point is None or not camera.on_screen(point) or point[2] > 8000:
                continue
            try:
                label = Actor(base).label
            except (RuntimeError, ValueError):
                label = f"0x{base:08X}"
            draw.text((point[0] + 4, point[1] - 14), T_TRIGGER[trigger[1]], f"{trigger[1]}: {label}")
        for zone in state["zones"]:
            center = zone["center"]
            point = camera.project(center[0], center[1] + load_zones.HEIGHT * 0.5, center[2])
            if point is None or not camera.on_screen(point) or point[2] > 8000:
                continue
            draw.text((point[0] + 4, point[1] - 14), T_TRIGGER["load"], f"load: exit {zone['exit_id']} (BG {zone['slot']})")


def _labels(camera):
    if cb_dot.checked:
        try:
            point = camera.project(*Player().pos3d())
        except RuntimeError:
            point = None
        if point is not None:
            overlay.circle_filled(point[:2], 7, 0xFF000000)
            overlay.circle_filled(point[:2], 5, C_LINK)
    if cb_names.checked:
        try:
            for actor in iter_actors():
                point = camera.project(*actor.pos3d())
                if point is not None and camera.on_screen(point) and point[2] < 8000:
                    draw.text((point[0] + 4, point[1] - 16), T_ACTOR, actor.label)
        except RuntimeError:
            pass
    if cb_bg_names.checked:
        from ww.actor import Actor
        for mesh in state["snapshot"]["meshes"].values():
            if not mesh["is_movebg"] or not memory.is_valid_address(mesh["actor"], 0x37C):
                continue
            try:
                actor = Actor(mesh["actor"])
                point = camera.project(*actor.pos3d())
            except (RuntimeError, ValueError):
                continue
            if point is not None and camera.on_screen(point):
                draw.text((point[0] + 4, point[1]), T_MOVEBG, f"BG {mesh['slot']}: {actor.label}")


# ---- Free cam, enemy HP, actor and collider selectors ----------------------------------------------
FREECAM_BACKGROUND = 0xFF15181D
C_SELECT = 0xFFFFFFFF
T_SELECT = 0xFFFFE14D
ACTOR_OLD_POS = 0x300                 # fopAc old position (GC 0x1E4 + 0x11C)
ACTOR_HP = 0x3A0                      # s8 max health, s8 health (d_cc_uty::cc_at_check 0x025192A8 subtracts damage at +0x3A1)
SET_HOOK, SET_OPCODE = 0x0200E240, 0x80040000   # cCcS::Set entry: lwz r0,0(r4); r4 = the collider
SHAPE_POINTS = {"sphere": (0x118,), "cylinder": (0x118,), "capsule": (0x118, 0x124),
                "triangle": (0x12C, 0x138, 0x144)}
AABB_POINTS = (0xF8, 0x104)
PICK_PIXELS = 28.0
select = dict(actor=None, actor_lock=None, collider=None, offsets={}, drag=None, hook=None, hook_error="",
              left=False, right=False, mouse=None, captured=False, pad=False)
free = dict(eye=None, yaw=0.0, pitch=0.0)


def _mouse():
    """(x, y, inside, left, right) over the game image, or None on Cemu builds without pointer input."""
    if not draw.POINTER:
        return None
    try:
        return overlay.mouse()
    except (AttributeError, RuntimeError):
        return None


def _vec(address):
    return tuple(memory.read_f32(address + 4 * i) for i in range(3))


def _write_vec(address, value):
    for i in range(3):
        memory.write_f32(address + 4 * i, float(value[i]))


def _freecam_from(camera):
    """Start the free cam where the game camera is."""
    back = camera.view[2][:3]
    forward = (-back[0], -back[1], -back[2])
    free.update(eye=camera.camera_position(), yaw=math.degrees(math.atan2(-forward[0], -forward[2])),
                pitch=math.degrees(math.asin(max(-1.0, min(1.0, forward[1])))))


def _freecam(game_camera, mouse):
    """Move the free cam (mouse right-drag looks; gamepad moves/looks) and return it as the camera."""
    if free["eye"] is None or btn_freecam_reset.clicked:
        if game_camera.valid:
            _freecam_from(game_camera)
        else:
            free.update(eye=(0.0, 1000.0, 3000.0), yaw=0.0, pitch=-15.0)
    if mouse is not None:
        x, y, inside, _left, right = mouse
        if right and select["right"] and select["mouse"] is not None and inside:
            free["yaw"] -= (x - select["mouse"][0]) * 0.25
            free["pitch"] = max(-89.0, min(89.0, free["pitch"] - (y - select["mouse"][1]) * 0.25))
    proj = game_camera.proj if game_camera.valid else None
    camera = freecam.FreeCamera(free["eye"], free["yaw"], free["pitch"], proj, flip_y=cb_flip.checked)
    if cb_freecam_pad.checked:
        pad = controller.get_state(0)
        buttons = pad.get("buttons", 0)
        speed = sl_freecam_speed.value * (3.0 if buttons & controller.BUTTONS["R"] else 1.0)
        lift = (1.0 if buttons & controller.BUTTONS["ZR"] else 0.0) - (1.0 if buttons & controller.BUTTONS["ZL"] else 0.0)
        lx, ly = pad.get("left_x", 0.0), pad.get("left_y", 0.0)
        lx, ly = (lx if abs(lx) > 0.15 else 0.0), (ly if abs(ly) > 0.15 else 0.0)
        move = [camera.forward[i] * ly + camera.right[i] * lx for i in range(3)]
        move[1] += lift
        free["eye"] = tuple(free["eye"][i] + move[i] * speed for i in range(3))
        rx, ry = pad.get("right_x", 0.0), pad.get("right_y", 0.0)
        free["yaw"] -= (rx if abs(rx) > 0.15 else 0.0) * 3.0
        free["pitch"] = max(-89.0, min(89.0, free["pitch"] + (ry if abs(ry) > 0.15 else 0.0) * 2.0))
        controller.set_state(0, buttons=0, left_x=0.0, left_y=0.0, right_x=0.0, right_y=0.0)
        select["pad"] = True
        camera = freecam.FreeCamera(free["eye"], free["yaw"], free["pitch"], proj, flip_y=cb_flip.checked)
    else:
        _release_pad()
    return camera


def _release_pad():
    if select["pad"]:
        controller.clear_state(0)
        select["pad"] = False


def _enemy_hp(camera, records, link):
    """HP bars over the owners of target colliders (s8 max / current health)."""
    if not cb_enemy_hp.checked:
        return
    tops = {}
    for record in records:
        owner = record["owner"]
        if not owner or owner == link or "tg" not in record["roles"]:
            continue
        shape = record["shape"]
        top = shape["center"][1] + shape.get("height", 0.0) + shape.get("radius", 0.0)
        if owner not in tops or top > tops[owner][1]:
            tops[owner] = (shape["center"][0], top, shape["center"][2])
    for owner, top in tops.items():
        try:
            maximum, health = memory.read_s8(owner + ACTOR_HP), memory.read_s8(owner + ACTOR_HP + 1)
        except (RuntimeError, ValueError):
            continue
        if not (0 < maximum <= 127 and 0 <= health <= maximum):
            continue
        point = camera.project(top[0], top[1] + 30.0, top[2])
        if point is None or not camera.on_screen(point) or point[2] > 6000:
            continue
        x, y, width = point[0] - 30, point[1] - 6, 60.0
        overlay.rect_filled((x - 1, y - 1), (x + width + 1, y + 7), 0xE0000000)
        overlay.rect_filled((x, y), (x + width * health / maximum, y + 6),
                            0xFF3DDC5A if health * 2 > maximum else 0xFFFFB020 if health * 4 > maximum else 0xFFFF3D3D)
        draw.text((x + width + 5, y - 5), 0xFFFFFFFF, f"{health}/{maximum}", 13)


def _patch_hook():
    """The cCcS::Set patch hook that applies collider offsets before the collision checks."""
    if select["hook"] is None and not select["hook_error"]:
        try:
            select["hook"] = memory.add_patch_hook(SET_HOOK, 4, expected_opcode=SET_OPCODE)
        except AttributeError:
            select["hook_error"] = "moving colliders needs a newer Cemu build (patch hooks)"
        except (RuntimeError, ValueError) as error:
            select["hook_error"] = str(error)
    return select["hook"]


def _collider_adds(record, delta):
    """(offset, delta) float patches that translate one collider shape (and its AABB) by delta."""
    adds = []
    for base in SHAPE_POINTS.get(record["kind"], ()) + AABB_POINTS:
        adds += [(base + 4 * i, delta[i]) for i in range(3)]
    if record["kind"] == "triangle":            # plane distance: d - n.delta (the normal is unchanged)
        normal = _vec(record["address"] + 0x118)
        adds.append((0x124, -sum(normal[i] * delta[i] for i in range(3))))
    return adds


def _set_collider_offset(record, delta):
    hook = _patch_hook()
    if hook is None:
        return False
    if delta is None or not any(delta):
        select["offsets"].pop(record["address"], None)
        hook.set(record["address"], None)
    else:
        select["offsets"][record["address"]] = delta
        hook.set(record["address"], _collider_adds(record, delta))
    return True


def _pick(camera, point, candidates):
    """The candidate (item, world position) nearest to an overlay point, within PICK_PIXELS."""
    best, best_distance = None, PICK_PIXELS
    for item, position in candidates:
        screen = camera.project(*position)
        if screen is None or not camera.on_screen(screen):
            continue
        distance = math.hypot(screen[0] - point[0], screen[1] - point[1])
        if distance < best_distance:
            best, best_distance = (item, position), distance
    return best


def _actor_candidates():
    try:
        return [(actor.base, actor.pos3d()) for actor in iter_actors()]
    except RuntimeError:
        return []


def _selectors(camera, mouse, records, positions, colors):
    """Actor / Collider Selector: click to select, drag in the view plane to move."""
    active = cb_actor_select.checked or cb_collider_select.checked
    if not cb_actor_select.checked:
        select.update(actor=None, actor_lock=None)
    if not cb_collider_select.checked:
        select["collider"] = None
    if btn_collider_reset_all.clicked:
        for address in list(select["offsets"]):
            if select["hook"] is not None:
                select["hook"].set(address, None)
        select["offsets"].clear()
    if active and not draw.POINTER:
        select_info.set("Selectors need a newer Cemu build (overlay.mouse).")
        return
    if draw.POINTER and active != select["captured"]:
        overlay.capture_mouse(active)                 # clicks select things instead of touching the GamePad
        select["captured"] = active
    by_address = {r["address"]: r for r in records}
    if mouse is not None and active:
        x, y, inside, left, _right = mouse
        if left and not select["left"] and inside:
            select["drag"] = None
            hit = None
            if cb_collider_select.checked:
                hit = _pick(camera, (x, y), [(r["address"], r["shape"]["center"]) for r in records])
                if hit:
                    depth = freecam.view_depth(camera, hit[1])
                    select["collider"] = hit[0]
                    select["drag"] = dict(kind="collider", target=hit[0], depth=depth,
                                          anchor=freecam.point_at_depth(camera, x, y, depth),
                                          start=select["offsets"].get(hit[0], (0.0, 0.0, 0.0)))
            if hit is None and cb_actor_select.checked:
                hit = _pick(camera, (x, y), _actor_candidates())
                if hit:
                    depth = freecam.view_depth(camera, hit[1])
                    select["actor"] = hit[0]
                    select["drag"] = dict(kind="actor", target=hit[0], depth=depth, start=hit[1],
                                          anchor=freecam.point_at_depth(camera, x, y, depth))
            if hit is None:
                select.update(actor=None, collider=None)
        elif left and select["drag"] is not None:
            drag = select["drag"]
            now = freecam.point_at_depth(camera, x, y, drag["depth"])
            moved = tuple(now[i] - drag["anchor"][i] for i in range(3))
            target = tuple(drag["start"][i] + moved[i] for i in range(3))
            if drag["kind"] == "actor":
                _move_actor(drag["target"], target)
                if select["actor_lock"] is not None:
                    select["actor_lock"] = target
            elif drag["target"] in by_address:
                _set_collider_offset(by_address[drag["target"]], target)
        elif not left:
            select["drag"] = None
    lines = []
    if select["collider"] in by_address:
        record = by_address[select["collider"]]
        if btn_collider_reset.clicked:
            _set_collider_offset(record, None)
        flat, count = colliders.wire_positions(record)
        positions.extend(flat)
        colors.extend([C_SELECT] * count)
        lines += _collider_lines(record)
    if select["actor"] is not None:
        lines += _actor_lines(camera)
    for index, line in enumerate(lines):
        draw.text((14, 100 + 17 * index), T_SELECT, line, 14)
    if select["hook_error"] and cb_collider_select.checked:
        select_info.set("Collider Selector: " + select["hook_error"])
    elif active:
        select_info.set(f"{len(select['offsets'])} collider offsets active; drag to move, or reset below."
                        if select["offsets"] else "Click an actor or collider over the game; drag it to move it.")


def _collider_lines(record):
    shape = record["shape"]
    lines = [f"Collider 0x{record['address']:08X}  {record['kind']}  owner {colliders.owner_label(record)}  "
             f"roles {'/'.join(sorted(r.upper() for r in record['roles']))}"]
    if "at" in record["roles"]:
        lines.append(f"  AT {'/'.join(colliders.attack_type_names(record['at_type'])) or 'NONE'}  "
                     f"DMG {record['at_power']}  {'HIT' if record['at_hit'] else 'no hit'}  sprm 0x{record['at_sprm']:X}")
    if "tg" in record["roles"]:
        lines.append(f"  TG {colliders.target_type_name(record['tg_type'])}  "
                     f"{'HIT' if record['tg_hit'] else 'no hit'}  sprm 0x{record['tg_sprm']:X}")
    if "co" in record["roles"]:
        lines.append(f"  CO {colliders.physical_collision_name(record['co_sprm'])}  "
                     f"{'HIT' if record['co_hit'] else 'no hit'}")
    lines.append("  " + "  ".join(f"{k} {tuple(round(c, 1) for c in v) if isinstance(v, tuple) else round(v, 2)}"
                                  for k, v in shape.items() if k != "points"))
    offset = select["offsets"].get(record["address"])
    if offset:
        lines.append("  offset " + str(tuple(round(c, 1) for c in offset)))
    return lines


def _actor_lines(camera):
    from ww.actor import Actor
    try:
        actor = Actor(select["actor"])
        position = actor.pos3d()
    except (RuntimeError, ValueError):
        select["actor"] = None
        return []
    point = camera.project(*position)
    if point is not None and camera.on_screen(point):
        overlay.circle((point[0], point[1]), 12, T_SELECT, 2)
    return [f"Actor {actor.label}  0x{actor.base:08X}  pos {tuple(round(c, 1) for c in position)}"
            + ("  LOCKED" if select["actor_lock"] is not None else "")]


def _move_actor(base, position):
    try:
        p = require_supported()
        _write_vec(base + p.actor_position, position)
        _write_vec(base + ACTOR_OLD_POS, position)
        _write_vec(base + p.actor_velocity, (0.0, 0.0, 0.0))
        return True
    except (RuntimeError, ValueError):
        return False


def _actor_buttons():
    lock, to_link, from_link = btn_actor_lock.clicked, btn_actor_to_link.clicked, btn_link_to_actor.clicked
    actor = select["actor"]
    if actor is None:
        return
    from ww.actor import Actor
    try:
        link = Player()
        link_pos = link.pos3d()
    except RuntimeError:
        link, link_pos = None, None
    if lock:
        select["actor_lock"] = None if select["actor_lock"] is not None else Actor(actor).pos3d()
    if to_link and link_pos is not None:
        _move_actor(actor, link_pos)
        if select["actor_lock"] is not None:
            select["actor_lock"] = link_pos
    if from_link and link is not None:
        _move_actor(link.base, Actor(actor).pos3d())
    if select["actor_lock"] is not None:
        _move_actor(actor, select["actor_lock"])


@event.on_frameadvance
def update():
    refresh = btn_refresh.clicked
    if refresh:
        state["key"] = state["move_key"] = None
        refresh_collision(force=True)
    elif event.get_frame_count() % 4 == 0 or state["snapshot"] is None:
        try:
            refresh_collision()
        except (RuntimeError, ValueError) as error:
            info.set(f"Collision unavailable: {error}")
            return
    overlay.clear()
    mouse = _mouse()
    camera = Projector(flip_y=cb_flip.checked)
    if cb_freecam.checked:
        camera = _freecam(camera, mouse)
    else:
        _release_pad()
    if not camera.valid:
        overlay.mesh_camera((0.0,) * 12, (0.0,) * 16, enabled=False)
        draw.text((16, 16), 0xFFFF5050, "Collision viewer: " + camera.problem, 16)
        return
    draw.mesh_camera([v for row in camera.view for v in row], [v for row in camera.proj for v in row],
                     background=FREECAM_BACKGROUND if cb_hide_game.checked else 0,
                        flip_y=cb_flip.checked, fill_opacity=sl_fill.value, line_opacity=sl_wire.value,
                        max_distance=sl_radius.value, max_triangles=int(sl_budget.value),
                        line_thickness=1.0 if draw.GROUP_STYLE else
                        sl_collider_thickness.value if cb_colliders.checked else sl_wire_thickness.value,
                        enabled=True)
    _triggers(camera, force=refresh)
    collider_positions, collider_colors = _colliders(camera)
    _upload_fill(G_COLLIDER_FILL, *state["collider_fill"], sl_collider_fill.value)
    if draw.GROUP_STYLE:                             # own group, thickness and opacity
        draw.mesh(G_COLLIDERS, collider_positions, collider_colors if len(collider_colors) else array("I", [0]),
                  lines=True, on_top=True, thickness=sl_collider_thickness.value, opacity=sl_collider_opacity.value)
        positions, colors = array("f"), array("I")   # on-top line group: floor ray, culling, inspector
    else:                                            # older Cemu (groups 0-8): share the on-top group,
        factor = sl_collider_opacity.value / sl_wire.value if sl_wire.value > 0 else 0.0   # opacity baked in
        positions = collider_positions
        colors = array("I", (draw.scale_alpha(c, factor) for c in collider_colors))
    _floor_ray(camera, positions, colors)
    _culling(camera, positions, colors)
    _triangle_inspector(camera, positions, colors)
    _actor_buttons()
    _selectors(camera, mouse, state.get("records", []), positions, colors)
    if mouse is not None:
        select.update(left=mouse[3], right=mouse[4], mouse=(mouse[0], mouse[1]))
    if not draw.GROUP_STYLE:
        _upload_legacy_fills()
    overlay.mesh(G_ON_TOP, positions, colors if len(colors) else array("I", [0]), lines=True, on_top=True)
    _labels(camera)


@event.on_stop
def close():
    overlay.clear_mesh()
    _release_pad()
    if select["hook"] is not None:                 # takes every collider offset back out
        select["hook"].remove()


try:
    refresh_collision(force=True)
except (RuntimeError, ValueError) as error:
    info.set(f"Collision unavailable: {error}")
print("TWW Collision Viewer running: settings are in its window.")
