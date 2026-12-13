"""Actor viewer for Wind Waker HD USA: projected markers and names for loaded actors.

HD port of the "Actor Names" view from the Dolphin collision/actor viewer, drawn over
the game with cemu.overlay. Its settings window (Tools > Python scripting > Show script
windows) has the options the Dolphin viewer kept as checkboxes. Colliders, triggers
and cull boxes are not drawn yet: their HD layouts still need verifying.
Run camera_probe.py first to confirm the projection lines up in your setup.
Read-only: this script never writes game memory.
"""
from cemu import event, gui, overlay
from ww.actor import iter_actors, proc_id
from ww.camera import Projector
from ww.profile import require_supported

LABEL_HEIGHT = 60.0       # draw labels this far above the actor's origin
TEXT_SIZE = 15.0
PLAYER, CHEST, OTHER, BACK = 0xFF40FF40, 0xFFFFD040, 0xFFFFFFFF, 0xA0101418

require_supported()
CHEST_PID = proc_id("takara")

panel = gui.window("WWHD Actor Viewer")
show_markers = panel.checkbox("Show markers", True, group="Display")
show_names = panel.checkbox("Show names", True, group="Display")
show_addresses = panel.checkbox("Show addresses", False, group="Display")
show_link = panel.checkbox("Include Link", True, group="Display")
room_only = panel.checkbox("Current room only", False, group="Filter")
chests_only = panel.checkbox("Chests only", False, group="Filter")
flip_y = panel.checkbox("Flip Y (if the probe needed it)", False, group="Camera")
distance = panel.slider_float("Max distance", 500.0, 20000.0, group="Filter")
distance.value = 6000.0
name_filter = panel.input_text("Name contains", "", group="Filter")
summary = panel.text("", group="Display")
print("WWHD actor viewer running: settings are in its window.")


def color_for(actor):
    if actor.is_player:
        return PLAYER
    if actor.pid == CHEST_PID:
        return CHEST
    return OTHER


def faded(color, dist, max_distance):
    """Fade far actors so nearby labels stay readable."""
    alpha = (color >> 24) & 0xFF
    scale = max(0.35, 1.0 - dist / max_distance)
    return (int(alpha * scale) << 24) | (color & 0x00FFFFFF)


@event.on_frameadvance
def update():
    overlay.clear()
    camera = Projector(flip_y=flip_y.checked)
    if not camera.valid:
        overlay.text((16, 690), 0xFFFF5050, "Actor viewer: " + camera.problem, 16)
        summary.set("Camera: " + camera.problem)
        return
    try:
        actors = list(iter_actors())
    except RuntimeError as error:
        overlay.text((16, 690), 0xFFFFE040, "Actor viewer: " + str(error), 16)
        summary.set(str(error))
        return
    max_distance = max(1.0, distance.value)
    query = name_filter.value.strip().lower()
    link_room = next((actor.room for actor in actors if actor.is_player), None)
    shown = 0
    for actor in actors:
        if actor.is_player and not show_link.checked:
            continue
        if room_only.checked and link_room is not None and actor.room != link_room:
            continue
        if chests_only.checked and actor.pid != CHEST_PID:
            continue
        name = actor.label
        if query and query not in name.lower():
            continue
        x, y, z = actor.pos3d()
        base = camera.project(x, y, z)
        if base is None or base[2] > max_distance or not camera.on_screen(base, 40):
            continue
        color = faded(color_for(actor), base[2], max_distance)
        if show_markers.checked:
            overlay.circle_filled(base[:2], 4, color)
        if show_names.checked:
            top = camera.project(x, y + LABEL_HEIGHT, z) or base
            label = name + (f" @{actor.base:08X}" if show_addresses.checked else "")
            overlay.line(base[:2], top[:2], color & 0x80FFFFFF, 1)
            overlay.text((top[0] + 4, top[1] - TEXT_SIZE), color, label, TEXT_SIZE)
        shown += 1
    text = f"Actors loaded {len(actors)}, shown {shown}"
    overlay.rect_filled((10, 686), (330, 712), BACK, 4)
    overlay.text((16, 690), 0xFFFFFFFF, text, 16)
    if event.get_frame_count() % 15 == 0:
        summary.set(text)
