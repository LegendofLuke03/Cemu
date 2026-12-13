"""Read-only recorder for Link's whole-body flip (shield jump + big stored skew + early unequip).

Keeps the last 240 frames (8 s) of the raw memory of: Link's player object, his physics controller (player +0x1328),
character controller (+0x8 of it), the surf object (+0x6C of it), its SurfingCharacter RigidBody (surf +0x8) and that
body's Havok body (+0x4). Do the trick (let him flip, and be eased back up or stay upside down), then tap D-pad Down:
the 8 s before the tap are written to <scripting data folder>/botw/upside_ring_<n>.bin with upside_ring_<n>.json
(the block layout and addresses). Tap again for another. Nothing is written to the game."""
import json
import struct

from cemu import controller, event, memory
from ww import paths
from ww.menu import read_pad

PLAYER_INFO, FRAMES = 0x10463F38, 240
DOWN = controller.BUTTONS["Down"]
BLOCKS = (("player", 0x3000), ("ctrl", 0x600), ("cc", 0x1C00), ("surf", 0x148), ("surf_rigid", 0x200),
          ("surf_havok", 0x700))
STATE = dict(ring=[], held=False, saves=0, frame=0)
print("upside ring: recording; tap D-pad Down to save the last 8 seconds")


def word(address):
    return memory.read_u32(address) if address and memory.is_valid_address(address, 4) else 0


def addresses():
    player = word(word(PLAYER_INFO) + 0x30)
    ctrl = word(player + 0x1328) if player else 0
    cc = word(ctrl + 0x8) if ctrl else 0
    surf = word(ctrl + 0x6C) if ctrl else 0
    rigid = word(surf + 0x8) if surf else 0
    havok = word(rigid + 0x4) if rigid else 0
    return dict(player=player, ctrl=ctrl, cc=cc, surf=surf, surf_rigid=rigid, surf_havok=havok)


@event.on_frameadvance
def step():
    STATE["frame"] += 1
    found = addresses()
    parts = []
    for name, size in BLOCKS:
        address = found[name]
        ok = address and memory.is_valid_address(address, size)
        parts.append(memory.read_bytes(address, size) if ok else bytes(size))
    STATE["ring"].append((STATE["frame"], found, b"".join(parts)))
    if len(STATE["ring"]) > FRAMES:
        STATE["ring"].pop(0)
    down = bool(read_pad()["buttons"] & DOWN)
    if down and not STATE["held"]:
        STATE["saves"] += 1
        folder = paths.ensure("botw")
        n = STATE["saves"]
        (folder / f"upside_ring_{n}.bin").write_bytes(b"".join(data for _f, _a, data in STATE["ring"]))
        (folder / f"upside_ring_{n}.json").write_text(json.dumps({
            "blocks": BLOCKS, "frames": [f for f, _a, _d in STATE["ring"]],
            "addresses": [{k: f"0x{v:08X}" for k, v in a.items()} for _f, a, _d in STATE["ring"]]}),
            encoding="utf-8")
        print(f"upside ring: saved {len(STATE['ring'])} frames as upside_ring_{n}")
    STATE["held"] = down
