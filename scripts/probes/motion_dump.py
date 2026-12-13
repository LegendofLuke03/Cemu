"""One-shot, read-only: each Ragdoll_ bone's ksys body wrapper (physics controller +0x14, one 0x2B0 block per bone)
from +0x190 (the cached hkpMotion copy) to +0x2B0 as floats, next to the bone entity's own position (+0x120) and
Link's position. Writes <scripting data folder>/botw/motion_dump.txt."""
import struct

from cemu import event, memory
from ww import paths
from botw.linkphysics import entity_name

info = memory.read_u32(0x10463F38)
link = memory.read_u32(info + 0x30)
m = struct.unpack(">12f", memory.read_bytes(link + 0x1F8, 48))
ctrl14 = memory.read_u32(memory.read_u32(link + 0x1328) + 0x14)
lines = [f"Link ({m[3]:.3f} {m[7]:.3f} {m[11]:.3f})  ctrl14 0x{ctrl14:08X}"]
for b in range(15):
    e = ctrl14 + b * 0x2B0
    body = memory.read_u32(e + 0x5C)
    pos = struct.unpack(">3f", memory.read_bytes(body + 0x120, 12))
    lines.append(f"bone {b:2d} {entity_name(body) or '-'} body 0x{body:08X} world 0x{memory.read_u32(body + 8):08X} "
                 f"entity pos ({pos[0]:.3f} {pos[1]:.3f} {pos[2]:.3f}) flags50 0x{memory.read_u32(e + 0x50):08X} "
                 f"flags54 0x{memory.read_u32(e + 0x54):08X} motion@+0x48 0x{memory.read_u32(e + 0xF0):08X}")
    data = memory.read_bytes(e + 0x190, 0x120)
    for row in range(0, 0x120, 0x10):
        w = struct.unpack_from(">4I", data, row)
        f = struct.unpack_from(">4f", data, row)
        lines.append(f"    +0x{0x190 + row:03X} " + " ".join(f"{x:08X}" for x in w) + "   "
                     + " ".join(f"{v:12.4g}" for v in f))
(paths.ensure("botw") / "motion_dump.txt").write_text("\n".join(lines) + "\n")
print("motion_dump: written")
