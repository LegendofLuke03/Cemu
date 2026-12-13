"""Checks the BotW menu's run-time layouts on the running game (USA v208) and writes what it found to
<scripting data folder>/botw/probe.json every 2 seconds: game state, process count, Link's matrix offset, actor
names and positions near Link, rigid body paths and shape kinds, and the map object hash path. Read only."""
import json
import time

from cemu import event
from ww import paths
from botw import actors, game, state, world

LIVE = actors.Actors(every=30)
STATE = state.GameState()
WORLD = world.World(__import__("botw.assets", fromlist=["DECODE"]).DECODE, {})
SUPPORTED = game.supported()


def diagnostics(position):
    """Raw memory around the structures the discovery depends on (fixed reads; nothing is written)."""
    import struct
    from cemu import memory
    raw = {}
    mgr = memory.read_u32(actors.PROC_MGR) if memory.is_valid_address(actors.PROC_MGR, 4) else 0
    raw["mgr"] = f"{mgr:08X}"
    if mgr and memory.is_valid_address(mgr, 0x200):
        data = memory.read_bytes(mgr, 0x200)
        raw["mgr_words"] = [f"+{i:03X} " + " ".join(f"{w:08X}" for w in struct.unpack_from(">4I", data, i))
                            for i in range(0, 0x200, 16)]
        count, base = struct.unpack_from(">iI", data, 0x64)
        if memory.is_valid_address(base, 0x180):
            group = memory.read_bytes(base, 0x180)
            raw["group0"] = [" ".join(f"{w:08X}" for w in struct.unpack_from(">4I", group, i))
                             for i in range(0, 0x180, 16)]
    info = game.pointer(game.PLAYER_INFO)
    link = info and game.pointer(info + 0x30)
    raw["link"] = f"{link:08X}" if link else None
    if link and position and memory.is_valid_address(link, 0x4000):
        blob = memory.read_bytes(link, 0x4000)
        raw["link_head"] = memory.read_bytes(link, 0x40).hex()
        matches = []
        for at in range(0, 0x4000 - 4, 4):
            if abs(struct.unpack_from(">f", blob, at)[0] - position[0]) < 1.0:
                around = struct.unpack_from(">12f", blob, max(0, at - 12))
                matches.append(f"+{at:X}: " + " ".join(f"{v:.3f}" for v in around))
        raw["link_x_matches"] = matches[:24]
        raw["link_words"] = [f"+{i:03X} " + " ".join(f"{w:08X}" for w in struct.unpack_from(">4I", blob, i))
                             for i in range(0, 0x100, 16)]
        raw["bodies"] = body_candidates(link)
    return raw


def body_candidates(actor):
    """Pointers up to three levels from Link whose +0x18 points 0xC0-0x140 bytes into themselves (hkpCdBody.m_motion)."""
    import struct
    from cemu import memory
    found, seen = [], set()
    frontier = [((), actor, 0x800)]
    for depth in range(3):
        following = []
        for path, base, size in frontier:
            if not actors.valid(base, size):
                continue
            words = struct.unpack(f">{size // 4}I", memory.read_bytes(base, size))
            for index, target in enumerate(words):
                if target in seen or not actors.valid(target, 0x140):
                    continue
                seen.add(target)
                head = struct.unpack(">8I", memory.read_bytes(target, 0x20))
                delta = head[6] - target
                step = path + (4 * index,)
                if 0xC0 <= delta <= 0x140:
                    shape = head[4]
                    kind = memory.read_u8(shape + 8) if actors.valid(shape, 0x10) else None
                    found.append(dict(path=[hex(o) for o in step], body=hex(target), delta=hex(delta),
                                      parent=hex(head[7]), shape=hex(shape), kind=kind))
                elif depth < 2 and len(seen) < 3000:
                    following.append((step, target, 0x100 if depth == 0 else 0x80))
        frontier = following
    return found[:40]


GROUND_LOG = []
MATERIAL_LOG = []
GROUND = None


def material_like(word):
    """A word shaped like a Havok material mask: a material 1-35, floor < 13, wall < 10, nothing above bit 28."""
    return 0 < word & 0x3F < 36 and (word >> 10 & 0x1F) < 13 and (word >> 15 & 0x1F) < 10 and word < 0x20000000


def material_sample():
    """Every material-shaped word in Link's actor and in the objects its first 0x800 bytes point to."""
    import struct
    from cemu import memory
    global GROUND
    if GROUND is None:
        from botw import assets, groundinfo
        GROUND = groundinfo.Ground(assets.DECODE)
    info = game.pointer(game.PLAYER_INFO)
    link = info and game.pointer(info + 0x30)
    position = game.player_position()
    if not link or not position or not memory.is_valid_address(link, 0x2800):
        return None
    static = GROUND.under(position)
    values = {}
    blob = memory.read_bytes(link, 0x2800)
    words = struct.unpack(">2560I", blob)
    for index, word in enumerate(words):
        if material_like(word):
            values[f"a+{4 * index:X}"] = word
    seen = {link}
    for index, target in enumerate(words[:0x300]):
        if target in seen or not actors.valid(target, 0x400) or abs(target - link) < 0x2800:
            continue
        seen.add(target)
        inner = struct.unpack(">256I", memory.read_bytes(target, 0x400))
        for k, word in enumerate(inner):
            if material_like(word):
                values[f"[a+{4 * index:X}]+{4 * k:X}"] = word
        for k, deeper in enumerate(inner[:0x40]):               # two pointers deep: first 0x100 bytes only
            if deeper in seen or not actors.valid(deeper, 0x200):
                continue
            seen.add(deeper)
            for m, word in enumerate(struct.unpack(">128I", memory.read_bytes(deeper, 0x200))):
                if material_like(word):
                    values[f"[[a+{4 * index:X}]+{4 * k:X}]+{4 * m:X}"] = word
        if len(seen) > 2500:
            break
    return dict(frame=STATE.frame, position=[round(v, 2) for v in position],
                static=static["word"] if static else None, static_name=f"{static['material']}/{static['sub']}"
                if static else None, values=values)


def ground_sample():
    """Every place the last valid ground could be kept, sampled now."""
    from cemu import memory
    def vec(address):
        return [round(v, 2) for v in game.floats(address, 3)] if address and memory.is_valid_address(address, 12) else None
    info = game.pointer(game.PLAYER_INFO)
    link = info and game.pointer(info + 0x30)
    sample = dict(frame=STATE.frame, link=vec(info + 0x4C) if info else None)
    if info and memory.is_valid_address(info + 0x78, 16):
        buffer, capacity, head, count = (memory.read_u32(info + 0x78), memory.read_s32(info + 0x7C),
                                         memory.read_s32(info + 0x80), memory.read_s32(info + 0x84))
        sample["ring"] = dict(capacity=capacity, head=head, count=count,
                              newest=vec(buffer + 12 * head) if 0 <= head < max(capacity, 1) else None,
                              oldest=vec(buffer + 12 * ((head + count - 1) % capacity)) if capacity > 0 else None)
    if link:
        for offset in (0x1238, 0x1D14, 0x1D20, 0x1D34):
            sample[f"p+{offset:X}"] = vec(link + offset)
    _count, rows, override, state_value = game.reset_positions()
    sample["reset"] = [[round(v, 2) for v in row[1:5]] for row in rows[:4]] + ([["...", len(rows)]] if len(rows) > 4 else [])
    if rows:
        sample["reset_last"] = [round(v, 2) for v in rows[-1][1:5]]
    sample["reset_state"] = state_value
    for name in ("PlayerSavePos", "Last_Ridden_Horse_Pos", "Horse_Pos_For_Map"):
        found = game.flag_address(name, "vector3f")
        sample[name] = vec(found[0]) if found else None
    horses = [item for item in LIVE.items if item.name.startswith(("GameRomHorse", "Animal_Horse"))]
    sample["horses"] = [[item.name, [round(v, 2) for v in item.position]] for item in horses[:3]]
    return sample


@event.on_frameadvance
def update():
    if not SUPPORTED:
        return
    STATE.update()
    position = STATE.position
    nearby = {}
    if position:
        for row in WORLD.objects_near(position[0], position[2], 150.0, 2000):
            nearby.setdefault(row[0], []).append(row)
    LIVE.update(nearby, search_steps=24)
    if STATE.frame % 30 == 15:
        sample = material_sample()
        if sample:
            MATERIAL_LOG.append(sample)
            del MATERIAL_LOG[:-600]
        if STATE.frame % 120 == 15:
            (paths.ensure("botw") / "materials.json").write_text(json.dumps(MATERIAL_LOG), encoding="utf-8")
    if STATE.frame % 10 == 0:
        GROUND_LOG.append(ground_sample())
        del GROUND_LOG[:-900]
        (paths.ensure("botw") / "ground.json").write_text(json.dumps(GROUND_LOG), encoding="utf-8") \
            if STATE.frame % 60 == 0 else None
    if STATE.frame % 120:
        return
    near = LIVE.near(position, 60.0, 40) if position else []
    report = dict(
        time=time.time(), state=STATE.rows(), strings=STATE.strings[:12], procs=len(actors.procs()),
        matrix_offset=LIVE.matrix_offset, actors=len(LIVE.items), hash_path=LIVE.hash_path,
        votes={"+".join(map(hex, k)): v for k, v in LIVE.hash_votes.items()},
        body_paths={hex(k): v for k, v in LIVE.body_paths.items()}, pending=len(LIVE.pending),
        loaded=len(LIVE.by_hash),
        near=[dict(name=item.name, address=hex(item.address), vtable=hex(item.vtable),
                   position=[round(v, 2) for v in item.position], hash=item.hash, bodies=len(item.bodies),
                   kinds=actors.shape_lines(__import__("cemu").memory.read_u32(item.bodies[0] + 0x10),
                                            *actors.body_transform(item.bodies[0]), [], [], {})
                   if item.bodies else {}) for item in near])
    report["near"] = [dict(entry, kinds={str(k): v for k, v in entry["kinds"].items()}) for entry in report["near"]]
    report["raw"] = diagnostics(position)
    (paths.ensure("botw") / "probe.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
