"""Read-only probe for the shield-surf snap glitch. Every 2 frames it keeps the last 60 s of:
  Link's player object (PlayerInfo + 0x30, 0x3000 bytes), his matrix (+0x1F8), and the nearest Weapon_Shield actor
  (0x800 bytes) with its matrix,
and saves them when L + R + Y are held together to <scripting data folder>/botw/surf_glitch.bin, rows of
  [frame u32][link matrix 48][link 0x3000][shield address u32][shield matrix 48][shield 0x800].
Print a line in the output each time it saves."""
from collections import deque
import struct

from cemu import event, memory
from ww import paths
from ww.menu import read_pad
from botw import actors

PLAYER_INFO, LINK_SIZE, SHIELD_SIZE, MATRIX = 0x10463F38, 0x3000, 0x800, 0x1F8
L, R, Y = 0x20, 0x10, 0x1000
LIVE = actors.Actors(every=30)
STATE = dict(frame=0, record=deque(maxlen=1800), held=False, shield=0)


def link():
    info = memory.read_u32(PLAYER_INFO) if memory.is_valid_address(PLAYER_INFO, 4) else 0
    player = memory.read_u32(info + 0x30) if info and memory.is_valid_address(info + 0x30, 4) else 0
    return player if player and memory.is_valid_address(player, LINK_SIZE) else 0


def block(address, size):
    return memory.read_bytes(address, size) if address and memory.is_valid_address(address, size) else bytes(size)


@event.on_frameadvance
def sample():
    STATE["frame"] += 1
    frame = STATE["frame"]
    buttons = read_pad()["buttons"]
    combo = buttons & (L | R | Y) == (L | R | Y)
    if combo and not STATE["held"] and STATE["record"]:
        (paths.ensure("botw") / "surf_glitch.bin").write_bytes(b"".join(STATE["record"]))
        print("surf_glitch_probe: saved", len(STATE["record"]), "samples")
    STATE["held"] = combo
    if frame % 30 == 0:
        LIVE.update({})
        here = actors.game.player_position()
        shields = [item for item in LIVE.items if (item.name or "").startswith("Weapon_Shield")]
        if here and shields:
            STATE["shield"] = min(shields, key=lambda item: sum((a - b) ** 2 for a, b in zip(item.position,
                                                                                               here))).address
    if frame % 2:
        return
    player = link()
    if not player:
        return
    shield = STATE["shield"]
    STATE["record"].append(struct.pack(">I", frame) + block(player + MATRIX, 48) + block(player, LINK_SIZE)
                           + struct.pack(">I", shield) + block(shield + MATRIX, 48) + block(shield, SHIELD_SIZE))
