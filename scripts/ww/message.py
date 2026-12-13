"""Wind Waker HD message state (the Dolphin Inspector's MSG tab, the parts verified on HD).

HD replaced the GameCube fopMsg text boxes with a MsgMgr singleton, but kept the play-struct
message status. Verified in the USA v0 executable:

  dComIfG_play_c is game_info + 0x12A0 (same as GameCube): MsgMgr::messageSet (0x025F7DB0)
  writes play +0x4926 at game_info + 0x5BC6 and play +0x4990 at game_info + 0x5C30.
  play.mMesgStatus = game_info + 0x5BB2 (MsgMgr::getMessageMode 0x025F795C / setMessageMode)
  MsgMgr::sInstance = *0x101F4B5C (MsgMgr::createInstance 0x025F7658, 0x9A4 bytes)
  MsgMgr +0x938 current message id, +0x94C box handler (FUN_025F7980 sets both)
  The message entry being opened copies its +4 (u16), +0xB and +0xE bytes into play +0x4904,
  +0x4994 and +0x4925 (FUN_025F7980); their meaning is not named in the HD symbols.

Status names are the GameCube Inspector's (messageSet treats 0 as idle and 0xF as "continues",
matching that list).
"""

import struct

from . import memory
from .profile import require_supported

STATUSES = (
    "Idle", "Preparing", "Box opening", "Scope opening", "Scope opening (demo)",
    "Message state 5", "Typing", "Stopped", "Select 2", "Select 3", "Close wait",
    "Scope active", "Scope demo", "Scope wait", "Displayed", "Continues", "Ends",
    "Box closing", "Box closed", "Destroyed", "Horizontal choice", "Input",
    "Conducting", "Demo",
)
STATUS = 0x5BB2
MSG_MGR = 0x101F4B5C
PLAY_FIELDS = (
    ("Message status", STATUS, "u8"),
    ("Entry +4 (u16)", 0x5BA4, "u16"),
    ("Entry +0xE (u8)", 0x5BC5, "u8"),
    ("Reset to 0xFF on open", 0x5BC6, "u8"),
    ("Reset to -1 on open", 0x5C30, "s32"),
    ("Entry +0xB (u8 as u32)", 0x5C34, "u32"),
)
# MsgMgr (0x9A4 bytes; MsgMgr::MsgMgr 0x025F7500 initialises it, FUN_025F7980 opens a message).
# (section, label, offset, kind, note). Window pointers are the objects FUN_025F7980 hands a message to.
MANAGER_FIELDS = (
    ("Current message", "Current message id", 0x938, "u32", "id"),
    ("Current message", "Box handler", 0x94C, "u32", "handler"),
    ("Current message", "Unknown +948 (init -1)", 0x948, "s32", ""),
    ("Current message", "Unknown +10", 0x10, "u32", ""),
    ("Message lookup (MsgMgrSubstruct +0x14)", "Lookup state +14", 0x14, "u32", ""),
    ("Message lookup (MsgMgrSubstruct +0x14)", "INF1 entry index", 0x12C, "u32", "entry in the message file"),
    ("Message lookup (MsgMgrSubstruct +0x14)", "Looked-up message id", 0x130, "u32", "id"),
    ("Message lookup (MsgMgrSubstruct +0x14)", "Id text (\"%05d\")", 0x140, "str", "BufferedSafeString"),
    ("Message lookup (MsgMgrSubstruct +0x14)", "INF1 entry pointer", 0x240, "ptr", ""),
    ("Message lookup (MsgMgrSubstruct +0x14)", "Tact (song) message flag", 0x920, "u8", "set by tactMessageSet"),
    ("Windows", "Talk window (h0, types 1/9/E)", 0x95C, "ptr", ""),
    ("Windows", "Default text box (h1)", 0x954, "ptr", ""),
    ("Windows", "Choice window (h2-4, types 2/7/6)", 0x950, "ptr", ""),
    ("Windows", "Message-only screen (h5)", 0x960, "ptr", ""),
    ("Windows", "Window +958", 0x958, "ptr", ""),
    ("Windows", "Window +964", 0x964, "ptr", ""),
    ("Windows", "Window +968", 0x968, "ptr", ""),
    ("Windows", "Window +96C", 0x96C, "ptr", ""),
    ("Windows", "dMesg_tControl (JMessage)", 0x970, "ptr", ""),
    ("Settings", "Float +974", 0x974, "f32", ""), ("Settings", "Float +978", 0x978, "f32", ""),
    ("Settings", "Float +97C", 0x97C, "f32", ""), ("Settings", "Float +980", 0x980, "f32", ""),
    ("Settings", "Byte +984", 0x984, "u8", ""), ("Settings", "Byte +985", 0x985, "u8", ""),
    ("Settings", "Float +988", 0x988, "f32", ""), ("Settings", "Float +98C", 0x98C, "f32", ""),
    ("Settings", "Float +990", 0x990, "f32", ""), ("Settings", "Word +994", 0x994, "u32", ""),
    ("Settings", "Word +998", 0x998, "u32", ""), ("Settings", "Word +99C", 0x99C, "u32", ""),
    ("Settings", "Byte +9A0", 0x9A0, "u8", ""), ("Settings", "Byte +9A1", 0x9A1, "u8", ""),
)
# The INF1 entry of the open message: FUN_025F7980 switches on +1 and copies +4, +0xB and +0xE into play.
ENTRY_FIELDS = (("Entry +0", 0x0, "u8", ""), ("Box type (+1)", 0x1, "u8", "picks the window"),
                ("Entry +2", 0x2, "u8", ""), ("Entry +3", 0x3, "u8", ""),
                ("Entry +4 (u16 -> play +0x4904)", 0x4, "u16", ""), ("Entry +6 (u16)", 0x6, "u16", ""),
                ("Entry +8", 0x8, "u8", ""), ("Entry +9", 0x9, "u8", ""), ("Entry +A", 0xA, "u8", ""),
                ("Entry +B (-> play +0x4994)", 0xB, "u8", ""), ("Entry +C", 0xC, "u8", ""),
                ("Entry +D", 0xD, "u8", ""), ("Entry +E (-> play +0x4925)", 0xE, "u8", ""),
                ("Entry +F", 0xF, "u8", ""))
BOX_HANDLERS = {0: "talk window", 1: "default text box", 2: "choice window (type 2)",
                3: "choice window (type 7)", 4: "choice window (type 6)",
                5: "message-only screen", 6: "none yet"}


def status_text(value):
    return "%s (0x%02X)" % (STATUSES[value] if value < len(STATUSES) else "Unknown", value)


def read():
    """dict(status, manager, play=[(label, address, kind)], manager=[(section, label, address, kind, note)],
    entry=[...] for the open message's INF1 entry, or [])."""
    p = require_supported()
    status = memory.read_u8(p.game_info + STATUS)
    manager = memory.read_pointer(MSG_MGR, 0x9A4)
    fields, entry = [], []
    if manager:
        fields = [(section, label, manager + offset, kind, note) for section, label, offset, kind, note in MANAGER_FIELDS]
        pointer = memory.read_u32(manager + 0x240)
        if memory.is_valid_address(pointer, 0x10):
            entry = [(label, pointer + offset, kind, note) for label, offset, kind, note in ENTRY_FIELDS]
    return dict(status=status, status_text=status_text(status), manager=manager,
                play=[(label, p.game_info + offset, kind) for label, offset, kind in PLAY_FIELDS],
                manager_fields=fields, entry=entry)


# ---- Message boxes ---------------------------------------------------------------------------------
# Each MsgMgr window is a menu object with a MenuStateChanger at +0x18 (pStateToStart +4, holder +8;
# the holder's current sStateID_c is at holder +8; getState 0x02006478, MenuStateHolder::getState
# 0x026FA29C). A state id has its "::StateID_..." name at +4; NullStateID is 0x1020F32C. A closed
# window sits in StateID_Blank. The text lives in nw::lyt TextBox panes (vtable 0x1010BE80 at pane
# +8; name +0x80; UTF-16 text pointer +0xA4; buffer length +0xCC and text length +0xCE, both u16).
# Text uses the MsgStd tag escape: 0x000E, group, tag, parameter bytes, parameters.
NULL_STATE = 0x1020F32C
TEXTBOX_VTBL = 0x1010BE80
WINDOW_SLOTS = ((0x95C, "Talk window"), (0x954, "Default text box"), (0x950, "Choice window"),
                (0x960, "Message-only screen"), (0x958, "Window +958"), (0x964, "Window +964"),
                (0x968, "Window +968"), (0x96C, "Window +96C"))
CLOSED_STATES = ("Blank", "(none)", "")
ICONS = {(3, 9): "←", (3, 10): "→"}           # seen on signposts; other tags are shown as <group:tag>
SCAN = 0x300


def window_state(window):
    """(state id address, state name without "::StateID_") of a MsgMgr window."""
    changer = window + 0x18
    holder = memory.read_u32(changer + 8)
    if memory.is_valid_address(holder, 0xC):
        state = memory.read_u32(holder + 8)
    else:
        state = memory.read_u32(changer + 4) or NULL_STATE
    name = ""
    if memory.is_valid_address(state, 8):
        text = memory.read_u32(state + 4)
        if memory.is_valid_address(text, 1):
            name = memory.read_string(text, 64)
    return state, (name[len("::StateID_"):] if name.startswith("::StateID_") else name) or "(none)"


def decode_text(raw):
    """UTF-16BE message text with MsgStd tags shown as <group:tag> (known icons as arrows)."""
    count = len(raw) // 2
    units = struct.unpack(f">{count}H", raw[:count * 2])
    out, i = [], 0
    while i < count:
        unit = units[i]
        if unit == 0:
            break
        if unit == 0x0E and i + 3 < count:
            group, tag, size = units[i + 1], units[i + 2], units[i + 3]
            params = raw[(i + 4) * 2:(i + 4) * 2 + size]
            out.append(ICONS.get((group, tag)) or f"<{group}:{tag}{' ' + params.hex() if params else ''}>")
            i += 4 + (size + 1) // 2
        elif unit == 0x0F and i + 2 < count:
            out.append(f"</{units[i + 1]}:{units[i + 2]}>")
            i += 3
        else:
            out.append(chr(unit))
            i += 1
    return "".join(out)


def text_box(pane):
    """dict(address, name, text, length, capacity) of a TextBox pane, or None."""
    if not memory.is_valid_address(pane, 0xD0) or memory.read_u32(pane + 8) != TEXTBOX_VTBL:
        return None
    length, capacity = memory.read_u16(pane + 0xCE), memory.read_u16(pane + 0xCC)
    buffer = memory.read_u32(pane + 0xA4)
    text = ""
    if length and length <= 0x1000 and memory.is_valid_address(buffer, length * 2):
        text = decode_text(bytes(memory.read_bytes(buffer, length * 2)))
    return dict(address=pane, name=memory.read_string(pane + 0x80, 24), text=text, length=length,
                capacity=capacity, buffer=buffer)


def windows():
    """[dict(slot, label, address, state, state_name, open, boxes=[text_box...])] for MsgMgr's windows.
    Windows share some panes, so each TextBox pane is listed once, under the first open window that
    references it (open windows are scanned first)."""
    manager = memory.read_pointer(MSG_MGR, 0x9A4)
    if not manager:
        return []
    out = []
    for slot, label in WINDOW_SLOTS:
        window = memory.read_u32(manager + slot)
        if not memory.is_valid_address(window, SCAN):
            out.append(dict(slot=slot, label=label, address=0, state=0, state_name="null", open=False, boxes=[]))
            continue
        state, name = window_state(window)
        out.append(dict(slot=slot, label=label, address=window, state=state, state_name=name,
                        open=name not in CLOSED_STATES, boxes=[]))
    seen = set()
    for w in sorted((w for w in out if w["address"]), key=lambda w: not w["open"]):
        words = struct.unpack(f">{SCAN // 4}I", bytes(memory.read_bytes(w["address"], SCAN)))
        for offset, pane in enumerate(words):
            if pane in seen:
                continue
            box = text_box(pane)
            if box:
                seen.add(pane)
                box["offset"] = offset * 4
                w["boxes"].append(box)
    return out
