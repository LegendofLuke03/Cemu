"""Read-only check: each time one changes, the UI manager's (*0x1046BDD8) +0x40800, +0x40804 (open mode), +0x40808
(state), +0x40810, +0x40814 (flags) and the pause manager's kinds on now (0x105296BC)."""
from cemu import event, memory

UI = 0x1046BDD8
STATE = {"frame": 0, "last": None}


def u32(at):
    return memory.read_u32(at) if at and memory.is_valid_address(at, 4) else 0


@event.on_frameadvance
def check():
    STATE["frame"] += 1
    ui = u32(UI)
    if not ui:
        return
    now = tuple(u32(ui + o) for o in (0x40800, 0x40804, 0x40808, 0x40810, 0x40814)) + (u32(0x105296BC),)
    if now != STATE["last"]:
        STATE["last"] = now
        print(f"ui {STATE['frame']}: 800={now[0]} mode={now[1]} state={now[2]} 810=0x{now[3]:X} "
              f"flags=0x{now[4]:X} kinds=0x{now[5]:X}")
