"""Read-only one-shot probe: finds every rotation matrix tilted 5 - 85 deg from upright within two pointer hops of
Link, his physics controller (player +0x1328), its surf object (+0x6C) and the surf object's two rigid bodies.
Written to <scripting data folder>/botw/tilt_scan.json as [path, address, offset, layout, tilt, up axis].
It waits for a D-pad Down tap: do the glitch first (surf onto a slope, unequip early), then tap Down. Spread over
frames; tap Down again later for another scan (tilt_scan_2.json, ...)."""
import json
import math
import struct

from cemu import controller, event, memory
from ww import paths
from ww.menu import read_pad

PLAYER_INFO, SIZE, HOPS, LIMIT = 0x10463F38, 0x600, 2, 8000
STATE = dict(queue=None, seen=set(), found=[], done=True, frame=0, held=False, scans=0)
DOWN = controller.BUTTONS["Down"]


def word(address):
    return memory.read_u32(address) if address and memory.is_valid_address(address, 4) else 0


def roots():
    link = word(word(PLAYER_INFO) + 0x30)
    ctrl = word(link + 0x1328) if link else 0
    surf = word(ctrl + 0x6C) if ctrl else 0
    out = [("link", link, 0x3000), ("ctrl", ctrl, SIZE), ("surf", surf, SIZE)]
    if surf:
        out += [("surf+4", word(surf + 4), SIZE), ("surf+8", word(surf + 8), SIZE)]
    return [(name, address, size, 0) for name, address, size in out if address]


def tilt(up):
    length = math.sqrt(sum(v * v for v in up))
    if not 0.98 < length < 1.02:
        return None
    return math.degrees(math.acos(max(-1.0, min(1.0, up[1] / length))))


def orthonormal(axes):
    for i in range(3):
        for j in range(3):
            dot = sum(a * b for a, b in zip(axes[i], axes[j]))
            if abs(dot - (1.0 if i == j else 0.0)) > 0.02:
                return False
    return True


def scan_block(path, address, data):
    floats = struct.unpack(f">{len(data) // 4}f", data)
    n = len(floats)
    for i in range(0, n - 11):
        if not all(math.isfinite(v) and abs(v) <= 1.01 for v in floats[i:i + 3]):
            continue
        # rows of 4 (3x4, axes are columns): column c = floats[i + c], [i + 4 + c], [i + 8 + c]
        rows = [(floats[i + c], floats[i + 4 + c], floats[i + 8 + c]) for c in range(3)]
        # columns of 4 (Havok hkTransform / hkRotation): axis c = floats[i + 4c : i + 4c + 3]
        cols = [tuple(floats[i + 4 * c:i + 4 * c + 3]) for c in range(3)] if i + 11 < n else None
        for layout, axes in (("rows", rows), ("columns", cols)):
            if axes and all(all(math.isfinite(v) for v in a) for a in axes) and orthonormal(axes):
                t = tilt(axes[1])
                if t is not None and 5.0 < t < 85.0:
                    STATE["found"].append([path, f"0x{address:08X}", f"0x{4 * i:X}", layout, round(t, 2),
                                           [round(v, 4) for v in axes[1]]])


@event.on_frameadvance
def step():
    STATE["frame"] += 1
    down = bool(read_pad()["buttons"] & DOWN)
    if down and not STATE["held"] and STATE["done"]:
        STATE.update(queue=None, seen=set(), found=[], done=False)
        STATE["scans"] += 1
        print("surf tilt scan: scanning", STATE["scans"])
    STATE["held"] = down
    if STATE["done"]:
        return
    if STATE["queue"] is None:
        STATE["queue"] = roots()
        print("surf tilt scan: roots", [(n, hex(a)) for n, a, _, _ in STATE["queue"]])
    budget = 6
    while STATE["queue"] and budget:
        path, address, size, depth = STATE["queue"].pop(0)
        if address in STATE["seen"] or not memory.is_valid_address(address, size):
            continue
        STATE["seen"].add(address)
        budget -= 1
        data = memory.read_bytes(address, size)
        scan_block(path, address, data)
        if depth < HOPS and len(STATE["seen"]) + len(STATE["queue"]) < LIMIT:
            for o in range(0, size, 4):
                target = struct.unpack_from(">I", data, o)[0]
                if 0x30000000 <= target < 0x80000000 and target not in STATE["seen"]:
                    STATE["queue"].append((f"{path}>+0x{o:X}", target, SIZE, depth + 1))
    if not STATE["queue"]:
        STATE["done"] = True
        name = "tilt_scan.json" if STATE["scans"] == 1 else f"tilt_scan_{STATE['scans']}.json"
        (paths.ensure("botw") / name).write_text(json.dumps(STATE["found"], indent=0), encoding="utf-8")
        print("surf tilt scan: done,", len(STATE["seen"]), "blocks,", len(STATE["found"]), "tilted rotations")
