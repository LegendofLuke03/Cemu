"""Wind Waker HD process list (the Dolphin Inspector's Processes tab).

Every process (actors, scenes, kankyo, message boxes, cameras, overlaps, ...) is registered
in a layer. The layout below was checked in the USA v0 executable and matches GameCube:

base_process_class (fpcBs_Create 0x025DD414)
  +0x00 type id (fpcBs_MakeOfType)      +0x04 bsPcId          +0x08 proc name (s16)
  +0x0B pause flag (fpcPause_Init)      +0x0C init state      +0x0D create result
  +0x0E profile name (s16)              +0x10 profile*        +0x14 create request*
  +0x18 layer tag (layer* at +0x2C)     +0x34 line tag        +0x4C delete tag
  +0x68 priority                        +0xA8 method table*   +0xAC append data*
  +0xB0 parameters
leaf / node processes: +0xB8 subtype id; node: +0xBC node method*, +0xC0 its own layer
leafdraw subclasses: +0xC4 subtype id (actor, kankyo, message)
process_profile_definition: +0 layer, +4 list, +6 list priority, +8 proc name, +0xC method,
  +0x10 size, +0x14 heap size, +0x18 default parameters.

Lifecycle (checked in cking.rpx; the GameCube layout):
  creation queue g_fpcCtTg_Queue 0x101F39A4 {head, tail, count} (fpcCtRq_Create 0x025DDAD4 adds via
    0x025DDC18). A create request: tag node {prev +0, next +8, data +0xC}, creating flag +0x14,
    method* +0x34, bsPcId +0x3C, process* +0x40 (0 until allocated), layer* +0x44.
  deletion queue g_fpcDtTg_Queue 0x101F3A1C {head, tail, count} (fpcDtTg_ToDeleteQ 0x025DDE2C);
    the delete tag is process + 0x4C {next +8, process +0xC, layer +0x14, timer s16 +0x18}; a
    deleting process has init state 3.
Actors (fopAc_Execute 0x025D475C, fopAc_Draw 0x025D4654; fopAc method table 0x101F3088):
  condition +0x2E4: 0x2 = execute skipped last frame, 0x4 = draw skipped last frame.
  status +0x2E0: 0x20 on minimap, 0x80 skip execute when not drawn, 0x100 cull-checked draw,
    0x20000 runs during pause, 0x01000000 hide next frame, 0x04000000 boss. Execute and draw are
    also skipped while (status & stopStatus) != 0, stopStatus = *0x101F3084.
"""

from . import memory, runtime
from .actor import Actor
from .profile import require_supported

CREATE_QUEUE, DELETE_QUEUE, STOP_STATUS = 0x101F39A4, 0x101F3A1C, 0x101F3084
ACTOR_STATUS, ACTOR_CONDITION, ACTOR_CULL_TYPE = 0x2E0, 0x2E4, 0x2DB
COND_NO_EXECUTE, COND_NO_DRAW = 0x2, 0x4
STATUS_BITS = ((0x20, "On minimap"), (0x80, "No exec undrawn"), (0x100, "Cull-checked"),
               (0x400, "Freeze (GC)"), (0x2000, "Carried"), (0x20000, "Runs in pause"),
               (0x01000000, "Hide next frame"), (0x04000000, "Boss"))

MAX_LAYERS, MAX_LISTS, MAX_NODES = 512, 64, 4096

# (label, offset, type) rows shown when a process is expanded; all are editable through Apply.
BASE_FIELDS = (
    ("Type id", 0x00, "u32"), ("bsPcId", 0x04, "u32"), ("Proc name", 0x08, "s16"),
    ("Pause flag", 0x0B, "u8"), ("Init state", 0x0C, "u8"), ("Create result", 0x0D, "u8"),
    ("Profile name", 0x0E, "s16"), ("Profile", 0x10, "u32"), ("Create req", 0x14, "u32"),
    ("Layer", 0x2C, "u32"), ("Method table", 0xA8, "u32"), ("Append data", 0xAC, "u32"),
    ("Parameters", 0xB0, "u32"),
)
LEAF_FIELDS = (("Subtype +B8", 0xB8, "u32"),)
NODE_FIELDS = (("Node method", 0xBC, "u32"), ("Node layer id", 0xCC, "u32"))
DRAW_FIELDS = (("Subtype +C4", 0xC4, "u32"),)


def _actor_fields(p):
    return (("Position X", p.actor_position, "f32"), ("Position Y", p.actor_position + 4, "f32"),
            ("Position Z", p.actor_position + 8, "f32"), ("Angle X", p.actor_rotation, "s16"),
            ("Angle Y", p.actor_rotation + 2, "s16"), ("Angle Z", p.actor_rotation + 4, "s16"),
            ("Room", p.actor_room, "s8"), ("Velocity X", p.actor_velocity, "f32"),
            ("Velocity Y", p.actor_velocity + 4, "f32"), ("Velocity Z", p.actor_velocity + 8, "f32"),
            ("Speed", p.actor_speed, "f32"), ("Subtype", p.actor_subtype, "s8"))


def type_ids():
    """The boot-time type ids (0 means the game has not assigned that type yet)."""
    p = require_supported()
    return dict(leaf=memory.read_u32(p.type_leaf), node=memory.read_u32(p.type_node),
                actor=memory.read_u32(p.type_actor), kankyo=memory.read_u32(p.type_kankyo),
                msg=memory.read_u32(p.type_msg))


def classify(address, types):
    subtype = memory.read_u32(address + 0xB8)
    if types["node"] and subtype == types["node"]:
        return "scene/node"
    if types["leaf"] and subtype == types["leaf"]:
        draw = memory.read_u32(address + 0xC4)
        for kind in ("actor", "kankyo", "msg"):
            if types[kind] and draw == types[kind]:
                return kind
        return "leaf"
    return "base"


def state_name(init_state):
    return {0: "creating", 1: "created", 2: "created", 3: "deleting"}.get(init_state, f"state {init_state}")


def _walk():
    """(process address, layer id, list index), each process once, bounded and cycle-safe."""
    p = require_supported()
    out, seen_layers, seen = [], set(), set()
    layer = memory.read_pointer(p.layer_list, 0x18)
    while layer is not None and layer not in seen_layers and len(seen_layers) < MAX_LAYERS:
        seen_layers.add(layer)
        layer_id = memory.read_u32(layer + 0xC)
        lists, count = memory.read_u32(layer + 0x10), memory.read_u32(layer + 0x14)
        if count <= MAX_LISTS and memory.is_valid_address(lists, count * 0xC):
            for index in range(count):
                node, steps = memory.read_u32(lists + index * 0xC), 0
                while node and memory.is_valid_address(node - 0x18, 0xC8) and steps < MAX_NODES:
                    process = node - 0x18
                    if process in seen:
                        break
                    seen.add(process)
                    out.append((process, layer_id, index))
                    node, steps = memory.read_u32(node + 8), steps + 1
        layer = memory.read_pointer(layer + 8, 0x18)
    return out


def _queue(header, limit=MAX_NODES):
    """Tag nodes of a node_list {head, tail, count}, bounded and cycle-safe."""
    node, seen = memory.read_u32(header), []
    count = memory.read_s32(header + 8)
    while node and memory.is_valid_address(node, 0x1C) and node not in seen and len(seen) < min(max(count, 0), limit):
        seen.append(node)
        node = memory.read_u32(node + 8)
    return seen


def creating():
    """Pending create requests: [dict(request, pid, address or None, layer)]."""
    out = []
    for request in _queue(CREATE_QUEUE):
        if not memory.is_valid_address(request, 0x48):
            continue
        address = memory.read_u32(request + 0x40)
        valid = memory.is_valid_address(address, 0xC8) and memory.read_u32(address + 4) == memory.read_u32(request + 0x3C)
        layer = memory.read_pointer(request + 0x44, 0x10)
        out.append(dict(request=request, pid=memory.read_u32(request + 0x3C), address=address if valid else None,
                        layer=memory.read_u32(layer + 0xC) if layer else None,
                        busy=memory.read_u8(request + 0x14)))
    return out


def deleting():
    """Queued deletions: [dict(tag, address, pid, layer, timer)]."""
    out = []
    for tag in _queue(DELETE_QUEUE):
        address = memory.read_u32(tag + 0xC)
        if not memory.is_valid_address(address, 0xC8) or address + 0x4C != tag:
            continue
        layer = memory.read_pointer(tag + 0x14, 0x10)
        out.append(dict(tag=tag, address=address, pid=memory.read_u32(address + 4),
                        layer=memory.read_u32(layer + 0xC) if layer else None, timer=memory.read_s16(tag + 0x18)))
    return out


def actor_queue():
    """Actors in g_fopAcTg_Queue (every created actor, whatever its layer)."""
    p = require_supported()
    out, node = [], memory.read_u32(p.actor_queue)
    while node and memory.is_valid_address(node, 0x10) and len(out) < MAX_NODES:
        address = memory.read_u32(node + 0xC)
        if memory.is_valid_address(address, 0x3AC) and address not in out:
            out.append(address)
        node = memory.read_u32(node + 8)
    return out


DRAWN_KINDS = ("actor", "kankyo", "msg", "leaf", "camera")


def run_state(process, stop_status=None):
    """dict(execute, draw, ...): what the process did last frame. Every process honours its pause
    flag (+0xB: 1 execute, 2 draw); actors also report fopAc_Execute / fopAc_Draw's skips."""
    address, kind = process["address"], process["kind"]
    paused = memory.read_u8(address + 0xB)
    life = process.get("lifecycle", "active")
    out = dict(paused=paused, cond=None, status=None, stop=None, room=None, cull=None)
    if kind == "actor":
        out.update(cond=memory.read_u32(address + ACTOR_CONDITION), status=memory.read_u32(address + ACTOR_STATUS),
                   stop=memory.read_u32(STOP_STATUS) if stop_status is None else stop_status,
                   room=memory.read_s8(address + require_supported().actor_room),
                   cull=memory.read_u8(address + ACTOR_CULL_TYPE))
    if life != "active":
        out.update(execute=life, draw=life)
        return out
    draws = kind in DRAWN_KINDS
    if kind == "actor":
        cond, status = out["cond"], out["status"]
        frozen = bool(status & out["stop"])
        execute = ("paused" if paused & 1 else "frozen" if frozen
                   else "skipped" if cond & COND_NO_EXECUTE else "running")
        draw = ("paused" if paused & 2 else "frozen" if frozen
                else ("culled" if status & 0x100 else "skipped") if cond & COND_NO_DRAW
                else "hide next" if status & 0x01000000 else "drawn")
    else:
        execute = "paused" if paused & 1 else "running"
        draw = ("paused" if paused & 2 else "drawn") if draws else "-"
    out.update(execute=execute, draw=draw)
    return out


actor_state = run_state


def processes():
    """Every process as a dict (address, pid, kind, name, lifecycle, ...): registered ones in layer
    order, then actors only in the actor queue, then pending creations and queued deletions."""
    types = type_ids()
    result = []
    walked = _walk()
    known = {address for address, _layer, _list in walked}
    queued = actor_queue()
    extra = [(address, None, None) for address in queued if address not in known]   # unlayered actors
    known.update(address for address, _l, _i in extra)
    pending = {c["address"]: c for c in creating() if c["address"]}
    removing = {d["address"]: d for d in deleting()}
    extra += [(address, c["layer"], None) for address, c in pending.items() if address not in known]
    known.update(pending)
    extra += [(address, d["layer"], None) for address, d in removing.items() if address not in known]
    queued = set(queued)
    for address, layer_id, list_index in walked + extra:
        kind = "actor" if address in queued else classify(address, types)
        profile_name = memory.read_s16(address + 0x0E)
        profile = memory.read_pointer(address + 0x10, 0x1C)
        size = memory.read_u32(profile + 0x10) if profile else 0
        proc = memory.read_s16(address + 8)
        info = runtime.proc_info(proc) or {}
        name = info.get("proc") or f"profile 0x{profile_name & 0xFFFF:04X}"
        if kind == "leaf" and info.get("cls") == "camera_process_class":
            kind = "camera"
        if kind == "actor":
            try:
                name = Actor(address).label
            except RuntimeError:
                pass
        lifecycle = ("deleting" if address in removing else
                     "creating" if address in pending and memory.read_u8(address + 0x0C) == 0 else "active")
        result.append(dict(address=address, layer=layer_id, list=list_index, kind=kind, name=name,
                           lifecycle=lifecycle, request=pending.get(address), removal=removing.get(address),
                           pid=memory.read_u32(address + 4), proc=proc, proc_name=info.get("proc") or "",
                           cls=info.get("cls") or "",
                           profile_name=profile_name, profile=profile, size=size,
                           state=memory.read_u8(address + 0x0C), paused=memory.read_u8(address + 0x0B)))
    return result


def fields(process):
    """(label, address, type) rows for one process, by what its kind is known to contain."""
    p = require_supported()
    base = process["address"]
    rows = list(BASE_FIELDS)
    if process["kind"] != "base":
        rows += LEAF_FIELDS
    if process["kind"] == "scene/node":
        rows += NODE_FIELDS
    if process["kind"] in ("actor", "kankyo", "msg"):
        rows += DRAW_FIELDS
    if process["kind"] == "actor":
        rows += _actor_fields(p)
    return [(label, base + offset, kind) for label, offset, kind in rows]
