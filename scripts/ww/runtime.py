"""Runtime variables for the Inspector: the Runtime tab (Game Info, Actor Globals, Game Globals) and
the class trees in the Processes view.

Class layouts are the GameCube decomp ones (ww/data/layouts.json, from the Dolphin toolkit). Wind
Waker HD keeps some of them and moves others, so every field carries how its HD placement is known:
  "✓"   the HD offset was read from HD code (constructors, accessors; see below and docs/WindWakerHD/wwhd-port.md)
  "GC"  GameCube layout inside a block that sits where HD code puts it and keeps its GameCube size
  "GC?" GameCube layout inside a class whose HD size differs; offsets may be off past the change
  "HD"  an HD-only field (no GameCube counterpart)

Placement rules (GameCube offset -> HD offset), per class:
  dSv_info_c        unchanged, at *0x101F84DC + 0x20 (ww/flags.py has the anchors)
  dComIfG_play_c    game_info + 0x12A0, 0x4A90 bytes; ranges from its constructor (0x0251FD94),
                    ::ct, ::itemInit (0x025248BC), createParticle and dScnPly_Execute (PLAY_RANGES)
  base_process_class  unchanged to mParameters (+0xB0); HD inserts a word at +0xB4 and mSubType moves
                    to +0xB8 (process type checks read +0xB8); 0xBC bytes
  leafdraw_class    mpDrawMtd .. mDwPi +4 (0xC4 bytes)
  fopAc_ac_c        actor_type .. eventInfo +4 (fopAc_Create 0x025D4C70: mAcType 0xC4, mAcTg 0xC8,
                    mDwTg 0xDC, sub_method 0xF0); dKy_tevstr_c tevStr at 0x110 is 0x1C8 bytes in HD
                    (GC 0xB0); setID .. stealItemLeft +0x11C (setID 0x2D8, group 0x2DA, cullType 0x2DB,
                    status 0x2E0, home 0x2EC, current 0x314, scale 0x330, speed 0x33C, speedF 0x370);
                    0x3AC bytes
  actor classes     fields below fopAc_ac_c sit at GameCube + 0x11C. A class is "GC" when the HD
                    instance size (its profile) is the GameCube size + 0x118/0x11C/0x120 (the class end
                    re-aligned to 8), otherwise "GC?" (some member changed size; Link is 0x8284 in HD,
                    0x4C28 + 0x11C would be 0x4D44).
HD proc ids are matched to GameCube PROC names and classes in ww/data/hd_procs.json.
"""
import json
import os
import struct

from . import memory
from .profile import require_supported

PLAY_OFFSET, PLAY_SIZE = 0x12A0, 0x4A90
INFO_OFFSET = 0x20
MAX_ELEMENTS = 512
ACTOR_SHIFT = 0x11C
ACTOR_CONSISTENT = (0x118, 0x11C, 0x120)
PROFILE_LIST, PROFILE_COUNT = 0x101F3EE0, 486

PRIMITIVES = {
    "u8": ("u8", 1), "s8": ("s8", 1), "bool": ("u8", 1), "char": ("u8", 1), "u16": ("u16", 2),
    "s16": ("s16", 2), "short": ("s16", 2), "u32": ("u32", 4), "s32": ("s32", 4), "int": ("s32", 4),
    "BOOL": ("s32", 4), "fpc_ProcID": ("u32", 4), "size_t": ("u32", 4), "uintptr_t": ("u32", 4),
    "f32": ("f32", 4), "float": ("f32", 4), "u64": ("u64", 8), "s64": ("s64", 8), "OSTime": ("s64", 8),
    "f64": ("f64", 8), "MtxP": ("ptr", 4), "void*": ("ptr", 4), "dCcMassS_ObjCallback": ("ptr", 4),
    # enums are 4 bytes in both compilers
    "Mode_e": ("s32", 4), "Type_e": ("s32", 4), "Type": ("s32", 4), "SpecificType": ("s32", 4),
    "State_e": ("s32", 4), "MenuClothType": ("s32", 4), "daObjMkiek_State": ("s32", 4),
}
HD_SIZE = {"dStage_stageDt_c": 0x80, "dEvent_manager_c": 0x540, "dAttention_c": 0x198,
           "dComIfG_play_c": PLAY_SIZE, "dKy_tevstr_c": 0x1C8, "base_process_class": 0xBC,
           "leafdraw_class": 0xC4, "fopAc_ac_c": 0x3AC, "dStage_roomStatus_c": 0x22C}
SAVE_VERIFIED = {"mSavedata", "mMemory", "mDan", "mZone", "mRestart", "mTurnRestart", "mEvent", "mSave"}
STAGE_DATA_VERIFIED = {"mpRoomReads", "mpScls", "mpEventInfo"}

PLAY_VERIFIED = {
    "mBgS", "mCcS", "mADM", "mCurStage", "mNextStage", "mStageData", "mEvtCtrl", "mEvtManager", "mAttention",
    "mVibration", "mDetect", "mParticle", "mDemo", "mpWoodPacket", "mpFlowerPacket", "mLkDArcIdx",
    "mDlstWindowNum", "mStatus", "mpPlayerPtr", "mItemScopeWipeScale", "mItemLifeCount", "mItemRupeeCount",
    "mNpcNameMessageID", "mItemNameMessageID", "mItemKeyNumCount", "mMesgStatus", "mSelectItem",
    "mSelectEquip", "mMetronome", "mGameoverStatus", "mMenuCollect", "mHeapLockFlag", "mNowVibration",
    "mInputPassword", "m2dShow", "mMesgCamInfo", "mPlayerInfoBuffer", "mpAgb", "mMinigameFlags", "mTimerInfo",
    "mCurrentWindow", "mCurrentView", "mCurrentViewport", "mCurrentGrafPort", "mIkadaShipBeforeRoomId",
    "mIkadaLinkPos", "mpItemTable", "mpFmapData",
}
PLAY_RANGES = ((0x0000, 0x3F34, 0), (0x3F34, 0x3F38, None), (0x3F38, 0x4568, -8), (0x4568, 0x46F8, -4),
               (0x46F8, 0x4700, None), (0x4700, 0x4798, -4), (0x4798, 0x4838, None), (0x4838, 0x4933, -0x18),
               (0x4933, 0x493B, None), (0x493B, 0x4966, -0x16), (0x4966, 0x4977, None), (0x4977, 0x497B, 9),
               (0x497B, 0x4980, None), (0x4980, 0x4A7C, 0x10))
PLAY_HD_FIELDS = (
    (0x4794, "void*", "ptr_4794", [], "HD"), (0x4798, "void*", "ptr_4798", [], "HD"),
    (0x479C, "void*", "ptr_479C", [], "HD"), (0x47A0, "JKRArchive*", "mpMenuArchive", [], "HD"),
    (0x47A4, "void*", "ptr_47A4", [], "HD"), (0x47A8, "void*", "ptr_47A8", [], "HD"),
    (0x47AC, "void*", "ptr_47AC", [], "HD"), (0x47B0, "SafeString", "mLkDArc", [], "HD"),
) + tuple((offset, "void*", f"ptr_{offset:04X}", [], "HD") for offset in range(0x47C4, 0x4810, 4)) + (
    (0x4810, "dPa_control_c*", "mParticle", [], "✓"), (0x4814, "dDemo_manager_c*", "mDemo", [], "✓"),
    (0x4818, "void*", "ptr_4818", [], "HD"), (0x481C, "void*", "ptr_481C", [], "HD"),
    (0x491B, "u8", "mSelectItem", [5], "✓"), (0x4920, "u8", "mSelectEquip", [5], "✓"),
    (0x4950, "WBufferedSafeString", "mInputPassword", [], "✓"), (0x4A8C, "u8", "field_0x4A8C", [], "HD"),
)
PROCESS_VERIFIED = {"mBsType", "mBsPcId", "mProcName", "mPauseFlag", "mInitState", "mCreateResult", "mProfName",
                    "mpProf", "mLyTg", "mpPcMtd", "mpUserData", "mParameters", "mSubType"}
ACTOR_VERIFIED = {"base", "actor_type", "actor_tag", "draw_tag", "sub_method", "setID", "group", "cullType",
                  "actor_status", "actor_condition", "home", "old", "current", "shape_angle", "scale", "speed",
                  "cullMtx", "box", "sphere", "cullSizeFar", "speedF", "argument"}
# Per-class placement: GameCube ranges (start, end, delta or None = not in HD), HD-only fields, verified names.
CLASS_MAPS = {
    "dComIfG_play_c": dict(ranges=PLAY_RANGES, extra=PLAY_HD_FIELDS, verified=PLAY_VERIFIED,
                           drop=("mSelectItem", "mSelectEquip", "mInputPassword")),
    "base_process_class": dict(ranges=((0, 0xB4, 0), (0xB4, 0xB8, 4)), verified=PROCESS_VERIFIED,
                               extra=((0xB4, "u32", "field_0xB4", [], "HD"),)),
    "leafdraw_class": dict(ranges=((0, 0xB8, 0), (0xB8, 0xC0, 4)), verified={"base"}, extra=()),
    "fopAc_ac_c": dict(ranges=((0, 0xC0, 0), (0xC0, 0x1BC, 4), (0x1BC, 0x290, ACTOR_SHIFT)),
                       verified=ACTOR_VERIFIED, extra=()),
}
# HD structures with no GameCube layout entry: name -> (size, [(offset, type, name, dims, status)]).
CUSTOM = {
    "SafeString": (0x14, []), "WBufferedSafeString": (0x30, []),
    "HD profile": (0x30, [
        (0x00, "s32", "layer", [], "✓"), (0x04, "u16", "listID", [], "✓"), (0x06, "u16", "listPrio", [], "✓"),
        (0x08, "s16", "procName", [], "✓"), (0x0C, "void*", "method (process_method_class*)", [], "✓"),
        (0x10, "u32", "instanceSize", [], "✓"), (0x14, "u32", "sizeOther", [], "✓"),
        (0x18, "u32", "parameters", [], "✓"), (0x1C, "void*", "leaf draw method", [], "GC"),
        (0x20, "s16", "drawPriority", [], "GC"), (0x24, "void*", "sub_method (actor_method_class*)", [], "✓"),
        (0x28, "u32", "status", [], "✓"), (0x2C, "u8", "group", [], "✓"), (0x2D, "u8", "cullType", [], "✓")]),
    "HD actor methods": (0x14, [
        (0x00, "void*", "create", [], "✓"), (0x04, "void*", "delete", [], "✓"), (0x08, "void*", "execute", [], "✓"),
        (0x0C, "void*", "isDelete", [], "✓"), (0x10, "void*", "draw", [], "✓")]),
    "HD object name": (0xC, [(0x0, "char", "name", [8], "✓"), (0x8, "s16", "procName", [], "✓"),
                             (0xA, "s8", "subtype", [], "✓")]),
    "HD chunk loader": (0xC, [(0x0, "char", "tag", [8], "✓"), (0x8, "void*", "init", [], "✓")]),
    "HD matrix 3x4": (0x30, [(0x0, "f32", "row", [3, 4], "✓")]),
    "HD matrix 4x4": (0x40, [(0x0, "f32", "row", [4, 4], "✓")]),
}
_layouts = None
_procs = None


def _load(name):
    with open(os.path.join(os.path.dirname(__file__), "data", name), encoding="utf-8") as source:
        return json.load(source)


def layouts():
    global _layouts
    if _layouts is None:
        _layouts = _load("layouts.json")["classes"]
    return _layouts


def hd_procs():
    """HD proc id (str) -> {proc, cls, source, hd_size, gc_size, profile}."""
    global _procs
    if _procs is None:
        _procs = _load("hd_procs.json")["procs"]
    return _procs


def proc_info(proc_id):
    return hd_procs().get(str(proc_id))


def _chain(typ):
    out, seen = [], set()
    while typ in layouts() and typ not in seen:
        seen.add(typ)
        out.append(typ)
        bases = layouts()[typ]["b"]
        if not bases:
            break
        typ = bases[0]
    return out


def is_actor_class(typ):
    return "fopAc_ac_c" in _chain(typ)


def type_size(typ):
    if typ.endswith("*"):
        return 4
    if typ in PRIMITIVES:
        return PRIMITIVES[typ][1]
    if typ in CUSTOM:
        return CUSTOM[typ][0]
    if typ in HD_SIZE:
        return HD_SIZE[typ]
    cls = layouts().get(typ)
    return cls.get("s") if cls else None


def node(name, typ, address, dims=(), status="GC", path="", **extra):
    n = dict(name=name, type=typ, address=address, dims=list(dims), status=status, path=path or name)
    n.update(extra)
    return n


def group(name, path, make, value="", status="✓", address=0, **extra):
    """A virtual folder whose children come from make()."""
    return node(name, "", address, status=status, path=path, make=make, value=value, **extra)


def text(name, value, path, status=""):
    """A leaf that only shows text."""
    return node(name, "@text", 0, status=status, path=path, value=value)


def expandable(n):
    if "make" in n:
        return True
    if n["type"] == "@text":
        return False
    if n["dims"]:
        return None not in n["dims"]
    typ = n["type"]
    if typ.endswith("*") or typ in PRIMITIVES:
        return False
    if typ in CUSTOM:
        return bool(CUSTOM[typ][1])
    return typ in layouts()


def _mapped_fields(typ, cls):
    m = CLASS_MAPS[typ]
    out = []
    for offset, ftyp, name, dims in cls["f"]:
        delta = next((d for start, end, d in m["ranges"] if start <= offset < end), None)
        if delta is None or name in m.get("drop", ()):
            continue
        out.append((offset + delta, ftyp, name, dims, "✓" if name in m["verified"] else "GC"))
    names = {f[2] for f in out}
    out += [f for f in m["extra"] if f[2] not in names]
    return sorted(out, key=lambda f: f[0])


def children(n):
    if "make" in n:
        return n["make"]()
    typ, address, path = n["type"], n["address"], n["path"]
    if n["dims"]:
        if None in n["dims"]:
            return []
        first, rest = n["dims"][0], n["dims"][1:]
        if typ == "HD profile*" and not rest:       # follow the profile pointers
            out = []
            for i in range(min(first, MAX_ELEMENTS)):
                pointer = memory.read_u32(address + 4 * i)
                info = proc_info(i) or {}
                label = f"[{i}] {info.get('proc') or ''}".rstrip()
                if pointer and memory.is_valid_address(pointer, 0x30):
                    out.append(node(label, "HD profile", pointer, (), "✓", f"{path}[{i}]"))
                else:
                    out.append(node(label, "void*", address + 4 * i, (), "✓", f"{path}[{i}]"))
            return out
        size = type_size(typ)
        if size is None:
            return []
        for extra in rest:
            size *= extra
        return [node(f"[{i}]", typ, address + i * size, rest, n["status"], f"{path}[{i}]",
                     actor_status=n.get("actor_status"))
                for i in range(min(first, MAX_ELEMENTS))]
    if typ in CUSTOM:
        return [node(name, ftyp, address + offset, dims, status, f"{path}.{name}")
                for offset, ftyp, name, dims, status in CUSTOM[typ][1]]
    cls = layouts().get(typ)
    if cls is None:
        return []
    if typ in CLASS_MAPS:
        out = [node(name, ftyp, address + offset, dims, status, f"{path}.{name}",
                    actor_status=n.get("actor_status"))
               for offset, ftyp, name, dims, status in _mapped_fields(typ, cls)]
        if typ == "fopAc_ac_c":            # tevStr grew in HD: its insides are unverified
            for child in out:
                if child["type"] == "dKy_tevstr_c":
                    child["status"] = "GC?"
        return out
    inherited = n["status"]
    if typ in HD_SIZE:
        inherited = "GC?"
    elif inherited in ("✓", "HD"):
        inherited = "GC"
    actor = is_actor_class(typ) and typ != "fopAc_ac_c"
    if actor:
        inherited = n.get("actor_status") or "GC?"
    out = []
    for base in cls["b"]:
        out.append(node(f"<{base}>", base, address, (), inherited, f"{path}.<{base}>",
                        actor_status=n.get("actor_status")))
    limit = HD_SIZE.get(typ)
    for offset, ftyp, name, dims in cls["f"]:
        if not actor and limit is not None and offset >= limit:
            continue
        status = inherited
        if path.startswith("save") and name in SAVE_VERIFIED:
            status = "✓"
        elif typ == "dStage_stageDt_c" and name in STAGE_DATA_VERIFIED:
            status = "✓"
        hd_offset = offset + (ACTOR_SHIFT if actor else 0)
        out.append(node(name, ftyp, address + hd_offset, dims, status, f"{path}.{name}",
                        actor_status=n.get("actor_status")))
    return out


def kind(n):
    """The memory read/write kind for an editable leaf, or None."""
    if "make" in n or n["type"] == "@text" or n["dims"] or n["type"].endswith("*"):
        return None
    prim = PRIMITIVES.get(n["type"])
    return prim[0] if prim and prim[0] != "ptr" else None


def _string(address, size):
    raw = bytes(memory.read_bytes(address, size))
    return raw.split(b"\0", 1)[0].decode("ascii", "replace")


def value_text(n):
    if "show" in n:                      # computed leaves (bit fields, text fields)
        return n["show"]()
    if "make" in n or n["type"] == "@text":
        return n.get("value", "")
    typ, address = n["type"], n["address"]
    if not memory.is_valid_address(address, max(1, type_size(typ) or 1)):
        return "(unmapped)"
    if n["dims"]:
        if typ == "char" and len(n["dims"]) == 1:
            return repr(_string(address, n["dims"][0]))
        return f"[{' x '.join('?' if d is None else str(d) for d in n['dims'])}]"
    if typ.endswith("*") or PRIMITIVES.get(typ, ("",))[0] == "ptr":
        return f"0x{memory.read_u32(address):08X}"
    if typ == "SafeString":
        text = memory.read_pointer(address, 1)
        return repr(_string(text, 32)) if text else "(null)"
    if typ == "WBufferedSafeString":
        text = memory.read_pointer(address, 2)
        if not text:
            return "(null)"
        chars = struct.unpack(">17H", bytes(memory.read_bytes(text, 34)))
        return repr("".join(chr(c) for c in chars).split("\0", 1)[0])
    prim = kind(n)
    if prim is None:
        size = n.get("size") or type_size(typ)
        return f"{{{typ}}}" + (f"  0x{size:X} bytes" if size else "")
    value = getattr(memory, "read_" + prim)(address)
    if prim in ("f32", "f64"):
        return f"{value:.4f}"
    if prim in ("u8", "s8", "u16", "s16", "u32", "s32"):
        return f"{value}  (0x{value & 0xFFFFFFFF:X})"
    return str(value)


# ---- Game Info ------------------------------------------------------------------------------------

def roots():
    """Top-level nodes of the Game Info tree."""
    p = require_supported()
    nodes = []
    save = memory.read_pointer(p.save_pointer, INFO_OFFSET + 0x12A0)
    if save:
        nodes.append(node("save", "dSv_info_c", save + INFO_OFFSET, status="✓", path="save"))
    nodes.append(node("play", "dComIfG_play_c", p.game_info + PLAY_OFFSET, status="✓", path="play"))
    return nodes


# ---- processes ------------------------------------------------------------------------------------

def actor_status(info):
    """'GC' when the HD instance size confirms the GameCube layout below fopAc_ac_c, else 'GC?'."""
    if not info or not info.get("gc_size") or not info.get("hd_size"):
        return "GC?"
    return "GC" if info["hd_size"] - info["gc_size"] in ACTOR_CONSISTENT else "GC?"


def process_class_node(process, path=None):
    """The class tree root for one process dict from ww.process.processes()."""
    info = proc_info(process["proc"])
    cls = info.get("cls") if info else None
    if process["kind"] == "actor":
        typ = cls if cls in layouts() and is_actor_class(cls) else "fopAc_ac_c"
    elif cls in layouts():
        typ = cls
    else:
        typ = "leafdraw_class" if process["kind"] in ("leaf", "kankyo", "msg") else "base_process_class"
    status = "✓" if typ in CLASS_MAPS else actor_status(info) if process["kind"] == "actor" else "GC?"
    return node(f"class {typ}", typ, process["address"], status=status,
                path=path or f"proc{process['address']:08X}", actor_status=actor_status(info),
                size=(info or {}).get("hd_size") if typ == (info or {}).get("cls") else None)


def match_text(info):
    if not info or not info.get("proc"):
        return (info or {}).get("note") or "no GameCube counterpart"
    how = {"name": "matched by object name", "order": "matched by proc order (unconfirmed)",
           "code": "matched from HD code (" + info.get("note", "").removeprefix("code: ") + ")"}.get(info["source"], "")
    sizes = f"HD 0x{info['hd_size']:X}" if info.get("hd_size") else ""
    if info.get("gc_size"):
        sizes += f" / GC 0x{info['gc_size']:X}"
    return ", ".join(t for t in (how, sizes) if t)


# ---- Actor Globals --------------------------------------------------------------------------------

def actor_globals(processes):
    """One virtual folder per HD proc: its profile, method table and live instances."""
    by_proc = {}
    for p in processes:
        by_proc.setdefault(p["proc"], []).append(p)
    rows = []
    for key, info in hd_procs().items():
        proc_id = int(key)
        profile = info.get("profile")
        slot = PROFILE_LIST + 4 * proc_id
        if memory.is_valid_address(slot, 4):                 # the live list (it is static data in cking.rpx)
            live_profile = memory.read_u32(slot)
            if live_profile and memory.is_valid_address(live_profile, 0x30):
                profile = live_profile
        if not profile:
            continue
        label = f"{info.get('proc') or f'proc {proc_id}'}" + (f"  ({info['cls']})" if info.get("cls") else "")
        live = by_proc.get(proc_id, [])

        def make(proc_id=proc_id, info=info, profile=profile, live=live):
            kids = [node("g_profile", "HD profile", profile, status="✓", path=f"ag{proc_id}.profile")]
            sub = memory.read_u32(profile + 0x24) if memory.is_valid_address(profile + 0x24, 4) else 0
            if sub and memory.is_valid_address(sub, 0x14):
                kids.append(node("method table", "HD actor methods", sub, status="✓", path=f"ag{proc_id}.methods"))
            kids.append(text("GameCube match", match_text(info), f"ag{proc_id}.match"))
            if live:
                kids.append(group(f"instances ({len(live)})", f"ag{proc_id}.live",
                                  lambda: [dict(process_class_node(p, f"ag{proc_id}.live.{p['address']:08X}"),
                                                name=f"bsPcId {p['pid']}  {p['name']}") for p in live]))
            return kids

        rows.append(group(label, f"ag{proc_id}.{(info.get('proc') or '').lower()}.{(info.get('cls') or '').lower()}",
                          make, value=f"proc {proc_id}" + (f", {len(live)} live" if live else ""),
                          status="✓" if info.get("source") in ("name", "code") else "GC?", address=profile))
    rows.sort(key=lambda n: n["name"].lower())
    return rows


# ---- Game Globals ---------------------------------------------------------------------------------

def game_globals():
    """[(library, [nodes])]: the HD globals located in cking.rpx, grouped like the original's libraries."""
    p = require_supported()
    save = memory.read_u32(p.save_pointer) if memory.is_valid_address(p.save_pointer, 4) else 0
    v = lambda name, typ, address, dims=(), path=None: node(name, typ, address, dims, "✓",
                                                            path or "gg." + name.lower())
    libraries = [
        ("f_pc (process framework)", [
            v("g_fpcPf_ProfileList", "HD profile*", PROFILE_LIST, [PROFILE_COUNT]),
            v("fpcLy layer list", "void*", p.layer_list, [3]),
            v("g_fpcLf_type", "int", p.type_leaf), v("g_fpcNd_type", "int", p.type_node),
        ]),
        ("f_op (actor / kankyo / message processes)", [
            v("g_fopAc_type", "int", p.type_actor), v("g_fopKy_type", "int", p.type_kankyo),
            v("g_fopMsg_type", "int", p.type_msg), v("actor queue (g_fopAcTg_Queue)", "void*", p.actor_queue, [3]),
            v("cull box table", "fopAc_cullSizeBox", 0x101F30F0, [14]),
        ]),
        ("d_com_inf_game", [
            v("g_dComIfG_gameInfo.play", "dComIfG_play_c", p.game_info + PLAY_OFFSET, path="play"),
            v("SaveData (dSv_info_c - 0x20)", "void*", p.save_pointer),
        ] + ([v("dSv_info_c (SaveData + 0x20)", "dSv_info_c", save + INFO_OFFSET, path="save")] if save else [])),
        ("d_stage", [
            v("dStage_roomControl_c::mStayNo", "s8", p.stay_room),
            v("dStage_roomControl_c::mStatus", "dStage_roomStatus_c", p.room_status, [64]),
            v("l_objectName", "HD object name", p.actor_names, [p.actor_name_count]),
            v("stage chunk loaders", "HD chunk loader", 0x101EBCC0, [34]),
            v("room chunk loaders", "HD chunk loader", 0x101EBE58, [22]),
        ]),
        ("m_Do_ext (heaps)", [
            v("gameHeap", "void*", 0x1048CF28, [2]), v("zeldaHeap", "void*", 0x1048CF34),
            v("commandHeap", "void*", 0x1048CF3C), v("archiveHeap", "void*", 0x1048CF44),
        ]),
        ("camera / matrices", [
            v("camera table", "void*", p.camera_table), v("view matrix", "HD matrix 3x4", p.view_matrix),
            v("projection matrix", "HD matrix 4x4", p.projection_matrix),
        ]),
        ("d_msg", [v("MsgMgr::sInstance", "void*", 0x101F4B5C)]),
    ]
    return libraries
