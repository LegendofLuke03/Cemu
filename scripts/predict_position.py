"""Port of the original angle-easing position diagnostic.

Uses HD's live target angle and trig table. The original fixed 17-unit movement
model is retained as a diagnostic assumption, not a collision or physics solver.
"""
import json

from cemu import event
from ww import game, mathutils
from ww.actors import Player

DISTANCE = 17.0
_last = None


@event.on_frameadvance
def update():
    global _last
    if _last is not None and game.frame() - _last < 15:
        return
    _last = game.frame()
    player = Player()
    distance = player.stick_distance() ** 2
    angle, _ = mathutils.cLib_addCalcAngleS(player.angle_y, player.target_facing(), 5,
                                           int(distance * 3000), int(distance * 100))
    x, z = player.pos2d()
    projected = mathutils.project2d(x, z, mathutils.halfword_to_deg(angle), DISTANCE, lookup=True)
    print(json.dumps(dict(frame=game.frame(), position=[x, z], target=player.target_facing(),
                          predicted_angle=angle, predicted_position=projected, assumed_speed=DISTANCE)))
