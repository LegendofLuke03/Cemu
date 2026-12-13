"""One-shot fix-up: write 0x200 back to the u16 at +0x96 of the PauseMenuBG_00 screen (type 29 in the screen manager
*0x1047E650, array at +0x18), as the game had it."""
from cemu import event, memory

STATE = {"done": False}


@event.on_frameadvance
def restore():
    if STATE["done"]:
        return
    mgr = memory.read_u32(0x1047E650)
    screen = memory.read_u32(memory.read_u32(mgr + 0x18) + 4 * 29)
    memory.write_u16(screen + 0x96, 0x200)
    print(f"pause_test: PauseMenuBG_00 0x{screen:08X} +0x96 back to 0x200")
    STATE["done"] = True
