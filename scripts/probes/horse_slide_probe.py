"""Read-only probe for the Horse Slide glitch: does the ledge guard's push-back plane stay armed while Link rides?

Ledge guard (USA v208, Ghidra): each frame the player update FUN_02D61180 sets bit 0x400 of the player physics
controller's flags ([player+0x1328] +0xB0) when the guard applies (FUN_02D60824) and calls FUN_0335A008. On ground
that is not NoPreventFall, with the ground contact flagged as an edge, that stores a plane through FUN_0344F078 in the
character controller ([controller+8] = cc): [cc+0x1C] +0x28 armed byte, +0x2C point, +0x38 normal (the contact
normal reversed). The controller step FUN_0344CECC pushes Link along the normal when he is past the plane (velocity =
normal x how far past), and FUN_0344DF94 clears the armed byte at the end of a step that runs. A step that returns
early (cc +0xE4 / +0xE8 / +0xFC checks) leaves it armed. Riding: u16 at player +0x1F74 +0x18, bit 0 (vtable +0x414
returns player +0x1F74; FUN_02D32E50 tests that bit).

Logs to <scripting data folder>/botw/horse_slide.txt: every change of the armed byte, the plane, riding, the step
inputs and the player / controller objects (a warp or load that rebuilds them starts a fresh, unarmed plane), every
change of animation while the plane is armed (names as in ledge_hold_probe.py), plus every frame for 120 frames after
Link gets off a horse or jumps more than 20 m in one frame (a warp or load): position, speed, signed distance to the
plane (negative = past it, the side the push acts on)."""
import math
import struct

from cemu import event, memory
from ww import paths

PLAYER_INFO = 0x10463F38
AFTER_DISMOUNT = 120
TELEPORT = 20.0                        # metres in one frame: a warp or a load, not movement
S = dict(frame=0, last=None, riding=False, after=0, previous=None, lines=[], dirty=False, anim=None)


def valid(address, size=4):
    return address and memory.is_valid_address(address, size)


def u32(address):
    return memory.read_u32(address) if valid(address) else 0


def vec(address):
    return struct.unpack(">3f", memory.read_bytes(address, 12))


def fmt(v):
    return "(" + " ".join(f"{c:9.2f}" for c in v) + ")"


def log(line):
    line = f"frame {S['frame']:6d}  {line}"
    S["lines"].append(line)
    del S["lines"][:-6000]
    S["dirty"] = True
    print("horse_slide:", line)


def text(address, limit=48):
    if not valid(address, 1):
        return "?"
    raw = memory.read_bytes(address, limit) if valid(address, limit) else b""
    return raw.split(b"\0", 1)[0].decode("ascii", "replace") or "(empty)"


def anims(link):
    """'Move ItemCommonReady ...': base, upper body and equip animations Link is playing (see ledge_hold_probe.py)."""
    player = u32(link + 0x394)
    if not valid(player + 0x94, 8):
        return "?"
    names = []
    table = u32(player + 0x98)
    for slot in range(min(memory.read_u32(player + 0x94), 3)):          # 0 body, 1 upper body, 2 equip
        entry = table + slot * 0x34
        if not valid(entry + 0x18, 8):
            break
        rows = u32(entry + 0x1C)
        for layer in range(min(memory.read_u32(entry + 0x18), 2)):
            row = rows + layer * 0x68
            if valid(row, 0x10) and memory.read_u32(row + 0xC):
                name = text(u32(u32(row) + 4))
                if name not in ("?", "(empty)") and name not in names:
                    names.append(name)
    return " ".join(names) or "(none)"


def read():
    link = u32(u32(PLAYER_INFO) + 0x30)
    ctrl = u32(link + 0x1328) if link else 0
    cc = u32(ctrl + 8) if ctrl else 0
    plane = u32(cc + 0x1C) if cc else 0
    if not (valid(link + 0x1F74, 0x1C) and valid(cc + 0xE4, 0x1C) and valid(plane + 0x28, 0x1C)):
        return None
    m = struct.unpack(">12f", memory.read_bytes(link + 0x1F8, 48))
    return dict(
        link=link, cc=cc, anim=anims(link),
        position=(m[3], m[7], m[11]),
        riding=bool(memory.read_u16(link + 0x1F74 + 0x18) & 1),
        guard=bool(u32(ctrl + 0xB0) & 0x400),
        armed=memory.read_u8(plane + 0x28),
        point=vec(plane + 0x2C),
        normal=vec(plane + 0x38),
        step=(memory.read_u16(cc + 0xE4), u32(cc + 0xE8), memory.read_u8(cc + 0xFC)),
    )


def plane_distance(now):
    return sum((p - q) * n for p, q, n in zip(now["position"], now["point"], now["normal"]))


print("horse_slide: watching the ledge guard plane; log goes to botw/horse_slide.txt")


@event.on_frameadvance
def step():
    S["frame"] += 1
    now = read()
    if now is None:
        return
    speed = 0.0
    if S["previous"] is not None:
        speed = math.dist(now["position"], S["previous"]) * 30.0   # m/s at 30 fps
    S["previous"] = now["position"]
    state = (now["riding"], now["guard"], now["armed"], now["point"], now["normal"], now["step"], now["link"], now["cc"])
    where = (f"Link {fmt(now['position'])}  speed {speed:7.2f} m/s  plane {fmt(now['point'])} "
             f"n {fmt(now['normal'])}  past by {-plane_distance(now):8.2f}  [{now['anim']}]")
    if speed > TELEPORT * 30.0:
        log(f"TELEPORT {speed / 30.0:.0f} m  armed {now['armed']}  " + where)
        S["after"] = AFTER_DISMOUNT
    if now["riding"] != S["riding"]:
        S["riding"] = now["riding"]
        log(("MOUNT" if now["riding"] else "DISMOUNT") + f"  armed {now['armed']}  " + where)
        if not now["riding"]:
            S["after"] = AFTER_DISMOUNT
    if state != S["last"]:
        S["last"] = state
        e4, e8, fc = now["step"]
        log(f"riding {int(now['riding'])} guard {int(now['guard'])} armed {now['armed']}  "
            f"step e4 {e4:04X} e8 {e8:08X} fc {fc}  player {now['link']:08X} cc {now['cc']:08X}  " + where)
    elif now["armed"] and now["anim"] != S["anim"]:
        log(f"armed, animation now [{now['anim']}]  " + where)
    if now["anim"] != S["anim"]:
        S["anim"] = now["anim"]
    if S["after"] > 0 and S["lines"] and not S["lines"][-1].startswith(f"frame {S['frame']:6d}"):
        log(f"after  armed {now['armed']}  " + where)
    if S["after"] > 0:
        S["after"] -= 1
    if S["dirty"] and (S["after"] == 0 or S["frame"] % 10 == 0):
        S["dirty"] = False
        (paths.ensure("botw") / "horse_slide.txt").write_text("\n".join(S["lines"]) + "\n", encoding="utf-8")
