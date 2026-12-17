"""Apparatus Storage and Ragdoll Lock (USA v208): an event that never ends, and a ragdoll nobody switches off.
docs/BotW/Glitches/ApparatusGlitch.md and docs/BotW/Glitches/RagdollLock.md. This module only reads memory. What it reads, and from where:

  event       EventMgr *0x1046D3AC: +0x175B0 the running event (0 none), +0x1752C value 2 all events stand still (set by the
              pause menu and by the memory screen as it closes), +0x174B7 the respawn refuses events, +0x175D0 0x20000 a loading map refuses them. A flow's +0x27C
              0x1000000: it stops everyone who is no part of it (is_pause_non_demo_member, FUN_031D20C0).
  in an event actor +0xFC, or bit 17 of the word at [actor +0x4FC]. While set: no void-out (FUN_02D164E8). Not so in
              the glitch; Link's element code stops for any running event (FUN_02D44414).
  storage     the terminal's event is loaded but never begins to play (phase "loading") while events stand still, and Link has
              stopped waiting for it (PlayerEventStartWait). It plays at the next closing of the pause menu, or in a load.
  camera      player +0x1268 the point the camera looks at, +0x1B34 how far it is off his position: in a ragdoll that eases
              after RollingBody (FUN_02D4E254). It belongs to no body.
  area sensor SensorForArea: player +0x3A0 -> +0x24 / +0x2C sets -> +0xC / +0x14 bodies -> +0x5C Havok body, +0x80 -> +0x38 the
              spin the game believes it has. FUN_02D62838 asks for no spin every frame, and FUN_034A3BDC drops a request
              that equals the stored one, so a real spin that differs from it is never stopped.
  respawn     PlayerResetPosMgr *0x10463DC0: +0x434 its step, 0 = not respawning.
  load        0x10463E60 the step of the map being taken down (FUN_02C268D0); scene *0x10463EA0 +0x556 from then until the
              new map stands. Link is never deleted (ResidentActors.yml): step 5 puts him to sleep, the new map wakes him,
              and only waking reads hearts, stamina and gravity again (FUN_02D5A948). Process: actor +0x54.
  hearts      PlayerInfo +0x64 f32 the most hearts he has now; the flag MaxHartValue is the save's.
  world       *0x1047BE88: FUN_03677EF0 counts these down, and FUN_03678C38 skips it while an event runs: +0x60C the weather
              somebody set (+0x649 which one, 0xFF none), +0x614 to +0x628 heat, cold and burning air. Each is set to 4 frames
              and renewed by its source (FUN_03679410, FUN_036796E0, FUN_03679898). +0x464 -> the time manager, +0x98 the time of day.
  ragdoll     ctrl (player +0x1328) +0xB0 0x2000. PlayerSlippingDown switches it off when it ends only if Link is alive and
              player +0x8E4 0x100 (a void-out was asked for) is off (FUN_03349988); else the death demo has to."""
import math
import struct

from cemu import memory
from . import calls, eventpanel, game, linkphysics, lockedstate, player, soul, speedcap
from .actors import valid
from .lockedstate import u16, u32

FROZEN_AT, FROZEN = 0x1752C, 0x2
FLOW_WAITS = 0x5C                                         # the flow's player -> text: what its loading waits for
WAITING = "PlayerEventStartWait"                          # he stands ready for an event to begin
CAMERA_POINT, CAMERA_OFFSET = 0x1268, 0x1B34               # player, 3 f32
ATTENTION_POINT = 0x28C                                   # actor, 3 f32: a copy of the camera point (FUN_02D4EFE4)
SETS, SET_LIST, BODY_COUNT, BODY_LIST = 0x24, 0x2C, 0xC, 0x14
HAVOK_BODY, MOTION, STORED_SPIN = 0x5C, 0x80, 0x38
AREA_SENSOR = "SensorForArea"
LOADING_FLAG = 0x20000
FLOW_FLAGS, STOPS_OTHERS = 0x27C, 0x1000000
EVENT_MARK, PLACED, PLACED_MARK = 0xFC, 0x4FC, 0x20000
PAUSED, PAUSED_BIT = 0x370, 0x80000000
RESET_POS, RESET_STEP = 0x10463DC0, 0x434
UNLOAD_STEP, SCENE, SCENE_LOADING = 0x10463E60, 0x10463EA0, 0x556
MAP_NAME = 0x1054F664
PROCESS = {0: "starting", 1: "awake", 2: "asleep", 3: "being deleted"}
MOST_HEARTS = 0x64                                        # PlayerInfo, f32, quarter hearts
WORLD, MANAGERS, TIME_OF_DAY, SET_WEATHER = 0x1047BE88, 0x464, 0x98, 0x649
TIMERS = {"weather": 0x60C, "extreme area": 0x614, "heat or cold": 0x618, "heat or cold by day": 0x61C,
          "heat or cold by night": 0x620, "+0x624": 0x624, "burning air": 0x628}
WEATHERS = ("clear", "cloudy", "rain", "heavy rain", "snow", "heavy snow", "thunderstorm", "thunder rain", "sun shower")
VOID_ASKED, DYING = (0x8E4, 0x100), (0x364, 0x10)
GRAVITY, FALL_LIMIT = 0xE0, 0xD4                          # character controller, f32
GLIDING = "PlayerParashawlGlide"
CC_FLAGS, CC_PUSHES = (0xE4, 0xE8), (0x64, 0xF0)           # character controller: switches, and 3 f32 each, likely pushes
LINK_FLAGS = (0x83C, 0x840, 0x848, 0x854, 0x8DC, 0x8E0, 0x8E4)
MAIN_WORD = 0xA8               # character controller -> +4 (main RigidBody) -> +0xA8: 0xA in good glides, 0xE in broken ones
WAKE_SET = (0x28, 0x14)        # character controller -> +0x28 -> +0x14, f32: 9.0, written only as he wakes (FUN_0344E874)
# raw blocks to compare good and broken glides: (name, where, start, end). where: the character controller (cc), the block
# at its +0x28, its state (+0x14), its RigidBody (+4) and the hkpRigidBody in that (+0x5C, motion and damping), the physics
# controller, Link, and his animation controller (+0x394)
DUMPS = (("controller", "cc", 0x0, 0x300), ("controller +28", "cc28", 0x0, 0x80), ("controller state", "ccstate", 0x0, 0x40),
         ("main RigidBody", "rigid", 0x0, 0x100), ("main hkpRigidBody", "hkbody", 0x0, 0x220),
         ("physics", "ctrl", 0x80, 0x1A0), ("Link", "link", 0x800, 0x900), ("Link", "link", 0x1200, 0x1340),
         ("Link", "link", 0x1A80, 0x1B80), ("animation", "anim", 0x0, 0x100))
TERMINALS = ("Demo043_0", "Demo650_0")
DEMO_AI = "PlayerDemoRoot"                                # this branch of his AI: an event moves him
RAGDOLL_ACTIONS = ("PlayerSlippingDown", "PlayerDead", "PlayerDeadWait", "PlayerHell", "PlayerHellStartWait",
                   "PlayerHellNoFade")                    # states that may own a ragdoll
HOLD = 5                                                  # frames a stage must last, so a change of state is no stage
STORED, LOCKED, HEARTS = "APPARATUS STORAGE", "RAGDOLL LOCK", "HEARTS FROM ANOTHER SAVE"


def u8(address):
    return memory.read_u8(address) if valid(address & ~3) else 0


def f32(address):
    return struct.unpack(">f", memory.read_bytes(address, 4))[0] if valid(address) else 0.0


def vector(address):
    """3 floats, or None for an unreadable or broken one."""
    found = struct.unpack(">3f", memory.read_bytes(address, 12)) if valid(address, 12) else None
    return found if found and all(math.isfinite(v) for v in found) else None


def find_body(link, name):
    """The game's rigid body of that name among Link's, or 0."""
    physics = u32(link + lockedstate.PHYSICS)
    sets = u32(physics + SET_LIST) if physics else 0
    for i in range(min(u32(physics + SETS), 32) if sets else 0):
        group = u32(sets + 4 * i)
        bodies = u32(group + BODY_LIST) if group else 0
        for k in range(min(u32(group + BODY_COUNT), 32) if bodies else 0):
            rigid = u32(bodies + 4 * k)
            if rigid and linkphysics.entity_name(u32(rigid + HAVOK_BODY)) == name:
                return rigid
    return 0


def area_sensor(rigid):
    """{place, tilt (degrees off upright), spin and stored (rad/s vectors), in_world} of SensorForArea, or None."""
    entity = u32(rigid + HAVOK_BODY) if rigid else 0
    if not valid(entity, linkphysics.ENTITY_SIZE + 0x10):
        return None
    columns, place = linkphysics.transform(entity)
    up = columns[1][1]
    return dict(place=place, tilt=math.degrees(math.acos(max(-1.0, min(1.0, up)))) if math.isfinite(up) else None,
                spin=vector(entity + speedcap.ANGULAR), stored=vector(u32(rigid + MOTION) + STORED_SPIN),
                in_world=bool(u32(entity + 8)))


def in_event(link):
    """Whether the game counts him as part of an event."""
    placed = u32(link + PLACED)
    return bool(u32(link + EVENT_MARK)) or bool(placed and u32(placed) & PLACED_MARK)


def events():
    """{name, node, frozen, refuses, stops, waits} of EventMgr."""
    manager = game.pointer(eventpanel.EVENT_MGR)
    if not manager or not memory.is_valid_address(manager + eventpanel.FLAGS, 4):
        return dict(name="", flow="", nodes=[], phase="", frozen=False, refuses="", stops=None, waits="")
    running, name, flow, nodes, phase, stops, waits = eventpanel.running(), "", "", [], "", None, ""
    if running:
        name = " > ".join(f"{f[0]}<{f[1]}>" for f in running["flows"]) or running["file"] or "?"
        if running["flows"]:
            flow, _entry, _steps, phase, nodes = running["flows"][-1]
            count = memory.read_u32(running["address"] + eventpanel.COUNT)
            index = memory.read_u8(running["address"] + eventpanel.STACK)
            address = u32(u32(running["address"] + eventpanel.FLOWS) + 4 * index) if index < count else 0
            stops = bool(u32(address + FLOW_FLAGS) & STOPS_OTHERS) if address else None
            waits = eventpanel.name_at(u32(address + eventpanel.PLAYER) + FLOW_WAITS) if address and phase == "loading" else ""
    refuses = ", ".join(["an event runs"] * bool(running) + ["respawn"] * bool(u8(manager + eventpanel.RESPAWN_BLOCK))
                        + ["map loading"] * bool(u32(manager + eventpanel.FLAGS) & LOADING_FLAG))
    return dict(name=name, flow=flow, nodes=nodes, phase=phase, frozen=bool(u32(manager + FROZEN_AT) & FROZEN),
                refuses=refuses, stops=stops, waits=waits)


def world():
    """{weather, timers, time} of the world manager, or None."""
    at = u32(WORLD)
    if not valid(at, 0x650):
        return None
    weather, clock = u8(at + SET_WEATHER), u32(u32(at + MANAGERS))
    timers = {name: struct.unpack(">i", memory.read_bytes(at + offset, 4))[0] for name, offset in TIMERS.items()}
    return dict(weather=WEATHERS[weather] if weather < len(WEATHERS) else "", time=f32(clock + TIME_OF_DAY) if clock else 0.0,
                timers={name: value for name, value in timers.items() if value > 0})


def glide(link, controller, ctrl):
    """Every switch and push that can differ between a good and a broken glide: {name: number or vector}."""
    found = {f"controller +{at:X}": u32(controller + at) for at in CC_FLAGS} if controller else {}
    found.update({f"controller +{at:X}": vector(controller + at) for at in CC_PUSHES} if controller else {})
    found["physics +B0"] = u32(ctrl + speedcap.FLAGS) if ctrl else 0
    found.update({f"Link +{at:X}": u32(link + at) for at in LINK_FLAGS})
    held = u32(controller + WAKE_SET[0]) if controller else 0
    found["controller +28 +14"] = f32(held + WAKE_SET[1]) if held and memory.is_valid_address(held + WAKE_SET[1], 4) else None
    return found


def glide_dump(link, controller, ctrl):
    """[(name, start, hex)] of the DUMPS blocks that can be read."""
    rigid = u32(controller + 4) if controller else 0
    bases = dict(cc=controller, cc28=u32(controller + WAKE_SET[0]) if controller else 0, ctrl=ctrl, link=link,
                 ccstate=u32(controller + 0x14) if controller else 0, rigid=rigid, hkbody=u32(rigid + HAVOK_BODY) if rigid else 0,
                 anim=u32(link + 0x394) if link else 0)
    found = []
    for name, where, start, end in DUMPS:
        base = bases[where]
        if base and memory.is_valid_address(base + start, end - start):
            found.append((name, start, memory.read_bytes(base + start, end - start).hex().upper()))
    return found


SAVE_FLAGS = (("MaxHartValue", "s32"), ("CurrentHart", "s32"), ("Horse_IsRide", "bool"), ("Horse_Pos", "vector3f"))


def save_flag(name, kind="s32"):
    found = game.flag_address(name, kind)
    if not found or not memory.is_valid_address(found[0], {"bool": 1, "vector3f": 12}.get(kind, 4)):
        return None
    if kind == "bool":
        return bool(memory.read_u8(found[0]))
    if kind == "vector3f":
        return game.floats(found[0], 3)
    raw = memory.read_bytes(found[0], 4)
    return struct.unpack(">f" if kind == "f32" else ">i", raw)[0]


class Apparatus:
    """read(frame) once a frame: everything the two write-ups name. "link" is 0 while he is not there."""

    def __init__(self):
        self.soul, self.speed, self.held, self.flags, self.looked = soul.Soul(), speedcap.SpeedCap(), {}, {}, None
        self.sensor, self.sensor_of = 0, None

    def saved(self, frame):
        if self.looked is None or not 0 <= frame - self.looked < 30:
            self.flags, self.looked = {name: save_flag(name, kind) for name, kind in SAVE_FLAGS}, frame
        return self.flags

    def area(self, link, frame):
        """SensorForArea, found again for a new Link, after a load and once a second while it is missing."""
        if self.sensor_of != link or (not self.sensor and frame % 30 == 0) or (
                self.sensor and linkphysics.entity_name(u32(self.sensor + HAVOK_BODY)) != AREA_SENSOR):
            self.sensor, self.sensor_of = find_body(link, AREA_SENSOR), link
        return area_sensor(self.sensor)

    def read(self, frame):
        info = game.pointer(game.PLAYER_INFO)
        link = u32(info + 0x30) if info else 0
        link = link if valid(link, 0x2600) else 0
        scene, reset = u32(SCENE), u32(RESET_POS)
        now = dict(link=link, event=events(), world=world(), map=eventpanel.name_at(MAP_NAME), unload=u32(UNLOAD_STEP),
                   loading=bool(scene and u8(scene + SCENE_LOADING)), respawn=u32(reset + RESET_STEP) if reset else 0,
                   saved=self.saved(frame), camera=calls.camera(), stages=[])
        if not link:
            self.held = {}
            return now
        path, controller = lockedstate.ai_path(link), u32(u32(link + lockedstate.PHYSICS) + lockedstate.MAIN_BODY)
        ctrl, unit = u32(link + speedcap.CONTROLLER), u32(link + 0xE0)
        parts, speed = self.soul.update(frame) or {}, self.speed.read()
        rolling = speedcap.wrapped(u32(ctrl + speedcap.ROLLING)) if ctrl else None
        most = f32(info + MOST_HEARTS)
        now.update(
            id=u32(unit + 0x3C) if unit else 0, process=PROCESS.get(u8(link + 0x54), "?"),
            action=path[-1][0] if path else "?", state=path[-1][1] if path else "", demo=any(p[0] == DEMO_AI for p in path),
            in_event=in_event(link), paused=bool(u32(link + PAUSED) & PAUSED_BIT),
            life=player.life(), most=int(most) if math.isfinite(most) and 0 <= most < 1e4 else None,
            stamina=player.stamina(), job=speedcap.job(ctrl), ragdoll=bool(ctrl and u32(ctrl + speedcap.FLAGS) & speedcap.RAGDOLL),
            void_asked=bool(u32(link + VOID_ASKED[0]) & VOID_ASKED[1]), dying=bool(u32(link + DYING[0]) & DYING[1]),
            riding=bool(u16(link + lockedstate.RIDE_LINK + lockedstate.RIDE_FLAGS) & lockedstate.RIDING),
            gravity=f32(controller + GRAVITY) if controller else 0.0, fall=f32(controller + FALL_LIMIT) if controller else 0.0,
            actor=parts.get("position"), model=parts.get("model"), body=parts.get("body"), velocity=parts.get("velocity"),
            speed=parts.get("speed") or 0.0, rolling=rolling, gap=speed["gap"] if speed else None,
            camera_point=vector(link + CAMERA_POINT), attention=vector(link + ATTENTION_POINT),
            camera_offset=vector(link + CAMERA_OFFSET), area=self.area(link, frame))
        main = u32(controller + 4) if controller else 0
        now.update(controller=controller, ctrl=ctrl,
                   main_word=u32(main + MAIN_WORD) if main and memory.is_valid_address(main + MAIN_WORD, 4) else None)
        now["glide"] = glide(link, controller, ctrl) if now["action"] == GLIDING else None
        now["stages"] = self.stages(now)
        return now

    def stages(self, now):
        """The stages that have held for HOLD frames."""
        saved, quiet = now["saved"]["MaxHartValue"], not now["loading"] and now["process"] == "awake"
        signs = {STORED: now["event"]["phase"] == "loading" and not now["in_event"] and not now["demo"] and now["action"] != WAITING
                 and any(name in now["event"]["name"] for name in TERMINALS),
                 LOCKED: now["ragdoll"] and quiet and now["action"] not in RAGDOLL_ACTIONS and not now["demo"],
                 HEARTS: quiet and saved is not None and now["most"] is not None and now["most"] > saved}
        for name, sign in signs.items():
            self.held[name] = self.held.get(name, 0) + 1 if sign else 0
        return [name for name in signs if self.held[name] >= HOLD]
