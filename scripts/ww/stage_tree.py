"""Wind Waker HD Stage Info as expandable, editable trees (rendered by the Inspector's tree_rows).

SCLS, FILI, RTBL and EVNT come from the loaded stage/room data (offsets in ww.stage_info). The
event_list.dat tables are the GameCube format, read through dEvent_manager_c (game_info + 0x52C4):
eight pointers {header, events 0xB0, staff 0x50, cuts 0x50, properties 0x40, floats, ints, strings}
(getSubstance 0x025439E0 reads floats +0x14, ints +0x18, strings +0x1C; header counts at slot*8-4).
The shared event-script flags (dEvDtFlag_c, 0x140 words) are game_info + 0x5300 = manager + 0x3C
(dEvDtCut_c::startCheck 0x025408E8; flagSet 0x02540848 sets bit n & 31 of word n >> 5).
dEvDtStaff_c::advanceCut (0x02540A18) confirms the staff fields: current cut +0x38, cached action
+0x3C, wipe +0x40, timer +0x42, +0x44/+0x45, advance +0x46, has-action +0x47.

STB: HD keeps the demo state in statics (dDemo_manager_c::create 0x02528CEC stores the STB data
pointer in 0x101D6004; the update 0x025291C8 advances the frame 0x101D6008 and, when JStudio is not
suspended, 0x101D600C; mode 0x101D6010 is 1 while playing, 2 when finished). Loaded-but-idle STB
files are not listed: HD loads archives through ResLoadTask, not GameCube's dRes_control_c.

Every node is a runtime.node; editable leaves are typed nodes, `bitfield=(address, shift, width,
size)` nodes or `textfield=(address, size)` nodes, which the Inspector edits in place.
"""

import struct

from . import memory, runtime, stage_info
from .profile import require_supported
from .stb_decode import paragraphs

node, group, text = runtime.node, runtime.group, runtime.text

EVENT_MANAGER = 0x52C4
EVENT_FLAGS = 0x5300
FLAG_COUNT = 0x140 * 32
TABLES = {"event": (1, 0xB0, 2048), "staff": (2, 0x50, 8192), "cut": (3, 0x50, 16384),
          "property": (4, 0x40, 65536), "float": (5, 4, 524288), "int": (6, 4, 524288),
          "string": (7, 1, 2097152)}
EVENT_STATES = {0: "idle", 1: "ORDER", 2: "PLAY", 3: "state 3", 4: "CLOSE"}
STAFF_TYPES = ("actor", "all", "camera", "effect", "timekeeper", "type 5", "director", "message",
               "sound", "light", "type 10", "package", "create")
PROPERTY_TYPES = {0: "float", 1: "vector", 2: "float (type 2)", 3: "int", 4: "string"}

DEMO_DATA, DEMO_FRAME, DEMO_FRAME_NO_MSG, DEMO_MODE = 0x101D6004, 0x101D6008, 0x101D600C, 0x101D6010
DEMO_ARC_NAME = 0x1047E6B8               # dStage_roomControl_c::mDemoArcName (read in create)
DEMO_MODES = {0: "idle", 1: "playing", 2: "finished"}
TRACKS = {b"JACT": "Actor", b"JCMR": "Camera", b"JSND": "Sound", b"JMSG": "Message", b"JPTC": "Particle",
          b"JABL": "Ambient light", b"JLIT": "Light", b"JFOG": "Fog", b"JFVB": "Function values",
          b"\xff\xff\xff\xff": "Timeline control"}
CONTROL = b"\xff\xff\xff\xff"
COMMANDS = {0: "END", 1: "FLAGS", 2: "WAIT", 3: "JUMP", 4: "SUSPEND", 0x80: "PARAGRAPHS"}


# ---- Leaf builders --------------------------------------------------------------------------------

def num(name, typ, address, path, note="", status="✓"):
    """A typed, editable value (u8 .. s32, f32)."""
    return node(name, typ, address, status=status, path=path, note=note)


def _bits_value(address, size, shift, width):
    word = (memory.read_u8, memory.read_u16, None, memory.read_u32)[size - 1](address)
    return (word >> shift) & ((1 << width) - 1)


def bits(name, address, size, mask, path, names=None, note="", status="✓"):
    """An editable bit field of a 1-, 2- or 4-byte word; the other bits are preserved on write."""
    shift = (mask & -mask).bit_length() - 1
    width = bin(mask).count("1")

    def show():
        value = _bits_value(address, size, shift, width)
        label = names.get(value, "") if names else ""
        return f"{value}" + (f"  {label}" if label else "") + (f"  (0x{value:X})" if width > 4 else "")
    span = f"bit {shift}" if width == 1 else f"bits {shift}-{shift + width - 1}"
    return node(name, "@bits", address, status=status, path=path, show=show,
                bitfield=(address, shift, width, size), note=note or span)


def textf(name, address, size, path, note="", status="✓"):
    """An editable fixed-size ASCII field (NUL padded)."""
    def show():
        return repr(memory.read_string(address, size))
    return node(name, "@textfield", address, status=status, path=path, show=show, textfield=(address, size),
                note=note or f"char[{size}]")


def flag_bit(index, path, label=None):
    p = require_supported()
    address = p.game_info + EVENT_FLAGS + (index // 32) * 4
    return bits(label or f"Live flag #{index}", address, 4, 1 << (index % 32), path,
                names={0: "clear", 1: "set"}, note="event-script flag (not saved)")


def _name(raw):
    return bytes(raw).split(b"\0", 1)[0].decode("shift_jis", "replace")


def _i32(raw, offset):
    return struct.unpack_from(">i", raw, offset)[0]


# ---- SCLS -----------------------------------------------------------------------------------------

def _scls_entry(entry, path):
    a = entry["address"]
    label = f"#{entry['index']}  -> {entry['stage']}"

    def make():
        return [textf("Stage name", a, 8, path + ".stage"),
                num("Start point", "u8", a + 8, path + ".start"),
                num("Room", "s8", a + 9, path + ".room"),
                bits("Wipe", a + 0xA, 1, 0x0F, path + ".wipe", note="low nibble of +0A"),
                bits("Unknown (+0A high nibble)", a + 0xA, 1, 0xF0, path + ".wipehi"),
                num("Extra (+0B)", "u8", a + 0xB, path + ".extra")]
    return group(label, path, make, value=f"point {entry['start']}, room {entry['room']}, wipe {entry['wipe']}",
                 address=a)


def scls_roots():
    p = require_supported()
    current = memory.read_s8(p.stay_room)
    roots = []
    stage = stage_info.stage_scls()
    roots.append(group(f"Stage exits (dStage_stageDt_c){'' if stage else ': none loaded'}", "st-scls.stage",
                       lambda: [_scls_entry(e, f"st-scls.stage.{e['index']}") for e in stage or ()],
                       value=f"{len(stage)} entries" if stage else "", address=stage[0]["address"] if stage else 0))
    for room in sorted(range(64), key=lambda r: (r != current, r)):
        table = stage_info.room_scls(room)
        if not table:
            continue
        roots.append(group(f"Room {room} exits{' (current)' if room == current else ''}", f"st-scls.room{room}",
                           (lambda table=table, room=room:
                            [_scls_entry(e, f"st-scls.room{room}.{e['index']}") for e in table]),
                           value=f"{len(table)} entries", address=table[0]["address"]))
    return roots, {f"rt:st-scls.stage", f"rt:st-scls.room{current}"}


# ---- FILI -----------------------------------------------------------------------------------------

WIND_LEVELS = {0: "strength 0.3", 1: "strength 0.6", 2: "strength 0.9", 3: "strength 0.0"}
FILI_FIELDS = (
    ("Dark-room flag", 0x00000001, None), ("Tingle Tuner communication blocked", 0x00000002, None),
    ("Tingle Tuner hover / item flag", 0x00000004, None), ("Dark-status slot", 0x00000078, None),
    ("Photo depth", 0x00007F80, None), ("Unknown bit 15", 1 << 15, None), ("Unknown bit 16", 1 << 16, None),
    ("Unknown bit 17", 1 << 17, None), ("Global wind level", 0x000C0000, WIND_LEVELS),
    ("Wind-line effect enabled", 0x00100000, None), ("Room particle bank", 0x1FE00000, None),
    ("Unknown bit 29", 1 << 29, None), ("Block Song of Passing", 0x40000000, None), ("Unknown bit 31", 1 << 31, None),
)


def fili_roots():
    p = require_supported()
    current = memory.read_s8(p.stay_room)
    roots = []
    for room in sorted(range(64), key=lambda r: (r != current, r)):
        record = stage_info.fili(room)
        if record is None:
            continue
        a, path = record["address"], f"st-fili.{room}"

        def make(a=a, path=path):
            return ([num("Parameters (+00)", "u32", a, path + ".param"),
                     num("Sea level (+04)", "f32", a + 4, path + ".sea", "sky / weather reference")]
                    + [bits(label, a, 4, mask, f"{path}.{label.lower()}", names) for label, mask, names in FILI_FIELDS])
        roots.append(group(f"Room {room}{' (current)' if room == current else ''}", path, make,
                           value=f"0x{record['param']:08X}, sea {record['sea']:.1f}", address=a))
    return roots, {f"rt:st-fili.{current}"}


# ---- RTBL -----------------------------------------------------------------------------------------

def rtbl_roots():
    groups = stage_info.rtbl() or []
    roots = []
    for g in groups:
        a, path = g["address"], f"st-rtbl.{g['index']}"
        rooms = ", ".join(str(v & 0x3F) + ("*" if v & 0x80 else "") for _, v in g["rooms"])

        def make(g=g, a=a, path=path):
            out = [num("Room count (+00)", "u8", a, path + ".count", "rooms in this group"),
                   bits("Reverb", a + 1, 1, 0x7F, path + ".reverb"),
                   bits("Unknown reverb-byte flag", a + 1, 1, 0x80, path + ".reverbhi"),
                   bits("Time progression", a + 2, 1, 0x03, path + ".time", {0: "stopped"}),
                   bits("Unknown time-byte flags", a + 2, 1, 0xFC, path + ".timehi"),
                   num("Unknown (+03)", "u8", a + 3, path + ".pad"),
                   node("Room list pointer (+04)", "void*", a + 4, status="✓", path=path + ".list")]
            for slot, (address, value) in enumerate(g["rooms"]):
                rp = f"{path}.room{slot}"
                out.append(group(f"[{slot}] room {value & 0x3F}{' (background)' if value & 0x80 else ''}", rp,
                                 (lambda address=address, rp=rp:
                                  [num("Packed room byte", "u8", address, rp + ".raw"),
                                   bits("Room number", address, 1, 0x3F, rp + ".room"),
                                   bits("Background flag", address, 1, 0x80, rp + ".bg"),
                                   bits("Unknown bit 6", address, 1, 0x40, rp + ".bit6")]),
                                 value=f"0x{value:02X}", address=address))
            return out
        roots.append(group(f"Group {g['index']}: rooms {rooms or '-'}", path, make,
                           value=f"reverb {g['reverb'] & 0x7F}, time {g['time'] & 3}", address=a))
    return roots, set()


# ---- event_list.dat -------------------------------------------------------------------------------

class EventData:
    """One refresh's view of the loaded event tables (bulk reads; records sliced from them)."""

    def __init__(self):
        p = require_supported()
        self.manager = p.game_info + EVENT_MANAGER
        self.flags = p.game_info + EVENT_FLAGS
        self.pointers = [memory.read_u32(self.manager + 4 * i) for i in range(8)]
        header = self.pointers[0]
        if not memory.is_valid_address(header, 0x40):
            raise ValueError("No loaded event_list.dat")
        self.header = header
        self.counts = {}
        for table, (slot, stride, limit) in TABLES.items():
            count = memory.read_s32(header + (slot - 1) * 8 + 4)
            if not 0 <= count <= limit or (count and not memory.is_valid_address(self.pointers[slot], count * stride)):
                raise ValueError(f"Invalid {table} table (count {count})")
            self.counts[table] = count
        self._buffers = {}

    def address(self, table, index):
        slot, stride, _ = TABLES[table]
        return self.pointers[slot] + index * stride

    def record(self, table, index):
        slot, stride, _ = TABLES[table]
        if not 0 <= index < self.counts[table]:
            raise ValueError(f"{table} #{index} is outside the loaded table")
        if table not in self._buffers:
            self._buffers[table] = bytes(memory.read_bytes(self.pointers[slot], self.counts[table] * stride))
        return self._buffers[table][index * stride:(index + 1) * stride]

    def chain(self, table, first, next_offset, limit=256):
        seen, index = set(), first
        while index != -1 and 0 <= index < self.counts[table] and len(seen) < limit:
            if index in seen:
                return
            seen.add(index)
            yield index
            index = _i32(self.record(table, index), next_offset)


# Record variables: (label, offset, type, count). Everything in each record, including unknowns.
EVENT_FIELDS = ((
    ("Unknown +20", 0x20, "u32", 1), ("Unknown +24", 0x24, "u32", 1), ("Priority", 0x28, "u32", 1),
    ("Staff index", 0x2C, "s32", 20), ("Staff count", 0x7C, "s32", 1), ("Start flag", 0x80, "s32", 2),
    ("Finish flag", 0x88, "s32", 3), ("End sound", 0x94, "u8", 1), ("Unknown +95", 0x95, "u8", 3),
    ("Unknown +98", 0x98, "u32", 1), ("Unknown +9C", 0x9C, "u32", 1), ("Unknown +A0", 0xA0, "u32", 1),
    ("State", 0xA4, "s32", 1), ("Unknown +A8", 0xA8, "u32", 1), ("Unknown +AC", 0xAC, "u32", 1)))
STAFF_FIELDS = (
    ("Tag ID", 0x20, "s32", 1), ("Staff ID", 0x24, "s32", 1), ("Unknown +28", 0x28, "u32", 1),
    ("Staff type", 0x2C, "s32", 1), ("First cut", 0x30, "s32", 1), ("Unknown +34", 0x34, "u32", 1),
    ("Current cut", 0x38, "s32", 1), ("Cached action index", 0x3C, "s32", 1), ("Wipe direction", 0x40, "s16", 1),
    ("Timer", 0x42, "s16", 1), ("Unknown +44", 0x44, "u8", 1), ("Unknown +45", 0x45, "u8", 1),
    ("Advance", 0x46, "u8", 1), ("Has cached action", 0x47, "u8", 1), ("Unknown +48", 0x48, "u32", 1),
    ("Unknown +4C", 0x4C, "u32", 1))
CUT_FIELDS = (
    ("Tag ID", 0x20, "u32", 1), ("Cut ID", 0x24, "u32", 1), ("Start flag", 0x28, "s32", 3),
    ("Completion flag", 0x34, "s32", 1), ("First property", 0x38, "s32", 1), ("Next cut", 0x3C, "s32", 1),
    ("Unknown +40", 0x40, "u32", 1), ("Unknown +44", 0x44, "u32", 1), ("Unknown +48", 0x48, "u32", 1),
    ("Unknown +4C", 0x4C, "u32", 1))
PROPERTY_FIELDS = (
    ("Property ID", 0x20, "s32", 1), ("Value type", 0x24, "s32", 1), ("Value pool index", 0x28, "s32", 1),
    ("Value count / string bytes", 0x2C, "s32", 1), ("Next property", 0x30, "s32", 1),
    ("Unknown +34", 0x34, "u32", 1), ("Unknown +38", 0x38, "u32", 1), ("Unknown +3C", 0x3C, "u32", 1))
NAME_NOTES = {"event": "event name", "staff": "actor binding", "cut": "action / cut name", "property": "parameter name"}
FIELD_NOTES = {"State": "0 idle, 1 ORDER, 2 PLAY, 3 ?, 4 CLOSE", "Staff type": "0 actor .. 12 create",
               "Advance": "0 same cut, 1 new cut, 2 initialized", "Value type": "0 f32, 1 xyz, 2 f32, 3 int, 4 str",
               "Staff index": "-1 = empty slot", "Next cut": "-1 ends", "Next property": "-1 ends",
               "Start flag": "-1 = none", "Finish flag": "-1 = none", "Completion flag": "-1 = none"}


def _variables(data, table, index, path, fields):
    a = data.address(table, index)

    def make():
        out = [textf("Name", a, 32, path + ".name", NAME_NOTES[table])]
        for label, offset, typ, count in fields:
            size = 1 if typ == "u8" else 2 if typ == "s16" else 4
            for element in range(count):
                name = label + (f"[{element}]" if count > 1 else "")
                out.append(num(name, typ, a + offset + element * size, f"{path}.{offset:X}.{element}",
                               FIELD_NOTES.get(label, "")))
        return out
    return group(f"{table.title()} variables", path + ".vars", make, value=f"0x{TABLES[table][1]:X} bytes", address=a)


def _flags(path, refs):
    refs = sorted({r for r in refs if 0 <= r < FLAG_COUNT})
    if not refs:
        return []
    return [group("Live flags", path + ".flags", lambda: [flag_bit(r, f"{path}.flag{r}") for r in refs],
                  value=", ".join(f"#{r}" for r in refs))]


def property_node(data, index, path):
    raw = data.record("property", index)
    typ, start, count = struct.unpack_from(">3i", raw, 0x24)
    a = data.address("property", index)

    def make():
        out = []
        pool = "int" if typ == 3 else "string" if typ == 4 else "float"
        length = count * 3 if typ == 1 else count
        if typ not in PROPERTY_TYPES or start < 0 or count < 0 or start + length > data.counts[pool]:
            out.append(text("Values", "invalid type / pool index / count", path + ".bad"))
        elif typ == 4:
            out.append(textf("String value", data.pointers[7] + start, max(1, length), path + ".str"))
        else:
            base = data.pointers[TABLES[pool][0]] + start * 4
            for element in range(min(length, 96)):
                label = f"Vector [{element // 3}].{'XYZ'[element % 3]}" if typ == 1 else f"Value [{element}]"
                out.append(num(label, "s32" if typ == 3 else "f32", base + element * 4, f"{path}.v{element}"))
        out.append(_variables(data, "property", index, path, PROPERTY_FIELDS))
        return out
    return group(f"Property #{index} {_name(raw[:32])}", path, make,
                 value=f"{PROPERTY_TYPES.get(typ, f'type {typ}')} x{count}", address=a, color="property")


def cut_node(data, index, path, current=None):
    raw = data.record("cut", index)
    a = data.address("cut", index)

    def make():
        out = [_variables(data, "cut", index, path, CUT_FIELDS)]
        out += _flags(path, [_i32(raw, o) for o in (0x28, 0x2C, 0x30, 0x34)])
        out += [property_node(data, pi, f"{path}.p{pi}") for pi in data.chain("property", _i32(raw, 0x38), 0x30)]
        return out
    return group(f"Cut #{index} {_name(raw[:32])}", path, make,
                 value=("CURRENT; " if index == current else "") + f"next #{_i32(raw, 0x3C)}", address=a, color="cut")


def staff_node(data, index, path):
    raw = data.record("staff", index)
    current, typ = _i32(raw, 0x38), _i32(raw, 0x2C)
    a = data.address("staff", index)

    def make():
        out = [_variables(data, "staff", index, path, STAFF_FIELDS)]
        cuts = list(data.chain("cut", _i32(raw, 0x30), 0x3C))
        if 0 <= current < data.counts["cut"] and current not in cuts:
            cuts.insert(0, current)            # a running staff can jump outside its authored chain
        out += [cut_node(data, ci, f"{path}.c{ci}", current) for ci in cuts]
        return out
    kind = STAFF_TYPES[typ] if 0 <= typ < len(STAFF_TYPES) else f"type {typ}"
    return group(f"Staff #{index} {_name(raw[:32])}", path, make,
                 value=f"{kind}, cut #{current}, timer {struct.unpack_from('>h', raw, 0x42)[0]}", address=a,
                 color="staff")


def event_node(data, index, path, selectors=()):
    raw = data.record("event", index)
    state, count = _i32(raw, 0xA4), _i32(raw, 0x7C)
    slots = [_i32(raw, 0x2C + 4 * i) for i in range(max(0, min(count, 20)))]
    a = data.address("event", index)

    def make():
        out = [num("Script state", "s32", a + 0xA4, path + ".state", "0 idle, 1 ORDER, 2 PLAY, 4 CLOSE"),
               _variables(data, "event", index, path, EVENT_FIELDS)]
        out += _flags(path, [_i32(raw, o) for o in range(0x80, 0x94, 4)])
        for slot, si in enumerate(slots):
            if 0 <= si < data.counts["staff"]:
                out.append(staff_node(data, si, f"{path}.s{slot}"))
            else:
                out.append(text(f"Staff slot [{slot}]", "empty (-1): the game still reads it", f"{path}.s{slot}"))
        return out
    label = f"#{index} {_name(raw[:32])}" + (f"  [EVNT {', '.join(f'0x{s:02X}' for s in selectors)}]" if selectors else "")
    return group(label, path, make, value=f"{EVENT_STATES.get(state, f'state {state}')}, {len(slots)} staff",
                 address=a, color="active" if state in (1, 2, 3, 4) else None)


def _selectors():
    out = {}
    for entry in stage_info.evnt() or ():
        out.setdefault(entry["name"], []).append(entry["index"])
    return out


def event_roots():
    try:
        data = EventData()
    except (ValueError, RuntimeError) as error:
        return [text("event_list.dat", str(error), "st-ev.none")], set(), "No loaded event_list.dat"
    selectors = _selectors()
    running = []
    for ei in range(data.counts["event"]):
        raw = data.record("event", ei)
        if _i32(raw, 0xA4) in (2, 3, 4):
            for slot in range(max(0, min(_i32(raw, 0x7C), 20))):
                si = _i32(raw, 0x2C + 4 * slot)
                if 0 <= si < data.counts["staff"]:
                    running.append(staff_node(data, si, f"st-ev.run.{ei}.{si}"))
    roots = [group("Running staff", "st-ev.run", lambda: running, value=f"{len(running)} staff")]
    roots += [event_node(data, ei, f"st-ev.{ei}", selectors.get(_name(data.record("event", ei)[:32]), ()))
              for ei in range(data.counts["event"])]
    summary = (f"{data.counts['event']} events, {data.counts['staff']} staff, {data.counts['cut']} cuts, "
               f"{data.counts['property']} properties (event manager 0x{data.manager:08X})")
    return roots, {"rt:st-ev.run"}, summary


def loaded_roots():
    """Every staff, cut and property record in the shared tables, linked or not, in pages of 64."""
    try:
        data = EventData()
    except (ValueError, RuntimeError) as error:
        return [text("event_list.dat", str(error), "st-all.none")], set(), "No loaded event_list.dat"
    builders = (("staff", "All loaded staffs", lambda i, p: staff_node(data, i, p)),
                ("cut", "All loaded cuts", lambda i, p: cut_node(data, i, p)),
                ("property", "All loaded properties", lambda i, p: property_node(data, i, p)))
    roots = []
    for table, title, build in builders:
        count = data.counts[table]

        def pages(table=table, count=count, build=build):
            return [group(f"[{start}..{min(start + 63, count - 1)}]", f"st-all.{table}.{start}",
                          (lambda start=start: [build(i, f"st-all.{table}.{i}")
                                                for i in range(start, min(start + 64, count))]),
                          address=data.address(table, start))
                    for start in range(0, count, 64)]
        roots.append(group(title, f"st-all.{table}", pages, value=f"{count} records", address=data.pointers[TABLES[table][0]]))
    return roots, set(), "Shared tables, including records no event links to"


# ---- EVNT -----------------------------------------------------------------------------------------

def evnt_roots():
    entries = stage_info.evnt() or []
    try:
        data = EventData()
        names = {_name(data.record("event", i)[:32]): i for i in range(data.counts["event"])}
    except (ValueError, RuntimeError):
        names = {}
    roots = []
    for entry in entries:
        a, path = entry["address"], f"st-evnt.{entry['index']}"

        def make(a=a, path=path):
            return [textf("Event name (+01)", a + 1, 15, path + ".name", "looked up in event_list.dat"),
                    num("Next selector (+00)", "u8", a, path + ".next", "0xFF ends the chain"),
                    num("Unknown +10", "u8", a + 0x10, path + ".u10"),
                    num("Unknown +11", "u8", a + 0x11, path + ".u11"),
                    num("Tool selector / tag (+12)", "u8", a + 0x12, path + ".tool", "0xFF = chain order"),
                    num("Spawn-played switch (+13)", "u8", a + 0x13, path + ".switch", "0xFF = no gate"),
                    num("Room index (+14)", "u8", a + 0x14, path + ".room", "0xFF = unset"),
                    num("Unknown +15", "u8", a + 0x15, path + ".u15"), num("Unknown +16", "u8", a + 0x16, path + ".u16"),
                    num("Unknown +17", "u8", a + 0x17, path + ".u17")]
        index = names.get(entry["name"])
        roots.append(group(f"0x{entry['index']:02X}  {entry['name'] or '(no name)'}", path, make,
                           value=f"event #{index}" if index is not None else "not in event_list.dat", address=a))
    return roots, set()


# ---- STB ------------------------------------------------------------------------------------------

def _stb_paragraph(base, p, path):
    def make():
        out = [num("Length / encoding word", "u16" if p["width"] == 2 else "u32", base + p["offset"], path + ".len"),
               num("Paragraph type", "u16" if p["width"] == 2 else "u32", base + p["offset"] + p["width"], path + ".type")]
        for i, v in enumerate(p["values"]):
            address = base + v["offset"]
            if v["fmt"] == "f32":
                out.append(num(v["label"], "f32", address, f"{path}.v{i}"))
            elif v["fmt"] == "s32":
                out.append(num(v["label"], "s32", address, f"{path}.v{i}"))
            elif v["fmt"] in ("u32", "uint") and v["size"] in (1, 2, 4):
                out.append(num(v["label"], {1: "u8", 2: "u16", 4: "u32"}[v["size"]], address, f"{path}.v{i}"))
            elif v["fmt"] == "text":
                out.append(textf(v["label"], address, v["size"], f"{path}.v{i}"))
            else:
                out.append(text(v["label"], v["value"], f"{path}.v{i}"))
        if p.get("error"):
            out.append(text("Error", p["error"], path + ".err"))
        return out
    values = " / ".join(v["value"] for v in p["values"][:3])
    value = ": ".join(part for part in (p["operation"], values) if part)
    return group(p["title"], path, make, value=value, address=base + p["offset"])


def _stb_commands(address, size, kind, path, limit=2048):
    out, offset, index = [], 0, 0
    while offset + 4 <= size and index < limit:
        start = address + offset
        raw = bytes(memory.read_bytes(start, 4))
        typ, param = raw[0], int.from_bytes(raw[1:], "big")
        signed = param - 0x1000000 if typ in (3, 4) and param & 0x800000 else param
        following = offset + 4 + (param if typ > 0x7F else 0)
        cp = f"{path}.{offset:X}"

        def make(start=start, typ=typ, param=param, cp=cp, following=following):
            kids = [num("Command type", "u8", start, cp + ".type"),
                    bits("Payload size" if typ > 0x7F else "Parameter", start, 4, 0x00FFFFFF, cp + ".param")]
            if typ == 0x80 and following <= size:
                payload = bytes(memory.read_bytes(start + 4, param))
                try:
                    kids += [_stb_paragraph(start + 4, p, f"{cp}.p{p['index']}") for p in paragraphs(payload, kind)]
                except ValueError as error:
                    kids.append(text("Paragraphs", str(error), cp + ".err"))
            return kids
        out.append(group(f"#{index} {COMMANDS.get(typ, f'type 0x{typ:02X}')}", cp, make,
                         value=str(signed), address=start))
        if following > size or typ == 0:
            break
        offset, index = following, index + 1
    return out


def _stb_file(data):
    head = bytes(memory.read_bytes(data, 0x20))
    if head[:4] != b"STB\0" or head[4:6] != b"\xfe\xff":
        return [text("STB data", "no STB signature at the data pointer", "st-stb.bad")]
    size = struct.unpack_from(">I", head, 8)[0]
    count = struct.unpack_from(">I", head, 12)[0]
    out = [textf("Signature", data, 4, "st-stb.sig"), num("Byte order", "u16", data + 4, "st-stb.bom"),
           num("STB version", "u16", data + 6, "st-stb.ver"), num("File size", "u32", data + 8, "st-stb.size"),
           num("Block count", "u32", data + 12, "st-stb.count"), textf("Target", data + 16, 8, "st-stb.target"),
           num("Target version", "u16", data + 30, "st-stb.tver")]
    if not 0x20 <= size <= 0x400000 or not memory.is_valid_address(data, size) or count > 4096:
        out.append(text("Blocks", f"implausible size 0x{size:X} / count {count}", "st-stb.blocks"))
        return out
    offset = 0x20
    for index in range(count):
        if offset + 8 > size:
            break
        a = data + offset
        length = memory.read_u32(a)
        kind = bytes(memory.read_bytes(a + 4, 4))
        if length < 8 or length & 3 or offset + length > size:
            out.append(text(f"Block #{index}", "invalid size", f"st-stb.b{index}"))
            break
        ident, sequence = "", a + 8
        if kind not in (b"JFVB", b"\xff\xff\xff\xff") and length >= 12:
            id_size = memory.read_u16(a + 10)
            if 12 + id_size <= length:
                ident = _name(memory.read_bytes(a + 12, id_size))
                sequence = a + 12 + ((id_size + 3) & ~3)
        bp = f"st-stb.b{index}"

        def make(a=a, kind=kind, length=length, sequence=sequence, bp=bp, ident=ident):
            kids = [num("Block size", "u32", a, bp + ".size"),
                    textf("Block type", a + 4, 4, bp + ".type") if kind != CONTROL else text("Block type", "0xFFFFFFFF", bp + ".type")]
            if kind not in (b"JFVB", b"\xff\xff\xff\xff"):
                kids += [num("Object flags", "u16", a + 8, bp + ".flags"), num("ID size", "u16", a + 10, bp + ".idsize")]
                if ident:
                    kids.append(textf("Object ID", a + 12, memory.read_u16(a + 10), bp + ".id"))
            if kind == b"JFVB":
                kids.append(text("Function values", f"{length - 8} bytes (FVB not decoded yet)", bp + ".fvb"))
            else:
                end = a + length
                kids.append(group("Sequence commands", bp + ".cmds",
                                  lambda: _stb_commands(sequence, end - sequence, kind, bp + ".cmds"),
                                  address=sequence))
            return kids
        title = TRACKS.get(kind, _name(kind) or "Unknown")
        label = "control" if kind == CONTROL else _name(kind)
        out.append(group(f"#{index} {label}" + (f" / {ident}" if ident else ""),
                         bp, make, value=f"{title}, {length} bytes", address=a))
        offset += length
    return out


def stb_roots():
    mode = memory.read_s32(DEMO_MODE)
    data = memory.read_u32(DEMO_DATA)
    playback = [num("Mode", "s32", DEMO_MODE, "st-stb.mode", "0 idle, 1 playing, 2 finished"),
                num("Frame", "s32", DEMO_FRAME, "st-stb.frame"),
                num("Frame excluding suspension", "s32", DEMO_FRAME_NO_MSG, "st-stb.framenomsg"),
                node("Current STB data", "void*", DEMO_DATA, status="✓", path="st-stb.data"),
                textf("Demo archive (mDemoArcName)", DEMO_ARC_NAME, 10, "st-stb.arc")]
    roots = [group("Playback (dDemo_manager_c)", "st-stb.play", lambda: playback,
                   value=DEMO_MODES.get(mode, f"mode {mode}") + (f", frame {memory.read_s32(DEMO_FRAME)}" if data else ""),
                   address=DEMO_DATA)]
    if data and memory.is_valid_address(data, 0x20):
        roots.append(group(f"Current STB  ({memory.read_string(DEMO_ARC_NAME, 10) or 'demo'})", "st-stb.file",
                           lambda: _stb_file(data), value=f"{DEMO_MODES.get(mode, mode)}", address=data))
    else:
        roots.append(text("Current STB", "none: no cutscene has started since the stage loaded", "st-stb.none"))
    return roots, {"rt:st-stb.play", "rt:st-stb.file"}
