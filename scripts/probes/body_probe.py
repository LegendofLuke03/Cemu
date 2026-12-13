"""Read-only probe: the hkpRigidBody objects of the live actors near Link (botw.actors), with the words that may hold
their collision layer (collidable filter info, userData object) and any names they point to. Written to
<scripting data folder>/botw/body_probe.json after 300 frames."""
import json
import struct

from cemu import event, memory
from botw import actors, game
from ww import paths

LIVE = actors.Actors(every=20)
FRAMES = [0]


def text_at(address):
    if not actors.valid(address, 0x40):
        return None
    raw = memory.read_bytes(address, 0x40).split(b"\0", 1)[0]
    return raw.decode("ascii") if 3 <= len(raw) < 60 and all(32 < c < 127 for c in raw) else None


def strings(address, size):
    found = {}
    if not actors.valid(address, size):
        return found
    for at, word in enumerate(struct.unpack(f">{size // 4}I", memory.read_bytes(address, size))):
        name = text_at(word)
        if name:
            found[f"{4 * at:X}"] = name
        elif actors.valid(word, 8):
            inner = text_at(memory.read_u32(word))
            if inner:
                found[f"{4 * at:X}*"] = inner
    return found


@event.on_frameadvance
def sample():
    FRAMES[0] += 1
    for _ in range(4):
        LIVE.update({}, search_steps=200)
    if FRAMES[0] != 300:
        return
    position = game.player_position()
    out = []
    for item in LIVE.near(position, 60.0, 80) if position else []:
        bodies = []
        for body in item.bodies:
            user = memory.read_u32(body + 0x0C)
            bodies.append(dict(body=f"{body:08X}", words=memory.read_bytes(body, 0x40).hex(),
                               body_strings=strings(body, 0x200),
                               user=f"{user:08X}",
                               user_words=memory.read_bytes(user, 0xC0).hex() if actors.valid(user, 0xC0) else "",
                               user_strings=strings(user, 0x100)))
        out.append(dict(name=item.name, address=f"{item.address:08X}", bodies=bodies))
    (paths.ensure("botw") / "body_probe.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print("body_probe: wrote", len(out), "actors")
