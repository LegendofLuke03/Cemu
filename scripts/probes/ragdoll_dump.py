"""One-shot, read-only: writes <scripting data folder>/botw/ragdoll_dump.txt with the words of the physics controller's
+0x14 object (the ragdoll controller), the player +0x330 holder and its +0x4 ragdoll."""
import struct

from cemu import event, memory
from ww import paths
from botw.linkphysics import LinkPhysics

PLAYER_INFO = 0x10463F38
PHYSICS = LinkPhysics(chunk=0x400000)
STATE = dict(frame=0)


def u32(address):
    ok = 0x10000000 <= address < 0xC0000000 and memory.is_valid_address(address, 4)
    return memory.read_u32(address) if ok else 0


@event.on_frameadvance
def once():
    link = u32(u32(PLAYER_INFO) + 0x30)
    if not link:
        return
    STATE["frame"] += 1
    PHYSICS.search(STATE["frame"])
    if not PHYSICS.bodies and STATE["frame"] < 20:
        return
    ctrl = u32(link + 0x1328)
    holder = u32(link + 0x330)
    objects = (("ctrl14", u32(ctrl + 0x14), 0x400), ("holder", holder, 0x100), ("ragdoll", u32(holder + 4), 0x400),
               ("ctrl", ctrl, 0x100))
    lines = [f"player 0x{link:08X}"]
    for name, base, size in objects:
        lines.append(f"{name} 0x{base:08X}")
        if not base or not memory.is_valid_address(base, size):
            continue
        words = struct.unpack(f">{size // 4}I", memory.read_bytes(base, size))
        for row in range(0, len(words), 8):
            lines.append(f"  +0x{row * 4:03X} " + " ".join(f"{w:08X}" for w in words[row:row + 8]))
    lines.append("bodies (linear m/s, angular rad/s, in world):")
    for entity, (group, name) in sorted(PHYSICS.bodies.items(), key=lambda item: item[1]):
        if not memory.is_valid_address(entity, 0x1D0):
            continue
        lin = struct.unpack(">3f", memory.read_bytes(entity + 0x1B0, 12))
        ang = struct.unpack(">3f", memory.read_bytes(entity + 0x1C0, 12))
        lines.append(f"  {group:<10} {name:<22} 0x{entity:08X} lin ({lin[0]:10.3f} {lin[1]:10.3f} {lin[2]:10.3f}) "
                     f"ang ({ang[0]:10.3f} {ang[1]:10.3f} {ang[2]:10.3f}) {'world' if u32(entity + 8) else 'out'}")
    base = u32(ctrl + 0x14)
    lines.append("ragdoll body requests (ctrl +0x14 + n * 0x2B0: flags +0x54, body +0x5C, +0x260, +0x270):")
    for n in range(15):
        at = base + n * 0x2B0
        if not memory.is_valid_address(at, 0x280):
            break
        f = struct.unpack(">6f", memory.read_bytes(at + 0x260, 24))
        lines.append(f"  {n:2} flags 0x{u32(at + 0x54):08X} body 0x{u32(at + 0x5C):08X} +0x260 ({f[0]:.3f} {f[1]:.3f} "
                     f"{f[2]:.3f}) +0x270 ({f[3]:.3f} {f[4]:.3f} {f[5]:.3f})")
    (paths.ensure("botw") / "ragdoll_dump.txt").write_text("\n".join(lines) + "\n")
    print("ragdoll_dump: written")
    event.set_frameadvance_callback(None)
