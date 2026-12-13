"""Read-only one-shot probe: the SurfingCharacter board's Havok body (surf object +0x8 -> +0x4) header and its
collision shape tree. Writes <scripting data folder>/botw/surf_shape.txt once the board is loaded."""
from cemu import event, memory
from ww import paths

PLAYER_INFO = 0x10463F38
STATE = dict(done=False)


def word(address):
    return memory.read_u32(address) if address and memory.is_valid_address(address, 4) else 0


def dump(label, address, size, out):
    if not address or not memory.is_valid_address(address, size):
        out.append(f"{label} 0x{address:08X}: unreadable")
        return b""
    data = memory.read_bytes(address, size)
    out.append(f"{label} 0x{address:08X}:")
    for i in range(0, size, 16):
        out.append(f"  +{i:03X} {data[i:i + 16].hex(' ')}")
    return data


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
    out = []
    dump("rigid", rigid, 0x100, out)
    head = dump("havok", havok, 0x300, out)
    seen = set()
    queue = [("shape", word(havok + 0x10), 0)]
    while queue and len(seen) < 24:
        label, address, depth = queue.pop(0)
        if address in seen or not address:
            continue
        seen.add(address)
        data = dump(f"{label} (vtable 0x{word(address):08X})", address, 0x100, out)
        if depth < 3:
            for i in range(4, len(data), 4):
                ptr = int.from_bytes(data[i:i + 4], "big")
                if ptr != address and (ptr >> 24) == (address >> 24) and memory.is_valid_address(ptr, 0x100) \
                        and 0x10000000 <= word(ptr) < 0x10800000:
                    queue.append((f"{label}+{i:X}", ptr, depth + 1))
    (paths.ensure("botw") / "surf_shape.txt").write_text("\n".join(out))
    print(f"surf_shape_probe: havok 0x{havok:08X} shape 0x{word(havok + 0x10):08X} written")
