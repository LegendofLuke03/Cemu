"""Read-only probe: why the ledge guard is on, when it arms its plane, and whether the controller step keeps it.

Guard (FUN_02D60824, sets controller +0xB0 bit 0x400). On when ZL is held (input action 13: mask = [[0x10528E8C] +
13 * 4], held buttons = [[player +0x1298] +0x110]) and none of these: player +0x8E0 bit 0x80000, RuneMgr +0x4C bit
0x20 (vtable +0x654), player +0x840 bit 0x2000, player +0x83C bit 0x2 (vtable +0x594). Also on, without ZL, when any
of these holds: vtable +0x654; player +0x840 bit 0x100 with +0x901 == 0; player +0x19B0 == 3 or 4 (vtable +0x704);
a bow animation in slot 1 / 0 (BowCharge, BowReload, BowShoot and the Squat / Wall forms, FUN_02D8A680); the rune
check FUN_02D33B84 with FUN_02D35A20; or the held item state (+0x91C) is Item_Magnetglove.

Arm (FUN_0335A008): controller +0xB0 bits 0x1 and 0x400, floor code under Link not 12, ground check
[controller +0x74] +0x1B8 bit 0x2 or 0x800.

Step, two halves. In Link's calc FUN_0344CECC first clears cc +0xE4 bit 0x8, then returns early and sets it again
when the physics world is paused ([0x1047C3D8] +0x40), the body [cc +4] is out of the world (+0x50 bit 0x8 clear), cc
+0xE8 bit 0x4, cc +0xE4 bit 0x2, cc +0xE4 bit 0x1 without bit 0x20 or +0xE8 bit 0x80, or body +0x50 bit 0x20000.
Otherwise it uses the plane (sets the velocity) and sets cc +0xFC = 1. At the top of the next frame's calc
(FUN_037A6EC4, before the paused-actor check) FUN_0344DF94 integrates when cc +0xFC != 0 and +0xE4 bit 0x8 is clear,
then clears +0xFC and the plane.

Logs to <scripting data folder>/botw/ledge_guard.txt one line per frame whose state differs from the last (frame,
animations, ZL, each guard cause, guard, edge flags, floor code, armed, step words, body flags, physics pause,
riding, position)."""
import struct

from cemu import event, memory
from ww import paths

PLAYER_INFO, INPUT_TABLE, PHYSICS = 0x10463F38, 0x10528E8C, 0x1047C3D8
BOW = {"BowCharge", "BowReload", "BowShoot", "SquatBowCharge", "SquatBowReload", "SquatBowShoot", "WallBowChargeL",
       "WallBowChargeR", "WallBowReloadL", "WallBowReloadR", "WallBowShootL", "WallBowShootR"}
S = dict(frame=0, last=None, lines=[])


def valid(address, size=4):
    return address and not address & 3 and memory.is_valid_address(address, size)


def u32(address):
    return memory.read_u32(address) if valid(address) else 0


def text(address, limit=48):
    if not address or not memory.is_valid_address(address, limit):
        return "?"
    return memory.read_bytes(address, limit).split(b"\0", 1)[0].decode("ascii", "replace")


def anims(link):
    player, names = u32(link + 0x394), []
    if not valid(player + 0x94, 8):
        return names
    table = u32(player + 0x98)
    for slot in range(min(memory.read_u32(player + 0x94), 3)):
        entry = table + slot * 0x34
        if not valid(entry + 0x18, 8):
            break
        rows = u32(entry + 0x1C)
        for layer in range(min(memory.read_u32(entry + 0x18), 2)):
            row = rows + layer * 0x68
            if valid(row, 0x10) and memory.read_u32(row + 0xC):
                name = text(u32(u32(row) + 4))
                if name and name != "?" and name not in names:
                    names.append(name)
    return names


def read():
    link = u32(u32(PLAYER_INFO) + 0x30)
    ctrl = u32(link + 0x1328) if link else 0
    cc = u32(ctrl + 8) if ctrl else 0
    plane, ground, body = u32(cc + 0x1C), u32(ctrl + 0x74), u32(cc + 4)
    if not (valid(link + 0x19B0) and valid(cc + 0xFC, 4) and valid(plane + 0x28) and valid(ground + 0x1B8)):
        return None
    m = struct.unpack(">12f", memory.read_bytes(link + 0x1F8, 48))
    names = anims(link)
    mask = u32(u32(INPUT_TABLE) + 13 * 4)
    held = u32(u32(link + 0x1298) + 0x110)
    f8e0, f840, f83c = u32(link + 0x8E0), u32(link + 0x840), u32(link + 0x83C)
    causes = []
    if f8e0 & 0x80000:
        causes.append("8E0.19")
    if f840 & 0x2000:
        causes.append("840.13")
    if f83c & 0x2:
        causes.append("83C.1")
    if f840 & 0x100 and not memory.read_u8(link + 0x901):
        causes.append("840.8")
    if memory.read_u32(link + 0x19B0) in (3, 4):
        causes.append(f"19B0={memory.read_u32(link + 0x19B0)}")
    if BOW & set(names):
        causes.append("bow")
    item = text(u32(link + 0x91C), 24)
    if item == "Item_Magnetglove":
        causes.append("magnesis")
    material = u32(cc + 0x20)
    floor = (u32(material + 0x10) >> 10) & 0x1F if material else -1
    physics = u32(PHYSICS)
    return dict(
        anim=" ".join(names) or "(none)", zl=int(bool(mask & held)), causes=",".join(causes) or "-",
        guard=int(bool(u32(ctrl + 0xB0) & 0x400)), enabled=int(bool(u32(ctrl + 0xB0) & 1)),
        edge=u32(ground + 0x1B8) & 0x802, floor=floor, armed=memory.read_u8(plane + 0x28),
        e4=memory.read_u16(cc + 0xE4), e8=u32(cc + 0xE8), fc=memory.read_u8(cc + 0xFC),
        body=(u32(body + 0x50) & 0x20008) if valid(body + 0x50) else -1,
        paused=memory.read_u8(physics + 0x40) if valid(physics + 0x40) else -1,
        riding=int(valid(link + 0x1F8C, 2) and bool(memory.read_u16(link + 0x1F8C) & 1)),
        item=item, position=(m[3], m[7], m[11]))


def save():
    head = ("frame   zl guard en edge flr armed  e4   e8       fc body  pause ride  causes / item / animations"
            "  / Link")
    (paths.ensure("botw") / "ledge_guard.txt").write_text("\n".join([head] + S["lines"][-20000:]) + "\n",
                                                          encoding="utf-8")


print("ledge_guard_probe: logging the ledge guard, its causes and the controller step to botw/ledge_guard.txt")


@event.on_frameadvance
def step():
    S["frame"] += 1
    now = read()
    if now is None:
        return
    key = tuple(v for k, v in now.items() if k != "position")
    if key != S["last"]:
        S["last"] = key
        x, y, z = now["position"]
        S["lines"].append(
            f"{S['frame']:6d}  {now['zl']}  {now['guard']}    {now['enabled']}  {now['edge']:04X} {now['floor']:3d}"
            f" {now['armed']}     {now['e4']:04X} {now['e8']:08X} {now['fc']}  {now['body']:05X} {now['paused']:2d}"
            f"    {now['riding']}     {now['causes']} / {now['item']} / {now['anim']}  / ({x:.2f}, {y:.2f}, {z:.2f})")
    if S["frame"] % 30 == 0:
        save()
