"""Probe (WRITES to the game while a mode is on): can Link's character controller stand on a wall?

Link's character controller (player +0x1328 -> +0x8; vtable 0x102C7E3C, made by FUN_03448470) keeps:
  +0x40  gravity vector (0, -29, 0), copied from the physics system (*(0x1047C3D8) +0x28) when it is made
  +0x4C  the gravity's direction, normalised (0, -1, 0)
  +0x70  a 3x3 frame (rows of 4 floats), identity while he faces any way: likely the controller's up frame
  +0x1D0, +0x1F0  two more (0, 1, 0) vectors
Run 1 found: the game never rewrites these; sideways gravity does nothing while he is grounded; and his matrix is
exactly Ry(facing yaw) x frame (+0x70, rows): the frame is a tilt in his own space, before his facing turn. A frame
built in world space laid his forward straight down and he spun.
Run 2 (the game's own wall jump, upside_ring): Link stays grounded (cc +0x290 / +0x291 = 1) for about a second
with the ground normal (+0x270) flat out of the wall and the ground point (+0x27C) on the wall, 0.35 m from him
(his capsule radius) and 0.5 m up, standing upright. These modes hold that state on the wall he faces:
  1  ground state on the wall only
  2  ... + the frame pitched 85 deg back (feet toward the wall)
  3  ... + gravity toward the wall
Face a wall (touching it or close), tap D-pad Right / Left for the next mode, Down for off.
Watch: does he fall toward the wall, land on it (grounded: standing / walking animation), stay there?
Writes every frame while on. For each mode, the values the game had put there just before the probe's write (first
90 frames) and Link's position go to <scripting data folder>/botw/gravity_probe_<mode>.json, to see which of them the
game rewrites itself. Watch: does he fall toward the wall, land on it, walk on it?"""
import json
import math
import struct

from cemu import controller, event, memory
from ww import paths
from ww.menu import read_pad

PLAYER_INFO, FACING, MATRIX = 0x10463F38, 0x19D4, 0x1F8
GRAVITY, DIRECTION, FRAME, UPS = 0x40, 0x4C, 0x70, (0x1D0, 0x1F0)
NORMAL, POINT, GROUNDED = 0x270, 0x27C, 0x290        # ground normal, ground point, two grounded bytes
RADIUS, LIFT = 0.35, 0.5                            # wall-jump ground point: out by his radius, up 0.5 m
RIGHT, DOWN = controller.BUTTONS["Right"] | controller.BUTTONS["Left"], controller.BUTTONS["Down"]
STATE = dict(mode=0, cc=None, saved=None, down=None, held=0, log=[], frame=0, missing=0)
print("gravity probe: loaded; face a wall and tap D-pad Right (or Left) for the next mode, Down for off")


def word(address):
    return memory.read_u32(address) if address and memory.is_valid_address(address, 4) else 0


def character_controller():
    player = word(word(PLAYER_INFO) + 0x30)
    ctrl = word(player + 0x1328) if player else 0
    return player, (word(ctrl + 0x8) if ctrl else 0)


def floats(address, count):
    return list(struct.unpack(f">{count}f", memory.read_bytes(address, 4 * count)))


def put(address, values):
    memory.write_bytes(address, struct.pack(f">{len(values)}f", *values))


def snapshot(cc):
    return {"gravity": floats(cc + GRAVITY, 3), "direction": floats(cc + DIRECTION, 3),
            "frame": floats(cc + FRAME, 12), "ups": [floats(cc + at, 3) for at in UPS],
        "normal": floats(cc + NORMAL, 3), "point": floats(cc + POINT, 3),
        "grounded": list(memory.read_bytes(cc + GROUNDED, 2))}


def restore(cc, saved):
    put(cc + GRAVITY, saved["gravity"])
    put(cc + DIRECTION, saved["direction"])
    put(cc + FRAME, saved["frame"])
    for at, value in zip(UPS, saved["ups"]):
        put(cc + at, value)


PITCH = math.radians(-85.0)          # about his own X: up -> back, forward -> up (feet toward what he faces)


def apply(cc, mode, down, player):
    strength = math.sqrt(sum(v * v for v in STATE["saved"]["gravity"])) or 29.0
    m = floats(player + MATRIX, 12)
    normal = [-v for v in down]
    put(cc + NORMAL, normal)
    put(cc + POINT, [m[3] + RADIUS * down[0], m[7] + LIFT, m[11] + RADIUS * down[2]])
    memory.write_bytes(cc + GROUNDED, b"\x01\x01")
    if mode == 3:
        put(cc + GRAVITY, [v * strength for v in down])
        put(cc + DIRECTION, down)
    if mode in (2, 3):
        c, s = math.cos(PITCH), math.sin(PITCH)
        frame = STATE["saved"]["frame"][:]
        frame[0:3], frame[4:7], frame[8:11] = [1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]
        put(cc + FRAME, frame)


@event.on_frameadvance
def step():
    STATE["frame"] += 1
    pad = read_pad()["buttons"]
    pressed = pad & ~STATE["held"]
    STATE["held"] = pad
    player, cc = character_controller()
    if not cc or not memory.is_valid_address(cc + 0x200, 4):
        if pressed & (RIGHT | DOWN) or STATE["frame"] % 300 == 1:
            print(f"gravity probe: Link's character controller not found (player 0x{player or 0:08X})")
        return
    if pressed & (RIGHT | DOWN):
        print(f"gravity probe: pad 0x{pad:04X}, character controller 0x{cc:08X}, gravity "
              f"{[round(v, 2) for v in floats(cc + GRAVITY, 3)]}")
    if pressed & DOWN and STATE["mode"]:
        restore(STATE["cc"], STATE["saved"])
        dump()
        print("gravity probe: off, the game's values put back")
        STATE.update(mode=0, cc=None, saved=None)
        return
    if pressed & RIGHT:
        if STATE["mode"]:
            restore(STATE["cc"], STATE["saved"])
            dump()
        else:
            STATE["saved"] = snapshot(cc)
        yaw = math.radians(memory.read_f32(player + FACING))
        STATE.update(mode=STATE["mode"] % 3 + 1, cc=cc, down=[math.sin(yaw), 0.0, math.cos(yaw)], log=[])
        print(f"gravity probe: mode {STATE['mode']}, wall toward {[round(v, 3) for v in STATE['down']]}")
    if not STATE["mode"]:
        return
    if cc != STATE["cc"]:
        print("gravity probe: the character controller changed (a load); off")
        STATE.update(mode=0, cc=None, saved=None)
        return
    if len(STATE["log"]) < 90:
        STATE["log"].append({"game": snapshot(cc), "link": floats(player + MATRIX, 12)})
    apply(cc, STATE["mode"], STATE["down"], player)


def dump():
    if STATE["log"]:
        (paths.ensure("botw") / f"gravity_probe_{STATE['mode']}.json").write_text(
            json.dumps({"down": STATE["down"], "saved": STATE["saved"], "frames": STATE["log"]}), encoding="utf-8")
