import math
import struct

from ..actor import Actor
from .. import memory
from ..profile import require_supported


class Player(Actor):
    """Resolve Link afresh; do not cache actor pointers across stage changes.

    The player pointer is the game's own current-player global, so it identifies Link
    directly. (The HD name table holds stage object names only; it has no Link entry.)
    """
    def __init__(self):
        p = require_supported()
        super().__init__(memory.require_pointer(p.player_pointer, p.player_speed + 4))

    @property
    def label(self):
        return "Link"

    def true_speed(self):
        return memory.read_f32(self.base + self.profile.player_speed)

    def state(self):
        return memory.read_u32(self.base + self.profile.player_proc)

    def stick_distance(self):
        return memory.read_f32(self.base + self.profile.player_stick_distance)

    def target_facing(self):
        return memory.read_s16(self.base + self.profile.player_target_angle)

    def ww_beat_frame(self):
        return memory.read_f32(self.base + self.profile.player_beat_frame)

    def ww_curr_beat(self):
        return memory.read_s16(self.base + self.profile.player_beat_index)

    debug_pos2d = Actor.pos2d
    debug_pos3d = Actor.pos3d

    def teleport(self, x, y, z):
        require_supported()
        values = tuple(float(value) for value in (x, y, z))
        if not all(math.isfinite(value) and abs(value) <= 10000000 for value in values):
            raise ValueError("Coordinates must be finite and within +/-10,000,000.")
        memory.write_bytes(self.base + self.profile.actor_position, struct.pack(">fff", *values))

    def set_speed(self, speed):
        require_supported()
        speed = float(speed)
        if not math.isfinite(speed) or abs(speed) > 100000:
            raise ValueError("Speed must be finite and within +/-100,000.")
        memory.write_f32(self.base + self.profile.player_speed, speed)

    def snapshot(self):
        result = super().snapshot()
        result["player_speed"] = self.true_speed()
        return result
