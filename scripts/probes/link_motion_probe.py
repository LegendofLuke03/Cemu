"""Read-only probe for Link's motion. It writes <scripting data folder>/botw/link_motion.txt:
  1. every Havok rigid body in the memory around Link's physics controller (player +0x1328), found with a fast byte
     search, with its name, offset, owner, world state, motion type, speed caps (hkUFloat8 bytes, decoded) and speed;
  2. the character controller's form bodies (controller +0x8 block) and which of them it points at each frame;
  3. which floats in the player, the controller object and the character controller follow his measured velocity
     (position change x 30), as m/s or as m a frame;
  4. the highest speeds seen: Link (measured), and each body's own Havok linear velocity.
Walk, run, sprint, crouch, climb, glide, fall and get knocked over, then press D-pad Down to write the file
(it is also written every 900 frames)."""
import math
import struct

from cemu import controller as pad_buttons, event, memory
from ww import paths
from ww.menu import read_pad
from botw.linkphysics import RIGID_VTABLE, entity_name, is_entity, owner

PLAYER_INFO = 0x10463F38
UFLOAT8_TABLE = 0x103FEB30
DOWN = pad_buttons.BUTTONS["Down"]
VTABLE = struct.pack(">I", RIGID_VTABLE)
CHUNK = 0x40000
BLOCKS = (("player", 0, 0x2000), ("ctrl", None, 0x400), ("charcon", None, 0x1000))
S = dict(frame=0, down=False, scan=None, bodies={}, forms={}, pointers={}, fit={}, top={}, last=None, link=None,
         ctrl=None, cc=None, written=0, log=[])


def valid(address, size=4):
    return 0x10000000 <= address < 0xC0000000 and not address & 3 and memory.is_valid_address(address, size)


def u32(address):
    return memory.read_u32(address) if valid(address) else 0


def ufloat8(code):
    entry = memory.read_u16(UFLOAT8_TABLE + 2 * code)
    return struct.unpack(">f", struct.pack(">I", entry * 0x1000 + 0x3B800000))[0] if entry else 0.0


def link_position(link):
    m = struct.unpack(">12f", memory.read_bytes(link + 0x1F8, 48))
    return m[3], m[7], m[11]


def start_scan(link):
    ctrl = u32(link + 0x1328)
    if not ctrl:
        return
    anchors = [ctrl]
    for word in struct.unpack(">256I", memory.read_bytes(ctrl, 0x400)):
        if abs(word - ctrl) < 0x400000 and valid(word):
            anchors.append(word)
    lo, hi = (min(anchors) - 0x40000) & ~3, (max(anchors) + 0x40000) & ~3
    S.update(ctrl=ctrl, cc=u32(ctrl + 8), scan=dict(at=lo, hi=hi, found=[]))
    S["log"].append(f"scan 0x{lo:08X} - 0x{hi:08X} ({(hi - lo) // 1024} KB), ctrl 0x{ctrl:08X}, "
                    f"char controller 0x{S['cc']:08X}")


def scan_step():
    scan = S["scan"]
    at = scan["at"]
    size = min(CHUNK, scan["hi"] - at)
    if size > 0 and valid(at, size):
        data = memory.read_bytes(at, size)
        index = data.find(VTABLE)
        while index >= 0:
            if not index & 3 and is_entity(at + index):
                scan["found"].append(at + index)
            index = data.find(VTABLE, index + 1)
    scan["at"] = at + max(size, CHUNK)
    if scan["at"] < scan["hi"]:
        return
    S["scan"] = None
    for entity in scan["found"]:
        S["bodies"].setdefault(entity, dict(top=0.0, top_frame=0, world_frames=0))
    cc = S["cc"]
    S["forms"] = {e: entity_name(e) for e in scan["found"] if cc <= e < cc + 0x2000}
    targets = {}
    for e in S["forms"]:
        targets[e] = f"form 0x{e - cc:X}"
        targets[u32(e + 0x10)] = f"form 0x{e - cc:X} shape"
    S["targets"] = targets


def body_line(entity, link_pos):
    info = S["bodies"][entity]
    name = entity_name(entity) or "-"
    lin, ang = memory.read_u8(entity + 0x19A), memory.read_u8(entity + 0x19B)
    v = struct.unpack(">3f", memory.read_bytes(entity + 0x1B0, 12))
    t = struct.unpack(">3f", memory.read_bytes(entity + 0x120, 12))
    shape = u32(entity + 0x10)
    kind = memory.read_u8(shape + 8) if valid(shape, 0x40) else -1
    return (f"{name:<22} 0x{entity:08X} ctrl{entity - S['ctrl']:+#9x} owner 0x{owner(entity):08X} "
            f"world {'yes' if u32(entity + 8) else 'no '} motion {memory.read_u8(entity + 0xE8)} shape {kind:>2} "
            f"cap lin 0x{lin:02X}={ufloat8(lin):8.2f} m/s ang 0x{ang:02X}={ufloat8(ang):7.2f} rad/s  "
            f"speed now {math.sqrt(sum(x * x for x in v)):7.2f} top {info['top']:7.2f} (f{info['top_frame']}) "
            f"in world {info['world_frames']} f  {math.dist(t, link_pos):8.2f} m from Link")


def watch(link):
    pos = link_position(link)
    last = S["last"]
    S["last"] = pos
    for entity, info in S["bodies"].items():
        if not is_entity(entity):
            continue
        v = struct.unpack(">3f", memory.read_bytes(entity + 0x1B0, 12))
        speed = math.sqrt(sum(x * x for x in v))
        if math.isfinite(speed) and speed > info["top"]:
            info["top"], info["top_frame"] = speed, S["frame"]
        if u32(entity + 8):
            info["world_frames"] += 1
    cc, targets = S["cc"], S.get("targets", {})
    if cc and targets:                       # which form the controller points at
        words = struct.unpack(">512I", memory.read_bytes(cc, 0x800))
        now = {i * 4: targets[w] for i, w in enumerate(words) if w in targets}
        if now != S["pointers"]:
            changed = {k: v for k, v in now.items() if S["pointers"].get(k) != v}
            S["log"].append(f"{S['frame']} controller +" + ", +".join(f"0x{k:X} -> {v}" for k, v in
                                                                         sorted(changed.items())))
            S["pointers"] = now
    if last is None:
        return
    d = tuple(a - b for a, b in zip(pos, last))
    step = math.sqrt(sum(x * x for x in d))
    if step < 1e-5 or step > 20.0:           # no game frame this time, or a warp
        return
    v = tuple(x * 30.0 for x in d)
    speed = step * 30.0
    top = S["top"]
    for key, value in (("speed", speed), ("horizontal", math.hypot(v[0], v[2])), ("up", v[1]), ("down", -v[1])):
        if value > top.get(key, (0.0,))[0]:
            top[key] = (value, S["frame"])
    if speed < 1.0:
        return
    for label, base, size in BLOCKS:
        base = link if label == "player" else S["ctrl"] if label == "ctrl" else cc
        if not base or not valid(base, size):
            continue
        f = struct.unpack(f">{size // 4}f", memory.read_bytes(base, size))
        for i in range(0, len(f) - 2):
            for scale, unit in ((1.0, "m/s"), (1.0 / 30.0, "m/f")):
                e = math.sqrt((f[i] - v[0] * scale) ** 2 + (f[i + 1] - v[1] * scale) ** 2 +
                              (f[i + 2] - v[2] * scale) ** 2) / (speed * scale)
                if not math.isfinite(e):
                    continue
                key = (label, i * 4, unit)
                total, count = S["fit"].get(key, (0.0, 0))
                S["fit"][key] = (total + min(e, 2.0), count + 1)


def write(link):
    pos = link_position(link)
    lines = [f"frame {S['frame']}, Link 0x{link:08X} at ({pos[0]:.2f} {pos[1]:.2f} {pos[2]:.2f})"] + S["log"][-200:]
    lines.append("")
    lines.append("highest measured Link speed (position change x 30): " + ", ".join(
        f"{k} {v:.2f} m/s (f{f})" for k, (v, f) in S["top"].items()))
    lines.append("")
    lines.append("bodies:")
    lines += [body_line(e, pos) for e in sorted(S["bodies"], key=lambda e: entity_name(e)) if is_entity(e)]
    lines.append("")
    lines.append("character controller forms: " + ", ".join(f"+0x{e - S['cc']:X} {n}" for e, n in S["forms"].items()))
    lines.append("")
    lines.append("floats that follow his velocity (mean error, frames):")
    fits = sorted(((t / c, c, k) for k, (t, c) in S["fit"].items() if c >= 20), key=lambda x: x[0])
    for err, count, (label, offset, unit) in fits[:30]:
        base = link if label == "player" else S["ctrl"] if label == "ctrl" else S["cc"]
        now = struct.unpack(">3f", memory.read_bytes(base + offset, 12))
        lines.append(f"  {label}+0x{offset:X} as {unit}: error {err:.3f} over {count} frames, now "
                     f"({now[0]:.3f} {now[1]:.3f} {now[2]:.3f})")
    (paths.ensure("botw") / "link_motion.txt").write_text("\n".join(lines) + "\n")
    print(f"link_motion_probe: written at frame {S['frame']} ({len(S['bodies'])} bodies)")


print("link_motion_probe: move around, then D-pad Down writes link_motion.txt")


@event.on_frameadvance
def step():
    S["frame"] += 1
    info = u32(PLAYER_INFO)
    link = u32(info + 0x30) if info else 0
    if not link or not valid(link + 0x1F8, 48):
        return
    if link != S["link"]:
        S.update(link=link, bodies={}, scan=None, last=None, pointers={}, fit={})
        start_scan(link)
        return
    if S["scan"]:
        scan_step()
        if not S["scan"]:
            print(f"link_motion_probe: {len(S['bodies'])} bodies, forms "
                  + ", ".join(f"+0x{e - S['cc']:X} {n}" for e, n in S["forms"].items()))
        return
    watch(link)
    pressed = bool(read_pad()["buttons"] & DOWN)
    if (pressed and not S["down"]) or S["frame"] - S["written"] >= 900:
        S["written"] = S["frame"]
        write(link)
    S["down"] = pressed
