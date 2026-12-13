"""HD port: list actor positions, facing, velocity and room from the live actor queue."""
import json

from cemu import event
from ww import actor, game
from ww.profile import require_supported

require_supported()
_last = None


@event.on_frameadvance
def update():
    global _last
    frame = game.frame()
    if _last is not None and frame - _last < 120:
        return
    _last = frame
    actors = [item.snapshot() for item in actor.iter_actors()]
    print(json.dumps(dict(frame=frame, actors=actors), sort_keys=True))
