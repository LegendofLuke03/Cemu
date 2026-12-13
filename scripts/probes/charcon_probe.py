"""Read-only one-shot probe: Havok world objects (rigid bodies and phantoms: a collidable at +0x10 whose motion
pointer points into the object at a rotation with unit columns) inside the objects Link's physics controller
(player +0x1328) points to, two levels deep. Writes <scripting data folder>/botw/charcon.txt."""
import math
import struct

from cemu import event, memory
from ww import paths

PLAYER_INFO = 0x10463F38
STATE = dict(done=False)


def valid(address, size=4):
    return 0x10000000 <= address < 0xC0000000 and not address & 3 and memory.is_valid_address(address, size)


def world_object(address):
    """motion offset if address looks like an hkpWorldObject (rigid body or phantom), else None."""
    if not valid(address, 0x80):
        return None
    vt, _ref, _world, _user, shape, key, motion, parent = struct.unpack(">8I", memory.read_bytes(address, 32))
    if parent != 0 or key != 0xFFFFFFFF or not (0x10000000 <= vt < 0x10800000) or not valid(shape, 0x40):
        return None
    offset = motion - address
    if not (0x20 <= offset <= 0x400) or not valid(motion, 64):
        return None
    m = struct.unpack(">16f", memory.read_bytes(motion, 64))
    cols = (m[0:3], m[4:7], m[8:11])
    if not all(math.isfinite(v) for v in m) or any(abs(sum(c * c for c in col) - 1) > 0.02 for col in cols):
        return None
    return offset


def hk_name(entity):
    p = (memory.read_u32(entity + 0x78) & ~1) if valid(entity + 0x78) else 0
    if not valid(p, 0x20):
        return "-"
    raw = memory.read_bytes(p, 0x20).split(b"\0", 1)[0]
    return raw.decode("ascii", "replace") if raw and all(32 <= c < 127 for c in raw) else "-"


def shape_text(shape, depth=0):
    if depth > 4 or not valid(shape, 0x60):
        return "?"
    data = memory.read_bytes(shape, 0x60)
    kind = data[8]
    f = struct.unpack(">20f", data[0x10:0x60])
    if kind == 8:
        children, count = struct.unpack_from(">Ii", data, 0x18)
        kids = [shape_text(memory.read_u32(children + 16 * i), depth + 1) for i in range(min(count, 8))] \
            if valid(children, 16) else []
        return f"list[{', '.join(kids)}]"
    if kind in (10, 11):
        return f"T{kind}({f[4]:.2f},{f[5]:.2f},{f[6]:.2f})->" + shape_text(struct.unpack_from(">I", data, 0x18)[0],
                                                                            depth + 1)
    return f"k{kind} r{f[0]:.3f} a({f[4]:.2f},{f[5]:.2f},{f[6]:.2f}) b({f[8]:.2f},{f[9]:.2f},{f[10]:.2f})"


@event.on_frameadvance
def scan():
    if STATE["done"]:
        return
    if "queue" not in STATE:
        info = memory.read_u32(PLAYER_INFO)
        link = memory.read_u32(info + 0x30) if valid(info + 0x30) else 0
        ctrl = memory.read_u32(link + 0x1328) if valid(link + 0x1328) else 0
        if not valid(ctrl, 0x100):
            return
        pos = struct.unpack(">12f", memory.read_bytes(link + 0x1F8, 48))[3::4]
        STATE.update(queue=[(ctrl, "ctrl", 0x400, 0)], seen=set(), found=set(),
                     out=[f"Link at ({pos[0]:.2f} {pos[1]:.2f} {pos[2]:.2f}) ctrl 0x{ctrl:08X}"])
    queue, seen, found, out = STATE["queue"], STATE["seen"], STATE["found"], STATE["out"]
    for _ in range(6):
        if not queue:
            break
        base, label, size, depth = queue.pop(0)
        if not valid(base, size):
            continue
        data = memory.read_bytes(base, size)
        for off in range(0, size, 4):
            p = struct.unpack_from(">I", data, off)[0]
            if 0x10000000 <= p < 0x10800000:            # a vtable: maybe a world object here
                here = base + off
                motion = world_object(here)
                if motion is not None and here not in found:
                    found.add(here)
                    t = struct.unpack(">3f", memory.read_bytes(here + motion + 0x30, 12))
                    out.append(f"{label}+{off:X}: 0x{here:08X} motion +{motion:X} vt {p:08X} "
                               f"{hk_name(here)} world {'yes' if memory.read_u32(here + 8) else 'no'} at "
                               f"({t[0]:.2f} {t[1]:.2f} {t[2]:.2f}) {shape_text(memory.read_u32(here + 0x10))}")
            elif depth < 2 and p not in seen and p >= 0x20000000 and valid(p, 0x40):
                seen.add(p)
                queue.append((p, f"{label}+{off:X}>", 0x1000 if depth == 0 else 0x400, depth + 1))
    if queue:
        return
    STATE["done"] = True
    (paths.ensure("botw") / "charcon.txt").write_text("\n".join(out))
    print(f"charcon_probe: {len(found)} world objects written")
