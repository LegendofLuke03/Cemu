"""Read-only probe for the shield-surf snap glitch, second try. Link's surf physics live outside his player object:
player +0x1328 is his physics controller (0x214 bytes, built by FUN_03359438), whose +0x6C is the surf object
(0x148 bytes, vtable 0x102B516C, built by FUN_0335DCA4 from the "SurfingBody" / "SurfingCharacter" rigid bodies).
Its +0xBC is the surf's ground normal (FUN_0335E468), set to straight up when it is made and not reset there.

Every frame it keeps the last 60 s of:
  [frame u32][link matrix 48][link +0x1AC4 f32][controller 0x214][surf object 0x148]
  [SurfingBody rigid body 0x200][SurfingCharacter rigid body 0x200]
and saves them to <scripting data folder>/botw/surf_body.bin every 10 s and when L + R + Y are held together.
It also prints the surf object's +0xBC normal when it has changed (checked every 10 frames)."""
from collections import deque
import struct

from cemu import event, memory
from ww import paths
from ww.menu import read_pad

PLAYER_INFO, MATRIX, SURFING = 0x10463F38, 0x1F8, 0x1AC4
CONTROLLER, SURF = 0x1328, 0x6C
SIZES = (0x214, 0x148, 0x200, 0x200)
L, R, Y = 0x20, 0x10, 0x1000
STATE = dict(frame=0, record=deque(maxlen=1800), held=False, normal=None)


def word(address):
    return memory.read_u32(address) if address and memory.is_valid_address(address, 4) else 0


def block(address, size):
    return memory.read_bytes(address, size) if address and memory.is_valid_address(address, size) else bytes(size)


@event.on_frameadvance
def sample():
    STATE["frame"] += 1
    buttons = read_pad()["buttons"]
    combo = buttons & (L | R | Y) == (L | R | Y)
    if STATE["record"] and ((combo and not STATE["held"]) or STATE["frame"] % 300 == 0):
        (paths.ensure("botw") / "surf_body.bin").write_bytes(b"".join(STATE["record"]))
        if combo:
            print("surf_body_probe: saved", len(STATE["record"]), "samples")
    STATE["held"] = combo
    link = word(word(PLAYER_INFO) + 0x30)
    if not link or not memory.is_valid_address(link, 0x2000):
        return
    controller = word(link + CONTROLLER)
    surf = word(controller + SURF) if controller else 0
    body, character = (word(surf + 4), word(surf + 8)) if surf else (0, 0)
    surf_block = block(surf, SIZES[1])
    STATE["record"].append(struct.pack(">I", STATE["frame"]) + block(link + MATRIX, 48) + block(link + SURFING, 4)
                           + block(controller, SIZES[0]) + surf_block + block(body, SIZES[2])
                           + block(character, SIZES[3]))
    normal = tuple(round(v, 3) for v in struct.unpack_from(">3f", surf_block, 0xBC))
    if normal != STATE["normal"] and STATE["frame"] % 10 == 0:
        STATE["normal"] = normal
        print("surf_body_probe: frame", STATE["frame"], "surf normal +0xBC", normal)
