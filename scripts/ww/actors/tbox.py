import math

from ..actor import Actor, proc_id
from .. import memory
from ..profile import require_supported

# Every chest object name ('takara', 'takara2', 'tkrASw', ...) shares the chest process.
CHEST_OBJECT_NAME = "takara"


def chest_proc_id():
    pid = proc_id(CHEST_OBJECT_NAME)
    if pid is None:
        raise RuntimeError("The HD name table has no 'takara' entry; chest process id unknown.")
    return pid


class TBox(Actor):
    def __init__(self, base):
        super().__init__(base)
        if self.pid != chest_proc_id() or not memory.is_valid_address(base, self.profile.chest_lighting + 4):
            raise ValueError("Address is not a mapped WWHD treasure-chest actor.")

    @property
    def lighting(self):
        return memory.read_f32(self.base + self.profile.chest_lighting)

    def write_lighting(self, value):
        require_supported()
        value = float(value)
        if not math.isfinite(value) or not 0 <= value <= 1:
            raise ValueError("Lighting must be between 0 and 1.")
        memory.write_f32(self.base + self.profile.chest_lighting, value)
