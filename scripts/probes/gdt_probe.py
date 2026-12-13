"""Probe for the two GameDataMgr flag buffers: sets IsGet_Obj_RemoteBomb to 1 and back to its old value through
botw.game.set_flag, dumping that flag's object in buffer A (*mParam, +0x6FC) and B (*mParam1, +0x700) before, between
and after, to <scripting data folder>/botw/gdt_probe.json."""
import json
import zlib

from cemu import event, memory
from botw import game
from ww import paths

FRAMES, LOG, NAME = [0], [], "IsGet_Obj_RemoteBomb"
STATE = {}


def u32(at):
    return memory.read_u32(at) if at and memory.is_valid_address(at, 4) else 0


def dump(label):
    manager = u32(game.GAME_DATA)
    a, b = u32(u32(manager + 0x6FC)), u32(u32(manager + 0x700))
    found = game.flag_slot(zlib.crc32(NAME.encode()), "bool")
    _param, index, address, _fmt = found
    flag_a = u32(u32(a + 12) + 4 * index)
    LOG.append(dict(label=label, index=index, b_value=memory.read_u8(address), a_object=memory.read_bytes(flag_a, 16).hex(),
                    buffers=[f"{p:08X}" for p in game.flag_buffers(_param, "bool")]))
    return memory.read_u8(address)


@event.on_frameadvance
def sample():
    FRAMES[0] += 1
    frame = FRAMES[0]
    if frame == 60:
        STATE["old"] = dump("before")
        game.set_flag("bool", 1, name=NAME)
    elif frame == 70:
        dump("after setting 1")
        game.set_flag("bool", STATE["old"], name=NAME)
    elif frame == 80:
        dump("after setting back")
        (paths.ensure("botw") / "gdt_probe.json").write_text(json.dumps(LOG, indent=1), encoding="utf-8")
