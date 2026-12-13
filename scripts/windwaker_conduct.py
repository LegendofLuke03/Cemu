"""Port of the original song conductor using HD's beat counter and native right stick.

Equip the Wind Waker with the default three-beat meter. This plays U,D,R while
the verified TactWait procedure is active, releasing input on exit.
"""
from cemu import controller, event
from ww.actors import Player

SONG = ("U", "D", "R")
DIRECTIONS = {"U": (0.0, 1.0), "D": (0.0, -1.0), "R": (1.0, 0.0),
              "L": (-1.0, 0.0), "C": (0.0, 0.0)}
_active = False


@event.on_frameadvance
def update():
    global _active
    player = Player()
    if player.state() != 0x9A:
        if _active:
            controller.clear_state(0)
        _active = False
        return
    beat = player.ww_curr_beat()
    if not 0 <= beat < len(SONG):
        controller.clear_state(0)
        _active = False
        return
    x, y = DIRECTIONS[SONG[beat]]
    controller.set_state(0, {"right_x": x, "right_y": y})
    _active = True
