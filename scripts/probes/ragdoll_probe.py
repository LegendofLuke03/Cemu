"""Read-only probe for Link's ragdoll. Every frame it reads the 15 Ragdoll_ bodies (player +0x330 -> +0x4 -> +0x118,
pointers at +0x30 - +0x68) and the objects around them: the +0x330 object, its +0x4 object (the ragdoll), the body
list and the physics controller's +0x14 object. It keeps the last 300 frames.

Each time a bone enters or leaves the physics world (the ragdoll starts or ends) it writes, 150 frames later,
<scripting data folder>/botw/ragdoll_<n>.txt: per frame, every bone (in world, motion type, position, speed, gap to
the nearest bone, distance from Link) and every word of those objects that changed from the frame before.
D-pad Down writes the current state the same way. The first file (ragdoll_0.txt) is written at start."""
import math  # ctrl14 = the physics controller's +0x14: one 0x2B0 wrapper a bone (+0x54 request flags,
#                                       +0x5C the hkpRigidBody, +0x260 queued linear, +0x270 queued angular velocity)
import struct
from array import array
from itertools import compress
from operator import ne

from cemu import controller as pad_buttons, event, memory
from ww import paths
from ww.menu import read_pad
from botw.linkphysics import entity_name

PLAYER_INFO = 0x10463F38
DOWN = pad_buttons.BUTTONS["Down"]
KEEP, AFTER = 300, 150
REQUEST_WORDS = frozenset((0x50, 0x54, 0x260, 0x264, 0x268, 0x270, 0x274, 0x278))
SIZES = dict(holder=0x100, ragdoll=0x400, list=0x100, ctrl14=15 * 0x2B0, player=0x800)
S = dict(frame=0, ring=[], pending=[], count=0, down=False, last_world=None, link=None)


def valid(address, size=4):
    return 0x10000000 <= address < 0xC0000000 and not address & 3 and memory.is_valid_address(address, size)


def u32(address):
    return memory.read_u32(address) if valid(address) else 0


def read(address, size):
    return memory.read_bytes(address, size) if address and valid(address, size) else b""


def sample(link):
    holder = u32(link + 0x330)
    ragdoll = u32(holder + 0x4) if holder else 0
    body_list = u32(ragdoll + 0x118) if ragdoll else 0
    ctrl = u32(link + 0x1328)
    ctrl14 = u32(ctrl + 0x14) if ctrl else 0
    m = struct.unpack(">12f", memory.read_bytes(link + 0x1F8, 48))
    bones = []
    raw = read(body_list + 0x30, 0x3C)
    for entity in (struct.unpack(">15I", raw) if raw else ()):
        data = read(entity, 0x1C0)
        if len(data) < 0x1C0:
            bones.append((entity, "?", False, -1, (math.nan,) * 3, math.nan))
            continue
        position = struct.unpack_from(">3f", data, 0x120)
        velocity = struct.unpack_from(">3f", data, 0x1B0)
        bones.append((entity, entity_name(entity) or "-", data[8:12] != b"\0\0\0\0", data[0xE8], position,
                      math.sqrt(sum(v * v for v in velocity))))
    blocks = dict(holder=(holder, read(holder, SIZES["holder"])), ragdoll=(ragdoll, read(ragdoll, SIZES["ragdoll"])),
                  list=(body_list, read(body_list, SIZES["list"])), ctrl14=(ctrl14, read(ctrl14, SIZES["ctrl14"])),
                  player=(link, read(link, SIZES["player"])))
    return dict(frame=S["frame"], link=(m[3], m[7], m[11]), bones=bones, blocks=blocks)


def bone_lines(entry):
    lines = []
    positions = [b[4] for b in entry["bones"]]
    for i, (entity, name, inside, motion, position, speed) in enumerate(entry["bones"]):
        others = [math.dist(position, p) for j, p in enumerate(positions) if j != i and all(map(math.isfinite, p))]
        gap = min(others) if others and all(map(math.isfinite, position)) else math.nan
        lines.append(f"    {name:<18} 0x{entity:08X} {'WORLD' if inside else 'out  '} motion {motion:>2} "
                     f"pos ({position[0]:9.3f} {position[1]:8.3f} {position[2]:9.3f}) speed {speed:8.2f} "
                     f"nearest bone {gap:7.3f} m  from Link {math.dist(position, entry['link']):8.3f} m")
    return lines


def diff_lines(before, after):
    lines = []
    for key, (address, data) in after["blocks"].items():
        old_address, old = before["blocks"][key]
        if address != old_address:
            lines.append(f"    {key}: object 0x{old_address:08X} -> 0x{address:08X}")
            continue
        if len(old) != len(data):
            continue
        if data == old:
            continue
        changed = list(compress(range(0, len(data), 4), map(ne, array("I", data), array("I", old))))
        if key == "player" and len(changed) > 40:          # the player moves every frame: only short lists
            lines.append(f"    player: {len(changed)} words changed")
            continue
        limit = 48
        if key == "ctrl14":                                  # each bone's request flags and queued velocities
            changed = [i for i in changed if i % 0x2B0 in REQUEST_WORDS]
            limit = 120
        for i in changed[:limit]:
            a, b = struct.unpack_from(">I", old, i)[0], struct.unpack_from(">I", data, i)[0]
            fa, fb = struct.unpack_from(">f", old, i)[0], struct.unpack_from(">f", data, i)[0]
            floats = f"  ({fa:.4g} -> {fb:.4g})" if all(math.isfinite(v) and 1e-6 < abs(v) < 1e7 for v in (fa, fb)) \
                else ""
            lines.append(f"    {key}+0x{i:X}: 0x{a:08X} -> 0x{b:08X}{floats}")
        if len(changed) > limit:
            lines.append(f"    {key}: {len(changed) - limit} more words changed")
    return lines


def write(reason, entries):
    n = S["count"]
    S["count"] += 1
    first = entries[0]
    lines = [f"ragdoll probe {n}: {reason}, frames {first['frame']} - {entries[-1]['frame']}"]
    for key, (address, _data) in first["blocks"].items():
        lines.append(f"  {key} 0x{address:08X}")
    lines.append("")
    lines.append(f"frame {first['frame']} Link ({first['link'][0]:.3f} {first['link'][1]:.3f} {first['link'][2]:.3f})")
    lines += bone_lines(first)
    previous = first
    for entry in entries[1:]:
        changes = diff_lines(previous, entry)
        moved = any(a[2] != b[2] for a, b in zip(previous["bones"], entry["bones"]))
        lines.append(f"frame {entry['frame']} Link ({entry['link'][0]:.3f} {entry['link'][1]:.3f} "
                     f"{entry['link'][2]:.3f})" + ("   <-- bones entered / left the world" if moved else ""))
        lines += bone_lines(entry) if moved or entry is entries[-1] or entry["frame"] % 5 == 0 else []
        lines += changes
        previous = entry
    (paths.ensure("botw") / f"ragdoll_{n}.txt").write_text("\n".join(lines) + "\n")
    print(f"ragdoll_probe: ragdoll_{n}.txt written ({reason})")


print("ragdoll_probe: watching Link's ragdoll; D-pad Down writes the current state")


@event.on_frameadvance
def step():
    S["frame"] += 1
    info = u32(PLAYER_INFO)
    link = u32(info + 0x30) if info else 0
    if not link or not valid(link + 0x1F8, 48):
        return
    entry = sample(link)
    ring = S["ring"]
    ring.append(entry)
    del ring[:-KEEP]
    world = tuple(b[2] for b in entry["bones"])
    if S["link"] is None:
        S["link"] = link
        write("start", [entry])
    elif S["last_world"] is not None and world != S["last_world"]:
        inside = sum(world)
        print(f"ragdoll_probe: frame {S['frame']} {inside} of {len(world)} bones in the world")
        S["pending"].append((S["frame"] + AFTER, f"bones in world {sum(S['last_world'])} -> {inside} at frame "
                                                 f"{S['frame']}"))
    S["last_world"] = world
    for due, reason in list(S["pending"]):
        if S["frame"] >= due:
            S["pending"].remove((due, reason))
            write(reason, ring[:])
    pressed = bool(read_pad()["buttons"] & DOWN)
    if pressed and not S["down"]:
        write("D-pad Down", ring[-60:])
    S["down"] = pressed
