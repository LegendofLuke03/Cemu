"""Read-only: watch the impulse Link's player physics controller keeps queued for the next ragdoll start.

Shield surfing (the surf action, FUN_02CCCFA8) stores an impulse and a world-space point on the controller
([player+0x1328] +0xB4 impulse, +0xC0 point) through FUN_0335D254. Only the ragdoll start (FUN_0335C990)
applies it, to every ragdoll bone with applyImpulseAt, and clears it. Every change is logged with Link's
position and the point's distance from him to <scripting data folder>/botw/pending_impulse.txt."""
import math
import struct

from cemu import event, memory
from ww import paths

PLAYER_INFO = 0x10463F38
S = dict(frame=0, last=None, lines=[])


def u32(address):
    return memory.read_u32(address) if address and memory.is_valid_address(address, 4) else 0


print("pending_impulse_watch: watching the queued ragdoll impulse")


@event.on_frameadvance
def step():
    S["frame"] += 1
    link = u32(u32(PLAYER_INFO) + 0x30)
    ctrl = u32(link + 0x1328) if link else 0
    if not ctrl:
        return
    raw = memory.read_bytes(ctrl + 0xB4, 24)
    if raw == S["last"]:
        return
    S["last"] = raw
    impulse, point = struct.unpack(">3f", raw[:12]), struct.unpack(">3f", raw[12:])
    m = struct.unpack(">12f", memory.read_bytes(link + 0x1F8, 48))
    pos = (m[3], m[7], m[11])
    line = (f"frame {S['frame']:6d}  impulse ({impulse[0]:8.2f} {impulse[1]:8.2f} {impulse[2]:8.2f})  "
            f"point ({point[0]:9.2f} {point[1]:8.2f} {point[2]:9.2f})  Link ({pos[0]:9.2f} {pos[1]:8.2f} "
            f"{pos[2]:9.2f})  point is {math.dist(point, pos):8.1f} m from Link")
    S["lines"].append(line)
    print("pending_impulse_watch:", line)
    (paths.ensure("botw") / "pending_impulse.txt").write_text("\n".join(S["lines"]) + "\n")
