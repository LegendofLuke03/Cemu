"""Wind Waker HD stage data readers: SCLS (scene-change / exit) tables.

The layouts were confirmed in the USA v0 executable (see ww.profile for the addresses):
- dStage_stageDt_c sits at game_info + 0x5150; its SCLS info pointer is at +0x4C.
- Each loaded room's dStage_roomDt_c is room_status + room * 0x22C; its SCLS pointer is at +0x38.
- SCLS info is {s32 count; entry *entries}. An entry is 0xC bytes:
  +0 stage name (8 chars), +8 start point (u8), +9 room (s8), +0xA wipe (low nibble), +0xB extra byte.
dLib_setNextStageBySclsNum (0x02587EFC) turns an entry into
setNextStage(name, point, room, layer=-1, wipe=+0xA & 0xF), which is what warp_to_exit mirrors.
"""

from . import game, memory
from .profile import require_supported

MAX_ENTRIES = 256
ENTRY_SIZE = 0xC


def _read_info(info):
    """Decode one SCLS info block, or return None when it is absent or implausible."""
    if info is None:
        return None
    count = memory.read_s32(info)
    entries = memory.read_pointer(info + 4, ENTRY_SIZE)
    if entries is None or not 0 < count <= MAX_ENTRIES or not memory.is_valid_address(entries, count * ENTRY_SIZE):
        return None
    result = []
    for index in range(count):
        address = entries + index * ENTRY_SIZE
        raw = memory.read_bytes(address, ENTRY_SIZE)
        result.append(dict(index=index, address=address, stage=raw[:8].split(b"\0")[0].decode("ascii", "replace"),
                           start=raw[8], room=raw[9] - 256 if raw[9] > 127 else raw[9],
                           wipe=raw[10] & 0xF, wipe_byte=raw[10], extra=raw[11]))
    return result


def stage_scls():
    """The stage-wide exit table (dStage_stageDt_c), or None before a stage is loaded."""
    p = require_supported()
    return _read_info(memory.read_pointer(p.stage_data + p.stage_scls, 8))


def room_scls(room):
    """A loaded room's exit table (dStage_roomDt_c), or None."""
    p = require_supported()
    if not 0 <= room < 64:
        return None
    return _read_info(memory.read_pointer(p.room_status + room * p.room_status_stride + p.room_scls, 8))


# FILI: dStage_roomDt_c::setFileListInfo (room vtable +0x1D4 -> 0x025C4DB4) stores +0x18, as on
# GameCube; the FILI chunk loader (0x025C1CD4) passes the 8-byte record {u32 param; f32 sea}.
# Bit layout from the GameCube Inspector's FILI table (ww/fili.py).
FILI_BITS = (
    ("Dark room", 0x00000001), ("Tingle Tuner blocked", 0x00000002), ("Tingle Tuner hover/item", 0x00000004),
    ("Dark-status slot", 0x00000078), ("Photo depth", 0x00007F80), ("Wind level (0-3)", 0x000C0000),
    ("Wind-line effect", 0x00100000), ("Particle bank", 0x1FE00000), ("Block Song of Passing", 0x40000000),
)
# RTBL: dStage_stageDt_c::setRoom (stage vtable +0x5C -> 0x025C4F28) stores +0x10; the chunk loader
# (0x025C20B0) fixes up {s32 count; entry **} and each entry's room-list pointer at +4.
# Entry: +0 room count, +1 reverb (low 7 bits), +2 time progression (low 2 bits), +4 u8 *rooms.
# EVNT: dStage_stageDt_c::setEventInfo (+0x1C4 -> 0x025C50A0) stores +0x64 (GameCube uses the
# same offset); {s32 count; entry *} with 0x18-byte entries, name at +1 (15 bytes).
STAGE_RTBL, STAGE_EVNT, ROOM_FILI = 0x10, 0x64, 0x18
EVNT_SIZE = 0x18
EVNT_BYTES = (("Next selector", 0x00), ("Unknown +10", 0x10), ("Unknown +11", 0x11), ("Tool selector / tag", 0x12),
              ("Spawn-played switch", 0x13), ("Room index", 0x14))


def _field(value, mask):
    shift = (mask & -mask).bit_length() - 1
    return (value & mask) >> shift


def fili(room):
    """dict(address, param, sea, bits=[(label, value)]) for a loaded room, or None."""
    p = require_supported()
    if not 0 <= room < 64:
        return None
    record = memory.read_pointer(p.room_status + room * p.room_status_stride + ROOM_FILI, 8)
    if record is None:
        return None
    param = memory.read_u32(record)
    return dict(room=room, address=record, param=param, sea=memory.read_f32(record + 4),
                bits=[(label, _field(param, mask)) for label, mask in FILI_BITS])


def rtbl():
    """[dict(index, address, rooms=[(address, value)], reverb, time)] or None."""
    p = require_supported()
    info = memory.read_pointer(p.stage_data + STAGE_RTBL, 8)
    if info is None:
        return None
    count = memory.read_s32(info)
    table = memory.read_pointer(info + 4, 4)
    if table is None or not 0 < count <= 64 or not memory.is_valid_address(table, count * 4):
        return None
    groups = []
    for index in range(count):
        entry = memory.read_pointer(table + index * 4, 8)
        if entry is None:
            continue
        n = memory.read_u8(entry)
        rooms = memory.read_pointer(entry + 4, max(1, n))
        groups.append(dict(index=index, address=entry, reverb=memory.read_u8(entry + 1),
                           time=memory.read_u8(entry + 2),
                           rooms=[(rooms + i, memory.read_u8(rooms + i)) for i in range(n)] if rooms else []))
    return groups


def evnt():
    """[dict(index, address, name, bytes=[(label, address, value)])] or None."""
    p = require_supported()
    info = memory.read_pointer(p.stage_data + STAGE_EVNT, 8)
    if info is None:
        return None
    count = memory.read_s32(info)
    entries = memory.read_pointer(info + 4, EVNT_SIZE)
    if entries is None or not 0 < count <= 256 or not memory.is_valid_address(entries, count * EVNT_SIZE):
        return None
    out = []
    for index in range(count):
        address = entries + index * EVNT_SIZE
        raw = memory.read_bytes(address, EVNT_SIZE)
        out.append(dict(index=index, address=address,
                        name=raw[1:16].split(b"\0")[0].decode("ascii", "replace"),
                        bytes=[(label, address + offset, raw[offset]) for label, offset in EVNT_BYTES]))
    return out


# event_list.dat: dEvent_manager_c is game_info + 0x52C4 (fopAcM_orderOtherEvent2 0x025D77DC passes it
# to getEventIdx; GameCube +0x52CC). Its first words are the loaded file header, events (0xB0 each,
# getEventIdx 0x02543F10), staff (0x50) and cuts (0x50). Header counts: events +4, staff +0xC,
# cuts +0x14. Event record: name +0 (32), staff indices +0x2C, staff count +0x7C, state +0xA4.
EVENT_MANAGER = 0x52C4
EVENT_SIZE = 0xB0
EVENT_STATES = {0: "idle", 1: "ORDER", 2: "PLAY", 3: "state 3", 4: "CLOSE"}   # GameCube Inspector names


def event_list(limit=2048):
    """dict(header, events=[dict(index, address, name, state, staff)]) or None if not loaded."""
    p = require_supported()
    manager = p.game_info + EVENT_MANAGER
    header = memory.read_pointer(manager, 0x40)
    events = memory.read_pointer(manager + 4, EVENT_SIZE)
    if header is None or events is None:
        return None
    count = memory.read_s32(header + 4)
    if not 0 <= count <= limit or not memory.is_valid_address(events, max(1, count) * EVENT_SIZE):
        return None
    out = []
    for index in range(count):
        address = events + index * EVENT_SIZE
        raw = memory.read_bytes(address, EVENT_SIZE)
        out.append(dict(index=index, address=address, name=raw[:32].split(b"\0")[0].decode("ascii", "replace"),
                        state=int.from_bytes(raw[0xA4:0xA8], "big", signed=True),
                        staff=int.from_bytes(raw[0x7C:0x80], "big", signed=True)))
    return dict(header=header, manager=manager, events=out,
                staff_count=memory.read_s32(header + 0xC), cut_count=memory.read_s32(header + 0x14))


def warp_to_exit(entry):
    """Latch the next-stage request exactly like dLib_setNextStageBySclsNum would."""
    game.warp(entry["stage"], spawn=entry["start"], room=entry["room"], layer=-1, wipe=entry["wipe"])
