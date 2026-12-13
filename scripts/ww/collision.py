"""Wind Waker HD background collision (DZB) reader, ported from the Dolphin viewer's
collision_geo module.

Layouts verified in the USA v0 executable (cking.rpx):
  dBgS manager       = g_dComIfG_gameInfo + 0x12A0 (call to cBgS::GroundCross, 0x02113CE0)
  m_chk_element[256] stride 0x14: +0 cBgW*, +4 flags (bit 0 in use), +8 actor id,
                     +0xC actor*   (cBgS::GetBgWPointer 0x02008498, GetActorPointer 0x02008438,
                     cBgS_ChkElm::init 0x02007F60)
  cBgW               +0x6C u8 flags (0x20 global, 0x01 move BG), +0x90 world vertices,
                     +0x94 cBgD_t* (cBgW::Set 0x0200A030)
  cBgD_t (DZB)       +0 v_num, +4 v_tbl, +8 t_num, +0xC t_tbl, +0x20 g_num, +0x24 g_tbl,
                     +0x28 ti_num, +0x2C ti_tbl; tri counts read at +8/+0x10/+0x18 in cBgW::Set
These match the GameCube layout, so the GameCube reader logic carries over unchanged.
"""
import struct

from . import memory
from .profile import require_supported

CHK_ELEM_COUNT = 256
CHK_ELEM_STRIDE = 0x14
OFF_BGW_PTR, OFF_BGW_FLAGS, OFF_BGW_ACTOR_ID, OFF_BGW_ACTOR = 0x00, 0x04, 0x08, 0x0C
OFF_CBGW_FLAGS, OFF_CBGW_PM_VTX, OFF_CBGW_PM_BGD, OFF_CBGW_ROOT_GROUP = 0x6C, 0x90, 0x94, 0xA4
FLAG_MOVE_BG, FLAG_GLOBAL = 0x01, 0x20
DBGS_OFFSET = 0x12A0
TRIANGLE_SIZE, VERTEX_SIZE, TI_SIZE, GROUP_SIZE = 10, 12, 16, 0x34


def manager_address():
    return require_supported().game_info + DBGS_OFFSET


def _ok(address, size):
    return bool(address) and memory.is_valid_address(address, max(1, size))


def tri_normal(v0, v1, v2):
    """Unit face normal via cross((v1-v0),(v2-v0)); winding as stored in the DZB."""
    ax, ay, az = v1[0] - v0[0], v1[1] - v0[1], v1[2] - v0[2]
    bx, by, bz = v2[0] - v0[0], v2[1] - v0[1], v2[2] - v0[2]
    nx, ny, nz = ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx
    length = (nx * nx + ny * ny + nz * nz) ** 0.5
    if length < 1e-9:
        return (0.0, 0.0, 0.0)
    return (nx / length, ny / length, nz / length)


def classify(ny):
    """cBgW_CheckB* thresholds: ny >= 0.5 ground, ny < -0.8 roof, otherwise wall."""
    if ny >= 0.5:
        return "ground"
    if ny < -0.8:
        return "roof"
    return "wall"


def surface_class(mesh, index):
    """Ground triangles Link's slide code accepts (special code 1, not ground code 8) are slopes."""
    cls = mesh["classes"][index]
    if cls != "ground":
        return cls
    return "slope" if mesh["special_codes"][index] == 1 and mesh["ground_codes"][index] != 8 else "ground"


def _vertex_probe(v_tbl, v_num):
    """A few exact vertices, to notice when a moving mesh's pose changes."""
    if v_num <= 0:
        return b""
    indices = sorted({0, v_num // 3, (2 * v_num) // 3, v_num - 1})
    return b"".join(bytes(memory.read_bytes(v_tbl + i * VERTEX_SIZE, VERTEX_SIZE)) for i in indices)


def _read_mesh(slot, bgw, pm_bgd, flags, actor, actor_id, actor_owned):
    v_num = memory.read_s32(pm_bgd + 0x00)
    t_num = memory.read_s32(pm_bgd + 0x08)
    t_tbl = memory.read_u32(pm_bgd + 0x0C)
    g_num, g_tbl = memory.read_s32(pm_bgd + 0x20), memory.read_u32(pm_bgd + 0x24)
    ti_num, ti_tbl = memory.read_s32(pm_bgd + 0x28), memory.read_u32(pm_bgd + 0x2C)
    v_tbl = memory.read_u32(bgw + OFF_CBGW_PM_VTX)
    if not (0 < v_num < 300000 and 0 < t_num < 600000):
        return None
    if not (_ok(v_tbl, v_num * VERTEX_SIZE) and _ok(t_tbl, t_num * TRIANGLE_SIZE)):
        return None
    vertex_bytes = bytes(memory.read_bytes(v_tbl, v_num * VERTEX_SIZE))
    flat = struct.unpack(">%df" % (v_num * 3), vertex_bytes)
    verts = [flat[i:i + 3] for i in range(0, len(flat), 3)]
    triangle_bytes = bytes(memory.read_bytes(t_tbl, t_num * TRIANGLE_SIZE))
    ti_words = []
    if 0 < ti_num < 600000 and _ok(ti_tbl, ti_num * TI_SIZE):
        ti_bytes = bytes(memory.read_bytes(ti_tbl, ti_num * TI_SIZE))
        ti_words = [struct.unpack_from(">4I", ti_bytes, i * TI_SIZE) for i in range(ti_num)]
    groups = []
    if 0 < g_num < 65536 and _ok(g_tbl, g_num * GROUP_SIZE):
        group_bytes = bytes(memory.read_bytes(g_tbl, g_num * GROUP_SIZE))
        groups = [(struct.unpack_from(">H", group_bytes, i * GROUP_SIZE + 0x24)[0],
                   struct.unpack_from(">I", group_bytes, i * GROUP_SIZE + 0x30)[0]) for i in range(g_num)]
    tris, exit_ids, special_codes, ground_codes, classes, normals = [], [], [], [], [], []
    for i in range(t_num):
        a, b, c, ti, group = struct.unpack_from(">5H", triangle_bytes, i * TRIANGLE_SIZE)
        if a >= v_num or b >= v_num or c >= v_num:
            a = b = c = 0  # malformed entry: degenerate, so it never draws
        tris.append((a, b, c, ti, group))
        if ti < len(ti_words):
            info0, info1 = ti_words[ti][0], ti_words[ti][1]
            exit_ids.append((info0 >> 13) & 0x3F)
            special_codes.append((info1 >> 12) & 0x0F)
            ground_codes.append((info1 >> 21) & 0x1F)
        else:
            exit_ids.append(0x3F)
            special_codes.append(0)
            ground_codes.append(0)
        normal = tri_normal(verts[a], verts[b], verts[c])
        normals.append(normal)
        classes.append(classify(normal[1]))
    return dict(slot=slot, bgw=bgw, pm_bgd=pm_bgd, flags=flags, is_global=bool(flags & FLAG_GLOBAL),
                is_movebg=bool(flags & FLAG_MOVE_BG) or actor_owned, actor=actor, actor_id=actor_id,
                v_num=v_num, t_num=t_num, v_tbl=v_tbl, t_tbl=t_tbl, g_num=g_num, g_tbl=g_tbl,
                ti_num=ti_num, ti_tbl=ti_tbl, ti_words=ti_words, groups=groups,
                root_group=memory.read_s32(bgw + OFF_CBGW_ROOT_GROUP), verts=verts, tris=tris,
                normals=normals, classes=classes, exit_ids=exit_ids, special_codes=special_codes,
                ground_codes=ground_codes, vertex_probe=_vertex_probe(v_tbl, v_num))


def read_collision(cache=None):
    """Scan dBgS.m_chk_element[256]; returns {"meshes": {slot: mesh}, "changed": bool}.

    Pass the previous result as `cache`: static meshes are reused without re-reading their
    tables, and moving meshes are re-read only when their vertex probe changes.
    """
    manager = manager_address()
    old = (cache or {}).get("meshes", {})
    meshes, changed = {}, False
    table = bytes(memory.read_bytes(manager, CHK_ELEM_COUNT * CHK_ELEM_STRIDE))
    for slot in range(CHK_ELEM_COUNT):
        bgw, flags, actor_id, actor = struct.unpack_from(">4I", table, slot * CHK_ELEM_STRIDE)
        if not (flags & 1) or not _ok(bgw, 0xA8):
            continue
        pm_bgd = memory.read_u32(bgw + OFF_CBGW_PM_BGD)
        if not _ok(pm_bgd, 0x30):
            continue
        cbgw_flags = memory.read_u8(bgw + OFF_CBGW_FLAGS)
        actor_owned = _ok(actor, 4) and not (cbgw_flags & FLAG_GLOBAL)
        v_tbl = memory.read_u32(bgw + OFF_CBGW_PM_VTX)
        v_num, t_num = memory.read_s32(pm_bgd), memory.read_s32(pm_bgd + 8)
        prev = old.get(slot)
        same = (prev is not None and prev["bgw"] == bgw and prev["pm_bgd"] == pm_bgd and prev["v_tbl"] == v_tbl
                and prev["v_num"] == v_num and prev["t_num"] == t_num)
        if same and (not prev["is_movebg"] or _vertex_probe(v_tbl, v_num) == prev["vertex_probe"]):
            prev["actor"], prev["actor_id"] = actor, actor_id
            meshes[slot] = prev
            continue
        mesh = _read_mesh(slot, bgw, pm_bgd, cbgw_flags, actor, actor_id, actor_owned)
        if mesh is not None:
            meshes[slot] = mesh
            changed = True
    if set(meshes) != set(old):
        changed = True
    return dict(meshes=meshes, changed=changed, manager=manager)


def summary(snapshot):
    meshes = snapshot["meshes"].values()
    return dict(meshes=len(snapshot["meshes"]), triangles=sum(m["t_num"] for m in meshes),
                movebg=sum(1 for m in snapshot["meshes"].values() if m["is_movebg"]))


# Ti (triangle property) record bit fields: (word, shift, width), from the GameCube viewer's
# collision_tools.FIELDS; HD reads the same 16-byte records (cBgD_t +0x2C).
PROPERTY_FIELDS = {
    "camera_id": (0, 0, 8), "material_sound": (0, 8, 5), "exit_id": (0, 13, 6),
    "poly_color": (0, 19, 8), "shadow_through": (0, 27, 1),
    "link_no": (1, 0, 8), "wall_code": (1, 8, 4), "special_code": (1, 12, 4),
    "attribute_code": (1, 16, 5), "ground_code": (1, 21, 5),
    "camera_move_bg": (2, 0, 8), "room_camera_id": (2, 8, 8),
    "room_path_id": (2, 16, 8), "room_path_point": (2, 24, 8),
    "camera_through": (3, 0, 1), "object_through": (3, 1, 1), "link_through": (3, 2, 1),
    "arrow_through": (3, 3, 1), "hookshot_stick": (3, 4, 1),
    "bomb_through": (3, 5, 1), "boomerang_through": (3, 6, 1), "rope_through": (3, 7, 1),
}
# DZB group record (0x34 bytes): the GameCube Inspector's GROUP_FIELDS.
GROUP_FIELDS = (
    ("Name pointer", 0x00, "u32"), ("Scale X", 0x04, "f32"), ("Scale Y", 0x08, "f32"), ("Scale Z", 0x0C, "f32"),
    ("Rotation X", 0x10, "s16"), ("Rotation Y", 0x12, "s16"), ("Rotation Z", 0x14, "s16"),
    ("Translation X", 0x18, "f32"), ("Translation Y", 0x1C, "f32"), ("Translation Z", 0x20, "f32"),
    ("Parent", 0x24, "u16"), ("Next sibling", 0x26, "u16"), ("First child", 0x28, "u16"),
    ("Room id", 0x2A, "u16"), ("First vertex", 0x2C, "u16"), ("Tree index", 0x2E, "u16"),
    ("Info flags", 0x30, "u32"),
)


def decode_properties(words):
    return {name: (words[word] >> shift) & ((1 << width) - 1)
            for name, (word, shift, width) in PROPERTY_FIELDS.items()}


def triangle_info(mesh, index):
    """Everything the Triangle Inspector shows for one triangle of a read mesh, or None."""
    if not 0 <= index < len(mesh["tris"]):
        return None
    a, b, c, ti, group = mesh["tris"][index]
    words = mesh["ti_words"][ti] if ti < len(mesh["ti_words"]) else None
    return dict(slot=mesh["slot"], index=index, vertices=(a, b, c), points=[mesh["verts"][v] for v in (a, b, c)],
                normal=mesh["normals"][index], surface=mesh["classes"][index], ti=ti, group=group,
                ti_address=mesh["ti_tbl"] + ti * TI_SIZE if words is not None else None,
                triangle_address=mesh["t_tbl"] + index * TRIANGLE_SIZE,
                properties=decode_properties(words) if words is not None else {})
