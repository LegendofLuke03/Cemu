"""Read-only probe: every Havok rigid body reachable from Link's actor (pointers up to 6 deep, spread over frames),
with its ksys name, shape, motion type, position and the path to it. Finds his normal, ragdoll and paraglider bodies.
Writes <scripting data folder>/botw/link_bodies.txt and prints a summary. Re-run (restart) in another state to
compare (e.g. while paragliding)."""
import struct

from cemu import event, memory
from ww import paths

PLAYER_INFO = 0x10463F38
ENTITY_IN_WRAPPER = 0x21C           # ksys RigidBody +0x4 -> wrapper; its hkpRigidBody at +0x21C (the surf board)
PER_FRAME, MAX_OBJECTS, DEPTH = 250, 150000, 6
STATE = dict(queue=None, seen=set(), found={}, done=False, link=0)


def valid(address, size=4):
    return 0x10000000 <= address < 0xC0000000 and not address & 3 and memory.is_valid_address(address, size)


def is_body(address):
    if not valid(address, 0x130):
        return False
    shape, _key, motion, parent = struct.unpack(">4I", memory.read_bytes(address + 0x10, 16))
    return motion == address + 0xF0 and parent == 0 and valid(shape, 0x40)


def strings_in(address, size=0x140):
    """Text reachable from an object: char* or SafeString (-> char*) fields in its first `size` bytes."""
    found = []
    if not valid(address, size):
        return found
    data = memory.read_bytes(address, size)
    for offset in range(0, size, 4):
        p = struct.unpack_from(">I", data, offset)[0]
        for text_at in (p, memory.read_u32(p) if valid(p) else 0, memory.read_u32(p + 4) if valid(p + 4) else 0):
            if valid(text_at, 0x20):
                raw = memory.read_bytes(text_at, 0x20).split(b"\0", 1)[0]
                if 3 <= len(raw) < 31 and all(32 < c < 127 for c in raw):
                    found.append(f"+{offset:X}:{raw.decode()}")
                    break
    return found[:6]


def hk_name(entity):
    """hkpWorldObject m_name (hkStringPtr at +0x78, low bit = owned)."""
    p = (memory.read_u32(entity + 0x78) & ~1) if valid(entity + 0x78) else 0
    if not valid(p, 0x20):
        return "-"
    raw = memory.read_bytes(p, 0x20).split(b"\0", 1)[0]
    return raw.decode("ascii", "replace") if raw else "-"


def name_of(entity):
    user = memory.read_u32(entity + 0xC) if valid(entity + 0xC) else 0
    string = memory.read_u32(user + 0x64) if valid(user + 0x64) else 0
    text = memory.read_u32(string) if valid(string) else 0
    if not valid(text, 0x20):
        return "?"
    raw = memory.read_bytes(text, 0x20).split(b"\0", 1)[0]
    return raw.decode("ascii", "replace") if raw else "?"


def describe(entity, path, link_pos):
    shape = memory.read_u32(entity + 0x10)
    kind = memory.read_u8(shape + 8) if valid(shape, 0x40) else -1
    radius = struct.unpack(">f", memory.read_bytes(shape + 0x10, 4))[0] if kind >= 0 else 0.0
    motion_type = memory.read_u8(entity + 0xE8) if valid(entity + 0xE8) else -1
    t = struct.unpack(">3f", memory.read_bytes(entity + 0x120, 12))
    world = memory.read_u32(entity + 0x8)
    d = sum((a - b) ** 2 for a, b in zip(t, link_pos)) ** 0.5 if link_pos else -1
    user = memory.read_u32(entity + 0xC)
    extra = " ".join(strings_in(user)) if name_of(entity) == "?" else ""
    return (f"{hk_name(entity):<26} {name_of(entity):<16} entity 0x{entity:08X} user 0x{user:08X} shape {kind:>2} r {radius:6.3f} "
            f"motion {motion_type:>2} world {'yes' if world else 'no '} at ({t[0]:9.2f} {t[1]:8.2f} {t[2]:9.2f}) "
            f"{d:7.2f} m from Link  uservt 0x{memory.read_u32(user) if valid(user) else 0:08X} {extra} path {'/'.join(o if isinstance(o, str) else f'{o:X}' for o in path)}")


@event.on_frameadvance
def walk():
    if STATE["done"]:
        return
    if STATE["queue"] is None:
        info = memory.read_u32(PLAYER_INFO) if valid(PLAYER_INFO) else 0
        link = memory.read_u32(info + 0x30) if valid(info + 0x30) else 0
        if not valid(link, 0x2000):
            return
        STATE["link"] = link
        STATE["queue"] = [(link, (), 0x2000)]
        STATE["seen"].add(link)
    link = STATE["link"]
    link_pos = struct.unpack(">12f", memory.read_bytes(link + 0x1F8, 48))[3::4] if valid(link + 0x1F8, 48) else None
    queue, seen, found = STATE["queue"], STATE["seen"], STATE["found"]
    for _ in range(PER_FRAME):
        if not queue or len(seen) > MAX_OBJECTS:
            break
        at, path, size = queue.pop(0)
        if not valid(at, size):
            continue
        data = memory.read_bytes(at, size)
        for offset in range(0, size, 4):
            target = struct.unpack_from(">I", data, offset)[0]
            if target in seen or not valid(target, 0x40) or target < 0x20000000:
                continue
            seen.add(target)
            here = path + (offset,)
            for entity, extra in ((target, ()), (target + ENTITY_IN_WRAPPER, ("+21C",))):
                if entity not in found and is_body(entity):
                    found[entity] = here + extra
            if len(here) < DEPTH:
                queue.append((target, here, 0x200))
    if queue and len(seen) <= MAX_OBJECTS:
        return
    STATE["done"] = True
    lines = [describe(entity, path, link_pos) for entity, path in found.items()]
    lines.sort()
    (paths.ensure("botw") / "link_bodies.txt").write_text(
        f"Link 0x{link:08X} at {link_pos}; {len(seen)} objects walked, {len(found)} bodies\n" + "\n".join(lines))
    print(f"link_bodies_probe: {len(found)} bodies from {len(seen)} objects written")
