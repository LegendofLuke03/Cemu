"""Read-only probe for the BotW event flow (USA v208). While an event runs it walks, every other frame, the objects
reachable from each flow (flow, its player at +0xE0, +0xE4, +0xE8) up to three pointers deep (0x100 bytes each, at
most 700 objects) and keeps the snapshots that differ from the previous one. Written to
<scripting data folder>/botw/event_probe.json every 30 frames, to find the field that follows the flowchart's event
(node) index."""
import json

from cemu import event, memory
from ww import paths

EVENT_MGR = 0x1046D3AC
FRAMES = [0]
SNAPS = []
LAST = {}
SIZE, DEPTH, LIMIT = 0x100, 3, 700


def u32(address):
    return memory.read_u32(address) if address and memory.is_valid_address(address, 4) else 0


def heap(value):
    return 0x20000000 <= value < 0x80000000 and value % 4 == 0 and memory.is_valid_address(value, SIZE)


def walk(roots):
    """{address: bytes} of everything reachable from roots, breadth first."""
    found, layer = {}, [r for r in roots if heap(r)]
    for _ in range(DEPTH + 1):
        following = []
        for address in layer:
            if address in found or len(found) >= LIMIT:
                continue
            data = memory.read_bytes(address, SIZE)
            found[address] = data
            for at in range(0, SIZE, 4):
                value = int.from_bytes(data[at:at + 4], "big")
                if heap(value) and value not in found:
                    following.append(value)
        layer = following
    return found


@event.on_frameadvance
def sample():
    FRAMES[0] += 1
    manager = u32(EVENT_MGR)
    running = u32(manager + 0x175B0) if manager else 0
    if running and FRAMES[0] % 2 == 0:
        count, array = u32(running + 4), u32(running + 0xC)
        for index in range(min(count, 4)):
            flow = u32(array + 4 * index)
            roots = [flow, u32(flow + 0xE0), u32(flow + 0xE4), u32(flow + 0xE8)]
            objects = walk(roots)
            previous = LAST.get(flow, {})
            changed = {a: d for a, d in objects.items() if previous.get(a) != d}
            LAST[flow] = objects
            if changed and len(SNAPS) < 400:
                SNAPS.append(dict(frame=FRAMES[0], flow=f"{flow:08X}", roots=[f"{r:08X}" for r in roots],
                                  objects={f"{a:08X}": d.hex() for a, d in changed.items()}))
    if FRAMES[0] % 30 == 0:
        starter = u32(manager + 0x174A4) if manager else 0
        table = u32(starter)
        (paths.ensure("botw") / "event_probe.json").write_text(
            json.dumps(dict(manager=f"{manager:08X}", running=f"{running:08X}", starter=f"{starter:08X}",
                            starter_vtable=f"{table:08X}", starter_b4=f"{u32(table + 0xB4):08X}",
                            starter_words=[f"{u32(starter + i):08X}" for i in range(0, 0x40, 4)], snaps=SNAPS)),
            encoding="utf-8")
