"""Read-only one-shot probe: where BotW (USA v208) keeps the Havok bodies of the loaded world, for drawing collision
live from memory instead of decoded files.

1. Finds a body of Link's that is in the physics world (hkpRigidBody vtable 0x10409FA8 near his physics controller,
   entity +0x8 = its hkpWorld).
2. Looks through the hkpWorld for hkArrays (pointer, size, capacity) of simulation islands, and through each island
   for hkArrays of rigid bodies; also for single island pointers (the fixed island).
3. Counts the bodies it found by shape (vtable, hkcdShapeType byte at shape +0x8) and how far they are from Link.
Writes <scripting data folder>/botw/world_bodies.txt.
"""
import struct
import time

from cemu import event, memory
from ww import paths

PLAYER_INFO, CONTROLLER = 0x10463F38, 0x1328
RIGID_VTABLE = 0x10409FA8
PHYS_SYSTEM = 0x1047C3D8
VTABLE_BYTES = struct.pack(">I", RIGID_VTABLE)
STATE = dict(step=None, done=False)


def word(address):
    return memory.read_u32(address) if address and memory.is_valid_address(address, 4) else 0


def valid(address, size=4):
    return bool(address) and address % 4 == 0 and memory.is_valid_address(address, size)


def is_body(address):
    return valid(address, 0x130) and word(address) == RIGID_VTABLE


def arrays_of(base, size, test, limit=20000):
    """[(offset, data pointer, count)] for hkArray-looking fields of an object whose first element passes test."""
    found = []
    if not valid(base, size):
        return found
    data = memory.read_bytes(base, size)
    for offset in range(0, size - 12, 4):
        pointer, count, capacity = struct.unpack_from(">IiI", data, offset)
        if not (0 < count <= limit and valid(pointer, 4 * count)):
            continue
        if (capacity & 0x3FFFFFFF) < count:
            continue
        first = word(pointer)
        if test(first):
            found.append((offset, pointer, count))
    return found


def world_bodies(world, log):
    """{body: island label} of one hkpWorld: fixed island +0x20, active +0x28, inactive +0x34 (entities at +0x4C)."""
    world_bytes = memory.read_bytes(world, 0x400)
    bodies = {}
    islands = [("fixed", word(world + 0x20))]
    for offset, name in ((0x28, "active"), (0x34, "inactive")):
        pointer, count = word(world + offset), word(world + offset + 4)
        if 0 < count < 100000 and valid(pointer, 4 * count):
            islands += [(f"{name}[{i}]", word(pointer + 4 * i)) for i in range(count)]
    log(f"world 0x{world:08X}: {len(islands)} islands")
    for label, island in islands:
        pointer, count = word(island + 0x4C), word(island + 0x50)
        if not (0 < count < 200000 and valid(pointer, 4 * count)):
            continue
        for i in range(count):
            body = word(pointer + 4 * i)
            if is_body(body):
                bodies.setdefault(body, label)
        yield
    log(f"world 0x{world:08X}: {len(bodies)} bodies")
    return bodies


def run():
    out = []

    def log(text):
        out.append(text)
        print(text)
    link = word(word(PLAYER_INFO) + 0x30)
    controller = word(link + CONTROLLER) if link else 0
    if not controller:
        log("Link is not loaded")
        return out
    matrix = struct.unpack(">12f", memory.read_bytes(link + 0x1F8, 48))
    position = (matrix[3], matrix[7], matrix[11])
    log(f"Link 0x{link:08X} at ({position[0]:.1f}, {position[1]:.1f}, {position[2]:.1f}), controller 0x{controller:08X}")
    yield
    # 1. the physics system's worlds (Ghidra: FUN_037ff0c8 builds two, holders in the system's array at +0x14/+0x1C)
    system = word(PHYS_SYSTEM)
    count, holders = word(system + 0x14), word(system + 0x1C)
    log(f"physics system 0x{system:08X}: {count} worlds")
    worlds = [word(word(holders + 4 * i)) for i in range(min(count, 4))]
    log("worlds: " + ", ".join(f"0x{w:08X} (vtable 0x{word(w):08X})" for w in worlds))
    yield
    all_bodies = {}
    for index, world in enumerate(worlds):
        if valid(world, 0x400):
            for body, label in (yield from world_bodies(world, log)).items():
                all_bodies[body] = f"w{index} {label}"
    bodies = all_bodies
    yield
    # 3. shapes and distances
    kinds, near = {}, []
    for body, label in bodies.items():
        shape = word(body + 0x10)
        vtable, kind = (word(shape), memory.read_u8(shape + 0x8)) if valid(shape, 0x10) else (0, -1)
        x, y, z = struct.unpack(">3f", memory.read_bytes(body + 0x120, 12))
        distance = ((x - position[0]) ** 2 + (z - position[2]) ** 2) ** 0.5
        entry = kinds.setdefault((vtable, kind), [0, 1e9, label])
        entry[0] += 1
        entry[1] = min(entry[1], distance)
        near.append((distance, body, shape, vtable, kind, (x, y, z)))
    for (vtable, kind), (count, closest, label) in sorted(kinds.items(), key=lambda item: -item[1][0]):
        log(f"shape vtable 0x{vtable:08X} type {kind:3d}: {count} bodies, closest {closest:.0f} m (island {label})")
    yield
    for body, label in bodies.items():
        shape = word(body + 0x10)
        if not valid(shape, 0x30) or memory.read_u8(shape + 0x8) != 16:
            continue
        pointer, count = word(shape + 0x20), word(shape + 0x24)
        children = {}
        for i in range(min(count, 20000)):
            child = word(pointer + 0x40 * i + 0x30)
            kind = memory.read_u8(child + 0x8) if valid(child, 0x10) else -1
            entry = children.setdefault((kind, word(child)), [0, None])
            entry[0] += 1
            entry[1] = entry[1] or child
        name_ptr = word(body + 0x78) & ~1
        name = memory.read_bytes(name_ptr, 32).split(b"\0", 1)[0].decode("ascii", "replace") if valid(name_ptr, 32) else ""
        log(f"static compound body 0x{body:08X} ({label}) shape 0x{shape:08X}: {count} instances {name} - "
            + ", ".join(f"type {k} vt 0x{v:08X} x{n} (e.g. 0x{c:08X})" for (k, v), (n, c) in sorted(children.items())))
    yield
    near.sort()
    for distance, body, shape, vtable, kind, (x, y, z) in near[:40]:
        name_ptr = word(body + 0x78) & ~1
        name = ""
        if valid(name_ptr, 32):
            name = memory.read_bytes(name_ptr, 32).split(b"\0", 1)[0].decode("ascii", "replace")
        log(f"  {distance:7.1f} m body 0x{body:08X} shape 0x{shape:08X} vt 0x{vtable:08X} type {kind} "
            f"at ({x:.1f}, {y:.1f}, {z:.1f}) {name}")
    return out


@event.on_frameadvance
def frame():
    if STATE["done"]:
        return
    if STATE["step"] is None:
        STATE["lines"] = []
        STATE["step"] = run()
    started = time.perf_counter()
    try:
        while time.perf_counter() - started < 0.03:
            next(STATE["step"])
    except StopIteration as stop:
        STATE["done"] = True
        lines = stop.value or []
        path = paths.ensure("botw") / "world_bodies.txt"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"wrote {path}")
