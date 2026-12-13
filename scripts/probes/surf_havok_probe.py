"""Read-only probe for the shield-surf snap glitch, fourth try. tilt_scan found the surf's Havok bodies still tilted
after the surf: the SurfingCharacter rigid body's Havok side (surf object +0x8 -> +0x4, matrix at +0x30C) and a body
under the physics controller (+0x14 -> matrix at +0x450). Every frame it keeps the last 60 s of:
  [frame u32][marker u32][link matrix 48][surf object 0x148]
  [SurfingCharacter Havok 0x400 from its +0x4 target + 0x200][SurfingBody Havok 0x400 the same]
  [controller +0x14 target + 0x350, 0x200]
and saves them to <scripting data folder>/botw/surf_havok.bin every 10 s and when L + R + Y are held together.
D-pad Down marks a moment. It prints the tilts of the matrices whenever one changes by more than 2 deg."""
from collections import deque
import math
import struct

from cemu import controller as pad_buttons, event, memory
from ww import paths
from ww.menu import read_pad

PLAYER_INFO, MATRIX = 0x10463F38, 0x1F8
L, R, Y = 0x20, 0x10, 0x1000
DOWN = pad_buttons.BUTTONS["Down"]
HK_FROM, HK_SIZE, CT_FROM, CT_SIZE = 0x200, 0x400, 0x350, 0x200
STATE = dict(frame=0, record=deque(maxlen=1800), held=False, down=False, marker=0, last=None)


def word(address):
    return memory.read_u32(address) if address and memory.is_valid_address(address, 4) else 0


def block(address, size):
    return memory.read_bytes(address, size) if address and memory.is_valid_address(address, size) else bytes(size)


def tilt(data, offset, layout):
    m = struct.unpack_from(">12f", data, offset)
    up = (m[1], m[5], m[9]) if layout == "rows" else (m[4], m[5], m[6])
    if not all(math.isfinite(v) for v in up):
        return None
    length = math.sqrt(sum(v * v for v in up)) or 1.0
    return round(math.degrees(math.acos(max(-1.0, min(1.0, up[1] / length)))), 1)


@event.on_frameadvance
def sample():
    STATE["frame"] += 1
    frame = STATE["frame"]
    buttons = read_pad()["buttons"]
    combo = buttons & (L | R | Y) == (L | R | Y)
    down = bool(buttons & DOWN)
    if down and not STATE["down"]:
        STATE["marker"] = 1
        print("surf_havok_probe: mark at frame", frame)
    STATE["down"] = down
    if STATE["record"] and ((combo and not STATE["held"]) or frame % 300 == 0):
        (paths.ensure("botw") / "surf_havok.bin").write_bytes(b"".join(STATE["record"]))
        if combo:
            print("surf_havok_probe: saved", len(STATE["record"]), "samples")
    STATE["held"] = combo
    link = word(word(PLAYER_INFO) + 0x30)
    if not link or not memory.is_valid_address(link, 0x2000):
        return
    ctrl = word(link + 0x1328)
    surf = word(ctrl + 0x6C) if ctrl else 0
    body, character = (word(surf + 4), word(surf + 8)) if surf else (0, 0)
    lm = block(link + MATRIX, 48)
    sb = block(surf, 0x148)
    hc = block(word(character + 4) + HK_FROM if character else 0, HK_SIZE)
    hb = block(word(body + 4) + HK_FROM if body else 0, HK_SIZE)
    ct = block(word(ctrl + 0x14) + CT_FROM if ctrl else 0, CT_SIZE)
    STATE["record"].append(struct.pack(">II", frame, STATE["marker"]) + lm + sb + hc + hb + ct)
    STATE["marker"] = 0
    tilts = (tilt(lm, 0, "rows"), tilt(sb, 0x18, "rows"), tilt(hc, 0x10C, "columns"), tilt(hb, 0x10C, "columns"),
             tilt(ct, 0x100, "columns"))
    last = STATE["last"]
    if last is None or any(a is not None and b is not None and abs(a - b) > 2.0 for a, b in zip(tilts, last)):
        STATE["last"] = tilts
        print(f"surf_havok_probe: {frame} link {tilts[0]} pose {tilts[1]} charHK {tilts[2]} bodyHK {tilts[3]}"
              f" ctrl14 {tilts[4]}")
