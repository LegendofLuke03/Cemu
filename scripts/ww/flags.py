"""Wind Waker HD flags for the Inspector's Flags tab: Story Flags, Event Registers, Scene Flags
and Zone Flags, with the zsr.gg flag-sheet names (ww/data/flags.json, from the Dolphin toolkit).

Layouts verified in the USA v0 executable (cking.rpx). dSv_info_c is *0x101F84DC + 0x20 (callers
of dSv_info_c::isSwitch pass save + 0x20); inside it every offset is the GameCube one:
  dSv_event_c         info + 0x624 (= save + 0x644), 0x100 bytes; flag 0xBBMM tests byte BB, mask MM.
                      Bytes 0x00-0x6F are story flags, 0x70-0xFF event registers (multi-bit values).
  dSv_save_c banks    info + 0x380 + stage * 0x24 (dSv_info_c::getSave 0x025B9C9C), 16 stages
  dSv_memory_c        info + 0x778: the current stage's live copy (dSv_info_c::isSwitch, no < 0x80)
    dSv_memBit_c      mTbox u32 +0x00 (chests 0-31), mSwitch[4] +0x04 (switches 0-127), mItem u32 +0x14
                      (items 0-31), mVisitedRoom[2] +0x18 (rooms 0-63), mKeyNum u8 +0x20,
                      mDungeonItem u8 +0x21 (bits 0-5: isDungeonItem 0x025B9100)
  dSv_danBit_c        info + 0x79C: mStageNo s8 +0, mSwitch[2] +0x04 (switches 128-191, isSwitch 0x80-0xBF)
  dSv_zone_c[32]      info + 0x7A8, 0x4C each: room s8 +0, dSv_zoneBit_c mSwitch[3] u16 +0x02 (switches
                      192-239), mItem u16 +0x08 (items 0x40-0x4F), dSv_zoneActor_c u32[16] +0x0C (actor
                      setIDs 0-511)
  room -> zone        dStage_roomControl_c::mStatus[room].mZoneNo = 0x1047E6CC + room * 0x22C + 0x21F
Bit n of a big-endian word is mask 1 << (n & 7) in byte (size - 1 - n // 8) of that word, which is
how the grid's columns (mask 0x80 first) are labelled below.
"""
import json
import os

from . import memory
from .profile import require_supported

STORY_BYTES = 0x100
REGISTER_START = 0x70
INFO_OFFSET = 0x20
EVENT, BANKS, LIVE_MEMORY, DAN, ZONES = 0x624, 0x380, 0x778, 0x79C, 0x7A8
MEMORY_SIZE, ZONE_SIZE, ZONE_COUNT, ROOM_ZONE = 0x24, 0x4C, 32, 0x21F
TABLES = ("story", "registers", "scene", "zone")
_MASKS = (0x80, 0x40, 0x20, 0x10, 0x08, 0x04, 0x02, 0x01)
_data = None


def _catalog():
    global _data
    if _data is None:
        with open(os.path.join(os.path.dirname(__file__), "data", "flags.json"), encoding="utf-8") as source:
            _data = json.load(source)
    return _data


def catalog():
    """Story-flag rows {"offset", "cells": [{"column", "span", "label"}]}; column 0 is mask 0x80."""
    return _catalog()["story"]["rows"]


def info_address():
    p = require_supported()
    return memory.require_pointer(p.save_pointer, INFO_OFFSET + ZONES + ZONE_COUNT * ZONE_SIZE) + INFO_OFFSET


def base_address():
    """dSv_event_c (story flags and event registers)."""
    return info_address() + EVENT


def read_story():
    return bytes(memory.read_bytes(base_address(), STORY_BYTES))


def mask(column, span=1):
    value = 0
    for index in range(column, min(8, column + span)):
        value |= _MASKS[index]
    return value


def is_set(data, offset, column):
    return bool(data[offset] & _MASKS[column])


def toggle(offset, column):
    """Flip one event bit; returns the new state. Writes game memory."""
    if not 0 <= offset < STORY_BYTES or not 0 <= column < 8:
        raise ValueError("Event flag byte must be 0x00-0xFF and column 0-7.")
    address = base_address() + offset
    value = memory.read_u8(address) ^ _MASKS[column]
    memory.write_u8(address, value)
    return bool(value & _MASKS[column])


def is_event_bit(flag):
    """Game-style test of a 0xBBMM flag code."""
    return bool(memory.read_u8(base_address() + (flag >> 8)) & (flag & 0xFF))


def cell_value(byte, column, span):
    return (byte & mask(column, span)) >> (8 - column - span)


def write_cell(address, column, span, value):
    """Store `value` into the `span` bits starting at grid column `column` of one byte."""
    if not 0 <= column < 8 or not 1 <= span <= 8 - column:
        raise ValueError("Invalid flag cell.")
    if not 0 <= value < (1 << span):
        raise ValueError(f"Value must be 0-{(1 << span) - 1}.")
    bits = mask(column, span)
    shift = 8 - column - span
    old = memory.read_u8(address)
    memory.write_u8(address, (old & ~bits & 0xFF) | (value << shift))
    return value


# ---- sheets ---------------------------------------------------------------------------------------

def _header(title, folder, level=0, closed=False):
    return dict(header=title, folder=folder, level=level, default_closed=closed)


def _bits_row(label, address, value, cells, writable=True):
    return dict(label=label, address=address, value=value, writable=writable,
                cells=[dict(cell, writable=writable and cell.get("writable", True)) for cell in cells])


def _word_cells(byte_in_word, word_size, first_number, name):
    """Single-bit cells for one byte of a big-endian bit word, labelled `name` + bit number."""
    high = (word_size - 1 - byte_in_word) * 8
    return [dict(column=c, span=1, label=f"{name} {first_number + high + 7 - c}") for c in range(8)]


def _merge(cells, named):
    """Catalog cells where they have a name; the generated single-bit cells elsewhere."""
    named = [c for c in named if c.get("label")]
    covered = {column for c in named for column in range(c["column"], c["column"] + c["span"])}
    return sorted(named + [c for c in cells if c["column"] not in covered], key=lambda c: c["column"])


def _event_sheet(table):
    base = base_address()
    data = bytes(memory.read_bytes(base, STORY_BYTES))
    rows = []
    for source in _catalog()[table]["rows"]:
        offset = source["offset"]
        cells = [dict(column=c["column"], span=c["span"], label=c["label"]) for c in source["cells"]]
        rows.append(_bits_row(f"+0x{offset:02X}", base + offset, data[offset], cells))
    if table == "story":
        title = "Story Flags (dSv_event_c bytes 0x00-0x6F)"
    else:
        title = "Event Registers (dSv_event_c bytes 0x70-0xFF; multi-bit cells hold values)"
    return dict(title=title, rows=rows, base=base)


def stage_number():
    """The current stage's save bank (dSv_danBit_c::mStageNo)."""
    return memory.read_s8(info_address() + DAN)


def scene_sheet_name(stage):
    sheet = next((s for s in _catalog()["scenes"] if s["stage_id"] == stage), None)
    if sheet is not None:
        return sheet["name"]
    return {1: "Great Sea 2", 14: "Blue Chu Jelly", 15: "Test"}.get(stage, f"Stage {stage:02X}")


SCENE_SECTIONS = (
    # (title, first byte, byte count, word size, first number, cell name)
    ("Opened chests (mTbox, chests 0-31)", 0x00, 4, 4, 0, "Chest"),
    ("Switches 0-127 (mSwitch, saved)", 0x04, 16, 4, 0, "Switch"),
    ("Items 0-31 (mItem: picked-up items)", 0x14, 4, 4, 0, "Item"),
    ("Visited rooms (mVisitedRoom, rooms 0-63)", 0x18, 8, 4, 0, "Room"),
)
# Bit n = isDungeonItem(n); names as on the zsr.gg scene sheets (e.g. Dragon Roost Cavern +0x21).
DUNGEON_ITEMS = ("Map", "Compass", "Boss Key", "Boss defeated (light portal)", "Heart Container taken",
                 "Boss fight started")


def scene_sheet(bank=None):
    """The current stage's live dSv_memory_c (editable) or a saved bank (read-only), plus mDanBit."""
    info = info_address()
    current = stage_number()
    stage = current if bank is None else bank
    if not 0 <= stage < 16:
        return dict(title=f"Scene Flags: no stage bank loaded (stage number {current})", rows=[], base=None)
    live = stage == current
    base = info + (LIVE_MEMORY if live else BANKS + stage * MEMORY_SIZE)
    data = bytes(memory.read_bytes(base, MEMORY_SIZE))
    catalog_rows = {}
    for sheet in _catalog()["scenes"]:
        if sheet["stage_id"] == stage:
            catalog_rows = {r["offset"]: r["cells"] for r in sheet["rows"]}
    rows = []
    for title, first, count, word, number, name in SCENE_SECTIONS:
        rows.append(_header(title, f"scene-{first:02X}"))
        for offset in range(first, first + count):
            cells = _word_cells((offset - first) % word, word, number + (offset - first) // word * word * 8, name)
            rows.append(_bits_row(f"+0x{offset:02X}", base + offset, data[offset],
                                  _merge(cells, catalog_rows.get(offset, [])), live))
    rows.append(_header("Small keys and dungeon items", "scene-20"))
    rows.append(_bits_row("+0x20", base + 0x20, data[0x20],
                          [dict(column=0, span=8, label="Small keys (mKeyNum)")], live))
    dungeon = [dict(column=7 - n, span=1, label=DUNGEON_ITEMS[n]) for n in range(6)]
    rows.append(_bits_row("+0x21", base + 0x21, data[0x21], _merge(dungeon, catalog_rows.get(0x21, [])), live))
    if live:
        dan = info + DAN + 4
        words = bytes(memory.read_bytes(dan, 8))
        rows.append(_header("Stage switches 128-191 (mDanBit; cleared when the stage changes)", "scene-dan"))
        for offset in range(8):
            rows.append(_bits_row(f"dan+{offset + 4:X}", dan + offset, words[offset],
                                  _word_cells(offset % 4, 4, 128 + offset // 4 * 32, "Switch")))
    return dict(title=f"Scene Flags: {scene_sheet_name(stage)} (bank 0x{stage:02X}, {'live' if live else 'read-only'})",
                rows=rows, base=base, stage=stage, live=live)


def zones():
    """[(zone, room)] for the allocated dSv_zone_c slots."""
    info = info_address()
    data = bytes(memory.read_bytes(info + ZONES, ZONE_COUNT * ZONE_SIZE))
    out = []
    for zone in range(ZONE_COUNT):
        room = data[zone * ZONE_SIZE]
        room = room - 256 if room > 127 else room
        if 0 <= room < 64:
            out.append((zone, room))
    return out


def room_zone(room):
    p = require_supported()
    return memory.read_s8(p.room_status + room * p.room_status_stride + ROOM_ZONE)


def zone_sheet():
    """Every loaded zone: switches 192-239, items 0x40-0x4F and actor setID bits (collapsed)."""
    p = require_supported()
    info = info_address()
    link_room = memory.read_s8(p.stay_room)
    rows = []
    loaded = zones()
    loaded.sort(key=lambda zr: (zr[1] != link_room, zr[0]))
    for zone, room in loaded:
        base = info + ZONES + zone * ZONE_SIZE
        data = bytes(memory.read_bytes(base, ZONE_SIZE))
        mapped = room_zone(room) == zone
        note = ("  (Link's room)" if room == link_room else "") + ("" if mapped else "  (room maps elsewhere)")
        rows.append(_header(f"Zone {zone}: room {room}{note}", f"zone-{zone}"))
        rows.append(_header("Switches 192-239 (mSwitch[3]; [2] is cleared by clearRoomSwitch)",
                            f"zone-{zone}-sw", level=1))
        for offset in range(2, 8):
            rows.append(_bits_row(f"+0x{offset:02X}", base + offset, data[offset],
                                  _word_cells((offset - 2) % 2, 2, 192 + (offset - 2) // 2 * 16, "Switch")))
        rows.append(_header("Items 0x40-0x4F (mItem)", f"zone-{zone}-item", level=1))
        for offset in (8, 9):
            cells = [dict(column=c, span=1, label=f"Item 0x{0x40 + (1 - (offset - 8)) * 8 + 7 - c:02X}")
                     for c in range(8)]
            rows.append(_bits_row(f"+0x{offset:02X}", base + offset, data[offset], cells))
        rows.append(_header("Actor setIDs 0-511 (dSv_zoneActor_c: actors that should not respawn)",
                            f"zone-{zone}-actor", level=1, closed=True))
        for offset in range(0x0C, 0x4C):
            rows.append(_bits_row(f"+0x{offset:02X}", base + offset, data[offset],
                                  _word_cells((offset - 0x0C) % 4, 4, (offset - 0x0C) // 4 * 32, "Actor")))
    title = f"Zone Flags: {len(loaded)} loaded zones (dSv_zone_c at 0x{info + ZONES:08X})"
    return dict(title=title, rows=rows, base=info + ZONES)


def sheet(table, bank=None):
    if table in ("story", "registers"):
        return _event_sheet(table)
    if table == "scene":
        return scene_sheet(bank)
    if table == "zone":
        return zone_sheet()
    raise ValueError(f"Unknown flag table {table!r}")
