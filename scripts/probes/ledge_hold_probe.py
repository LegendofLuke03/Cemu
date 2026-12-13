"""Probe: which player states keep the ledge guard's plane armed (the Horse Slide's "held" ledge state)?

The ledge guard arms a plane in Link's character controller (cc = [player +0x1328] +8; [cc +0x1C] +0x28 armed,
+0x2C point, +0x38 normal) and only a controller step that runs clears it (FUN_0344DF94). Riding skips the step, so a
plane armed as Link gets on is kept for the whole ride. This probe finds every other state that does the same.

It writes guest memory, harmlessly: every frame it arms a plane of its own 1000 m below Link, facing up (Link is
1000 m on its safe side, so a step that uses it pushes nothing) and, the next frame, records under Link's current
state whether the game cleared it (the step ran) or kept it (held). A plane the game armed itself (a real ledge) is
left alone. Untick the script to stop; its last plane is used up harmlessly by the next step.

Action: the names of the animations Link is playing (the shield surf start FUN_02CCC830 reads them this way, through
FUN_0370E458): A = [player +0x394]; A +0x94 slot count, [A +0x98] slots of 0x34 bytes; each slot +0x18 layer count,
[+0x1C] layers of 0x68 bytes; a layer with +0xC != 0 is playing, its name is the C string at [[layer] +4]. Item: player
+0x91C (sead SafeString: None / Sword / Bow / Bomb / ShiekahStone, what Link holds; FUN_02D60824 checks it).
Writes <scripting data folder>/botw/ledge_hold.txt: per action (animation names, slot.layer=name), frames held /
cleared, riding, the items and controller words (cc +0xE4, +0xE8, +0xFC) seen, and every switch between held and
cleared with the frame and Link's position."""
import struct

from cemu import event, memory
from ww import paths

PLAYER_INFO = 0x10463F38
BELOW = 1000.0
S = dict(frame=0, ours=None, states={}, lines=[], last=None, held_run=0)


def valid(address, size=4):
    return address and not address & 3 and memory.is_valid_address(address, size)


def u32(address):
    return memory.read_u32(address) if valid(address) else 0


def text(address, limit=64):
    if not address or not memory.is_valid_address(address, 1):
        return "?"
    raw = memory.read_bytes(address, limit) if memory.is_valid_address(address, limit) else b""
    return raw.split(b"\0", 1)[0].decode("ascii", "replace") or "(empty)"


def anims(link):
    """'0.0=Run 1.1=ParaEquipOff': the animations Link is playing, by slot and layer ('?' if unreadable)."""
    player = u32(link + 0x394)
    if not valid(player + 0x94, 8):
        return "?"
    names = []
    slots, table = memory.read_u32(player + 0x94), u32(player + 0x98)
    for slot in range(min(slots, 8)):
        entry = table + slot * 0x34
        if not valid(entry + 0x18, 8):
            break
        layers, rows = memory.read_u32(entry + 0x18), u32(entry + 0x1C)
        for layer in range(min(layers, 8)):
            row = rows + layer * 0x68
            if valid(row, 0x10) and memory.read_u32(row + 0xC):
                name = text(u32(u32(row) + 4), 48)
                if name not in ("?", "(empty)"):
                    names.append(f"{slot}.{layer}={name}")
    return " ".join(names) or "(none)"


def save():
    rows = ["  held cleared riding  action (animations playing)          items / controller words (e4 e8 fc)"]
    for name, s in sorted(S["states"].items(), key=lambda kv: (-kv[1]["held"], kv[0])):
        words = ", ".join(sorted(s["items"])) + " | " + ", ".join(sorted(s["words"]))[:100]
        rows.append(f"{s['held']:6d} {s['cleared']:7d}  {'yes' if s['riding'] else 'no ':3s}   {name:36s}  {words}")
    rows += ["", "switches:"] + S["lines"][-400:]
    (paths.ensure("botw") / "ledge_hold.txt").write_text("\n".join(rows) + "\n", encoding="utf-8")


print("ledge_hold_probe: arming a harmless plane 1000 m below Link each frame; log goes to botw/ledge_hold.txt")


@event.on_frameadvance
def step():
    S["frame"] += 1
    link = u32(u32(PLAYER_INFO) + 0x30)
    ctrl = u32(link + 0x1328) if link else 0
    cc = u32(ctrl + 8) if ctrl else 0
    plane = u32(cc + 0x1C) if cc else 0
    if not (valid(plane + 0x28, 0x1C) and valid(link + 0x1F8, 48) and valid(cc + 0xE4, 0x1C)):
        return
    m = struct.unpack(">12f", memory.read_bytes(link + 0x1F8, 48))
    position = (m[3], m[7], m[11])
    item = text(u32(link + 0x91C))
    state = anims(link)
    riding = valid(link + 0x1F8C, 2) and bool(memory.read_u16(link + 0x1F8C) & 1)
    words = f"{memory.read_u16(cc + 0xE4):04X} {u32(cc + 0xE8):08X} {memory.read_u8(cc + 0xFC)}"
    armed = memory.read_u8(plane + 0x28)
    raw = memory.read_bytes(plane + 0x2C, 24)
    entry = S["states"].setdefault(state, dict(held=0, cleared=0, riding=False, words=set(), items=set()))
    entry["words"].add(words)
    entry["items"].add(item)
    entry["riding"] |= riding
    if S["ours"] is not None:
        if armed and raw == S["ours"]:
            entry["held"] += 1
            result = "held"
        elif not armed:
            entry["cleared"] += 1
            result = "cleared"
        else:
            result = "game plane"          # a real ledge armed its own plane over ours
        if (result, state if result == "held" else None) != S["last"]:   # every action change while held
            S["lines"].append(f"frame {S['frame']:6d}  {result:10s} {state:36s} item {item:12s} riding {int(riding)}  "
                              f"cc {words}  Link ({position[0]:.1f}, {position[1]:.1f}, {position[2]:.1f})")
            S["last"] = (result, state if result == "held" else None)
    if not armed or (S["ours"] is not None and raw == S["ours"]):
        ours = struct.pack(">6f", position[0], position[1] - BELOW, position[2], 0.0, 1.0, 0.0)
        memory.write_bytes(plane + 0x2C, ours)
        memory.write_bytes(plane + 0x28, b"\x01")
        S["ours"] = ours
    else:
        S["ours"] = None
    if S["frame"] % 30 == 0:
        save()
