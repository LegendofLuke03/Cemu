"""Read-only probe for the Rotation Bug (Boomerang Curse; docs/BotW/Glitches/RotationBug.md). Writes
<scripting data folder>/botw/rotation_bug.txt.

Every frame it reads the Havok state of every rigid body in the physics world (world 0: its fixed island and every
active and inactive island, as botw.livecollision reaches it) within RADIUS of Link: position, orientation, speed,
spin, inverse inertia and mass, motion type. Each body is labelled with its actor (from the live actor list, else
"near <the nearest actor>") and its names (Havok's +0x78, the game's RigidBody name). Run 1 used the live actors'
bodies only and missed the elevator, the boomerang, chests and the water. It writes a line when a body's state
changes kind:

  RESET   speed and spin are both exactly (1, 0, 0): the physics engine's own check (FUN_040CCB88) found the body's
          speed or spin over 1e6 or not a number and replaced both (docs/BotW/Glitches/RagdollLock.md). The line also has the
          values the frame before, which show what blew up.
  NAN     a value of the body is not a number (position, orientation, speed, spin, inertia)
  FAST    speed over 100 m/s or spin over 50 rad/s
  QUAT    the orientation quaternion is no longer of length 1
  SHAKE   it moved back and forth over the last 10 frames (over 30 cm in all, under a third of that net)
  HIDDEN  a value the other kinds do not show is not a number: any float of the Havok body from +0x88 to +0x240
          (material, motion: swept transform, centre of mass, delta angle, damping, deactivation, ...) or of the
          game's own motion object for the body (hkpRigidBody +0x0C -> ksys RigidBody, +0x80 -> its motion accessor,
          +0x00 to +0xA0: the game's copies of speed and spin, mass, buoyancy, magnesis mass factor, a pending
          transform). The line names the offsets.
  CONTACT a value of the body's contacts is not a number. Havok keeps a list of the bodies a body touches
          (hkpLinkedCollidable collisionEntries, body +0x60: {agent entry, partner collidable}). For each pair the
          probe reads the agent entry (0xA0 bytes), every block it points to (0x100 bytes; the contact manager among
          them) and the contact atom found there (numContactPoints at +4, max at +0xC, the points from +0x30:
          position, separating normal, distance; taken as an atom only with unit normals and points within 10 m of
          the body). Since run 5 the contact manager (agent +0x8, vtable 0x1040A1A8) is also read directly: its
          contact atom (manager +0x3C, size at +0x40) is scanned whole and named by field ("friction data",
          "point 1 impulse", ...; run 6 found the curse there). The pair's constraint modifiers (manager +0x54,
          a chain of hkpModifierConstraintAtom: mass changer, viscous surface, ...) are named in the touching
          list, with any not-a-number or infinite value; the game puts a mass changer on two loose bodies that
          touch (setMagneMassScalingForContact) and a viscous surface on water. The line names the partner and the
          path: "agent+0x40", "agent+0x8>+0x54" (a block agent +0x8
          points to, at +0x54), "agent+0x8>+0x30>point 1 normal".
HIDDEN and CONTACT count only the not-a-number a calculation makes (0x7FC00000 / 0xFFC00000): other NaN bit patterns
are integers (-1, -2, ...), which run 4 found in every block. NAN lines give the raw bits of speed and spin, to check
that the game's are of that kind.
  ok      back to none of these

WATCH lines, every frame, for each loose small object (contact layer 1, EntitySmallObject: the boomerang once it
falls loose): for its pair with the water and each pair with contact points, the points, the deepest one, and the
solver's kept values: impulse and solver data per point, and the pair's friction data. They show those values just
before they break (run 9 and 10: on the frame the boomerang, deep in the water, first touches a loose object).

A RESET, NAN or CONTACT line also lists what the body touches ("touching: <partner> 2 points 0.01 m"). While a body
is in one of those it gets a TRACK line every 10 frames. D-pad Down writes MARK and a TABLE of every body
within 15 m, each with what it touches, and DUMP lines: the raw bytes of the contact data of the bodies within 5 m
(each agent entry and every block it points to), to map the contact manager (use it right when the boomerang freezes, when something starts to shake, when a door starts to move).
Water bodies (a name with "Water": BoxWater and the like) near Link are listed when they come and go.

Offsets (hkpRigidBody, USA v208): +0x08 world, +0xE8 motion type (1-3 dynamic, 4 keyframed, 5 fixed), +0xF0 rotation
(3 columns), +0x120 position, +0x130 / +0x140 centre of mass (swept), +0x150 / +0x160 orientation quaternions,
+0x1A0 inverse inertia (x, y, z) and inverse mass (w), +0x1B0 speed, +0x1C0 spin. Position, speed and spin are
used by the menu and earlier probes; the rest follows Havok's hkMotionState layout and is checked by the numbers
(quaternions of length 1, 1 / mass of known objects)."""
import math
import struct
import time

from cemu import controller as pad_buttons, event, memory
from ww import paths
from ww.menu import read_pad
from botw import actors, game, livecollision

RIGID_VTABLE = 0x10409FA8
ACCESSOR, ACCESSOR_SIZE = 0x80, 0xA0     # ksys RigidBody -> motion accessor (the game's copies; RagdollLock.md)
LABEL_FRAMES = 60                        # labels are worked out again this often (a freed body's address is reused)
CONTACT_MGR_VTABLE = 0x1040A1A8          # hkpSimpleConstraintContactMgr (run 5 dumps): its bodies at +0x58 / +0x5C,
MGR_ATOM, MGR_ATOM_SIZE = 0x3C, 0x40     # the contact atom (contact points) pointer and its size in bytes
MGR_MODIFIERS = 0x54                     # the contact constraint (manager +0x44) -> m_constraintModifiers
MODIFIER_SIZE = 0x60
SMALL_LAYER, WATER_LAYER = 1, 6          # contact layers (collidable +0x1C, body +0x2C, low 5 bits)
MODIFIERS = {31: "soft contact", 32: "mass changer", 33: "viscous surface", 34: "moving surface",
             35: "ignore constraint", 36: "centre of mass changer"}   # hkpConstraintAtom types (Havok reflection)
CONTACTS, MAX_CONTACTS = 0x60, 32        # hkpLinkedCollidable collisionEntries (32-bit layout of Havok's reflection)
AGENT_SIZE, FOLLOW_SIZE, ATOM_HEAD = 0xA0, 0x100, 0x30
CONTACT_RADIUS, MAX_FOLLOW, MAX_DUMPS = 20.0, 12, 40   # contacts are read for bodies this close; pointers followed per agent
LIST_FRAMES = 10                         # the world's body list is read again this often (bodies come and go)

RADIUS, TABLE_RADIUS, DUMP_RADIUS, MAX_BODIES = 40.0, 15.0, 5.0, 400
BLOCK = 0x240
DOWN = pad_buttons.BUTTONS["Down"]
MOTIONS = {0: "invalid", 1: "dynamic", 2: "dynamic-sphere", 3: "dynamic-box", 4: "keyframed", 5: "fixed",
           6: "thin-box", 7: "character"}
WATER_WORDS = ("Water",)
MAX_LINES = 200000
S = dict(live=None, frame=0, down=False, state={}, history={}, prev={}, lines=0, out=None, water=frozenset(),
         start=time.time(), bodies=[], labels={})


def u32(address):
    return memory.read_u32(address) if address and address % 4 == 0 and memory.is_valid_address(address, 4) else 0


def pointers(address, count):
    if not (0 < count < 50000 and address and memory.is_valid_address(address, 4 * count)):
        return ()
    return struct.unpack(f">{count}I", memory.read_bytes(address, 4 * count))


def world_bodies():
    """Every hkpRigidBody of world 0: the fixed island, then the active and inactive islands."""
    world = livecollision.entity_world()
    if not world or not memory.is_valid_address(world, 0x40):
        return []
    islands = [u32(world + 0x20)]
    for at in (0x28, 0x34):
        islands += pointers(u32(world + at), u32(world + at + 4))
    bodies = []
    for island in islands:
        if island and memory.is_valid_address(island, 0x60):
            bodies += pointers(u32(island + 0x4C), u32(island + 0x50))
    bodies = [body for body in dict.fromkeys(bodies) if body and body % 4 == 0]
    tables = memory.read_u32_many(bodies) if bodies else []
    return [body for body, table in zip(bodies, tables) if table == RIGID_VTABLE]


def label(body, position, live):
    """'<actor> / <Havok name> / <RigidBody name>', kept while the body stays in the list."""
    known = S["labels"].get(body)
    if known is not None:
        return known
    owner = next((item.name for item in live.items if body in (item.bodies or ())), None)
    if owner is None and live.items and finite(position):
        item = min(live.items, key=lambda i: math.dist(i.position, position))
        owner = f"near {item.name or '?'}" if math.dist(item.position, position) < 4.0 else "?"
    text = f"{owner or '?'} / {livecollision.body_name(body) or '-'} / {live.body_name(body) or '-'}"
    S["labels"][body] = text
    return text


def log(text):
    if S["lines"] >= MAX_LINES:
        return
    S["lines"] += 1
    if S["out"] is None:
        S["out"] = open(paths.ensure("botw") / "rotation_bug.txt", "w", encoding="utf-8")
    S["out"].write(text + "\n")
    if S["lines"] == MAX_LINES:
        S["out"].write("(line limit reached: the log stops here)\n")


def finite(values):
    return all(v == v and abs(v) != math.inf for v in values)


def length(v):
    return math.sqrt(sum(x * x for x in v))


def vec(v):
    return "(" + " ".join(f"{x:.4g}" for x in v) + ")"


def decode(raw):
    """The fields of a body block (hkpRigidBody from +0x00), or None when too short."""
    if raw is None or len(raw) < BLOCK:
        return None
    f = lambda at, n=3: struct.unpack_from(f">{n}f", raw, at)                     # noqa: E731
    return dict(bits=raw[0x1B0:0x1BC].hex() + " " + raw[0x1C0:0x1CC].hex(), layer=raw[0x2F] & 0x1F,
                world=struct.unpack_from(">I", raw, 0x08)[0], motion=raw[0xE8], position=f(0x120),
                com=f(0x140), quaternion=f(0x160, 4), quaternion0=f(0x150, 4), inverse=f(0x1A0, 4),
                speed=f(0x1B0), spin=f(0x1C0))


def made_nan(word):
    """A not-a-number a calculation makes (0/0, inf - inf, ...): the default quiet NaN, 0x7FC00000 or 0xFFC00000.
    Other NaN bit patterns are almost always integers (-1, -2, 0xFFFF0000, ...): run 4 found them everywhere."""
    return word & 0x7FFFFFFF == 0x7FC00000


def infinite(word):
    return word & 0x7FFFFFFF == 0x7F800000


def modifier_chain(first):
    """[(address, type, bytes), ...]: the modifier atoms of a contact constraint, following each one's child
    (hkpModifierConstraintAtom: type +0, child +0x14 on 32 bits) while it is a modifier."""
    chain, at = [], first
    while heap_pointer(at) and len(chain) < 4 and memory.is_valid_address(at, MODIFIER_SIZE):
        raw = memory.read_bytes(at, MODIFIER_SIZE)
        kind = struct.unpack_from(">H", raw, 0)[0]
        if kind not in MODIFIERS:
            break
        chain.append((at, kind, raw))
        at = struct.unpack_from(">I", raw, 0x14)[0]
    return chain


def modifier_notes(chain):
    """'mass changer [not-a-number +0x20, infinite +0x24]', ... for a pair's modifiers."""
    notes = []
    for _, kind, raw in chain:
        bad = [f"not-a-number +0x{at:X}" for at in nans(raw, 0x18)]
        bad += [f"infinite +0x{at:X}" for at in range(0x18, len(raw) - 3, 4)
                if infinite(struct.unpack_from(">I", raw, at)[0])]
        notes.append(MODIFIERS[kind] + (f" [{', '.join(bad)}]" if bad else ""))
    return notes


def nans(block, start=0, end=None):
    """Offsets of the words of block that are made not-a-numbers (made_nan)."""
    end = len(block) - 3 if end is None else min(end, len(block) - 3)
    return [at for at in range(start, end, 4) if made_nan(struct.unpack_from(">I", block, at)[0])]


def hidden(raw, accessor):
    """['hk+0x130', 'acc+0x38', ...]: offsets of floats that are not a number in the Havok body (those not already
    shown) and in the game's motion accessor block."""
    shown = set(range(0x120, 0x130, 4)) | set(range(0x160, 0x170, 4)) | set(range(0x1A0, 0x1D0, 4))
    found = [f"hk+0x{at:X}" for at in nans(raw, 0x88, BLOCK) if at not in shown]
    if accessor:
        found += [f"acc+0x{at:X}" for at in nans(accessor)]
    return found


def heap_pointer(word):
    return 0x10000000 <= word < 0x80000000 and word % 4 == 0


def atom_fields(raw, offsets):
    """Names of the atom offsets (run 6 dumps, Wii U): +0x4 contact points in use, +0x6 slots, +0xA property
    stride, +0x10 info, +0x20 friction data (4 floats the solver keeps), +0x30 the slots (32 bytes: position,
    separating normal and distance), then one property block per slot (+0 impulse applied, +4 solver data)."""
    if len(raw) < ATOM_HEAD:
        return [f"atom+0x{at:X}" for at in offsets]
    count, slots = struct.unpack_from(">2H", raw, 4)
    stride = raw[0xA]
    ends = ATOM_HEAD + 32 * slots
    names = []
    for at in offsets:
        if 0x20 <= at < 0x30:
            name = "friction data"
        elif 0x10 <= at < 0x20:
            name = f"info+0x{at - 0x10:X}"
        elif ATOM_HEAD <= at < ends:
            slot = (at - ATOM_HEAD) // 32
            name = f"point {slot} {'position' if (at - ATOM_HEAD) % 32 < 16 else 'normal'}"
            name += "" if slot < count else " (free slot)"
        elif stride and ends <= at < ends + stride * slots:
            slot, part = divmod(at - ends, stride)
            name = f"point {slot} " + {0: "impulse", 4: "solver data"}.get(part, f"property+0x{part:X}")
            name += "" if slot < count else " (free slot)"
        else:
            name = f"atom+0x{at:X}"
        if name not in names:
            names.append(name)
    return names


def atom_points(atom, head, near_to):
    """[(position, normal, distance), ...] of a contact atom (hkpSimpleContactConstraintAtom), or None if head does
    not look like one: counts that fit, unit normals, positions within 10 m of near_to (the body)."""
    size, count, slots = struct.unpack_from(">3H", head, 2)
    striding = head[0xA]
    if not (0 < slots <= 64 and count <= slots and size >= ATOM_HEAD + 32 * slots and 0 < striding <= 0x80):
        return None
    if not count:
        return []
    if not memory.is_valid_address(atom + ATOM_HEAD, 32 * count):
        return None
    raw = memory.read_bytes(atom + ATOM_HEAD, 32 * count)
    points = []
    for i in range(count):
        position = struct.unpack_from(">3f", raw, 32 * i)
        normal = struct.unpack_from(">4f", raw, 32 * i + 16)
        points.append((position, normal[:3], normal[3]))
    good = [p for p in points if finite(p[0] + p[1])]
    if not good or any(abs(length(p[1]) - 1.0) > 0.05 for p in good):
        return None                             # no unit normals: not contact points
    if finite(near_to) and any(math.dist(p[0], near_to) > 10.0 for p in good):
        return None
    return points


def contacts(near, data_of, known):
    """{body: [dict(partner, agent, points, nans), ...]} for the bodies of near within CONTACT_RADIUS of Link that
    have data in data_of. Each agent entry is read once and given to both bodies of the pair. Pointers to known
    bodies (or their collidables, body + 0x10) are not followed: their own values would look like the contact's."""
    pairs, agents, pair_body = {}, {}, {}
    for body in near:
        if body not in data_of:
            continue
        head = memory.read_bytes(body + CONTACTS, 8) if memory.is_valid_address(body + CONTACTS, 8) else None
        if head is None:
            continue
        array, count = struct.unpack(">2I", head)
        if not (0 < count <= MAX_CONTACTS and array and memory.is_valid_address(array, 8 * count)):
            continue
        words = struct.unpack(f">{2 * count}I", memory.read_bytes(array, 8 * count))
        for agent, partner in zip(words[0::2], words[1::2]):
            if agent and partner - 0x10 in known:          # a partner that is a body of the world: the layout holds
                pairs.setdefault(body, []).append((agent, partner - 0x10))
                pair_body.setdefault(agent, body)
                agents[agent] = None
    if not agents:
        return {}
    blocks = dict(zip(agents, memory.read_many(list(agents), AGENT_SIZE)))
    managed = {}                                  # agent -> (atom, its bytes), through the contact manager at +0x8
    modified = {}                                 # agent -> its constraint's modifier chain
    managers = {agent: struct.unpack_from(">I", block, 8)[0] for agent, block in blocks.items() if block}
    heads_of = dict(zip(managers, memory.read_many([m if heap_pointer(m) else 0 for m in managers.values()], 0x60)))
    for agent, head in heads_of.items():
        if head is None or struct.unpack_from(">I", head, 0)[0] != CONTACT_MGR_VTABLE:
            continue
        atom, size = struct.unpack_from(">2I", head, MGR_ATOM)
        chain = modifier_chain(struct.unpack_from(">I", head, MGR_MODIFIERS)[0])
        if chain:
            modified[agent] = chain
        if heap_pointer(atom) and 0x30 <= size <= 0x1000 and memory.is_valid_address(atom, size):
            managed[agent] = (atom, memory.read_bytes(atom, size))
    follow = {}                                   # agent -> [(at, pointer)]
    for agent, block in blocks.items():
        if block is None:
            continue
        words = struct.unpack(f">{len(block) // 4}I", block)
        seen = set()
        for at, word in enumerate(words):
            if heap_pointer(word) and word not in seen and word not in known and word - 0x10 not in known:
                seen.add(word)
                follow.setdefault(agent, []).append((4 * at, word))
        follow[agent] = follow.get(agent, [])[:MAX_FOLLOW]
    targets = list(dict.fromkeys(word for items in follow.values() for _, word in items))
    followed = dict(zip(targets, memory.read_many(targets, FOLLOW_SIZE))) if targets else {}
    candidates = {}                               # atom pointer -> (target, at)
    for target, block in followed.items():
        if block is None:
            continue
        for at in range(0, len(block) - 3, 4):
            word = struct.unpack_from(">I", block, at)[0]
            if heap_pointer(word) and word not in known and word - 0x10 not in known and word not in candidates:
                candidates[word] = (target, at)
    heads = dict(zip(candidates, memory.read_many(list(candidates), ATOM_HEAD))) if candidates else {}
    result = {}
    for agent, block in blocks.items():
        if block is None:
            continue
        found, points = [f"agent+0x{at:X}" for at in nans(block, 4)], None
        if agent in managed:
            atom, raw = managed[agent]
            found += atom_fields(raw, nans(raw))
            got = atom_points(atom, raw[:ATOM_HEAD], data_of[pair_body[agent]]["position"])
            if got is not None:
                points = got
        for at, target in follow.get(agent, ()):
            inner = followed.get(target)
            if inner is None:
                continue
            found += [f"agent+0x{at:X}>+0x{inner_at:X}" for inner_at in nans(inner)]
            if points is not None:
                continue
            for atom, (owner, atom_at) in candidates.items():
                if owner != target or heads.get(atom) is None:
                    continue
                got = atom_points(atom, heads[atom], data_of[pair_body[agent]]["position"])
                if got is not None:
                    points = got
                    path = f"agent+0x{at:X}>+0x{atom_at:X}"
                    found += [f"{path}>info+0x{info:X}" for info in nans(heads[atom], 0x1C)]
                    for i, (position, normal, distance) in enumerate(got):
                        if not finite(position):
                            found.append(f"{path}>point {i} position")
                        if not finite(normal + (distance,)):
                            found.append(f"{path}>point {i} normal")
                    break
        notes = modifier_notes(modified.get(agent, []))
        found += [note for note in notes if "[" in note]                  # a broken or infinite modifier value
        result[agent] = (found, points or [], notes, managed.get(agent, (0, b""))[1], managed.get(agent, (0, b""))[0])
    out = {}
    for body, items in pairs.items():
        for agent, partner in items:
            found, points, notes, atom, at = result.get(agent, ([], [], [], b"", 0))
            out.setdefault(body, []).append(dict(body=body, partner=partner, agent=agent, points=points, nans=found,
                                                 modifiers=notes, atom=atom, atom_at=at))
            if partner in data_of and partner not in pairs:          # a partner further out: the same pair
                out.setdefault(partner, []).append(dict(body=partner, partner=body, agent=agent, points=points,
                                                        nans=found, modifiers=notes, atom=atom, atom_at=at))
    return out


def dump(frame_number, items, done):
    """DUMP lines (raw hex) of each new agent entry of items and of the first 0x100 bytes of every block it points
    to, so the contact manager's layout can be read off a run."""
    for item in items:
        agent = item["agent"]
        if agent in done or len(done) >= MAX_DUMPS:
            continue
        done.add(agent)
        block = memory.read_bytes(agent, AGENT_SIZE) if memory.is_valid_address(agent, AGENT_SIZE) else None
        if block is None:
            continue
        log(f"{frame_number} DUMP agent 0x{agent:08X} (bodies 0x{item['body']:08X} 0x{item['partner']:08X}): "
            f"{block.hex()}")
        manager = struct.unpack_from(">I", block, 8)[0]
        if heap_pointer(manager) and memory.is_valid_address(manager, 0x60) and memory.read_u32(manager) == \
                CONTACT_MGR_VTABLE:
            atom, size = memory.read_u32(manager + MGR_ATOM), memory.read_u32(manager + MGR_ATOM_SIZE)
            if heap_pointer(atom) and 0 < size <= 0x1000 and memory.is_valid_address(atom, size):
                log(f"{frame_number} DUMP atom 0x{atom:08X} size 0x{size:X}: {memory.read_bytes(atom, size).hex()}")
            for at, kind, raw in modifier_chain(memory.read_u32(manager + MGR_MODIFIERS)):
                log(f"{frame_number} DUMP modifier 0x{at:08X} {MODIFIERS[kind]}: {raw.hex()}")
        for at in range(0, AGENT_SIZE, 4):
            word = struct.unpack_from(">I", block, at)[0]
            if heap_pointer(word) and memory.is_valid_address(word, FOLLOW_SIZE):
                log(f"{frame_number} DUMP agent+0x{at:X} -> 0x{word:08X}: {memory.read_bytes(word, FOLLOW_SIZE).hex()}")


def solver_address(atom, at):
    """' (atom 0x..., point 0 solver data at 0x...)': where to put a write breakpoint in Cemu's debugger."""
    if not at or len(atom) < ATOM_HEAD:
        return ""
    count, slots = struct.unpack_from(">2H", atom, 4)
    if not count or not atom[0xA]:
        return f" (atom 0x{at:08X})"
    return f" (atom 0x{at:08X}, point 0 solver data at 0x{at + ATOM_HEAD + 32 * slots + 4:08X})"


def solver_values(atom):
    """'3 points, deepest -7.49 m, impulse (..) solver (..) friction (..)' from a contact atom's bytes."""
    if len(atom) < ATOM_HEAD:
        return "no contact data"
    count, slots = struct.unpack_from(">2H", atom, 4)
    stride = atom[0xA]
    ends = ATOM_HEAD + 32 * slots
    if not stride or len(atom) < ends + stride * count:
        return f"{count} points (no properties)"
    depths = [struct.unpack_from(">f", atom, ATOM_HEAD + 32 * i + 28)[0] for i in range(count)]
    impulses = [struct.unpack_from(">f", atom, ends + stride * i)[0] for i in range(count)]
    solver = [struct.unpack_from(">f", atom, ends + stride * i + 4)[0] for i in range(count)]
    friction = struct.unpack_from(">4f", atom, 0x20)
    deepest = f", deepest {min(depths):.3g} m" if depths else ""
    return (f"{count} points{deepest}, impulse {vec(impulses)} solver {vec(solver)} friction {vec(friction)}")


def watch(frame_number, body, data, items, text, label_of):
    """WATCH lines, every frame, for a small loose object (layer 1, EntitySmallObject: the boomerang): the solver's
    kept values of each of its pairs with contact data, and of its pairs with water (layer 6)."""
    for item in items:
        partner = item["partner"]
        layer = memory.read_u32(partner + 0x2C) & 0x1F if memory.is_valid_address(partner + 0x2C, 4) else -1
        if not item["atom"] and layer != WATER_LAYER:
            continue
        if len(item["atom"]) >= ATOM_HEAD and not struct.unpack_from(">H", item["atom"], 4)[0] \
                and layer != WATER_LAYER:
            continue
        log(f"{frame_number} WATCH {text} body 0x{body:08X} speed {vec(data['speed'])} spin {vec(data['spin'])} | "
            f"{'water' if layer == WATER_LAYER else label_of(partner)} body 0x{partner:08X}: "
            f"{solver_values(item['atom'])}{solver_address(item['atom'], item.get('atom_at', 0))}")


def touching(body, items, label_of):
    """'touching: <partner> 2 points 0.01 m, ...' and the not-a-number paths, for a log line."""
    if not items:
        return ""
    parts = []
    for item in items:
        distances = [p[2] for p in item["points"] if finite((p[2],))]
        near = f" {min(distances):.3g} m" if distances else ""
        bad = f" NOT A NUMBER {' '.join(item['nans'])}" if item["nans"] else ""
        mods = f" modifiers: {', '.join(item['modifiers'])}" if item.get("modifiers") else ""
        parts.append(f"{label_of(item['partner'])} body 0x{item['partner']:08X} {len(item['points'])} points{near}"
                     f"{mods}{bad}")
    return "  | touching: " + "; ".join(parts)


def kinds(body, data):
    """The set of problem kinds of a body this frame."""
    found = set()
    if data.get("hidden"):
        found.add("HIDDEN")
    if any(item["nans"] for item in data.get("contacts", ())):
        found.add("CONTACT")
    values = data["position"] + data["quaternion"] + data["speed"] + data["spin"] + data["inverse"]
    if not finite(values):
        found.add("NAN")
    if not data["world"]:                      # parked out of the physics world: nothing moves it, only NAN counts
        return found
    if data["speed"] == (1.0, 0.0, 0.0) and data["spin"] == (1.0, 0.0, 0.0):
        found.add("RESET")
    elif finite(data["speed"] + data["spin"]) and (length(data["speed"]) > 100 or length(data["spin"]) > 50):
        found.add("FAST")
    q = length(data["quaternion"])
    if finite(data["quaternion"]) and q > 0 and abs(q - 1.0) > 1e-3:
        found.add("QUAT")
    history = S["history"].setdefault(body, [])
    history.append(data["position"])
    del history[:-11]
    if len(history) == 11 and finite(sum(history, ())):
        travelled = sum(math.dist(a, b) for a, b in zip(history, history[1:]))
        net = math.dist(history[0], history[-1])
        if travelled > 0.3 and net < travelled / 3:
            found.add("SHAKE")
    return found


def describe(body, data, text):
    q = length(data["quaternion"]) if finite(data["quaternion"]) else math.nan
    inverse = data["inverse"]
    extra = f" hidden not-a-number: {' '.join(data['hidden'])}" if data.get("hidden") else ""
    if data.get("bits") and not finite(data["speed"] + data["spin"]):
        extra += f" speed/spin bits {data['bits']}"
    return (f"{text} body 0x{body:08X} {MOTIONS.get(data['motion'], data['motion'])}{extra}"
            f"{'' if data['world'] else ' (out of the world)'} at {vec(data['position'])} speed {vec(data['speed'])} "
            f"spin {vec(data['spin'])} |q| {q:.5f} q {vec(data['quaternion'])} inverse inertia {vec(inverse[:3])} "
            f"1/mass {inverse[3]:.4g}")


@event.on_frameadvance
def frame():
    S["frame"] += 1
    frame_number = S["frame"]
    link = game.player_position()
    if link is None:
        return
    live = S["live"]
    if live is None:
        live = S["live"] = actors.Actors(every=10)
        log(f"Rotation Bug probe started {time.strftime('%Y-%m-%d %H:%M:%S')}, Link at {vec(link)}, "
            f"radius {RADIUS} m. Frames are counted from the probe's start.")
    live.update()
    if frame_number % LABEL_FRAMES == 1:
        S["labels"] = {}
    if frame_number % LIST_FRAMES == 1 or not S["bodies"]:
        S["bodies"] = world_bodies()
        kept = set(S["bodies"])
        S["labels"] = {body: text for body, text in S["labels"].items() if body in kept}
    bodies = S["bodies"]
    places = memory.read_many([body + 0x120 for body in bodies], 12) if bodies else []
    near = []
    for body, raw in zip(bodies, places):
        if raw is None:
            continue
        at = struct.unpack(">3f", raw)
        if not finite(at) or math.dist(at, link) <= RADIUS:
            near.append(body)
    near = near[:MAX_BODIES]
    raws = memory.read_many(near, BLOCK) if near else []
    users = memory.read_u32_many([body + 0x0C for body in near]) if near else []
    tables = memory.read_u32_many([user + ACCESSOR if user else 0 for user in users]) if near else []
    accessors = memory.read_many([table if table and table % 4 == 0 else 0 for table in tables],
                                 ACCESSOR_SIZE) if near else []
    pad = read_pad()["buttons"]
    pressed = bool(pad & DOWN) and not S["down"]
    S["down"] = bool(pad & DOWN)
    if pressed:
        log(f"{frame_number} MARK (D-pad Down), Link at {vec(link)}")
    decoded = {}
    for body, raw, accessor in zip(near, raws, accessors):
        data = decode(raw)
        if data is not None:
            data["hidden"] = hidden(raw, accessor)
            decoded[body] = data
    close_by = {body: data for body, data in decoded.items()
                if not finite(data["position"]) or math.dist(data["position"], link) <= CONTACT_RADIUS}
    touches = contacts(list(close_by), decoded, set(bodies))
    names = lambda partner: (label(partner, S["prev"][partner]["position"], live)   # noqa: E731
                             if partner in S["prev"] else
                             f"far {livecollision.body_name(partner) or '-'} / {live.body_name(partner) or '-'}")
    seen, water, dumped = set(), set(), set()
    for body in near:
        data = decoded.get(body)
        if data is None:
            continue
        data["contacts"] = touches.get(body, [])
        if data["layer"] == SMALL_LAYER and data["motion"] in (1, 2, 3) and data["contacts"]:
            watch(frame_number, body, data, data["contacts"], label(body, data["position"], live), names)
        seen.add(body)
        text = label(body, data["position"], live)
        if any(word in text for word in WATER_WORDS):
            water.add((body, text))
        found = kinds(body, data)
        before = S["state"].get(body, frozenset())
        previous = S["prev"].get(body)
        if found != before:
            kind = " ".join(sorted(found)) or "ok"
            extra = ""
            if "RESET" in found and previous is not None:
                extra = f"  | frame before: speed {vec(previous['speed'])} spin {vec(previous['spin'])}"
            if found & {"RESET", "NAN", "CONTACT"}:
                extra += touching(body, data["contacts"], names)
            log(f"{frame_number} {kind}: {describe(body, data, text)}{extra}")
            S["state"][body] = frozenset(found)
        elif found and frame_number % 10 == 0:
            log(f"{frame_number} TRACK {' '.join(sorted(found))}: {describe(body, data, text)}")
        close = not finite(data["position"]) or math.dist(data["position"], link) <= TABLE_RADIUS
        if pressed and close:
            log(f"{frame_number} TABLE {' '.join(sorted(found)) or 'ok'}: {describe(body, data, text)}"
                f"{touching(body, data['contacts'], names)}")
            if math.dist(data["position"], link) <= DUMP_RADIUS if finite(data["position"]) else False:
                dump(frame_number, data["contacts"], dumped)
        S["prev"][body] = data
    water = frozenset(water)
    if water != S["water"]:
        for body, text in sorted(water - S["water"], key=lambda pair: pair[1]):
            data = S["prev"].get(body)
            log(f"{frame_number} WATER near: {describe(body, data, text) if data else text}")
        for body, text in sorted(S["water"] - water, key=lambda pair: pair[1]):
            log(f"{frame_number} WATER gone: {text} body 0x{body:08X}")
        S["water"] = water
    for body in list(S["state"]):                                   # bodies that left the radius or the game
        if body not in seen:
            S["state"].pop(body)
            S["history"].pop(body, None)
            S["prev"].pop(body, None)
    if frame_number % 300 == 0:
        counts = {}
        for kinds_now in S["state"].values():
            for kind in kinds_now:
                counts[kind] = counts.get(kind, 0) + 1
        log(f"{frame_number} SUMMARY {len(near)} bodies within {RADIUS:.0f} m of {len(bodies)} in the world, "
            f"Link at {vec(link)}" + "".join(f", {kind} {n}" for kind, n in sorted(counts.items())))
    if S["out"] is not None and frame_number % 60 == 0:
        S["out"].flush()


@event.on_stop
def stop():
    if S["out"] is not None:
        log(f"stopped after {S['frame']} frames")
        S["out"].close()
        S["out"] = None
