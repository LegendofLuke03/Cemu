"""Read-only probe for the character controller's form in use. Press D-pad Down three times: standing still, then
crouching (still), then holding onto a wall. Each press reads the character controller (physics controller +0x8,
0x1C00 bytes) and the physics controller (0x400 bytes) twice, 6 frames apart; after the third press the words that
hold steady within each snapshot but differ between all three are written to
<scripting data folder>/botw/form_probe.txt."""
import struct

from cemu import controller as pad_buttons, event, memory
from ww import paths
from ww.menu import read_pad

DOWN = pad_buttons.BUTTONS["Down"]
NAMES = ("standing", "crouching", "climbing")
S = dict(down=False, shots=[], pending=None, wait=0)


def blocks():
    link = memory.read_u32(memory.read_u32(0x10463F38) + 0x30)
    ctrl = memory.read_u32(link + 0x1328)
    cc = memory.read_u32(ctrl + 8)
    return dict(cc=(cc, memory.read_bytes(cc, 0x1C00)), ctrl=(ctrl, memory.read_bytes(ctrl, 0x400)),
                player=(link, memory.read_bytes(link, 0x2000)))


def words(data):
    return struct.unpack(f">{len(data) // 4}I", data)


@event.on_frameadvance
def step():
    pressed = bool(read_pad()["buttons"] & DOWN)
    if pressed and not S["down"] and S["pending"] is None and len(S["shots"]) >= 3:
        S["shots"], S["where"] = [], []                  # a fourth press starts again
    if pressed and not S["down"] and S["pending"] is None and len(S["shots"]) < 3:
        S["pending"], S["wait"] = blocks(), 6
        print(f"form_probe: reading {NAMES[len(S['shots'])]}")
    S["down"] = pressed
    if S["pending"] is None:
        return
    S["wait"] -= 1
    if S["wait"] > 0:
        return
    first, second = S["pending"], blocks()
    link = first["player"][0]
    m = struct.unpack(">12f", memory.read_bytes(link + 0x1F8, 48))
    S.setdefault("where", []).append(f"{NAMES[len(S['shots'])]}: Link ({m[3]:.2f} {m[7]:.2f} {m[11]:.2f}), "
                                     + ", ".join(f"{k} {sum(1 for x, y in zip(words(first[k][1]), words(second[k][1])) if x != y)} words moved in 6 frames"
                                                 for k in first))
    steady = {}
    for key in first:
        a, b = words(first[key][1]), words(second[key][1])
        steady[key] = (first[key][0], [x if x == y else None for x, y in zip(a, b)])
    S["shots"].append(steady)
    S["pending"] = None
    print(f"form_probe: {NAMES[len(S['shots']) - 1]} read")
    if len(S["shots"]) < 3:
        return
    lines = list(S["where"])
    for key in ("cc", "ctrl", "player"):
        lines.append(f"{key}: " + ", ".join(
            f"{NAMES[i]} vs {NAMES[j]} {sum(1 for a, b in zip(S['shots'][i][key][1], S['shots'][j][key][1]) if a != b)} differ"
            for i, j in ((0, 1), (1, 2), (0, 2))))
        base = S["shots"][0][key][0]
        lines.append(f"{key} 0x{base:08X}")
        rows = zip(*(shot[key][1] for shot in S["shots"]))
        for index, values in enumerate(rows):
            if None in values or len(set(values)) < 2:
                continue
            floats = [struct.unpack(">f", struct.pack(">I", v))[0] for v in values]
            mark = "ALL3" if len(set(values)) == 3 else "    "
            lines.append(f"  {mark} +0x{index * 4:04X}  " + "  ".join(
                f"{n} {v:08X} ({f:.4g})" for n, v, f in zip(NAMES, values, floats)))
    (paths.ensure("botw") / "form_probe.txt").write_text("\n".join(lines) + "\n")
    print("form_probe: written form_probe.txt")
