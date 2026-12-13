"""Read-only probe for two questions, written to <scripting data folder>/botw/:

1. Shield surfing: every 4th frame it keeps the last 30 s of Link's player object (0x2400 bytes from
   PlayerInfo + 0x30) and his matrix. The first Plus press saves that record to surf_record.bin (rows of
   [frame u32][matrix 48 bytes][player 0x2400 bytes]).
2. Pause screen: 50 frames after each Plus press (the game's pause screen opening, then closing, ...) it saves the
   game's data / bss (0x10000000 - 0x10600000) and three managers to snap_<n>.bin, plus snap_0.bin before the
   first press. Four presses are enough: paused, running, paused, running.
"""
from collections import deque
import struct

from cemu import controller, event, memory
from ww import paths
from ww.menu import read_pad

PLAYER_INFO, MATRIX, SIZE = 0x10463F38, 0x1F8, 0x2400
REGION, END, STEP = 0x10000000, 0x10600000, 0x80000
MANAGERS = (0x1047C244, 0x1046D3AC, 0x1046D5B0)
PLUS = 0x8
STATE = dict(frame=0, held=False, presses=0, due=None, snap=None, record=deque(maxlen=450), saved_record=False)


def player():
    info = memory.read_u32(PLAYER_INFO) if memory.is_valid_address(PLAYER_INFO, 4) else 0
    link = memory.read_u32(info + 0x30) if info and memory.is_valid_address(info + 0x30, 4) else 0
    return link if link and memory.is_valid_address(link, SIZE) else 0


def start_snap(label):
    STATE["snap"] = dict(label=label, at=REGION, data=bytearray())


def step_snap():
    snap = STATE["snap"]
    if snap["at"] < END:
        ok = memory.is_valid_address(snap["at"], STEP)
        snap["data"] += memory.read_bytes(snap["at"], STEP) if ok else bytes(STEP)
        snap["at"] += STEP
        return
    for pointer in MANAGERS:
        base = memory.read_u32(pointer)
        ok = base and memory.is_valid_address(base, 0x2000)
        snap["data"] += (memory.read_bytes(base, 0x2000) if ok else bytes(0x2000)) + base.to_bytes(4, "big")
    (paths.ensure("botw") / f"snap_{snap['label']}.bin").write_bytes(bytes(snap["data"]))
    print("research_probe: saved snap", snap["label"])
    STATE["snap"] = None


@event.on_frameadvance
def sample():
    STATE["frame"] += 1
    frame = STATE["frame"]
    if STATE["snap"] is not None:
        step_snap()
        return
    if frame == 30:
        start_snap(0)
        return
    pressed = bool(read_pad()["buttons"] & PLUS)
    if pressed and not STATE["held"]:
        STATE["presses"] += 1
        STATE["due"] = frame + 50
        if not STATE["saved_record"] and STATE["record"]:
            data = b"".join(STATE["record"])
            (paths.ensure("botw") / "surf_record.bin").write_bytes(data)
            STATE["saved_record"] = True
            print("research_probe: saved the surf record,", len(STATE["record"]), "samples")
    STATE["held"] = pressed
    if STATE["due"] is not None and frame >= STATE["due"]:
        STATE["due"] = None
        start_snap(STATE["presses"])
        return
    if frame % 4 == 0 and not STATE["saved_record"]:
        link = player()
        if link:
            STATE["record"].append(struct.pack(">I", frame) + memory.read_bytes(link + MATRIX, 48)
                                   + memory.read_bytes(link, SIZE))
