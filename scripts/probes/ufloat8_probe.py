"""Read-only one-shot probe: saves the game's static data (0x10000000 - 0x105DB1A0: rodata, data, bss) to
<scripting data folder>/botw/static_data.bin, 1 MiB a frame, to look for Havok's hkUFloat8 decode table offline."""
from cemu import event, memory
from ww import paths

START, END, STEP = 0x10000000, 0x105DB1A0, 0x100000
STATE = dict(at=START, parts=[])


@event.on_frameadvance
def dump():
    if STATE["at"] is None:
        return
    at = STATE["at"]
    size = min(STEP, END - at)
    STATE["parts"].append(memory.read_bytes(at, size) if memory.is_valid_address(at, size) else bytes(size))
    STATE["at"] = at + size if at + size < END else None
    if STATE["at"] is None:
        (paths.ensure("botw") / "static_data.bin").write_bytes(b"".join(STATE["parts"]))
        print("ufloat8_probe: saved", sum(map(len, STATE["parts"])), "bytes")
