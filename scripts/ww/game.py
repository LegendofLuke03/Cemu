"""Global and transition helpers adapted from the original ww.game module."""
import struct

from cemu import event
from . import memory
from .profile import require_supported


def frame():
    """Cemu scripting frame sequence; not the original GameCube gameplay counter."""
    return event.get_frame_count()


def parity():
    return frame() & 1


class FrameGate:
    def __init__(self):
        self.last = None

    def gate(self):
        current = frame()
        if self.last == current:
            return False
        self.last = current
        return True


def next_stage():
    p = require_supported()
    address = p.next_stage
    return dict(stage=memory.read_string(address), spawn=memory.read_u16(address + 8),
                room=memory.read_s8(address + 10), layer=memory.read_s8(address + 11),
                pending=bool(memory.read_u8(address + 12)), wipe=memory.read_u8(address + 13))


def warp(stage, spawn=0, room=0, layer=-1, wipe=0):
    """Set the pending destination; commit its load byte after all other fields."""
    p = require_supported()
    raw = stage.encode("ascii")
    if not 1 <= len(raw) <= 7 or not all(chr(c).isalnum() or c == 95 for c in raw):
        raise ValueError("Stage must be 1-7 ASCII letters, digits or underscores.")
    if not 0 <= spawn <= 65535 or not -1 <= room <= 127 or not -1 <= layer <= 15 or not 0 <= wipe <= 255:
        raise ValueError("Invalid spawn (0..65535), room (-1..127), layer (-1..15) or wipe (0..255).")
    if memory.read_u8(p.next_stage + 12):
        raise RuntimeError("A stage transition is already pending.")
    memory.require_pointer(p.player_pointer, 0x37C)
    payload = raw.ljust(8, b"\0") + struct.pack(">HbbBB", spawn, room, layer, 0, wipe)
    memory.write_bytes(p.next_stage, payload)
    memory.write_u8(p.next_stage + 12, 1)


def player_status():
    p = require_supported()
    save = memory.require_pointer(p.save_pointer, 0x40)
    return dict(address=f"0x{save:08X}", max_health=memory.read_u16(save + 0x20),
                health=memory.read_u16(save + 0x22), rupees=memory.read_u16(save + 0x24),
                max_magic=memory.read_u8(save + 0x33), magic=memory.read_u8(save + 0x34))


def set_health(value):
    p = require_supported()
    save = memory.require_pointer(p.save_pointer, 0x40)
    maximum = memory.read_u16(save + 0x20)
    if not isinstance(value, int) or not 0 <= value <= maximum:
        raise ValueError(f"Health must be an integer from 0 to {maximum} (quarter hearts).")
    memory.write_u16(save + 0x22, value)


def snapshot():
    p = require_supported()
    from .actors import Player
    result = dict(frame=frame(), next_stage=next_stage(), room=memory.read_s8(p.stay_room))
    try:
        result["player"] = Player().snapshot()
        result["status"] = player_status()
    except RuntimeError as error:
        result["loading"] = str(error)
    return result
