"""Read-only probe: every 60 frames writes the first 0x100 bytes of all 99 screens of the screen manager
(*0x1047E650: +0x14 count, +0x18 array by screen type) with their names, keyed by the UI manager's +0x40814 flags,
to <scripting data folder>/botw/screens.json."""
import json

from cemu import event, memory
from ww import paths

STATE = {"frame": 0, "out": {}}


def u32(at):
    return memory.read_u32(at) if at and memory.is_valid_address(at, 4) else 0


def text(at):
    if not at or not memory.is_valid_address(at, 32):
        return ""
    return memory.read_bytes(at, 32).split(b"\0", 1)[0].decode("ascii", "replace")


@event.on_frameadvance
def probe():
    STATE["frame"] += 1
    if STATE["frame"] % 60:
        return
    mgr = u32(0x1047E650)
    count, array = u32(mgr + 0x14), u32(mgr + 0x18)
    key = f"flags_{u32(u32(0x1046BDD8) + 0x40814):X}"
    screens = {}
    for index in range(min(count, 99)):
        screen = u32(array + 4 * index)
        if screen:
            screens[index] = dict(name=text(u32(screen + 0x78)), address=f"{screen:08X}",
                                  data=memory.read_bytes(screen, 0x100).hex())
    STATE["out"][key] = screens
    (paths.ensure("botw") / "screens.json").write_text(json.dumps(STATE["out"]), encoding="utf-8")
