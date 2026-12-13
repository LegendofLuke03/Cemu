"""Check the HD camera projection before trusting overlay viewers.

Run it while Link is standing in a normal gameplay area. A green cross should sit on
Link's feet and follow him as the camera moves. If it is mirrored vertically, tick
"Flip Y" in the probe's window (and in the actor viewer's). "Print matrices" writes
the camera matrices to the scripting output. Read-only: never writes game memory.
"""
from cemu import event, gui, overlay
from ww.actors import Player
from ww.camera import Projector
from ww.profile import require_supported

GREEN, YELLOW, WHITE, RED = 0xFF40FF40, 0xFFFFE040, 0xFFFFFFFF, 0xFFFF5050

require_supported()
panel = gui.window("Camera probe")
flip = panel.checkbox("Flip Y", False)
print_button = panel.button("Print matrices")
readout = panel.text("")
print("Camera probe running: the green cross should track Link's feet.")


def cross(point, color, size=12.0):
    x, y = point[0], point[1]
    overlay.line((x - size, y), (x + size, y), color, 2)
    overlay.line((x, y - size), (x, y + size), color, 2)


@event.on_frameadvance
def update():
    overlay.clear()
    cross((640, 360), 0x60FFFFFF, 8)  # canvas centre, for orientation
    camera = Projector(flip_y=flip.checked)
    frame = event.get_frame_count()
    if print_button.clicked:
        print(camera.describe())
    if not camera.valid:
        overlay.text((16, 16), RED, "Camera: " + camera.problem, 18)
        return
    try:
        link = Player()
    except RuntimeError as error:
        overlay.text((16, 16), YELLOW, "Waiting for Link: " + str(error), 18)
        return
    x, y, z = link.pos3d()
    feet = camera.project(x, y, z)
    head = camera.project(x, y + 140.0, z)
    if feet is None:
        overlay.text((16, 16), YELLOW, "Link is behind the camera", 18)
        return
    cross(feet, GREEN)
    if head is not None:
        overlay.line(feet[:2], head[:2], YELLOW, 2)
    overlay.text((feet[0] + 14, feet[1] - 8), WHITE,
                 f"Link ({x:.0f}, {y:.0f}, {z:.0f})  screen ({feet[0]:.0f}, {feet[1]:.0f})  {feet[2]:.0f} units", 16)
    if frame % 10 == 0:
        readout.set(f"Link ({x:.1f}, {y:.1f}, {z:.1f}) -> screen ({feet[0]:.0f}, {feet[1]:.0f}), {feet[2]:.0f} units")
