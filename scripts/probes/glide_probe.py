"""Read-only probe for paragliding physics. Every frame it watches Link's own Havok bodies (botw.linkphysics, searched
again every 3 s) and prints when one enters or leaves the physics world or a new one appears. D-pad Down starts a
snapshot: every rigid body reachable from Link (pointers up to 6 deep, about 5 s spread over frames), written to
<scripting data folder>/botw/glide_bodies_<n>.txt. Take one on foot and one while gliding (keep gliding until
"snapshot n written" prints)."""
import struct

from cemu import controller as pad_buttons, event, memory
from ww import paths
from ww.menu import read_pad
from botw.linkphysics import LinkPhysics, entity_name, is_entity, owner

PLAYER_INFO = 0x10463F38
DOWN = pad_buttons.BUTTONS["Down"]
PER_FRAME, MAX_OBJECTS, DEPTH = 250, 40000, 6
STATE = dict(frame=0, physics=LinkPhysics(every=90), world={}, names=set(), down=False, snap=None,
             count=0)


def valid(address, size=4):
    return 0x10000000 <= address < 0xC0000000 and not address & 3 and memory.is_valid_address(address, size)


def snapshot_step():
    snap = STATE["snap"]
    queue, seen, found = snap["queue"], snap["seen"], snap["found"]
    for _ in range(PER_FRAME):
        if not queue or len(seen) > MAX_OBJECTS:
            break
        at, path, size = queue.pop(0)
        if not valid(at, size):
            continue
        data = memory.read_bytes(at, size)
        for offset in range(0, size, 4):
            target = struct.unpack_from(">I", data, offset)[0]
            if target in seen or target < 0x20000000 or not valid(target, 0x40):
                continue
            seen.add(target)
            here = path + (offset,)
            for entity in (target, target + 0x21C):
                if entity not in found and is_entity(entity):
                    found[entity] = here
            if len(here) < DEPTH:
                queue.append((target, here, 0x200))
    if queue and len(seen) <= MAX_OBJECTS:
        return
    link = snap["link"]
    m = struct.unpack(">12f", memory.read_bytes(link + 0x1F8, 48)) if valid(link + 0x1F8, 48) else (0.0,) * 12
    pos = m[3::4]
    link_owner = snap["owner"]
    lines = [f"snapshot {snap['n']} at frame {snap['frame']}, Link ({pos[0]:.2f} {pos[1]:.2f} {pos[2]:.2f}), "
             f"{len(seen)} objects, {len(found)} bodies"]
    for entity, path in sorted(found.items(), key=lambda item: entity_name(item[0])):
        t = struct.unpack(">3f", memory.read_bytes(entity + 0x120, 12))
        d = sum((a - b) ** 2 for a, b in zip(t, pos)) ** 0.5
        mine = "LINK" if link_owner and owner(entity) == link_owner else "    "
        shape = memory.read_u32(entity + 0x10)
        kind = memory.read_u8(shape + 8) if valid(shape, 0x40) else -1
        lines.append(f"{mine} {entity_name(entity) or '-':<32} 0x{entity:08X} world "
                     f"{'yes' if memory.read_u32(entity + 8) else 'no '} shape {kind:>2} {d:9.2f} m  "
                     f"path {'/'.join(f'{o:X}' for o in path)}")
    (paths.ensure("botw") / f"glide_bodies_{snap['n']}.txt").write_text("\n".join(lines))
    print(f"glide_probe: snapshot {snap['n']} written ({len(found)} bodies)")
    STATE["snap"] = None


@event.on_frameadvance
def watch():
    STATE["frame"] += 1
    frame = STATE["frame"]
    physics = STATE["physics"]
    physics.search(frame)
    for entity, (group, name) in list(physics.bodies.items()):
        if not is_entity(entity):
            continue
        inside = memory.read_u32(entity + 8) != 0
        key = (group, name, entity)
        if key not in STATE["names"]:
            STATE["names"].add(key)
            if frame > 300:
                print(f"glide_probe: {frame} new {group} body {name} 0x{entity:08X}")
        if STATE["world"].get(entity) is not None and STATE["world"][entity] != inside:
            print(f"glide_probe: {frame} {name} {'enters' if inside else 'leaves'} the physics world")
        STATE["world"][entity] = inside
    down = bool(read_pad()["buttons"] & DOWN)
    if down and not STATE["down"] and STATE["snap"] is None:
        info = memory.read_u32(PLAYER_INFO)
        link = memory.read_u32(info + 0x30) if valid(info + 0x30) else 0
        if valid(link, 0x2000):
            STATE["count"] += 1
            body = next((e for e, (_g, n) in physics.bodies.items() if n == "Body"), 0)
            STATE["snap"] = dict(n=STATE["count"], frame=frame, link=link, queue=[(link, (), 0x2000)],
                                 seen={link}, found={}, owner=owner(body) if body else 0)
            print(f"glide_probe: snapshot {STATE['count']} started at frame {frame}")
    STATE["down"] = down
    if STATE["snap"] is not None:
        snapshot_step()
