"""A script-controlled camera with the same interface as ww.camera.Projector, plus screen rays.

FreeCamera keeps an eye position, a yaw and a pitch, borrows the game's projection (so the field
of view matches), and builds the 3x4 view matrix the overlay mesh and the 2D labels use.
screen_ray / point_at_depth turn an overlay point (1280x720) back into the world for
click-to-select and dragging, for either camera.
"""
import math

DEFAULT_FOVY = 60.0


def _default_proj(aspect=16.0 / 9.0, near=10.0, far=200000.0):
    f = 1.0 / math.tan(math.radians(DEFAULT_FOVY) * 0.5)
    return [[f / aspect, 0.0, 0.0, 0.0], [0.0, f, 0.0, 0.0],
            [0.0, 0.0, -(far + near) / (far - near), -2.0 * far * near / (far - near)], [0.0, 0.0, -1.0, 0.0]]


def forward_vector(yaw, pitch):
    """Unit forward for yaw (degrees about +Y, 0 = -Z) and pitch (degrees, + = up)."""
    y, p = math.radians(yaw), math.radians(pitch)
    return (-math.sin(y) * math.cos(p), math.sin(p), -math.cos(y) * math.cos(p))


class FreeCamera:
    def __init__(self, eye, yaw, pitch, proj=None, width=1280.0, height=720.0, flip_y=False):
        self.width, self.height, self.flip_y = float(width), float(height), bool(flip_y)
        self.eye = tuple(eye)
        self.forward = forward_vector(yaw, pitch)
        fx, fy, fz = self.forward
        right = (-fz, 0.0, fx)                     # forward x up(0,1,0)
        length = math.hypot(right[0], right[2]) or 1.0
        right = (right[0] / length, 0.0, right[2] / length)
        up = (right[1] * fz - right[2] * fy, right[2] * fx - right[0] * fz, right[0] * fy - right[1] * fx)
        self.right, self.up = right, up
        back = (-fx, -fy, -fz)
        self.view = [[*axis, -sum(axis[i] * self.eye[i] for i in range(3))] for axis in (right, up, back)]
        self.proj = [list(row) for row in (proj or _default_proj())]
        self.problem = None if all(math.isfinite(v) for row in self.view for v in row) else "free camera is invalid"

    @property
    def valid(self):
        return self.problem is None

    def camera_position(self):
        return self.eye

    def to_view(self, x, y, z):
        return tuple(row[0] * x + row[1] * y + row[2] * z + row[3] for row in self.view)

    def project(self, x, y, z):
        if self.problem:
            return None
        vx, vy, vz = self.to_view(x, y, z)
        clip = [row[0] * vx + row[1] * vy + row[2] * vz + row[3] for row in self.proj]
        if clip[3] <= 1e-3:
            return None
        ndc_x, ndc_y = clip[0] / clip[3], clip[1] / clip[3]
        if self.flip_y:
            ndc_y = -ndc_y
        sx, sy = (ndc_x + 1.0) * 0.5 * self.width, (1.0 - ndc_y) * 0.5 * self.height
        if not (math.isfinite(sx) and math.isfinite(sy)):
            return None
        return sx, sy, math.sqrt(vx * vx + vy * vy + vz * vz)

    def on_screen(self, point, margin=0.0):
        return (point is not None and -margin <= point[0] <= self.width + margin
                and -margin <= point[1] <= self.height + margin)


def _view_direction(camera, sx, sy):
    """The view-space direction through an overlay point, scaled so its depth component is 1."""
    proj = camera.proj
    ndc_x = sx / (camera.width * 0.5) - 1.0
    ndc_y = 1.0 - sy / (camera.height * 0.5)
    if camera.flip_y:
        ndc_y = -ndc_y
    vz = -1.0 if proj[3][2] < 0 else 1.0           # w = proj[3][2] * vz must be positive
    w = proj[3][2] * vz
    vx = (ndc_x * w - proj[0][2] * vz) / proj[0][0]
    vy = (ndc_y * w - proj[1][2] * vz) / proj[1][1]
    return vx, vy, vz


def _to_world(camera, v):
    rotation = [row[:3] for row in camera.view]
    translation = [row[3] for row in camera.view]
    return tuple(sum(rotation[r][axis] * (v[r] - translation[r]) for r in range(3)) for axis in range(3))


def screen_ray(camera, sx, sy):
    """(origin, unit direction) in world space through an overlay point."""
    v = _view_direction(camera, sx, sy)
    origin = _to_world(camera, (0.0, 0.0, 0.0))
    far = _to_world(camera, v)
    d = tuple(far[i] - origin[i] for i in range(3))
    length = math.sqrt(sum(c * c for c in d)) or 1.0
    return origin, tuple(c / length for c in d)


def view_depth(camera, point):
    """A world point's depth in front of the camera (view-space distance along the view axis)."""
    return abs(camera.to_view(*point)[2])


def point_at_depth(camera, sx, sy, depth):
    """The world point under an overlay point at a given view depth (for dragging in the view plane)."""
    v = _view_direction(camera, sx, sy)
    return _to_world(camera, tuple(c * depth for c in v))
