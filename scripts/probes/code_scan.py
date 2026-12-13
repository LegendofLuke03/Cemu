"""Read-only probe: scans the game's code (0x02000000 - 0x04000000) for loads / stores of floats and words at a few
displacements (player fields), and writes each site, its instruction and the start of its function (the nearest
earlier stwu r1,-n(r1)) to <scripting data folder>/botw/code_scan.json. One 1 MiB chunk per frame."""
import json
import struct

from cemu import event, memory
from ww import paths

START, END, CHUNK = 0x02000000, 0x04000000, 0x100000
WANTED = {0x1B94, 0x1B98, 0x1B9C, 0x18EC, 0x18F0, 0x1ACC}
OPS = {32: "lwz", 36: "stw", 48: "lfs", 52: "stfs", 50: "lfd", 54: "stfd"}
STATE = {"at": START, "found": []}


@event.on_frameadvance
def scan():
    at = STATE["at"]
    if at is None:
        return
    if at >= END:
        (paths.ensure("botw") / "code_scan.json").write_text(json.dumps(STATE["found"]), encoding="utf-8")
        print("code_scan:", len(STATE["found"]), "sites")
        STATE["at"] = None
        return
    if memory.is_valid_address(at, CHUNK):
        words = struct.unpack(f">{CHUNK // 4}I", memory.read_bytes(at, CHUNK))
        for i, word in enumerate(words):
            op = word >> 26
            if op in OPS and word & 0xFFFF in WANTED:
                start = i
                while start > 0 and start > i - 2000 and words[start] >> 16 != 0x9421:
                    start -= 1
                STATE["found"].append([f"{at + 4 * i:08X}", OPS[op], f"0x{word & 0xFFFF:X}", f"{at + 4 * start:08X}"])
    STATE["at"] = at + CHUNK
