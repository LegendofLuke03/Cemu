"""Wind Waker HD Inspector: the Dolphin Inspector's tabbed row/column canvas, for Cemu.

Tabs: Processes (sub-tabs Processes - every registered process: actors, scenes, kankyo,
message boxes, other leaves, with kind, name, bsPCID, profile, layer, state and size; click one
to expand its known base_process_class / actor fields; searchable - and Player - Link's fields
with their addresses), Runtime (sub-tabs Game Info - g_dComIfG_gameInfo's save and play objects
as an expandable tree of the decomp class layouts, each field marked with how its HD placement is
known - and Globals - the HD globals the scripts use), Flags (Story Flags, Event Registers, Scene
Flags with a stage-bank drop-down, Zone Flags: green set, red clear; click a cell), Colliders (the cCcS attack, target
and push lists with types, owners and hit state), BG (registered background collision
meshes), Stage (Stage Info sub-tabs: Transition, SCLS exits, FILI, RTBL, EVNT, Events, Build)
and Heaps (sub-tabs Heaps - the game heaps and their blocks - and MSG - message status).

Canvas controls, as in the Dolphin Inspector:
  click a tab to switch, click a column header to sort (Processes), click a row to select,
  right-click a row to copy its address, scroll with the wheel.
Editable values (yellow) are edited in place: click one, type, press Enter (Escape cancels).
Section headers are folders: click one to collapse or expand it. Nothing is written to the
game except through an inline edit or a flag click. Make an in-game save first.
"""
import math
import struct

from cemu import event, gui, get_game_info
from ww import collision, colliders, flags, heap, memory, message, process, runtime, stage_info, stage_tree
from ww.actor import Actor
from ww.actors import Player
from ww.profile import require_supported

P = require_supported()

# Colours (0xAARRGGBB), the original Inspector's dark canvas palette.
BG, PANEL, ROW_ALT, SELECT = 0xFF101418, 0xFF182028, 0xFF151B21, 0xFF27445F
TXT, DIM, ACCENT, GOOD, WARN, BAD = 0xFFE6EDF3, 0xFF8B98A5, 0xFF9CE3C0, 0xFF7EE787, 0xFFFFD866, 0xFFFF7B72
TAB_H, HEAD_H, ROW_H, FOOT_H, PAD = 30, 24, 20, 24, 8
CHAR_W = 7.8          # monospace advance at 13 px, used to clip cells to their column
REFRESH_EVERY = 3     # frames between re-reading memory
# Views (one row builder and column layout each). state["tab"] is the current view.
VIEWS = ("Player", "Flags", "Colliders", "BG", "Stage", "Processes", "Heaps", "Message Manager", "Runtime")
T_PLAYER, T_FLAGS, T_COLLIDERS, T_BG, T_STAGE, T_PROCS, T_HEAPS, T_MSG, T_RUNTIME = range(9)
# Canvas tabs: (name, views). A tab with several views shows them as its sub-tabs.
TABS = (("Processes", (T_PROCS, T_PLAYER, T_MSG)), ("Runtime", (T_RUNTIME,)), ("Flags", (T_FLAGS,)), ("Colliders", (T_COLLIDERS,)),
        ("BG", (T_BG,)), ("Stage", (T_STAGE,)), ("Heaps", (T_HEAPS,)))
TAB_STEP = 98         # tab pitch on the canvas; each tab is TAB_STEP - 4 wide
SORTABLE = (T_PROCS,)
# Stage Info sub-tabs, as in the Dolphin Inspector (STB and event-script editing are not ported yet).
STAGE_SUBTABS = ("Transition", "SCLS", "FILI", "RTBL", "EVNT", "Events", "Loaded", "STB", "Build")
BG_SUBTABS = ("Meshes", "Ti Record", "DZB group", "Triangle")
FLAG_SUBTABS = ("Story Flags", "Event Registers", "Scene Flags", "Zone Flags")     # = flags.TABLES
RUNTIME_SUBTABS = ("Game Info", "Actor Globals", "Game Globals")
SUBTABS = {T_STAGE: STAGE_SUBTABS, T_BG: BG_SUBTABS, T_FLAGS: FLAG_SUBTABS, T_RUNTIME: RUNTIME_SUBTABS}
SUB_H, SUB_W = 24, 96
C_AT, C_TG, C_CO = 0xFFFF7B72, 0xFF5CA8FF, 0xFF5FD7E0
FLAG_LABEL_W, FLAG_ROW_H = 64, 66
FLAG_SET, FLAG_CLEAR, FLAG_LOCKED = 0xFF3FB950, 0xFFE5534B, 0xFF687582
FLAG_HEAD_H = 24      # section header rows in the flag grid

# Column layouts: (title, share of the canvas width). Cells are padded monospace text.
COLUMNS = {
    T_PLAYER: (("Field", 0.30), ("Value", 0.34), ("Type", 0.12), ("Address (R-click)", 0.24)),
    T_FLAGS: (),
    T_COLLIDERS: (("Types / field", 0.36), ("Owner", 0.17), ("Shape", 0.09), ("Value", 0.12),
                  ("Roles", 0.09), ("Address (R-click)", 0.17)),
    T_BG: (("Slot", 0.06), ("Kind", 0.09), ("Owner", 0.17), ("Triangles", 0.09), ("Vertices", 0.09),
           ("Flags", 0.07), ("Groups", 0.08), ("cBgW (R-click)", 0.13), ("DZB", 0.11), ("Vertices at", 0.11)),
    T_STAGE: (("Field / event", 0.30), ("Value", 0.32), ("Type / note", 0.21), ("Address (R-click)", 0.17)),
    T_HEAPS: (("Heap / block", 0.30), ("Data", 0.14), ("Size", 0.13), ("Owner", 0.23), ("Header (R-click)", 0.20)),
    T_MSG: (("Field", 0.30), ("Value", 0.34), ("Type", 0.12), ("Address (R-click)", 0.24)),
    T_RUNTIME: (("Field", 0.34), ("Value", 0.25), ("Type", 0.17), ("HD", 0.05), ("Address (R-click)", 0.19)),
    T_PROCS: (("Kind / field", 0.22), ("Name / value", 0.15), ("Execute", 0.10), ("Draw", 0.10),
              ("Lifecycle", 0.09), ("PID", 0.06), ("Layer", 0.06), ("Proc", 0.10), ("Address", 0.12)),
}

RUNTIME_LEGEND = ("HD column: ✓ offset read from HD code; GC = GameCube layout in a block HD keeps; GC? = class "
                  "size differs in HD, may be off; HD = HD-only field")

# Link's fields, in folders: (folder, label, offset from the actor, type). USA v0 offsets.
PLAYER_FIELDS = (
    ("Position", "Position X", P.actor_position, "f32"),
    ("Position", "Position Y", P.actor_position + 4, "f32"),
    ("Position", "Position Z", P.actor_position + 8, "f32"),
    ("Position", "Room", P.actor_room, "s8"),
    ("Velocity and speed", "Velocity X", P.actor_velocity, "f32"),
    ("Velocity and speed", "Velocity Y", P.actor_velocity + 4, "f32"),
    ("Velocity and speed", "Velocity Z", P.actor_velocity + 8, "f32"),
    ("Velocity and speed", "Speed (forward)", P.player_speed, "f32"),
    ("Velocity and speed", "Actor speed", P.actor_speed, "f32"),
    ("Facing and input", "Facing (angle Y)", P.actor_rotation + 2, "u16"),
    ("Facing and input", "Target facing", P.player_target_angle, "s16"),
    ("Facing and input", "Stick distance", P.player_stick_distance, "f32"),
    ("Facing and input", "Process state", P.player_proc, "u32"),
    ("Camera", "Camera index", P.player_camera_index, "s32"),
)
# Save-data status: (label, offset from the live save pointer, type).
SAVE_FIELDS = (
    ("Max health (quarters)", 0x20, "u16"),
    ("Health (quarters)", 0x22, "u16"),
    ("Rupees", 0x24, "u16"),
    ("Max magic", 0x33, "u8"),
    ("Magic", 0x34, "u8"),
)
LIMITS = {"u8": (0, 0xFF), "s8": (-0x80, 0x7F), "u16": (0, 0xFFFF), "s16": (-0x8000, 0x7FFF),
          "u32": (0, 0xFFFFFFFF), "s32": (-0x80000000, 0x7FFFFFFF)}

panel = gui.window("WWHD Inspector")
canvas = panel.canvas(900, 430)
search = panel.input_text("Search (name, PID or address)", "", group="Search")
panel.text("Click a highlighted value to edit it in place (Enter applies, Escape cancels); "
           "click a folder to collapse it; right-click a row to copy its address.", group="Search")
EDIT_COLOR = 0xFFF2CC60      # editable value cells (the Dolphin Inspector's yellow)

state = dict(tab=T_PROCS, scroll=[0] * len(VIEWS), selected=[None] * len(VIEWS), rows=[],
             columns=[], tabs=[], body_top=0, visible=1, status="", status_color=DIM, story=b"",
             bg_cache=None, sorts={T_PROCS: (5, True)}, open=set(),
             sub={T_STAGE: 0, T_BG: 0, T_FLAGS: 0, T_RUNTIME: 0}, subtabs=[], grid=[], flag_title="",
             scene_bank=None, bank_menu=False, bank_box=None, bank_items=[], collapsed=set(), editing=None,
             last_view={index: views[0] for index, (_name, views) in enumerate(TABS)})


def top_tab():
    """Index in TABS of the tab holding the current view."""
    return next(index for index, (_name, views) in enumerate(TABS) if state["tab"] in views)


def subtab_items():
    """The sub-tab strip: [(label, active, action)], action ("view", view) or ("sub", index)."""
    views = TABS[top_tab()][1]
    if len(views) > 1:
        return [(VIEWS[v], v == state["tab"], ("view", v)) for v in views]
    if state["tab"] in SUBTABS:
        return [(name, index == state["sub"][state["tab"]], ("sub", index))
                for index, name in enumerate(SUBTABS[state["tab"]])]
    return []


def read(kind, address):
    return getattr(memory, "read_" + kind)(address)


def editable(r):
    return r is not None and (r["kind"] in LIMITS or r["kind"] == "f32" or "bitfield" in r or "flagcell" in r
                              or "textfield" in r)


def show(kind, value):
    if kind == "f32":
        return f"{value:14.4f}"
    return f"{value:10d}  0x{value & 0xFFFFFFFF:X}"


def row(cells, key, address=None, kind=None, sort=None):
    return dict(cells=[str(cell) for cell in cells], key=key, address=address, kind=kind, sort=sort)


def player_rows():
    try:
        link = Player()
    except RuntimeError as error:
        return [row(["Link", str(error), "", ""], "link")]
    rows, folder = [], None
    for group, label, offset, kind in PLAYER_FIELDS:
        if group != folder:
            rows.append(section(group))
            folder = group
        address = link.base + offset
        value = read(kind, address)
        text = show(kind, value)
        if label.startswith("Facing"):
            text = f"0x{value:04X}  ({value * 360 / 65536:7.2f} deg)"
        rows.append(row([label, text, kind, f"0x{address:08X}"], label, address, kind))
    save = memory.read_pointer(P.save_pointer, 0x40)
    if save:
        rows.append(section("Save status"))
        for label, offset, kind in SAVE_FIELDS:
            address = save + offset
            rows.append(row([label, show(kind, read(kind, address)), kind, f"0x{address:08X}"], label, address, kind))
    rows.append(section("Actor"))
    rows.append(row(["Link actor", "", "ptr", f"0x{link.base:08X}"], "base", link.base))
    return rows


def sort_rows(rows, tab):
    column, descending = state["sorts"][tab]
    rows.sort(key=lambda r: (r["sort"][column] if not (isinstance(r["sort"][column], float)
                                                     and math.isnan(r["sort"][column])) else math.inf),
              reverse=descending)
    return rows


STATE_COLORS = {"creating": WARN, "deleting": BAD}


def actor_detail_rows(p, st, child):
    """An actor's execute/draw controls: the skip bits fopAc_Execute / fopAc_Draw leave, each status bit,
    cull type, stopStatus, and its create request or delete timer (all editable)."""
    a = p["address"]

    def bit(label, offset, mask, note):
        value = (memory.read_u32(a + offset) & mask) != 0
        r = child(label, f"{int(value)}  {'yes' if value else 'no'}", a + offset, None, note)
        r["bitfield"] = (a + offset, (mask & -mask).bit_length() - 1, 1, 4)
        return r

    rows = [bit("Exec skipped", process.ACTOR_CONDITION, process.COND_NO_EXECUTE, "cond 0x2, last frame"),
            bit("Draw skipped", process.ACTOR_CONDITION, process.COND_NO_DRAW, "cond 0x4, last frame"),
            child("Condition word", f"0x{st['cond']:08X}", a + process.ACTOR_CONDITION, "u32", "+0x2E4"),
            child("Status word", f"0x{st['status']:08X}", a + process.ACTOR_STATUS, "u32", "+0x2E0")]
    rows += [bit(label, process.ACTOR_STATUS, mask, f"status 0x{mask:X}") for mask, label in process.STATUS_BITS]
    rows += [child("Cull type", str(st["cull"]), a + process.ACTOR_CULL_TYPE, "u8", "+0x2DB"),
             child("stopStatus", f"0x{st['stop']:08X}", process.STOP_STATUS, "u32", "global freeze mask")]
    return rows


def process_rows():
    """Processes: every process (actors, kankyo, message, scenes, ...) with what its last frame did
    (execute / draw), its lifecycle (active, creating, deleting) and, expanded, its fields, the
    actor's execute/draw bits and its whole class tree."""
    query = search.value.strip().lower()
    stop = memory.read_u32(process.STOP_STATUS)
    rows, counts, kinds = [], dict(running=0, drawn=0, creating=0, deleting=0), {}
    for p in process.processes():
        st = process.run_state(p, stop)
        life = p["lifecycle"]
        proc = p.get("proc_name") or f"0x{p['profile_name'] & 0xFFFF:04X}"
        text = (f"{p['kind']} {p['name']} {p.get('proc_name', '')} {p.get('cls', '')} {p['pid']} "
                f"{p['address']:08x} {st['execute']} {st['draw']} {p['lifecycle']}").lower()
        if query and query not in text:
            continue
        kinds[p["kind"]] = kinds.get(p["kind"], 0) + 1
        counts["running"] += st["execute"] == "running"
        counts["drawn"] += st["draw"] == "drawn"
        if p["lifecycle"] != "active":
            counts[p["lifecycle"]] += 1
        is_open = p["address"] in state["open"]
        layer = "" if p["layer"] is None else p["layer"]
        r = row([("▼ " if is_open else "▶ ") + p["kind"], p["name"], st["execute"], st["draw"], life, p["pid"],
                 layer, proc, f"0x{p['address']:08X}"],
                f"proc-{p['address']:08X}", p["address"],
                sort=[p["kind"], p["name"].lower(), st["execute"], st["draw"], p["lifecycle"], p["pid"],
                      -1 if p["layer"] is None else p["layer"], proc.lower(), p["address"]])
        r["process"], r["state"] = p, st
        r["color"] = STATE_COLORS.get(p["lifecycle"]) or (
            GOOD if st["execute"] == "running" and st["draw"] in ("drawn", "-") else
            WARN if st["execute"] == "running" or st["draw"] == "drawn" else DIM)
        rows.append(r)
    for q in process.creating():
        if q["address"] is None and (not query or query in f"request {q['pid']} creating"):
            r = row([f"  request #{q['pid']}", "(no process yet)", "creating", "creating", "creating", q["pid"],
                     "" if q["layer"] is None else q["layer"], "", f"0x{q['request']:08X}"],
                    f"req-{q['request']:08X}", q["request"],
                    sort=["~request", "", "creating", "creating", "creating", q["pid"], -1, "", q["request"]])
            r["color"] = WARN
            rows.append(r)
            counts["creating"] += 1
    out = []
    for r in sort_rows(rows, T_PROCS):
        out.append(r)
        if "process" not in r or r["address"] not in state["open"]:
            continue
        p, st, a = r["process"], r["state"], r["address"]

        def child(label, value, address, kind, note=""):
            c = row(["    " + label, value, note or kind or "", "", "", "", "", "",
                     f"0x{address:08X}" if address else ""], f"field-{address:08X}-{label}", address, kind)
            c["color"] = DIM
            return c
        size = f"0x{p['size']:X}" if p["size"] else "?"
        out.append(child("Instance size", f"{size} bytes", 0, None, process.state_name(p["state"])))
        for label, address, kind in process.fields(p):
            value = read(kind, address)
            text = f"{value:.4f}" if kind == "f32" else (f"0x{value & 0xFFFFFFFF:08X}" if kind == "u32" else str(value))
            out.append(child(label, text, address, kind))
        if p["kind"] == "actor":
            out += actor_detail_rows(p, st, child)
        if p.get("request"):
            q = p["request"]
            out.append(child("Create request", f"0x{q['request']:08X}, busy {q['busy']}", q["request"], None, "queued"))
        if p.get("removal"):
            out.append(child("Delete timer", str(p["removal"]["timer"]), p["removal"]["tag"] + 0x18, "s16",
                             "frames to removal"))
        # Every class variable, from the decomp layout placed at its HD offset.
        root = runtime.process_class_node(p)
        info = runtime.proc_info(p["proc"])
        out += tree_rows([root], cells=lambda n, label, value, typ: [label, value, typ, "HD " + n["status"], "", "",
                                                                      "", "", f"0x{n['address']:08X}"],
                         depth0=2, auto_open={"rt:" + root["path"]})
        out.append(dict(cells=["      GameCube match: " + runtime.match_text(info)], key=f"match-{a:08X}",
                        address=None, kind=None, sort=None, color=DIM, note=True))
    total = sum(kinds.values())
    split = ", ".join(f"{n} {k}" for k, n in sorted(kinds.items(), key=lambda kv: -kv[1]))
    set_status(f"{total} processes ({split}): {counts['running']} executing, {counts['drawn']} drawn, "
               f"{counts['creating']} creating, {counts['deleting']} deleting", DIM, note=True)
    return out


def section(title, folder=None):
    """A folder header: click it to collapse or expand the rows under it (up to the next folder).
    `folder` is a stable key for titles that change with live values."""
    key = folder or title
    return dict(cells=[title], key="head-" + key, address=None, kind=None, sort=None, color=DIM, header=True,
                folder=key)


def field(label, address, kind, note=""):
    """An editable typed field row (click its value cell to edit it inline)."""
    value = read(kind, address)
    if kind == "f32":
        text = f"{value:.4f}"
    elif kind == "str":
        text = memory.read_string(address, 8)
    else:
        text = f"{value}  (0x{value & 0xFFFFFFFF:X})" if kind in ("u32", "s32") else str(value)
    return row([label, text + (f"  {note}" if note else ""), kind, f"0x{address:08X}"], label, address, kind)


def transition_rows():
    """The Dolphin Inspector's Stage Info > Transition table (HD offsets in ww.profile)."""
    rows = [section("Current stage and NextStage (pending destination)")]
    cur, nxt = P.current_stage, P.next_stage
    rows.append(row(["Current stage", f"{memory.read_string(cur, 8)} / room {memory.read_s8(cur + 10)} / "
                     f"point {memory.read_s16(cur + 8)}", "read-only", f"0x{cur:08X}"], "cur", cur))
    rows.append(row(["Next stage", memory.read_string(nxt, 8), "str", f"0x{nxt:08X}"], "next", nxt))
    rows[-1]["textfield"] = (nxt, 8, 7)            # char[8]: up to 7 characters plus the NUL
    rows += [field("Next spawn / point", nxt + 8, "s16"), field("Next room", nxt + 10, "s8"),
             field("Next layer", nxt + 11, "s8"), field("Next enabled", nxt + 12, "u8", "1 = transition latched"),
             field("Next wipe", nxt + 13, "u8")]
    save = memory.read_pointer(P.save_pointer, P.save_turn_restart + 0x38)
    if save is None:
        return rows
    restart, turn = save + P.save_restart, save + P.save_turn_restart
    rows.append(section("Saved respawn parameters (dSv_restart_c)"))
    # Offsets from the HD setters: setRoom 0x025B9810, setRestartOption 0x025B9834, dStage_restartRoom.
    rows += [field("Saved restart room", restart, "s8", "used by point -1"),
             field("Saved restart angle Y", restart + 0x16, "s16"),
             field("Saved restart X", restart + 0x18, "f32"), field("Saved restart Y", restart + 0x1C, "f32"),
             field("Saved restart Z", restart + 0x20, "f32"),
             field("Restart parameters", restart + 0x24, "u32", "set by dStage_restartRoom"),
             field("Restart option", restart + 1, "u8"), field("Option room", restart + 2, "s8"),
             field("Option point", restart + 4, "s16"), field("Option angle Y", restart + 6, "s16"),
             field("Option X", restart + 8, "f32"), field("Option Y", restart + 0xC, "f32"),
             field("Option Z", restart + 0x10, "f32"),
             field("Last scene speed", restart + 0x28, "f32", "GC layout"),
             field("Last scene mode", restart + 0x2C, "u32", "GC layout")]
    rows.append(section("Turn / day-night restart (dSv_turnRestart_c) - used when the next point is -3"))
    rows += [field("Turn X", turn, "f32"), field("Turn Y", turn + 4, "f32"), field("Turn Z", turn + 8, "f32"),
             field("Turn-restart word", turn + 0xC, "u32"), field("Turn angle Y", turn + 0x10, "s16"),
             field("Turn room", turn + 0x12, "s8"), field("Turn ship X", turn + 0x24, "f32"),
             field("Turn ship Y", turn + 0x28, "f32"), field("Turn ship Z", turn + 0x2C, "f32"),
             field("Turn ship angle Y", turn + 0x30, "s16"), field("Turn has ship", turn + 0x34, "u32")]
    return rows


STAGE_COLORS = {"staff": 0xFF7CCBFF, "cut": 0xFFFFB870, "property": 0xFFD7A3FF}


def stage_cells(n, label, value, typ):
    address = f"0x{n['address']:08X}" if n["address"] else ""
    return [label, value, n.get("note") or (typ if not typ.startswith("@") else ""), address]


def stage_tree_rows(roots, auto_open, status):
    rows = tree_rows(roots, search.value.strip().lower(), stage_cells, auto_open=auto_open)
    for r in rows:
        color = r.get("node_color")
        if color == "active":
            r["color"] = GOOD
        elif color in STAGE_COLORS:
            r["color"] = STAGE_COLORS[color]
    set_status(status, DIM, note=True)
    return rows


def stage_rows():
    sub = state["sub"][T_STAGE]
    if sub == 0:
        return transition_rows()
    if sub == 8:
        return build_rows()
    if sub in (5, 6):
        roots, auto_open, summary = (stage_tree.event_roots if sub == 5 else stage_tree.loaded_roots)()
        return stage_tree_rows(roots, auto_open, summary + " | click a name to expand; highlighted values edit in place")
    roots, auto_open = (stage_tree.scls_roots, stage_tree.fili_roots, stage_tree.rtbl_roots, stage_tree.evnt_roots,
                        None, None, stage_tree.stb_roots)[sub - 1]()
    notes = {1: "Stage and room exit tables; names, points, rooms and wipes edit in place.",
             2: "Each loaded room's FILI word; every bit field edits in place and keeps the other bits.",
             3: "Room loading groups: reverb, time and each room byte, decoded and editable.",
             4: "Stage EVNT selectors with the event_list.dat event each name resolves to.",
             7: "The playing STB (JStudio demo): playback state, header, blocks, commands and paragraphs. "
                "Idle loaded STB files are not listed (HD loads archives through ResLoadTask)."}
    if not roots:
        roots = [runtime.text("(none)", "not loaded in this stage", f"st-empty.{sub}")]
    return stage_tree_rows(roots, auto_open, notes[sub])


def build_rows():
    info = get_game_info()
    rows = [section("Room, globals and build")]
    return rows + [
        field("Current room (stay)", P.stay_room, "s8"),
        row(["Game info global", "", "", f"0x{P.game_info:08X}"], "ginfo", P.game_info),
        row(["Actor queue", f"{memory.read_u32(P.actor_queue + 8)} actors", "", f"0x{P.actor_queue:08X}"],
            "queue", P.actor_queue),
        row(["Title", f"{info['name']}  {info['title_id']:016X} v{info['version']}", "", ""], "title"),
        row(["Executable", f"RPX hash {info['rpx_hash']:08X}", "", ""], "rpx"),
        row(["Script frame", event.get_frame_count(), "", ""], "frame"),
    ]


def bg_rows():
    builders = (bg_mesh_rows, ti_rows, group_rows, triangle_rows)
    return builders[state["sub"][T_BG]]()


def _bg_snapshot():
    snapshot = collision.read_collision(state["bg_cache"])
    state["bg_cache"] = snapshot
    return snapshot


def expander(title, key, address=None):
    """A clickable section row that opens or closes its child rows."""
    is_open = key in state["open"]
    r = section(("▼ " if is_open else "▶ ") + title)
    r.update(key=key, address=address, expand=key, folder=None)
    return r, is_open


def bitfield(label, word_address, shift, width, note=""):
    value = (memory.read_u32(word_address) >> shift) & ((1 << width) - 1)
    r = row(["    " + label, f"{value}  {note}".strip(), f"bits {shift}+{width}", f"0x{word_address:08X}"],
            f"bits-{word_address:08X}-{shift}", word_address, "bits")
    r["bitfield"] = (word_address, shift, width)
    return r


def ti_rows():
    """BG > Ti Record: each mesh's triangle property records, decoded and editable bit by bit."""
    rows, seen = [], set()
    for slot, mesh in sorted(_bg_snapshot()["meshes"].items()):
        if not mesh["ti_num"] or mesh["ti_tbl"] in seen:
            continue
        seen.add(mesh["ti_tbl"])
        used = {}
        for tri in mesh["tris"]:
            used[tri[3]] = used.get(tri[3], 0) + 1
        kind = "MoveBG" if mesh["is_movebg"] else "BG"
        for ti in range(mesh["ti_num"]):
            address = mesh["ti_tbl"] + ti * collision.TI_SIZE
            header, is_open = expander(f"{kind} #{slot} / Ti {ti}  ({used.get(ti, 0)} triangles)  at 0x{address:08X}",
                                       f"ti-{address:08X}", address)
            rows.append(header)
            if is_open:
                for name, (word, shift, width) in collision.PROPERTY_FIELDS.items():
                    rows.append(bitfield(name, address + word * 4, shift, width))
                rows += [field(f"    info{word} (raw)", address + word * 4, "u32") for word in range(4)]
    return rows or [section("No Ti records loaded.")]


def group_rows():
    """BG > DZB group: each mesh's group (node) records."""
    rows = []
    for slot, mesh in sorted(_bg_snapshot()["meshes"].items()):
        kind = "MoveBG" if mesh["is_movebg"] else "BG"
        for index in range(mesh["g_num"]):
            address = mesh["g_tbl"] + index * collision.GROUP_SIZE
            room, info = memory.read_u16(address + 0x2A), memory.read_u32(address + 0x30)
            flags_text = "/".join(name for bit, name in ((0x100, "water"), (0x200, "lava"), (0x400, "poison"),
                                                         (0x80000, "light")) if info & bit)
            header, is_open = expander(f"{kind} #{slot} / Group {index}  room {room}  {flags_text}  at 0x{address:08X}",
                                       f"grp-{address:08X}", address)
            rows.append(header)
            if is_open:
                for label, offset, kind_ in collision.GROUP_FIELDS:
                    note = "0x100 water, 0x200 lava, 0x400 poison, 0x80000 light" if label == "Info flags" else ""
                    rows.append(field("    " + label, address + offset, kind_, note))
    return rows or [section("No DZB groups loaded.")]


def triangle_rows():
    """BG > Triangle: the Triangle Inspector. Shows Link's floor triangle (the engine's own
    ground query), or the triangle typed into the search box as 'slot:index'."""
    from ww import floor
    snapshot = _bg_snapshot()
    target, source = None, ""
    text = search.value.strip()
    if ":" in text:
        try:
            slot, index = (int(part, 0) for part in text.split(":", 1))
            target, source = (slot, index), "typed in the search box"
        except ValueError:
            pass
    if target is None:
        query = floor.read_link_ground()
        if query is None or not query["valid"] or not query["floor"]:
            return [section("Link has no accepted floor; type 'slot:index' in the search box to pick one.")]
        target, source = query["floor"], f"Link's floor (engine ground Y {query['height']:.3f})"
    mesh = snapshot["meshes"].get(target[0])
    info = collision.triangle_info(mesh, target[1]) if mesh else None
    if info is None:
        return [section(f"BG slot {target[0]} has no triangle {target[1]}.")]
    rows = [section(f"BG #{info['slot']} / triangle {info['index']} - {source}", folder="triangle")]
    rows.append(row(["Surface", f"{info['surface']}  normal ({info['normal'][0]:.3f}, {info['normal'][1]:.3f}, "
                     f"{info['normal'][2]:.3f})", "", f"0x{info['triangle_address']:08X}"], "tri-surface",
                    info["triangle_address"]))
    for corner, (vertex, point) in enumerate(zip(info["vertices"], info["points"])):
        rows.append(row([f"Vertex {corner} (#{vertex})", f"{point[0]:.2f}, {point[1]:.2f}, {point[2]:.2f}", "", ""],
                        f"tri-v{corner}"))
    rows.append(row(["Group", info["group"], "", ""], "tri-group"))
    if info["ti_address"] is None:
        return rows + [section(f"Ti index {info['ti']} is out of range.")]
    rows.append(section(f"Ti record {info['ti']} at 0x{info['ti_address']:08X}", folder="triangle-ti"))
    for name, (word, shift, width) in collision.PROPERTY_FIELDS.items():
        rows.append(bitfield(name, info["ti_address"] + word * 4, shift, width))
    return rows


def bg_mesh_rows():
    snapshot = _bg_snapshot()
    rows = []
    for slot, mesh in sorted(snapshot["meshes"].items()):
        owner = ""
        if memory.is_valid_address(mesh["actor"], 0x37C):
            try:
                owner = Actor(mesh["actor"]).label
            except (RuntimeError, ValueError):
                owner = f"0x{mesh['actor']:08X}"
        kind = "MoveBG" if mesh["is_movebg"] else "BG"
        rows.append(row([slot, kind, owner, mesh["t_num"], mesh["v_num"], f"0x{mesh['flags']:02X}",
                         mesh["g_num"], f"0x{mesh['bgw']:08X}", f"0x{mesh['pm_bgd']:08X}",
                         f"0x{mesh['v_tbl']:08X}"], slot, mesh["bgw"]))
    total = sum(m["t_num"] for m in snapshot["meshes"].values())
    set_status(f"{len(rows)} / 256 registered, {total} triangles | BG: static, MoveBG: actor-owned | "
               f"right-click to copy the cBgW address", DIM)
    return rows


def _toggle_freeze():
    if colliders.frozen():
        colliders.unfreeze()
        set_status("Collider list unfrozen: showing this frame's colliders.", GOOD)
    else:
        colliders.freeze()
        set_status("Collider list frozen: these colliders stay listed (fields live) until you unfreeze.", GOOD)


def _toggle_keep_last():
    state["keep_last_colliders"] = not state.get("keep_last_colliders", True)
    colliders.set_keep_last(state["keep_last_colliders"])


def collider_rows():
    colliders.set_keep_last(state.get("keep_last_colliders", True))
    snapshot = colliders.read_colliders()
    owner = colliders.owner_label
    held = snapshot["source"] in ("held", "frozen")
    toggles = (("☑" if colliders.frozen() else "☐") + " Freeze collider list",
               ("☑" if state.get("keep_last_colliders", True) else "☐") + " Keep last when paused")
    rows = [row([toggles[0], "", "", "", "", ""], "col-freeze"),     # hints: the status line
            row([toggles[1], "", "", "", "", ""], "col-keep")]
    rows[0].update(action=_toggle_freeze, color=WARN if colliders.frozen() else ACCENT)
    rows[1].update(action=_toggle_keep_last, color=ACCENT)
    if held:
        rows.append(section(("FROZEN" if snapshot["source"] == "frozen" else "HELD") + ": " + snapshot["note"],
                            folder="col-held"))
        rows[-1]["color"] = WARN

    sections = (("at", "AT — Attack", 256, C_AT), ("tg", "TG — Target / receives attacks", 768, C_TG),
                ("co", "CO — Push / physical", 256, C_CO))
    for role, title, capacity, color in sections:
        members = [snapshot["colliders"][a] for a in snapshot["roles"][role] if a in snapshot["colliders"]]
        ownerless = sum(1 for r in members if not r["owner"])
        header = section(f"{title} ({snapshot['counts'][role]}/{capacity} registered; {ownerless} ownerless)",
                         folder="col-" + role)
        header.update(address=snapshot["base"], color=color)
        rows.append(header)
        for record in members:
            if role == "at":
                types = "/".join(colliders.attack_type_names(record["at_type"])) or "NONE"
                types += f" (power {record['at_power']})"
                hit = "HIT" if record["at_hit"] else "No hit"
            elif role == "tg":
                types = colliders.target_type_name(record["tg_type"])
                hit = "HIT" if record["tg_hit"] else "No hit"
            else:
                types = colliders.physical_collision_name(record["co_sprm"])
                hit = "HIT" if record["co_hit"] else "No hit"
            open_key = ("collider", role, record["address"])
            is_open = open_key in state["open"]
            rows.append(row([("▼ " if is_open else "▶ ") + types, owner(record), record["kind"], hit,
                             "/".join(sorted(r.upper() for r in record["roles"])), f"0x{record['address']:08X}"],
                            (role, record["address"]), record["address"]))
            rows[-1].update(color=color, expand=open_key)
            if is_open:
                group = None
                for folder, label, address, kind in colliders.record_fields(record):
                    sub = f"col-{record['address']:08X}-{folder}"
                    if folder != group:
                        rows.append(row(["      " + folder, "", "", "", "", ""], (open_key, folder)))
                        rows[-1].update(color=DIM, subfolder=sub)
                        group = folder
                    value = read(kind, address)
                    text = f"{value:.3f}" if kind == "f32" else f"0x{value:X}" if kind == "u32" else str(value)
                    if label == "AT type":
                        text += "  " + ("/".join(colliders.attack_type_names(value)) or "NONE")
                    elif label == "TG type":
                        text += "  " + colliders.target_type_name(value)
                    elif label == "CO sprm":
                        text += "  " + colliders.physical_collision_name(value)
                    child = row(["        " + label, text, kind, "", "", f"0x{address:08X}"],
                                (open_key, label), address, kind)
                    child.update(color=DIM, in_folder=sub)
                    rows.append(child)
    set_status(f"cCcS at 0x{snapshot['base']:08X} ({snapshot['source']}); {snapshot['unknown']} unrecognised | "
               f"Keep last when paused: the last colliders stay listed while none register (live fields); "
               f"Freeze: hold this list", DIM, note=True)
    return rows


def flag_rows():
    """The Flags tab grid for the selected sub-tab: section headers (collapsible) and byte rows."""
    table = flags.TABLES[state["sub"][T_FLAGS]]
    sheet = flags.sheet(table, state["scene_bank"] if table == "scene" else None)
    state["flag_title"] = sheet["title"]
    rows, closed_level, closed_row = [], None, None
    for r in sheet["rows"]:
        if "header" in r:
            if closed_level is not None and r["level"] > closed_level:
                closed_row["hidden"] += 1
                continue
            closed = ((T_FLAGS, r["folder"]) in state["collapsed"]) != r["default_closed"]
            row = dict(cells=[], key="fh-" + r["folder"], address=None, kind=None, sort=None,
                       grid_header=r, closed=closed, hidden=0)
            rows.append(row)
            closed_level, closed_row = (r["level"], row) if closed else (None, None)
            continue
        if closed_level is not None:
            closed_row["hidden"] += 1
            continue
        rows.append(dict(cells=[], key=r["address"], address=r["address"], kind=None, sort=None, flags=r))
    return rows


def heap_rows():
    """Heaps: each game heap's usage bar (green free, blue used, gold = a block holding a process)
    and, expanded, its blocks with the process that owns each one."""
    heaps = heap.read_heaps()
    if not heaps:
        return [section("No game heaps yet (the heaps are created at boot).")]
    owners = {}
    try:
        for p in process.processes():
            owners[p["address"]] = f"{p['kind']} {p['name']} #{p['pid']}"
    except RuntimeError:
        pass
    rows = []
    for h in heaps:
        span = max(1, h["size"])
        header, is_open = expander(
            f"{h['name']}  0x{h['start']:08X}-0x{h['start'] + h['size']:08X}  size 0x{h['size']:X}  "
            f"used 0x{h['used_bytes']:X} ({h['used_count']})  free 0x{h['free_bytes']:X} ({h['free_count']})  "
            f"largest 0x{h['largest_free']:X}", f"heap-{h['address']:08X}", h["address"])
        rows.append(header)
        bar = []
        for block in h["used"]:
            start = (block["address"] - h["start"]) / span
            color = 0xFFFFD866 if block["data"] in owners else 0xFF5CA8FF
            bar.append((max(0.0, start), min(1.0, start + block["span"] / span), color))
        rows.append(dict(cells=[""], key=f"bar-{h['address']:08X}", address=None, kind=None, sort=None, bar=bar))
        if not is_open:
            continue
        query = search.value.strip().lower()
        for block in sorted(h["used"] + h["free"], key=lambda b: b["address"]):
            owner = owners.get(block["data"], "") if block["kind"] == "used" else "(free)"
            if query and query not in owner.lower() and query not in f"{block['data']:08x}":
                continue
            r = row([f"    {block['kind']}", f"0x{block['data']:08X}", f"0x{block['size']:X}", owner,
                     f"0x{block['address']:08X}"], f"blk-{block['address']:08X}", block["address"])
            if block["kind"] == "free":
                r["color"] = GOOD
            rows.append(r)
    total = sum(h["size"] for h in heaps)
    set_status(f"{len(heaps)} heaps, 0x{total:X} bytes; gold blocks hold a registered process | "
               f"click a heap to list its blocks", DIM)
    return rows


def msg_rows():
    """Processes > Message Manager: the play-struct message status, HD's MsgMgr singleton (current
    message, lookup state, the open message's INF1 entry, its window objects) and message processes."""
    data = message.read()
    rows = [section(f"Message status: {data['status_text']}", folder="msg-status")]
    for label, address, kind in data["play"]:
        note = message.status_text(memory.read_u8(address)) if label == "Message status" else ""
        rows.append(field(label, address, kind, note))
    if not data["manager"]:
        return rows + [section("MsgMgr not created yet.")]
    rows += msg_box_rows()
    current = None
    for group, label, address, kind, note in data["manager_fields"]:
        if group != current:
            current = group
            title = f"MsgMgr at 0x{data['manager']:08X} (0x9A4 bytes): {group}" if group == "Current message" else group
            rows.append(section(title, folder=f"msg-{group}"))
        value = memory.read_u32(address) if kind in ("u32", "s32", "ptr") else None
        if note == "id":
            note = "none" if value == 0xFFFFFFFF else f"message {value & 0xFFFF:05d}"
        elif note == "handler":
            note = message.BOX_HANDLERS.get(value, "")
        if kind == "ptr":                     # pointers: hex value (editable as u32), live or null
            value = memory.read_u32(address)
            r = row([label, f"0x{value:08X}  {'live' if memory.is_valid_address(value, 4) else 'null'}", "ptr",
                     f"0x{address:08X}"], label, address, "u32")
            rows.append(r)
        elif kind == "str":
            rows.append(row([label, repr(memory.read_string(address, 16)), "text", f"0x{address:08X}"],
                            f"msg-{address:08X}", address))
        else:
            rows.append(field(label, address, kind, note))
    if data["entry"]:
        rows.append(section(f"INF1 entry of the open message at 0x{data['entry'][0][1]:08X}", folder="msg-entry"))
        rows += [field(label, address, kind, note) for label, address, kind, note in data["entry"]]
    try:
        boxes = [p for p in process.processes() if p["kind"] == "msg"]
    except RuntimeError:
        boxes = []
    rows.append(section(f"{len(boxes)} message processes (HD draws dialogue through MsgMgr, not processes)",
                        folder="msg-processes"))
    for p in boxes:
        st = process.run_state(p)
        rows.append(row([f"    {p['name']}", f"bsPcId {p['pid']}, {st['execute']} / {st['draw']}",
                         f"layer {p['layer']}", f"0x{p['address']:08X}"], f"msgproc-{p['address']:08X}", p["address"]))
    return rows


def msg_box_rows():
    """The MsgMgr window objects (talk window, text box, choice window, ...): their menu state, the
    message id they show and their TextBox panes with the decoded text, open windows first."""
    try:
        wins = message.windows()
    except RuntimeError:
        return []
    live = sorted((w for w in wins if w["address"]), key=lambda w: not w["open"])
    showing = [w for w in live if w["open"]]
    rows = [section(f"Message boxes: {len(showing)} open of {len(live)}"
                    + (f" ({', '.join(w['label'] for w in showing)})" if showing else ""), folder="msg-boxes")]
    for w in live:
        address = w["address"]
        msg_id = memory.read_u32(address + 0x5C)
        texts = [b for b in w["boxes"] if b["text"].strip()]
        r = row([f"  {w['label']}", ("OPEN  " if w["open"] else "") + w["state_name"],
                 f"slot +0x{w['slot']:03X}", f"0x{address:08X}"], f"msgwin-{w['slot']:03X}", address)
        r["color"] = GOOD if w["open"] else DIM
        rows.append(r)
        if not w["open"]:
            continue                              # closed windows keep stale text; show only the header
        for label, offset, kind, note in (
                ("    Message id (+0x5C)", 0x5C, "u32",
                 "none" if msg_id in (0, 0xFFFFFFFF) else f"message {msg_id & 0xFFFF:05d}"),
                ("    Flags (+0x110)", 0x110, "u8", ""), ("    Flags (+0x111)", 0x111, "u8", "")):
            r = field(label, address + offset, kind, note)
            r["key"] = f"msgwin-{w['slot']:03X}-{offset:X}"
            rows.append(r)
        for b in texts:
            lines = [line.strip() for line in b["text"].split("\n") if line.strip()]
            for i, line in enumerate(lines or [""]):
                rows.append(row([f"    {b['name']}" if i == 0 else "", line,
                                 f"{b['length']}/{b['capacity']} ch" if i == 0 else "",
                                 f"0x{b['buffer']:08X}" if i == 0 else ""],
                                f"msgbox-{b['address']:08X}-{i}", b["buffer"] if i == 0 else None))
    return rows


def tree_rows(roots, query="", cells=None, depth0=0, auto_open=()):
    """Rows for runtime.* trees: ▶/▼ expanders, the value, the type and the HD placement mark.
    `cells(n, label, value, typ)` builds a row's cells (default: the Runtime tab's five columns)."""
    rows = []
    if cells is None:
        def cells(n, label, value, typ):
            address = f"0x{n['address']:08X}" if n["address"] else ""
            return [label, value, typ, n["status"], address]

    def walk(n, depth, matched=False):
        can_open = runtime.expandable(n)
        key = "rt:" + n["path"]
        is_open = key in state["open"] or (key in auto_open and ("rt-closed:" + n["path"]) not in state["open"])
        try:
            value = runtime.value_text(n)
        except (RuntimeError, ValueError, OverflowError, struct.error):
            value = "(unreadable)"
        shown = is_open or bool(query and depth < depth0 + 1)        # search opens the top level
        label = "  " * depth + (("▼ " if shown else "▶ ") if can_open else "  ") + n["name"]
        typ = n["type"] if n["type"] != "@text" else ""
        typ += "".join(f"[{'?' if d is None else d}]" for d in n["dims"])
        r = row(cells(n, label, value, typ), key, n["address"] or None, runtime.kind(n))
        for extra in ("bitfield", "textfield"):
            if extra in n:
                r[extra] = n[extra]
        if n.get("color"):
            r["node_color"] = n["color"]
        if n["status"] == "GC?":
            r["color"] = WARN
        elif n["status"] == "HD":
            r["color"] = ACCENT
        if can_open:
            r["expand"] = key
            if key in auto_open:
                r["expand_default"] = "rt-closed:" + n["path"]
        matched = matched or not query or query in n["path"].lower() or query in n["name"].lower()
        if matched:
            rows.append(r)
        if can_open and shown:
            for child in runtime.children(n):
                walk(child, depth + 1, matched and bool(query))   # a match keeps its whole subtree

    for root in roots:
        walk(root, depth0)
    return rows


def runtime_rows():
    """Runtime: Game Info (g_dComIfG_gameInfo as a tree), Actor Globals (every HD actor profile, its
    method table and live instances) and Game Globals (the HD globals, by library)."""
    query = search.value.strip().lower()
    sub = state["sub"][T_RUNTIME]
    if sub == 1:
        try:
            live = process.processes()
        except RuntimeError:
            live = []
        roots = runtime.actor_globals(live)
        rows = tree_rows(roots, query)
        set_status(f"{len(roots)} HD actor profiles (g_fpcPf_ProfileList 0x{runtime.PROFILE_LIST:08X}) | "
                   + RUNTIME_LEGEND, DIM, note=True)
        return rows
    if sub == 2:
        roots = [runtime.group(name, "gg-" + name, (lambda nodes=nodes: nodes))
                 for name, nodes in runtime.game_globals()]
        rows = tree_rows(roots, query, auto_open={"rt:" + r["path"] for r in roots})
        set_status(RUNTIME_LEGEND, DIM, note=True)
        return rows
    rows = tree_rows(runtime.roots(), query)
    set_status(RUNTIME_LEGEND, DIM, note=True)
    return rows


BUILDERS = {T_RUNTIME: runtime_rows, T_PLAYER: player_rows, T_FLAGS: flag_rows, T_COLLIDERS: collider_rows, T_BG: bg_rows,
            T_STAGE: stage_rows, T_PROCS: process_rows, T_HEAPS: heap_rows, T_MSG: msg_rows}


def set_status(text, color=DIM, note=False):
    """`note`: a tab's standing hint, which does not replace a recent message (an edit result) for ~3 s."""
    now = event.get_frame_count()
    if note and state["status"] and now - state.get("status_frame", -1000) < 180:
        return
    state["status"], state["status_color"] = text, color
    if not note:
        state["status_frame"] = now


def selected_row():
    key = state["selected"][state["tab"]]
    return next((r for r in state["rows"] if r["key"] == key), None)


def copy_address(r):
    if r is None or r["address"] is None:
        set_status("That row has no address.", WARN)
        return
    gui.set_clipboard(f"0x{r['address']:08X}")
    set_status(f"Copied 0x{r['address']:08X} to the clipboard.", GOOD)


def select(r):
    state["selected"][state["tab"]] = r["key"]
    if "action" in r:                     # a toggle row (e.g. the Colliders tab's hold options)
        r["action"]()
        refresh()
    elif r.get("folder") or r.get("subfolder"):
        state["collapsed"].symmetric_difference_update({(state["tab"], r.get("folder") or r["subfolder"])})
        refresh()
    elif "expand" in r:
        if "expand_default" in r:
            state["open"].symmetric_difference_update({r["expand_default"]})
        else:
            state["open"].symmetric_difference_update({r["expand"]})
        refresh()
    elif "process" in r:
        key = r["address"]
        state["open"].symmetric_difference_update({key})
        p = r["process"]
        set_status(f"{p['kind']} {p['name']} (bsPcId {p['pid']}) at 0x{key:08X} "
                   + ("expanded: click a highlighted value to edit it." if key in state["open"] else "collapsed."))
        refresh()
    elif editable(r):
        set_status(f"{r['cells'][0].strip()}: click its highlighted value to edit it.", DIM)


def edit_text(r):
    """The text the inline editor opens with: the value without its notes."""
    if "flagcell" in r:
        address, column, span = r["flagcell"]
        return str(flags.cell_value(memory.read_u8(address), column, span))
    if "bitfield" in r:
        return r["cells"][1].split()[0]
    if "textfield" in r:
        return memory.read_string(*r["textfield"][:2])
    value = read(r["kind"], r["address"])
    if r["kind"] == "f32":
        return repr(round(value, 6))
    return str(value)


def start_edit(r, rect):
    """Open the native inline editor over the value cell `rect` = (x, y, w, h)."""
    begin = getattr(canvas, "begin_edit", None)
    if begin is None:
        set_status("Inline editing needs a Cemu build with canvas.begin_edit (rebuild Cemu).", BAD)
        return
    seq = begin(*rect, edit_text(r))
    if seq:
        state["editing"] = dict(seq=seq, tab=state["tab"], row=dict(r))
        set_status(f"Editing {r['cells'][0].strip()} ({'bits' if 'bitfield' in r or 'flagcell' in r else 'text' if 'textfield' in r else r['kind']} at "
                   f"0x{r['address']:08X}): Enter applies, Escape cancels.", DIM)


def cancel_edit():
    if state["editing"] is not None:
        state["editing"] = None
        cancel = getattr(canvas, "cancel_edit", None)
        if cancel is not None:
            cancel()


def finish_edit():
    """Apply (or drop) the inline editor's result. True if something finished."""
    take = getattr(canvas, "take_edit", None)
    result = take() if take is not None else None
    editing = state["editing"]
    if result is None or editing is None or result[0] != editing["seq"]:
        return False
    state["editing"] = None
    _seq, committed, text = result
    if committed and editing["tab"] == state["tab"]:
        apply_value(editing["row"], text)
    elif not committed:
        set_status("Edit cancelled.", DIM)
    return True


def apply_value(r, text):
    if not editable(r):
        set_status("That row is not editable.", WARN)
        return
    text = text.strip()
    if "flagcell" in r:
        address, column, span = r["flagcell"]
        try:
            value = int(text, 0)
            flags.write_cell(address, column, span, value)
        except ValueError as error:
            set_status(f"{error} ({r['cells'][0]})" if "Value must" in str(error)
                       else f"'{text}' is not a valid integer.", BAD)
            return
        set_status(f"Wrote {value} at 0x{address:08X}: {r['cells'][0]}", GOOD)
        return
    if "textfield" in r:
        address, size, *limit = r["textfield"]
        limit = limit[0] if limit else size
        try:
            data = text.encode("ascii")
        except UnicodeEncodeError:
            set_status("Text fields take printable ASCII.", BAD)
            return
        if len(data) > limit or any(byte < 32 or byte > 126 for byte in data):
            set_status(f"{r['cells'][0].strip()} holds at most {limit} printable ASCII characters.", BAD)
            return
        require_supported()
        memory.write_bytes(address, data.ljust(size, b"\0"))
        set_status(f"Wrote {text!r} to {r['cells'][0].strip()} at 0x{address:08X}.", GOOD)
        return
    if "bitfield" in r:
        address, shift, width, *size = r["bitfield"]
        size = size[0] if size else 4
        try:
            value = int(text, 0)
        except ValueError:
            set_status(f"'{text}' is not a valid integer.", BAD)
            return
        if not 0 <= value < (1 << width):
            set_status(f"{r['cells'][0].strip()} must be from 0 to {(1 << width) - 1}.", BAD)
            return
        require_supported()
        mask = ((1 << width) - 1) << shift
        reader, writer = {1: (memory.read_u8, memory.write_u8), 2: (memory.read_u16, memory.write_u16),
                          4: (memory.read_u32, memory.write_u32)}[size]
        writer(address, (reader(address) & ~mask & ((1 << size * 8) - 1)) | (value << shift))
        state["bg_cache"] = None             # cached Ti words are stale now
        set_status(f"Wrote {value} to {r['cells'][0].strip()} (bits {shift}+{width}) at 0x{address:08X}.", GOOD)
        return
    try:
        value = float(text) if r["kind"] == "f32" else int(text, 0)
    except ValueError:
        set_status(f"'{text}' is not a valid {r['kind']} value.", BAD)
        return
    if r["kind"] == "f32":
        if not math.isfinite(value):
            set_status("Floats must be finite.", BAD)
            return
    else:
        low, high = LIMITS[r["kind"]]
        if not low <= value <= high:
            set_status(f"{r['kind']} values must be from {low} to {high}.", BAD)
            return
    require_supported()
    getattr(memory, "write_" + r["kind"])(r["address"], value)
    set_status(f"Wrote {text} to {r['cells'][0].strip()} at 0x{r['address']:08X}.", GOOD)


def flag_cell_at(point):
    """(row, top, cell or None) under a canvas point in the flag grid, or None."""
    x, y = point
    for index, top, height in state["grid"]:
        if top <= y < top + height:
            r = state["rows"][index]
            if "grid_header" in r or x < FLAG_LABEL_W:
                return r, top, None
            cell_w = (canvas.width - FLAG_LABEL_W - PAD) / 8
            column = int((x - FLAG_LABEL_W) // cell_w)
            cell = next((c for c in r["flags"]["cells"] if c["column"] <= column < c["column"] + c["span"]), None)
            return r, top, cell
    return None


def click_flag(point):
    hit = flag_cell_at(point)
    if hit is None:
        return
    r, top, cell = hit
    if "grid_header" in r:
        state["collapsed"].symmetric_difference_update({(T_FLAGS, r["grid_header"]["folder"])})
        return
    if cell is None:
        return
    entry = r["flags"]
    name = cell["label"] or "Unknown"
    if not cell["writable"]:
        set_status(f"{name}: this stage bank is read-only (only the current stage's flags are live).", WARN)
        return
    current = flags.cell_value(entry["value"], cell["column"], cell["span"])
    if cell["span"] == 1:
        flags.write_cell(entry["address"], cell["column"], 1, 1 - current)
        set_status(f"{'Set' if not current else 'Cleared'} {name} (0x{entry['address']:08X} mask "
                   f"0x{flags.mask(cell['column']):02X}).", GOOD if not current else WARN)
        return
    cell_w = (canvas.width - FLAG_LABEL_W - PAD) / 8
    left = FLAG_LABEL_W + cell["column"] * cell_w
    edit_row = dict(cells=[name], kind=None, address=entry["address"],
                    flagcell=(entry["address"], cell["column"], cell["span"]))
    start_edit(edit_row, (left + 4, top + FLAG_ROW_H - 24, cell["span"] * cell_w - 12, 20))


def handle_click(point):
    x, y = point
    if state["tab"] == T_FLAGS and click_bank_menu(point):
        return
    for left, right, index in state["tabs"]:
        if left <= x <= right and y <= TAB_H:
            cancel_edit()
            set_status("", DIM)                    # each tab sets its own status line
            state["tab"] = state["last_view"][index]
            refresh()
            return
    if state["subtabs"] and TAB_H < y <= TAB_H + 4 + SUB_H:
        for left, right, action in state["subtabs"]:
            if left <= x <= right:
                cancel_edit()
                kind, value = action
                set_status("", DIM)
                if kind == "view":
                    state["tab"] = state["last_view"][top_tab()] = value
                else:
                    state["sub"][state["tab"]], state["scroll"][state["tab"]] = value, 0
                refresh()
        return
    if state["tab"] == T_FLAGS:
        click_flag(point)
        refresh()
        return
    header_top = state["body_top"] - HEAD_H
    if header_top <= y < state["body_top"]:
        tab = state["tab"]
        if tab in SORTABLE:
            for index, (_title, left, right) in enumerate(state["columns"]):
                if left <= x < right:
                    column, descending = state["sorts"][tab]
                    state["sorts"][tab] = (index, not descending if column == index else False)
                    refresh()
        return
    offset = int((y - state["body_top"]) // ROW_H)
    index = state["scroll"][state["tab"]] + offset
    if y >= state["body_top"] and 0 <= index < len(state["rows"]):
        r = state["rows"][index]
        if editable(r) and len(state["columns"]) > 1:
            _title, left, right = state["columns"][1]
            if left <= x < right:
                state["selected"][state["tab"]] = r["key"]
                top = state["body_top"] + offset * ROW_H
                start_edit(r, (left + 2, top + 1, right - left - 4, ROW_H - 2))
                return
        cancel_edit()
        select(r)


def handle_right_click(point):
    if state["tab"] == T_FLAGS:
        hit = flag_cell_at(point)
        if hit is not None and "flags" in hit[0]:
            copy_address(hit[0])
        return
    index = state["scroll"][state["tab"]] + int((point[1] - state["body_top"]) // ROW_H)
    if point[1] >= state["body_top"] and 0 <= index < len(state["rows"]):
        copy_address(state["rows"][index])


def apply_folders(rows):
    """Collapse folders: hide the rows under a collapsed folder header, up to the next folder.
    Sub-folders (an expanded collider's field groups) hide only the rows that name them in "in_folder"."""
    out, hidden, header, subs = [], False, None, {}
    for r in rows:
        if r.get("folder"):
            closed = (state["tab"], r["folder"]) in state["collapsed"]
            title = r["cells"][0]
            r["cells"] = [("▸ " if closed else "▾ ") + title]
            r["title"], header, hidden = title, (r if closed else None), closed
            r["hidden_rows"] = 0
            out.append(r)
        elif hidden:
            header["hidden_rows"] += 1
        elif r.get("subfolder"):
            closed = (state["tab"], r["subfolder"]) in state["collapsed"]
            indent = len(r["cells"][0]) - len(r["cells"][0].lstrip())
            r["cells"][0] = r["cells"][0][:indent] + ("▸ " if closed else "▾ ") + r["cells"][0][indent:]
            r["hidden_rows"], subs[r["subfolder"]] = 0, (r if closed else None)
            out.append(r)
        elif subs.get(r.get("in_folder")):
            subs[r["in_folder"]]["hidden_rows"] += 1
        else:
            out.append(r)
    for r in out:
        if r.get("hidden_rows"):
            r["cells"][0] += f"   ({r['hidden_rows']} row{'s' if r['hidden_rows'] != 1 else ''})"
    return out


def refresh():
    try:
        state["rows"] = apply_folders(BUILDERS[state["tab"]]())
    except RuntimeError as error:
        state["rows"] = []
        set_status(str(error), WARN)


def clip(text, width):
    limit = max(1, int((width - 10) / CHAR_W))
    return text if len(text) <= limit else text[:limit - 1] + "…"


def wrap(text, width, lines, char_w=6.6):
    """Greedy word wrap into at most `lines` lines; the last one ends in … if cut."""
    limit = max(4, int((width - 12) / char_w))
    words, out, current = text.split(), [], ""
    for word in words:
        candidate = (current + " " + word).strip()
        if len(candidate) <= limit:
            current = candidate
            continue
        if current:
            out.append(current)
        current = word[:limit]
        if len(out) == lines:
            break
    if current and len(out) < lines:
        out.append(current)
    if len(out) == lines and " ".join(out) != " ".join(words):
        out[-1] = out[-1][:max(1, limit - 1)] + "…"
    return out[:lines]


def bank_label(bank, menu=False):
    """The drop-down's text for a bank (None = follow the current stage)."""
    try:
        current = flags.stage_number()
    except RuntimeError:
        current = -1
    if bank is None:
        if menu:
            return "Current stage (follows stage changes)"
        if 0 <= current < 16:
            return f"0x{current:02X} {flags.scene_sheet_name(current)} (current)"
        return "current stage"
    return f"0x{bank:02X} {flags.scene_sheet_name(bank)}" + (" (current)" if bank == current else " (read-only)")


def draw_bank_menu(W, H):
    """The Scene Flags stage-bank drop-down list, drawn over the grid."""
    state["bank_items"] = []
    if not state["bank_menu"] or state["bank_box"] is None:
        return
    left, top, right = state["bank_box"][0], state["bank_box"][3] + 2, state["bank_box"][2]
    item_h = 20
    options = [None] + list(range(16))
    bottom = min(H - FOOT_H, top + item_h * len(options) + 4)
    canvas.rect_filled((left, top), (right, bottom), PANEL, 3)
    canvas.rect((left, top), (right, bottom), ACCENT, 3, 1)
    y = top + 2
    for bank in options:
        if y + item_h > bottom:
            break
        if bank == state["scene_bank"]:
            canvas.rect_filled((left + 2, y), (right - 2, y + item_h), SELECT, 2)
        canvas.text((left + 8, y + 15), TXT, clip(bank_label(bank, menu=True), right - left - 12), size=12)
        state["bank_items"].append((y, y + item_h, bank))
        y += item_h


def click_bank_menu(point):
    """Handle a click while the stage-bank drop-down matters; True if it consumed the click."""
    x, y = point
    box = state["bank_box"]
    if state["bank_menu"]:
        state["bank_menu"] = False
        if box is not None and box[0] <= x <= box[2]:
            for top, bottom, bank in state["bank_items"]:
                if top <= y < bottom:
                    state["scene_bank"] = bank
                    state["scroll"][T_FLAGS] = 0
                    set_status("Scene Flags: " + bank_label(bank), DIM)
        refresh()
        return True
    if box is not None and box[0] <= x <= box[2] and box[1] <= y <= box[3]:
        state["bank_menu"] = True
        return True
    return False


def flag_row_height(r):
    return FLAG_HEAD_H if "grid_header" in r else FLAG_ROW_H


def draw_flags(W, H, body_top):
    """The Dolphin Inspector's flag sheets: one row per byte, eight bit cells (green set, red
    clear, grey read-only); multi-bit cells show their value. Section headers fold."""
    canvas.rect_filled((0, body_top - HEAD_H), (W, body_top), PANEL)
    cell_w = (W - FLAG_LABEL_W - PAD) / 8
    canvas.text((PAD, body_top - 7), DIM, "Byte / value", size=12)
    for column in range(8):
        canvas.text((FLAG_LABEL_W + column * cell_w + 6, body_top - 7), ACCENT, f"0x{0x80 >> column:02X}", size=13)
    rows, bottom = state["rows"], H - FOOT_H
    # Scroll is in rows; the last scroll position still fills the grid.
    max_scroll, used = len(rows), 0
    for index in range(len(rows) - 1, -1, -1):
        used += flag_row_height(rows[index])
        if used > bottom - body_top:
            break
        max_scroll = index
    state["scroll"][T_FLAGS] = max(0, min(state["scroll"][T_FLAGS], max_scroll if rows else 0))
    grid, top = [], body_top
    for index in range(state["scroll"][T_FLAGS], len(rows)):
        r = rows[index]
        height = flag_row_height(r)
        if top + height > bottom:
            break
        grid.append((index, top, height))
        if "grid_header" in r:
            h = r["grid_header"]
            canvas.rect_filled((0, top + 1), (W, top + height - 1), PANEL)
            title = ("▸ " if r["closed"] else "▾ ") + h["header"]
            if r["closed"] and r["hidden"]:
                title += f"   ({r['hidden']} rows)"
            canvas.text((PAD + 16 * h["level"], top + 16), ACCENT if h["level"] == 0 else TXT,
                        clip(title, W - PAD), size=13, bold=h["level"] == 0)
            top += height
            continue
        entry = r["flags"]
        value = entry["value"]
        canvas.text((PAD, top + 16), TXT, entry["label"], size=13)
        canvas.text((PAD, top + 34), DIM, f"0x{value:02X}", size=12)
        for cell in entry["cells"]:
            left = FLAG_LABEL_W + cell["column"] * cell_w
            right = left + cell["span"] * cell_w - 4
            bits = flags.cell_value(value, cell["column"], cell["span"])
            on = bool(bits)
            border = (FLAG_SET if on else FLAG_CLEAR) if cell["writable"] else FLAG_LOCKED
            canvas.rect_filled((left, top + 2), (right, top + FLAG_ROW_H - 3), BG)
            canvas.rect((left, top + 2), (right, top + FLAG_ROW_H - 3), border, 2, 2)
            for line, text in enumerate(wrap(cell["label"] or "Unknown", right - left, 3)):
                canvas.text((left + 6, top + 16 + line * 14), TXT if cell["label"] else DIM, text, size=12)
            if cell["span"] == 1:
                canvas.text((left + 6, top + FLAG_ROW_H - 8), TXT if on else DIM, "SET" if on else "clear", size=11)
            else:
                canvas.text((left + 6, top + FLAG_ROW_H - 8), EDIT_COLOR if cell["writable"] else DIM,
                            f"{bits}  (0x{bits:X}){'  - click to edit' if cell['writable'] else ''}", size=11)
        top += height
    state["grid"], state["visible"] = grid, max(1, len(grid))
    return rows


def draw():
    W, H = canvas.width, canvas.height
    canvas.clear()
    canvas.rect_filled((0, 0), (W, H), BG)
    # Tabs
    state["tabs"] = []
    x = PAD
    for index, (name, views) in enumerate(TABS):
        active = state["tab"] in views
        canvas.rect_filled((x, 4), (x + TAB_STEP - 4, TAB_H), SELECT if active else PANEL, 4)
        canvas.text((x + 10, 22), TXT if active else DIM, name, size=14, bold=active)
        state["tabs"].append((x, x + TAB_STEP - 4, index))
        x += TAB_STEP
    header_top = TAB_H + 4
    state["subtabs"] = []
    items = subtab_items()
    if items:
        x = PAD
        for name, active, action in items:
            width = max(SUB_W, int(len(name) * 7.2) + 24)
            canvas.rect_filled((x, header_top + 2), (x + width - 4, header_top + SUB_H - 2), SELECT if active else PANEL, 3)
            canvas.text((x + 10, header_top + 17), TXT if active else DIM, name, size=12, bold=active)
            state["subtabs"].append((x, x + width - 4, action))
            x += width
        state["bank_box"] = None
        if state["tab"] == T_FLAGS and flags.TABLES[state["sub"][T_FLAGS]] == "scene":
            left = max(x + 8, W - 440)
            box = (left, header_top + 2, W - PAD, header_top + SUB_H - 2)
            canvas.rect_filled(box[:2], box[2:], PANEL, 3)
            canvas.rect(box[:2], box[2:], ACCENT, 3, 1)
            canvas.text((left + 8, header_top + 17), TXT, clip("Stage bank: " + bank_label(state["scene_bank"]) + "  ▾",
                                                              box[2] - left - 4), size=12)
            state["bank_box"] = box
        header_top += SUB_H
    if state["tab"] == T_FLAGS:
        body_top = header_top + HEAD_H
        state["body_top"] = body_top
        draw_flags(W, H, body_top)
        draw_bank_menu(W, H)
        canvas.rect_filled((0, H - FOOT_H), (W, H), PANEL)
        split = W * 0.48
        canvas.text((PAD, H - 7), DIM, clip(state["flag_title"], split - PAD), size=12)
        canvas.text((split + 10, H - 7), state["status_color"], clip(state["status"], W - split - 20), size=12)
        canvas.commit()
        return
    # Column header
    columns, left = [], 0.0
    layout = COLUMNS[state["tab"]]
    if state["tab"] == T_BG and state["sub"][T_BG]:
        layout = COLUMNS[T_STAGE]                                 # field / value / type / address
    for title, share in layout:
        right = left + share * W
        columns.append((title, left, right))
        left = right
    state["columns"] = columns
    canvas.rect_filled((0, header_top), (W, header_top + HEAD_H), PANEL)
    column, descending = state["sorts"].get(state["tab"], (-1, False))
    for index, (title, left, right) in enumerate(columns):
        if state["tab"] in SORTABLE and index == column:
            title += " ▼" if descending else " ▲"
        canvas.text((left + 6, header_top + 17), ACCENT, clip(title, right - left), size=13, bold=True)
        if index:
            canvas.line((left, header_top), (left, H - FOOT_H), 0xFF222B33)
    # Rows
    body_top = header_top + HEAD_H
    visible = max(1, int((H - FOOT_H - body_top) // ROW_H))
    rows = state["rows"]
    tab = state["tab"]
    state["scroll"][tab] = max(0, min(state["scroll"][tab], max(0, len(rows) - visible)))
    state["body_top"], state["visible"] = body_top, visible
    selected = state["selected"][tab]
    for offset, r in enumerate(rows[state["scroll"][tab]:state["scroll"][tab] + visible]):
        y = body_top + offset * ROW_H
        background = SELECT if r["key"] == selected else (PANEL if r.get("header") else
                                                          (ROW_ALT if offset % 2 else BG))
        canvas.rect_filled((0, y), (W, y + ROW_H), background)
        color = r.get("color", TXT)
        if r.get("bar"):
            # Heap usage bar: the heap's address range left to right, used blocks coloured.
            left, right = PAD, W - PAD
            canvas.rect_filled((left, y + 3), (right, y + ROW_H - 3), FLAG_SET)
            for start, end, segment_color in r["bar"]:
                x0, x1 = left + start * (right - left), left + end * (right - left)
                canvas.rect_filled((x0, y + 3), (max(x1, x0 + 1), y + ROW_H - 3), segment_color)
            continue
        if r.get("header") or r.get("note"):
            canvas.text((6, y + 15), color, clip(r["cells"][0], W), size=13, bold=bool(r.get("header")))
            continue
        for index, ((title, left, right), cell) in enumerate(zip(columns, r["cells"])):
            cell_color = color if index == 0 else TXT
            if index == 1 and editable(r):
                canvas.rect((left + 2, y + 2), (right - 2, y + ROW_H - 2), 0x55F2CC60, 2)
                cell_color = EDIT_COLOR
            canvas.text((left + 6, y + 15), cell_color, clip(cell, right - left), size=13, font="monospace")
    # Footer
    canvas.rect_filled((0, H - FOOT_H), (W, H), PANEL)
    shown = f"{len(rows)} rows" + (f", showing {state['scroll'][tab] + 1}-"
                                    f"{min(len(rows), state['scroll'][tab] + visible)}" if len(rows) > visible else "")
    canvas.text((PAD, H - 7), DIM, shown, size=12)
    canvas.text((PAD + 230, H - 7), state["status_color"], clip(state["status"], W - PAD - 240), size=12)
    canvas.commit()


@event.on_frameadvance
def update():
    click = canvas.take_click()
    if click is not None:
        handle_click(click)
    right = canvas.take_right_click()
    if right is not None:
        handle_right_click(right)
    wheel = canvas.take_wheel()
    if wheel:
        cancel_edit()
        state["scroll"][state["tab"]] -= int(round(wheel * (1 if state["tab"] == T_FLAGS else 3)))
    acted = finish_edit()
    if acted or click is not None or right is not None or wheel or event.get_frame_count() % REFRESH_EVERY == 0:
        refresh()
        draw()


refresh()
draw()
print("WWHD Inspector running: see its window (Tools > Python scripting > Show script windows).")
