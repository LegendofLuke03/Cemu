"""One-shot probe (USA v208): the materials of the terrain and water heightfields around Link, through the game's own
functions (guest calls), to check them before the world view uses them.

  ground material   0x038161F4(heightfield shape (vtable 0x1032214C), &(x, y, z)) -> r3 = material word
  water material    0x0381855C(water heightfield shape (vtable 0x10322224), &(x, y, z)) -> r3 = material word
  water height      0x03818B44(water shape, {spheres, count}, out): collideSpheres, as the ground's 0x038187B8
  tables            env = *(*(*0x1047BF14 + 0x2C0) + 0x4A4C): terrain texture -> (material, sub) at +0x638 (count
                    +0x634), water type -> (material, sub) at +0x30D8 (count +0x30D4), 8 bytes each

Writes <data folder>/botw/terrain_material.txt.
"""
import struct

from cemu import event, memory
from ww import paths
from botw import game, livecollision as lc
from botw.groundinfo import describe

GROUND_MATERIAL = (0x038161F4, 0x7C0802A6)
WATER_MATERIAL = (0x0381855C, None)
WATER_SPHERES = (0x03818B44, 0x9421FF98)
WATER_VTABLE = 0x10322224
STATE = dict(step=None, done=False)


def shapes(vtable):
    return [shape for _body, shape in lc.fixed_bodies(12) if lc.u32(shape) == vtable]


def table(env, count_at, pointer_at):
    count, pointer = lc.u32(env + count_at), lc.u32(env + pointer_at)
    if not (0 < count < 512 and lc.valid(pointer, 8 * count)):
        return []
    return [struct.unpack_from(">ii", memory.read_bytes(pointer + 8 * i, 8)) for i in range(count)]


def run(log):
    position = game.player_position()
    ground, water = shapes(lc.HEIGHTFIELD_VTABLE), shapes(WATER_VTABLE)
    log(f"Link at {position}; ground shapes {[hex(s) for s in ground]}; water shapes {[hex(s) for s in water]}")
    env = lc.u32(lc.u32(lc.u32(0x1047BF14) + 0x2C0) + 0x4A4C)
    log(f"env 0x{env:08X}")
    for name, count_at, pointer_at in (("terrain texture", 0x634, 0x638), ("water type", 0x30D4, 0x30D8)):
        rows = table(env, count_at, pointer_at)
        log(f"{name} table ({len(rows)}): " + ", ".join(f"{i}:{m}/{s}" for i, (m, s) in enumerate(rows)))
    yield
    if not ground:
        log("no ground heightfield")
        return
    slots = memory.scratch(16 * 32)
    x0, y0, z0 = position
    points = [(x0, y0, z0)] + [(x0 + 8.0 * i, y0, z0 + 8.0 * j) for i in (-2, -1, 1, 2) for j in (-2, 0, 2)]
    calls = []
    for k, point in enumerate(points[:31]):
        memory.write_bytes(slots + 16 * k, struct.pack(">3f", *point))
        calls.append((point, memory.call(GROUND_MATERIAL[0], (ground[0], slots + 16 * k),
                                         expected_opcode=GROUND_MATERIAL[1])))
    yield
    while not all(call.done for _p, call in calls):
        yield
    for point, call in calls:
        try:
            word = call.result()[0]
            names = describe(word)
            log(f"ground ({point[0]:.1f}, {point[2]:.1f}): 0x{word:08X} {names['material']} / {names['sub']} "
                f"floor {names['floor']} wall {names['wall']}")
        except RuntimeError as error:
            log(f"ground ({point[0]:.1f}, {point[2]:.1f}): call failed: {error}")
    if not water:
        log("no water heightfield")
        return
    # water heights on a 41 x 41 grid, 10 m apart, around Link (one batched call)
    n, spacing = 41, 10.0
    shape = water[0]
    offset_x, offset_z = lc.floats(shape + 0x88, 1)[0], lc.floats(shape + 0x90, 1)[0]
    header = memory.scratch(16)
    spheres = (memory.scratch(16 * n * n + 16) + 15) & ~15
    out = (memory.scratch(16 * n * n + 16) + 15) & ~15
    grid = [(x0 + spacing * (i - n // 2), z0 + spacing * (j - n // 2)) for j in range(n) for i in range(n)]
    values = []
    for x, z in grid:
        values += (x - offset_x, 0.0, z - offset_z, 0.0)
    memory.write_bytes(spheres, struct.pack(f">{len(values)}f", *values))
    memory.write_bytes(header, struct.pack(">II", spheres, len(grid)))
    call = memory.call(WATER_SPHERES[0], (shape, header, out), expected_opcode=WATER_SPHERES[1])
    yield
    while not call.done:
        yield
    try:
        call.result()
    except RuntimeError as error:
        log(f"water heights: call failed: {error}")
        return
    results = struct.unpack(f">{4 * len(grid)}f", memory.read_bytes(out, 16 * len(grid)))
    wet = []
    for k, (x, z) in enumerate(grid):
        nx, ny, nz, w = results[4 * k:4 * k + 4]
        if not (w == 0.0 and nx == 0.0 and ny == 1.0 and nz == 0.0):
            wet.append((x, -w, z, (nx, ny, nz)))
    log(f"water: {len(wet)} of {len(grid)} points within 200 m have water; heights "
        f"{min((p[1] for p in wet), default=0):.1f} .. {max((p[1] for p in wet), default=0):.1f}")
    picks = wet[::max(1, len(wet) // 30)][:31] or [(x0, y0, z0, None)]
    calls = []
    for k, (x, y, z, _normal) in enumerate(picks):
        memory.write_bytes(slots + 16 * k, struct.pack(">3f", x, y, z))
        calls.append(((x, y, z), memory.call(WATER_MATERIAL[0], (shape, slots + 16 * k))))
    yield
    while not all(c.done for _p, c in calls):
        yield
    for point, c in calls:
        try:
            word = c.result()[0]
            names = describe(word)
            log(f"water ({point[0]:.1f}, {point[1]:.1f}, {point[2]:.1f}): 0x{word:08X} {names['material']} / "
                f"{names['sub']}")
        except RuntimeError as error:
            log(f"water ({point[0]:.1f}, {point[2]:.1f}): call failed: {error}")


@event.on_frameadvance
def frame():
    if STATE["done"]:
        return
    if STATE["step"] is None:
        STATE["lines"] = []
        STATE["step"] = run(STATE["lines"].append)
    try:
        next(STATE["step"])
    except StopIteration:
        STATE["done"] = True
    except Exception as error:                     # keep what was found
        STATE["done"] = True
        STATE["lines"].append(f"failed: {type(error).__name__}: {error}")
    if STATE["done"]:
        path = paths.ensure("botw") / "terrain_material.txt"
        path.write_text("\n".join(STATE["lines"]) + "\n", encoding="utf-8")
        print(f"wrote {path}")
