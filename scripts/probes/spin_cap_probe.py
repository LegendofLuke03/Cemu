"""Read-only one-shot probe: every copy of the SurfingCharacter board's Havok motion-state tail (time factor hkHalf
1.0, max linear / angular velocity hkUFloat8 bytes 0x5A / 0x7F, deactivation class 2: bytes 3F 80 5A 7F 02) within
0x2000 bytes of its Havok body (surf object +0x8 -> +0x4), to find the copy the game restores the cap from."""
from cemu import event, memory

PLAYER_INFO = 0x10463F38
STATE = dict(done=False)
TAIL = bytes((0x3F, 0x80, 0x5A))


def word(address):
    return memory.read_u32(address) if address and memory.is_valid_address(address, 4) else 0


@event.on_frameadvance
def scan():
    if STATE["done"]:
        return
    link = word(word(PLAYER_INFO) + 0x30)
    ctrl = word(link + 0x1328) if link else 0
    surf = word(ctrl + 0x6C) if ctrl else 0
    rigid = word(surf + 8) if surf else 0
    havok = word(rigid + 4) if rigid else 0
    if not havok:
        return
    STATE["done"] = True
    start = havok - 0x1000
    data = memory.read_bytes(start, 0x2000)
    at = data.find(TAIL)
    while at >= 0:
        print(f"spin_cap_probe: havok {at + start - havok:+#x}: {data[at:at + 8].hex(' ')}")
        at = data.find(TAIL, at + 1)
    print(f"spin_cap_probe: havok 0x{havok:08X} rigid 0x{rigid:08X} done")
