"""Read-only probe: where the game keeps Link's whole-body rotation (the roll a shield jump + early unequip with a big
stored skew gives him, that the game eases back upright unless he is exactly upside down).

Do the trick so Link is tilted (best: stuck upside down), then tap D-pad Down. The probe looks, within two pointer
hops of Link, his physics controller (player +0x1328), his character controller (+0x8 of it) and the surf object
(+0x6C of it), for anything whose up axis matches Link's matrix (player +0x1F8) up within 3 degrees:
  rotation matrices (3x4 rows or Havok columns), quaternions (xyzw and wxyz) and plain unit up vectors.
Then it records every candidate's up and Link's up for 600 frames (20 s): flip him again meanwhile so the record shows
which value leads, which follows, and which one the game eases back upright.
Written to <scripting data folder>/botw/upside_scan_<n>.json and upside_track_<n>.json. Tap Down again for another
scan. Spread over frames (6 blocks a frame)."""
import json
import math
import struct

from cemu import controller, event, memory
from ww import paths
from ww.menu import read_pad

PLAYER_INFO, MATRIX, CONTROLLER, CHAR_CONTROLLER, SURF = 0x10463F38, 0x1F8, 0x1328, 0x8, 0x6C
SIZE, HOPS, LIMIT, MATCH, RECORD, MAX_FOUND = 0x600, 2, 6000, 3.0, 600, 600
STATE = dict(queue=None, seen=set(), found=[], done=True, held=False, scans=0, track=None, up=None, frame=0)
DOWN = controller.BUTTONS["Down"]


def word(address):
    return memory.read_u32(address) if address and memory.is_valid_address(address, 4) else 0


def link():
    return word(word(PLAYER_INFO) + 0x30)


def link_up():
    player = link()
    if not player or not memory.is_valid_address(player + MATRIX, 48):
        return None
    m = struct.unpack(">12f", memory.read_bytes(player + MATRIX, 48))
    return (m[1], m[5], m[9])


def angle(a, b):
    la, lb = math.sqrt(sum(v * v for v in a)), math.sqrt(sum(v * v for v in b))
    if not (la > 1e-6 and lb > 1e-6):
        return 180.0
    return math.degrees(math.acos(max(-1.0, min(1.0, sum(x * y for x, y in zip(a, b)) / (la * lb)))))


def quat_up(x, y, z, w):
    """(0, 1, 0) turned by the quaternion."""
    return (2 * (x * y - w * z), 1 - 2 * (x * x + z * z), 2 * (y * z + w * x))


def orthonormal(axes):
    for i in range(3):
        for j in range(3):
            if abs(sum(a * b for a, b in zip(axes[i], axes[j])) - (1.0 if i == j else 0.0)) > 0.02:
                return False
    return True


def up_of(floats, i, layout):
    """The up axis a candidate of `layout` at float index i holds, or None."""
    n = len(floats)
    if layout == "rows" and i + 11 <= n - 1:
        axes = [(floats[i + c], floats[i + 4 + c], floats[i + 8 + c]) for c in range(3)]
        return axes[1] if orthonormal(axes) else None
    if layout == "columns" and i + 11 <= n - 1:
        axes = [tuple(floats[i + 4 * c:i + 4 * c + 3]) for c in range(3)]
        return axes[1] if orthonormal(axes) else None
    if layout in ("xyzw", "wxyz") and i + 3 <= n - 1:
        q = floats[i:i + 4]
        if abs(sum(v * v for v in q) - 1.0) > 0.004:
            return None
        return quat_up(*q) if layout == "xyzw" else quat_up(q[1], q[2], q[3], q[0])
    if layout == "vector" and i + 2 <= n - 1:
        v = floats[i:i + 3]
        return v if abs(math.sqrt(sum(c * c for c in v)) - 1.0) < 0.01 else None
    return None


def scan_block(path, address, data, up):
    floats = struct.unpack(f">{len(data) // 4}f", data)
    for i in range(len(floats) - 3):
        if not all(math.isfinite(v) and abs(v) <= 1.01 for v in floats[i:i + 3]):
            continue
        for layout in ("rows", "columns", "xyzw", "wxyz", "vector"):
            got = up_of(floats, i, layout)
            if got is not None and angle(got, up) <= MATCH and len(STATE["found"]) < MAX_FOUND:
                STATE["found"].append([path, address + 4 * i, layout])


def roots():
    player = link()
    ctrl = word(player + CONTROLLER) if player else 0
    cc = word(ctrl + CHAR_CONTROLLER) if ctrl else 0
    surf = word(ctrl + SURF) if ctrl else 0
    out = [("link", player, 0x3000), ("ctrl", ctrl, SIZE), ("cc", cc, 0x1C00), ("surf", surf, SIZE)]
    return [(name, address, size, 0) for name, address, size in out if address]


def read_up(address, layout):
    size = {"rows": 48, "columns": 48, "xyzw": 16, "wxyz": 16, "vector": 12}[layout]
    if not memory.is_valid_address(address, size):
        return None
    floats = struct.unpack(f">{size // 4}f", memory.read_bytes(address, size))
    return up_of(floats, 0, layout)


@event.on_frameadvance
def step():
    STATE["frame"] += 1
    down = bool(read_pad()["buttons"] & DOWN)
    if down and not STATE["held"] and STATE["done"] and STATE["track"] is None:
        up = link_up()
        if up is None:
            print("upside probe: Link was not found")
        else:
            STATE.update(queue=None, seen=set(), found=[], done=False, up=up)
            STATE["scans"] += 1
            print(f"upside probe: scan {STATE['scans']}, Link's up {[round(v, 3) for v in up]} "
                  f"({angle(up, (0, 1, 0)):.1f} deg from upright)")
    STATE["held"] = down
    if STATE["track"] is not None:
        record()
        return
    if STATE["done"]:
        return
    if STATE["queue"] is None:
        STATE["queue"] = roots()
    budget = 6
    while STATE["queue"] and budget:
        path, address, size, depth = STATE["queue"].pop(0)
        if address in STATE["seen"] or not memory.is_valid_address(address, size):
            continue
        STATE["seen"].add(address)
        budget -= 1
        data = memory.read_bytes(address, size)
        scan_block(path, address, data, STATE["up"])
        if depth < HOPS and len(STATE["seen"]) + len(STATE["queue"]) < LIMIT:
            for o in range(0, size, 4):
                target = struct.unpack_from(">I", data, o)[0]
                if 0x30000000 <= target < 0x80000000 and target not in STATE["seen"]:
                    STATE["queue"].append((f"{path}>+0x{o:X}", target, SIZE, depth + 1))
    if not STATE["queue"]:
        STATE["done"] = True
        found = [[path, f"0x{address:08X}", layout] for path, address, layout in STATE["found"]]
        (paths.ensure("botw") / f"upside_scan_{STATE['scans']}.json").write_text(json.dumps(found, indent=0),
                                                                                 encoding="utf-8")
        print(f"upside probe: {len(STATE['seen'])} blocks, {len(found)} candidates; recording {RECORD} frames")
        STATE["track"] = {"link": [], "candidates": [[p, f"0x{a:08X}", l] for p, a, l in STATE["found"]],
                          "ups": [[] for _ in STATE["found"]]}


def record():
    track = STATE["track"]
    up = link_up()
    track["link"].append([round(v, 4) for v in up] if up else None)
    for index, (_path, address, layout) in enumerate(STATE["found"]):
        got = read_up(address, layout)
        track["ups"][index].append([round(v, 4) for v in got] if got else None)
    if len(track["link"]) >= RECORD:
        (paths.ensure("botw") / f"upside_track_{STATE['scans']}.json").write_text(json.dumps(track), encoding="utf-8")
        print(f"upside probe: track {STATE['scans']} written")
        STATE["track"] = None
