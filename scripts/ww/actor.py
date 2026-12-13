"""HD actor queue traversal. Its node links and actor layout differ from GameCube."""
from functools import lru_cache
import struct

from . import memory
from .profile import require_supported


class Actor:
    def __init__(self, base):
        self.profile = require_supported()
        self.base = int(base)
        if not memory.is_valid_address(self.base, 0x37C):
            raise RuntimeError(f"Invalid actor address: 0x{self.base:08X}")

    @property
    def pid(self):
        return memory.read_u16(self.base + self.profile.actor_type)

    @property
    def subtype(self):
        return memory.read_s8(self.base + self.profile.actor_subtype)

    @property
    def name(self):
        """Stage object name from the HD name table (at most 7 characters, e.g. 'takara').

        Link has no table entry; use is_player for him."""
        return proc_name(self.pid, self.subtype)

    @property
    def is_player(self):
        return self.base == memory.read_u32(self.profile.player_pointer)

    @property
    def label(self):
        return "Link" if self.is_player else self.name

    def pos3d(self):
        address = self.base + self.profile.actor_position
        return tuple(memory.read_f32(address + axis * 4) for axis in range(3))

    def pos2d(self):
        x, _, z = self.pos3d()
        return x, z

    @property
    def x(self):
        return self.pos3d()[0]

    @property
    def y(self):
        return self.pos3d()[1]

    @property
    def z(self):
        return self.pos3d()[2]

    @property
    def angle_y(self):
        return memory.read_u16(self.base + self.profile.actor_rotation + 2)

    @property
    def room(self):
        return memory.read_s8(self.base + self.profile.actor_room)

    def velocity(self):
        address = self.base + self.profile.actor_velocity
        return tuple(memory.read_f32(address + axis * 4) for axis in range(3))

    def speed(self):
        return memory.read_f32(self.base + self.profile.actor_speed)

    def snapshot(self):
        return dict(address=f"0x{self.base:08X}", pid=self.pid, name=self.label,
                    position=self.pos3d(), velocity=self.velocity(),
                    facing=self.angle_y, room=self.room)


@lru_cache(maxsize=2)
def _names(profile):
    # Immutable executable table: one native read, not 809 reads per actor.
    raw = bytes(memory.read_bytes(profile.actor_names, profile.actor_name_count * 12))
    result = {}
    for offset in range(0, len(raw), 12):
        name = raw[offset:offset + 8].split(b"\0", 1)[0].decode("ascii", "replace")
        pid, subtype = struct.unpack_from(">Hb", raw, offset + 8)
        result.setdefault(pid, []).append((subtype, name))
    return result


def proc_id(name):
    """Process id for a stage object name (e.g. 'takara' for treasure chests), or None."""
    p = require_supported()
    for pid, rows in _names(p).items():
        if any(row_name == name for _, row_name in rows):
            return pid
    return None


def proc_name(pid, subtype=-1):
    p = require_supported()
    fallback = f"proc_{pid:04X}"
    for row_subtype, name in _names(p).get(pid, ()):
        if row_subtype in (-1, subtype) or subtype == -1:
            return name
        fallback = name
    return fallback


def iter_actors(proc=None, typed=True, limit=4096):
    """Bounded traversal: queue.head, tag.next at +8, tag.actor at +12."""
    p = require_supported()
    count = memory.read_u32(p.actor_queue + 8)
    if count > limit:
        raise RuntimeError(f"Actor queue count {count} exceeds the safety limit {limit}.")
    node = memory.read_u32(p.actor_queue)
    seen = set()
    for _ in range(count):
        if not node:
            break
        if node in seen or not memory.is_valid_address(node, 16):
            raise RuntimeError("Actor queue has a cycle or unmapped node.")
        seen.add(node)
        base = memory.require_pointer(node + 12, 0x37C)
        item = Actor(base)
        if proc is None or proc == item.pid or proc == item.name or (proc == "Link" and item.is_player):
            yield item
        node = memory.read_u32(node + 8)
