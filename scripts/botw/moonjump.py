"""Horse Moon Jump (USA v208): Link on two horses at once, and what stays behind. docs/BotW/Glitches/MoonJumpGlitch.md.

The Mounted Archery Camp ends with a "get off" step only when the flag Horse_Is_LastRidden_Owned is off, and then always
puts Link on his registered horse (Demo_RideHorse). While he tames a wild horse the flag still names the registered one,
so he is put on it without getting off the wild one. This module only reads memory. What it reads, and from where:

  ride link   player +0x1F74: +0x8 {unit, id} the mount, +0x18 u16 bit 0 riding, +0x158 {unit, id} the horse his model
              is bound to, +0x1F8 u8 bit 0 bound / 1 place again / 2 off. Actor +0x328 = the bind in use (0 none).
  rideable    a horse's vtable +0x41C getter: +0x0 flags (0x400 not familiar yet, 0x800 wild nature), +0x100 status: low
              byte the rider (0 none, 1 player, 2 enemy, 3 NPC), 0x400 being tamed.
  HorseMgr    *0x1046D780: +0x10 the registered horse, +0x1C the horse ridden last, both {unit, id}.
  ground      [player +0x548] +0xC: what he stands on, 0x3C each: +0xC normal, +0x18 {unit, id}; +0x1E0 how many.
  partner     actor +0x68: the actor Link is updated after. One only: a second request is dropped, so on two horses he
              keeps the wild one, may not read the new one, and the saddle bind never moves (FUN_0378F2D4).
  fall check  PlayerNormal (FUN_02D164E8, 0x02D19894 on) does not start a fall while any of NO_FALL holds.
  save point  FUN_02D635FC moves +0x1D14 and writes PlayerSavePos only when none of BLOCKERS holds: +0x844 0x20000 = open
              this frame, with 0x40000 = riding, or a forced point (player +0x1170).
  pending map *0x104698F8: +0x37E u8 set when Link arrives at the travel medallion, +0x380 position, +0x38C map type,
              +0x3D8 map name, +0x424 angle of the save before the warp. While it is set and the save point is blocked,
              FUN_02D635FC writes that old place into the save every frame."""
import math

from cemu import memory
from . import game, lockedstate, soul
from .actors import read_name, valid
from .linkphysics import LinkPhysics, transform
from .lockedstate import RIDE_FLAGS, RIDE_LINK, u16, u32

HORSE_MGR, REGISTERED, LAST_RIDDEN = 0x1046D780, 0x10, 0x1C
PARTNER = 0x68
PAUSED, PAUSED_BIT = 0x370, 0x80000000                   # actor flag 0x3F: an event pauses this actor
BIND_HORSE, BIND_BYTE, BIND_IN_USE = 0x158, 0x1F8, 0x328
SADDLE_JOINT, JOINT_STATE = 0x1E8, 0x24                    # ride link -> joint soul to saddle; u16 bit 0: in the world
RIDEABLE_GETTER, STATUS = 0x41C, 0x100
TAMING, UNFAMILIAR, WILD = 0x400, 0x400, 0x800             # status; rideable flags; rideable flags
CONTACTS, CONTACT_LIST, CONTACT_COUNT, CONTACT_SIZE, CONTACT_ACTOR = 0x548, 0xC, 0x1E0, 0x3C, 0x18
GROUND_POINT = 0x1D14
WARP_MGR, PENDING, PENDING_POS, PENDING_TYPE, PENDING_NAME = 0x104698F8, 0x37E, 0x380, 0x38C, 0x3D8
MAP_TYPE, MAP_NAME = 0x1054F638, 0x1054F664                # SafeStrings: the map loaded now
GATES = {"title or new game": 0x10463E6D, "0x10463E6C": 0x10463E6C, "shrine": 0x10463EC4, "0x10463ECA": 0x10463ECA}
RIDERS = {0: "nobody", 1: "Link", 2: "an enemy", 3: "an NPC"}
PROCESS = {0: "starting", 1: "awake", 2: "asleep", 3: "being deleted"}
BODIES = ("TgtChemical", "SensorForArea", "Riding")
FLAGS = {"owned": ("Horse_Is_LastRidden_Owned", "bool"), "saved riding": ("Horse_IsRide", "bool"),
         "PSavePosNotUpdate": ("PSavePosNotUpdate", "bool"),
         "PlayerUpdateOnlyBottomComebackPos": ("PlayerUpdateOnlyBottomComebackPos", "bool"),
         "save position": ("PlayerSavePos", "vector3f"), "medallion": ("WarpDLC_DestPos", "vector3f")}
FLAG_REFRESH = 60                                          # frames a flag's address is kept
# player word, bit, what it is; a fall does not start while one is on (after that the ground under him is measured)
NO_FALL = ((0x8DC, 0x2, "jumping or in the air"), (0x8DC, 0x40, "+0x8DC 0x40"), (0x8DC, 0x80, "+0x8DC 0x80"),
           (0x8E0, 0x200000, "+0x8E0 0x200000"), (0x8DC, 0x400, "+0x8DC 0x400"), (0x8E0, 0x10000, "+0x8E0 0x10000"),
           (0x8E0, 0x800000, "+0x8E0 0x800000"), (0x8DC, 0x4000000, "+0x8DC 0x4000000"),
           (0x8DC, 0x80000, "ragdoll"), (0x8EC, 0x1, "standing on something"), (0x894, 0x10000, "+0x894 0x10000"),
           (0x844, 0x100000, "+0x844 0x100000"))
BLOCKERS = ((0x844, 0x400000, "+0x844 0x400000"), (0x8E0, 0x100, "+0x8E0 0x100"), (0x854, 0x20000000, "+0x854 bit 29"),
            (0x8DC, 0x80000, "ragdoll"), (0x8D4, 0x8, "+0x8D4 0x8"))
OPEN, OPEN_RIDING = 0x20000, 0x40000                       # +0x844


def linked(address):
    """The actor a process link {unit, id} points to, or 0."""
    unit, identity = u32(address), u32(address + 4)
    if not unit or identity == 0xFFFFFFFF or not valid(unit + 0x3C, 8) or u32(unit + 0x3C) != identity:
        return 0
    actor = u32(unit + 0x40)
    return actor if valid(actor, 0x228) else 0


def joint_state(ride):
    """The joint that ties the soul to the saddle (FUN_02D4775C adds it, FUN_02D474F0 removes it only while the bind byte
    says bound): True in the physics world, False out of it, None without one."""
    joint = u32(ride + SADDLE_JOINT)
    return bool(u16(joint + JOINT_STATE) & 1) if valid(joint, 0x28) else None


def place(values):
    return tuple(values) if values and all(math.isfinite(v) and abs(v) < 1e6 for v in values) else None


def paused(actor):
    """Whether a running event has stopped this actor (who is no part of it)."""
    return bool(u32(actor + PAUSED) & PAUSED_BIT)


def horse(actor):
    """What the glitch needs to know of a horse, or None."""
    if not actor:
        return None
    function = u32(u32(actor + 0xE8) + RIDEABLE_GETTER)
    steps = game.parse_getter(function)
    rideable = game.follow_steps(actor, steps) if steps else 0
    if rideable and steps[-1][0] == "lwz":
        rideable = u32(rideable)
    known = bool(rideable) and valid(rideable, 0x110)
    status, flags = (u32(rideable + STATUS), u32(rideable)) if known else (0, 0)
    return dict(actor=actor, name=read_name(actor), state=PROCESS.get(memory.read_u8(actor + 0x54), "?"),
                rider=RIDERS.get(status & 0xFF, "?") if known else "?", taming=bool(status & TAMING),
                wild=bool(flags & WILD) if known else None, familiar=not flags & UNFAMILIAR if known else None,
                paused=paused(actor), position=lockedstate.position_of(actor))


def horse_text(entry):
    if entry is None:
        return "none"
    nature = {True: "wild", False: "gentle", None: "?"}[entry["wild"]]
    return (f"{entry['name']} @{entry['actor']:08X} ({nature}, {entry['state']}, ridden by {entry['rider']}"
            + (", TAMING" if entry["taming"] else "") + ")")


def partner_name(link):
    """The actor Link is updated after, as "name @address", or ""."""
    actor = u32(link + PARTNER)
    return f"{read_name(actor)} @{actor:08X}" if valid(actor, 0x228) else ""


def standing_on(link):
    """(how many contacts, names of the actors under him)."""
    holder = u32(link + CONTACTS)
    contacts = u32(holder + CONTACT_LIST) if holder else 0
    if not contacts or not valid(contacts, CONTACT_COUNT + 4):
        return 0, ()
    count = u32(contacts + CONTACT_COUNT)
    if count > 8:
        return 0, ()
    actors = [linked(contacts + CONTACT_SIZE * i + CONTACT_ACTOR) for i in range(count)]
    return count, tuple(read_name(a) if a else "the world" for a in actors)


class MoonJump:
    """read() once a frame: everything the write-up names, or None while Link is not loaded."""

    def __init__(self):
        self.soul, self.physics = soul.Soul(), LinkPhysics()
        self.addresses, self.looked = {}, None

    def flags(self, frame):
        if self.looked is None or frame - self.looked >= FLAG_REFRESH or frame < self.looked:
            self.addresses = {key: game.flag_address(*flag) for key, flag in FLAGS.items()}
            self.looked = frame
        found = {}
        for key, (_name, kind) in FLAGS.items():
            at = self.addresses[key][0] if self.addresses.get(key) else 0
            size = 1 if kind == "bool" else 12
            if not at or not memory.is_valid_address(at, size):
                found[key] = None
            else:
                found[key] = bool(memory.read_u8(at)) if kind == "bool" else place(game.floats(at, 3))
        return found

    def read(self, frame):
        info = game.pointer(game.PLAYER_INFO)
        link = u32(info + 0x30) if info else 0
        controller = u32(u32(link + lockedstate.PHYSICS) + lockedstate.MAIN_BODY) if valid(link, 0x2600) else 0
        if not controller or not valid(controller, 0x100):
            return None
        ride, flags = link + RIDE_LINK, self.flags(frame)
        riding = bool(u16(ride + RIDE_FLAGS) & lockedstate.RIDING)
        manager = u32(HORSE_MGR)
        in_world, _adding = lockedstate.body_state(controller)
        words = {offset: u32(link + offset) for offset in (0x840, 0x844, 0x848, 0x854, 0x894, 0x8D4, 0x8DC, 0x8E0,
                                                            0x8E4, 0x8E8, 0x8EC)}
        chemical = u16(link + lockedstate.CHEMICAL)
        no_fall = [text for offset, bit, text in NO_FALL if words[offset] & bit]
        no_fall += ["riding"] * riding + ["frozen or shocked"] * bool(chemical & 0x18)
        blocked = [text for offset, bit, text in BLOCKERS if words[offset] & bit]
        blocked += ["flag PSavePosNotUpdate"] * bool(flags["PSavePosNotUpdate"])
        is_open = bool(words[0x844] & OPEN)
        if not is_open and not blocked:                    # what is left: FUN_02D635FC's checks not read here
            blocked = ["not on the ground and not riding, or a map check"]
        count, under = standing_on(link)
        warp, parts = u32(WARP_MGR), self.soul.update(frame) or {}
        self.physics.search(frame)
        bodies = {name: None for name in BODIES}
        for entity, (_group, name) in self.physics.bodies.items():
            if name in bodies and valid(entity, 0x1C0):
                bodies[name] = dict(position=place(transform(entity)[1]), in_world=bool(u32(entity + 8)))
        event = lockedstate.eventpanel.running()
        return dict(
            link=link, paused=paused(link), riding=riding, mount=horse(linked(ride + 8)), bound_to=horse(linked(ride + BIND_HORSE)),
            saddle_joint=joint_state(ride), bind_in_use=bool(u32(link + BIND_IN_USE)), partner=partner_name(link), bind_byte=memory.read_u8(ride + BIND_BYTE),
            registered=horse(linked(manager + REGISTERED)) if manager else None,
            last_ridden=horse(linked(manager + LAST_RIDDEN)) if manager else None,
            flags=flags, words=words, body_in_world=in_world, controller_state=u32(u32(controller + 0x14) + 0x10),
            no_fall=tuple(no_fall), contacts=count, under=under, save_open=is_open,
            save_riding=bool(is_open and words[0x844] & OPEN_RIDING and riding),
            save_forced=bool(is_open and words[0x844] & OPEN_RIDING and not riding), blocked=() if is_open else tuple(blocked),
            ground_point=place(game.floats(link + GROUND_POINT, 3)),
            gates=tuple(name for name, at in GATES.items() if valid(at & ~3) and memory.read_u8(at)),
            map=(game.text(MAP_TYPE), game.text(MAP_NAME)),
            saved_map=(game.flag_text("PlayerSavePosMapType"), game.flag_text("PlayerSavePosMapName"))
            if frame % 15 == 0 or self.looked == frame else None,
            pending=bool(warp and valid(warp, 0x430) and memory.read_u8(warp + PENDING)),
            pending_map=(game.text(warp + PENDING_TYPE), game.text(warp + PENDING_NAME))
            if warp and valid(warp, 0x430) else ("", ""),
            pending_position=place(game.floats(warp + PENDING_POS, 3)) if warp and valid(warp, 0x430) else None,
            position=parts.get("position"), body=parts.get("body"), model=parts.get("model"), bodies=bodies,
            classes=tuple(row[0] for row in lockedstate.ai_path(link)), event=lockedstate.event_text(event))


def two_horses(now):
    """Horses marked as ridden by Link: two of them is the glitch."""
    found = {entry["actor"]: entry for entry in (now["mount"], now["bound_to"], now["registered"], now["last_ridden"])
             if entry is not None and entry["rider"] == "Link"}
    return list(found.values())


def stages(now):
    """The stages of docs/BotW/Glitches/MoonJumpGlitch.md that hold now."""
    found = []
    mount, bound = now["mount"], now["bound_to"]
    if now["riding"] and mount is not None and mount["taming"]:
        found.append("TAMING, get-off step will be " + ("SKIPPED" if now["flags"]["owned"] else "done"))
    if len(two_horses(now)) > 1:
        found.append("TWO HORSES")
    if now["bind_in_use"] and (not now["riding"] or (bound and mount and bound["actor"] != mount["actor"])):
        found.append("MODEL BOUND TO THE OTHER HORSE")
    if "PlayerRideHorse" not in now["classes"] and "PlayerNormal" in now["classes"]:
        if now["riding"]:
            found.append("RIDING BIT STUCK")
        if now["bind_in_use"]:
            found.append("BIND STUCK")
    if now["pending"] and now["pending_map"] != now["map"]:
        found.append("OLD MAP PENDING")
    return found
