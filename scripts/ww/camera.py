"""Camera helpers: stick-relative angle and world-to-screen projection for overlays.

Projection reads the j3dSys view (3x4) and device projection (4x4) matrices that the
HD camera's draw step publishes. Screen coordinates are on cemu.overlay's 1280x720
canvas. Validate the result in-game with camera_probe.py before trusting it.
"""
import math
import struct

from . import memory
from .actors import Player
from .profile import require_supported

_VIEW = struct.Struct(">12f")
_PROJ = struct.Struct(">16f")


def _perspective_w(row):
    """A perspective projection's w row is (0, 0, +/-1, 0)."""
    return (abs(row[0]) < 1e-3 and abs(row[1]) < 1e-3 and abs(abs(row[2]) - 1.0) < 1e-3
            and abs(row[3]) < 1e-3)


def cs_angle_halfword():
    p = require_supported()
    index = memory.read_s32(Player().base + p.player_camera_index)
    if not 0 <= index < 2:
        raise RuntimeError(f"Unsupported camera index: {index}")
    camera = memory.require_pointer(p.camera_table + index * 0x34, p.camera_yaw + 2)
    return memory.read_u16(camera + p.camera_yaw)


class Projector:
    """One frame's camera snapshot. Build a new one each frame; it never writes memory.

    `flip_y` mirrors the vertical axis if the probe shows markers upside down.
    """

    def __init__(self, width=1280.0, height=720.0, flip_y=False):
        p = require_supported()
        view = _VIEW.unpack(bytes(memory.read_bytes(p.view_matrix, _VIEW.size)))
        proj = _PROJ.unpack(bytes(memory.read_bytes(p.projection_matrix, _PROJ.size)))
        self.width, self.height, self.flip_y = float(width), float(height), bool(flip_y)
        self.view = [view[0:4], view[4:8], view[8:12]]
        rows = [proj[0:4], proj[4:8], proj[8:12], proj[12:16]]
        # A perspective matrix has w = -z_view in its fourth row. If that row is found
        # in the fourth column instead, the table is stored column-major: transpose it.
        self.transposed = (not _perspective_w(rows[3])
                           and _perspective_w([row[3] for row in rows]))
        if self.transposed:
            rows = [list(column) for column in zip(*rows)]
        self.proj = rows
        self.problem = self._check()

    @property
    def valid(self):
        return self.problem is None

    def _check(self):
        values = [value for row in self.view for value in row] + [value for row in self.proj for value in row]
        if not all(math.isfinite(value) for value in values):
            return "camera matrices contain non-finite values"
        for row in self.view:
            length = math.sqrt(sum(value * value for value in row[:3]))
            if not 0.98 <= length <= 1.02:
                return "view matrix is not a rotation (camera not ready, or a non-3D pass wrote it)"
        if not _perspective_w(self.proj[3]):
            return "projection matrix is not a perspective projection"
        return None

    def camera_position(self):
        """World-space eye position: -R^T * t."""
        rotation = [row[:3] for row in self.view]
        translation = [row[3] for row in self.view]
        return tuple(-sum(rotation[row][axis] * translation[row] for row in range(3)) for axis in range(3))

    def to_view(self, x, y, z):
        return tuple(row[0] * x + row[1] * y + row[2] * z + row[3] for row in self.view)

    def project(self, x, y, z):
        """Return (screen_x, screen_y, distance) or None when behind the camera."""
        if self.problem:
            return None
        vx, vy, vz = self.to_view(x, y, z)
        clip = [row[0] * vx + row[1] * vy + row[2] * vz + row[3] for row in self.proj]
        w = clip[3]
        if w <= 1e-3:
            return None
        ndc_x, ndc_y = clip[0] / w, clip[1] / w
        if self.flip_y:
            ndc_y = -ndc_y
        sx = (ndc_x + 1.0) * 0.5 * self.width
        sy = (1.0 - ndc_y) * 0.5 * self.height
        if not (math.isfinite(sx) and math.isfinite(sy)):
            return None
        return sx, sy, math.sqrt(vx * vx + vy * vy + vz * vz)

    def on_screen(self, point, margin=0.0):
        return (point is not None and -margin <= point[0] <= self.width + margin
                and -margin <= point[1] <= self.height + margin)

    def describe(self):
        def fmt(rows):
            return "\n".join("  " + " ".join(f"{value:11.4f}" for value in row) for row in rows)
        state = "ok" if self.valid else self.problem
        return (f"view (3x4):\n{fmt(self.view)}\nprojection (4x4{', transposed' if self.transposed else ''}):\n"
                f"{fmt(self.proj)}\neye: {tuple(round(v, 2) for v in self.camera_position())}\nstate: {state}")
