"""Read-only probe for the shield-surf snap glitch, third try: the surf object's +0xBC / +0xC8 normal is reset to
straight up while the game still keeps the skew, so the skew lives somewhere else. Every 2 frames it keeps the last
60 s of everything near it:
  [frame u32][marker u32: 1 when D-pad Down was pressed since the last sample][link matrix 48][link 0x3000]
  [controller (player +0x1328) 0x214][surf object (controller +0x6C) 0x148][controller +0x70 object 0x60]
  [controller +0x68 object 0x200][controller +0x74 object 0x200]
  [SurfingBody RigidBody 0x200][its Havok body 0x300][SurfingCharacter RigidBody 0x200][its Havok body 0x300]
  [shield actor address u32][shield matrix 48][shield actor 0x800]
The Havok body is the block one pointer away from the RigidBody that holds a position within 4 m of Link.
Saved to <scripting data folder>/botw/surf_store.bin every 20 s and when L + R + Y are held together.
Tap D-pad Down (whistle) to mark moments: right after unequipping the shield, and when the next surf snaps."""
from collections import deque
import struct

from cemu import controller as pad_buttons, event, memory
from ww import paths
from ww.menu import read_pad
from botw import actors

PLAYER_INFO, MATRIX, LINK_SIZE = 0x10463F38, 0x1F8, 0x3000
CONTROLLER, SURF, BOARD, SUB_A, SUB_B = 0x1328, 0x6C, 0x70, 0x68, 0x74
L, R, Y = 0x20, 0x10, 0x1000
DOWN = pad_buttons.BUTTONS["Down"]
LIVE = actors.Actors(every=30)
STATE = dict(frame=0, record=deque(maxlen=900), held=False, down=False, marker=0, shield=0, havok={})


def word(address):
    return memory.read_u32(address) if address and memory.is_valid_address(address, 4) else 0


def block(address, size):
    return memory.read_bytes(address, size) if address and memory.is_valid_address(address, size) else bytes(size)


def havok(rigid, here):
    """The block (one pointer away from the RigidBody) holding a position near Link; remembered per RigidBody."""
    if not rigid or not here:
        return 0
    found = STATE["havok"].get(rigid)
    if found is not None:
        return found
    data = block(rigid, 0x200)
    best = 0
    for o in range(0, 0x200, 4):
        target = struct.unpack_from(">I", data, o)[0]
        if not 0x10000000 <= target < 0x80000000 or not memory.is_valid_address(target, 0x300):
            continue
        floats = struct.unpack(">192f", memory.read_bytes(target, 0x300))
        for i in range(190):
            x, y, z = floats[i:i + 3]
            if abs(x - here[0]) < 4.0 and abs(y - here[1]) < 4.0 and abs(z - here[2]) < 4.0:
                best = target
                break
        if best:
            break
    STATE["havok"][rigid] = best
    if best:
        print(f"surf_store_probe: RigidBody 0x{rigid:08X} -> Havok body 0x{best:08X}")
    return best


@event.on_frameadvance
def sample():
    STATE["frame"] += 1
    frame = STATE["frame"]
    buttons = read_pad()["buttons"]
    combo = buttons & (L | R | Y) == (L | R | Y)
    down = bool(buttons & DOWN)
    if down and not STATE["down"]:
        STATE["marker"] = 1
        print("surf_store_probe: mark at frame", frame)
    STATE["down"] = down
    if STATE["record"] and ((combo and not STATE["held"]) or frame % 600 == 0):
        (paths.ensure("botw") / "surf_store.bin").write_bytes(b"".join(STATE["record"]))
        if combo:
            print("surf_store_probe: saved", len(STATE["record"]), "samples")
    STATE["held"] = combo
    if frame % 30 == 0:
        LIVE.update({})
        here = actors.game.player_position()
        shields = [item for item in LIVE.items if (item.name or "").startswith("Weapon_Shield")]
        STATE["shield"] = min(shields, key=lambda item: sum((a - b) ** 2 for a, b in zip(item.position, here))
                              ).address if here and shields else 0
    if frame % 2:
        return
    link = word(word(PLAYER_INFO) + 0x30)
    if not link or not memory.is_valid_address(link, LINK_SIZE):
        return
    matrix = block(link + MATRIX, 48)
    m = struct.unpack(">12f", matrix)
    here = (m[3], m[7], m[11])
    ctrl = word(link + CONTROLLER)
    surf = word(ctrl + SURF) if ctrl else 0
    body, character = (word(surf + 4), word(surf + 8)) if surf else (0, 0)
    shield = STATE["shield"]
    STATE["record"].append(
        struct.pack(">II", frame, STATE["marker"]) + matrix + block(link, LINK_SIZE)
        + block(ctrl, 0x214) + block(surf, 0x148) + block(word(ctrl + BOARD) if ctrl else 0, 0x60)
        + block(word(ctrl + SUB_A) if ctrl else 0, 0x200) + block(word(ctrl + SUB_B) if ctrl else 0, 0x200)
        + block(body, 0x200) + block(havok(body, here), 0x300)
        + block(character, 0x200) + block(havok(character, here), 0x300)
        + struct.pack(">I", shield) + block(shield + MATRIX if shield else 0, 48) + block(shield, 0x800))
    STATE["marker"] = 0
