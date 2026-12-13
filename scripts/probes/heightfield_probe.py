"""Read-only dump of the terrain heightfield bodies (hkcdShapeType 12, game vtables 0x10322224 / 0x1032214C) in the
entity world's fixed island: body name and transform, the shape's first 0x100 bytes, and 0x100 bytes at each pointer
in it. Writes <data folder>/botw/heightfield.bin (raw) and heightfield.txt."""
import struct

from cemu import event, memory
from ww import paths
from botw import livecollision as lc

STATE = dict(done=False)


@event.on_frameadvance
def frame():
    if STATE["done"]:
        return
    STATE["done"] = True
    world = lc.entity_world()
    island = lc.u32(world + 0x20)
    pointer, count = lc.u32(island + 0x4C), lc.u32(island + 0x50)
    lines, blobs = [], []
    for body in struct.unpack(f">{count}I", memory.read_bytes(pointer, 4 * count)):
        if not lc.valid(body, 0x130) or lc.u32(body) != lc.RIGID_VTABLE:
            continue
        shape = lc.u32(body + 0x10)
        if not lc.valid(shape, 0x100) or memory.read_u8(shape + 8) != 12:
            continue
        values = lc.floats(body + 0xF0, 12)
        lines.append(f"body 0x{body:08X} {lc.body_name(body)!r} shape 0x{shape:08X} vt 0x{lc.u32(shape):08X} "
                     f"rot {values[0:3]} {values[4:7]} {values[8:11]} at {lc.floats(body + 0x120, 3)}")
        head = memory.read_bytes(shape, 0x100)
        blobs.append((shape, head))
        words = struct.unpack(">64I", head)
        lines.append("  " + " ".join(f"{4 * i:02X}:{w:08X}" for i, w in enumerate(words) if w))
        lines.append("  floats " + " ".join(f"{4 * i:02X}:{f:.4g}" for i, f in enumerate(struct.unpack(">64f", head))
                                               if words[i] and 1e-6 < abs(f) < 1e7))
        for i, w in enumerate(words):
            if lc.valid(w, 0x100) and w != shape:
                data = memory.read_bytes(w, 0x100)
                blobs.append((w, data))
                lines.append(f"  +{4 * i:02X} -> 0x{w:08X}: " + data[:64].hex(" ", 4))
    folder = paths.ensure("botw")
    (folder / "heightfield.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    with open(folder / "heightfield.bin", "wb") as out:
        for address, data in blobs:
            out.write(struct.pack(">II", address, len(data)) + data)
    print(f"{len(lines)} lines; wrote {folder / 'heightfield.txt'}")
