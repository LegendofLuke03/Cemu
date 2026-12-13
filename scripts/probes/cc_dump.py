"""One-shot read-only dump: Link's character controller (player +0x1328 -> +0x8) and the player's +0x200 - +0x300
as floats / words, 10 frames apart, to <scripting data folder>/botw/cc_dump.txt."""
import struct

from cemu import event, memory
from ww import paths

S = dict(frame=0, shots=[])


def dump(base, start, end):
    data = memory.read_bytes(base + start, end - start)
    out = []
    for i in range(0, end - start, 4):
        word = struct.unpack_from(">I", data, i)[0]
        value = struct.unpack_from(">f", data, i)[0]
        out.append(f"+0x{start + i:04X} {word:08X} {value:12.4f}")
    return out


@event.on_frameadvance
def step():
    S["frame"] += 1
    if S["frame"] % 10 or len(S["shots"]) >= 3:
        return
    info = memory.read_u32(0x10463F38)
    link = memory.read_u32(info + 0x30)
    cc = memory.read_u32(memory.read_u32(link + 0x1328) + 8)
    m = struct.unpack(">12f", memory.read_bytes(link + 0x1F8, 48))
    S["shots"].append((f"frame {S['frame']} Link ({m[3]:.3f} {m[7]:.3f} {m[11]:.3f}) cc 0x{cc:08X}",
                       dump(cc, 0, 0x788), dump(link, 0x200, 0x300)))
    if len(S["shots"]) == 3:
        lines = [" | ".join(s[0] for s in S["shots"]), "charcon:"]
        lines += ["   ".join(s[1][i] for s in S["shots"]) for i in range(len(S["shots"][0][1]))]
        lines.append("player:")
        lines += ["   ".join(s[2][i] for s in S["shots"]) for i in range(len(S["shots"][0][2]))]
        (paths.ensure("botw") / "cc_dump.txt").write_text("\n".join(lines) + "\n")
        print("cc_dump: written")
