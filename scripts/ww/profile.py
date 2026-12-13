"""USA v0 profile derived from the matching CGames RPX and loaded Ghidra program."""
from dataclasses import dataclass


class UnsupportedBuild(RuntimeError):
    pass


@dataclass(frozen=True)
class Profile:
    title_id: int = 0x0005000010143500
    version: int = 0
    rpx_hash: int = 0xB1C033DD
    sha256: str = "c4f0ab300542e0bfc462696850534e71db2ad02288a7eb55e5a4cd4062f16153"
    game_info: int = 0x1046F0B0
    next_stage: int = 0x104741F0
    player_pointer: int = 0x10474BE4
    boat_pointer: int = 0x10474BEC
    save_pointer: int = 0x101F84DC
    actor_queue: int = 0x101F3328
    actor_names: int = 0x101EBFDC
    actor_name_count: int = 0x329
    stay_room: int = 0x1047E6C8
    actor_position: int = 0x314
    actor_rotation: int = 0x320
    actor_room: int = 0x326
    actor_velocity: int = 0x33C
    actor_speed: int = 0x370
    actor_scale: int = 0x330      # fopAc_ac_c::mScale (fopAc_Create 0x025D4C70); GameCube 0x214
    actor_type: int = 0x0E
    actor_subtype: int = 0x2DD
    player_speed: int = 0x6A14
    player_proc: int = 0x65F0
    player_stick_distance: int = 0x6A08
    player_target_angle: int = 0x6930
    player_beat_frame: int = 0x69F8
    player_beat_index: int = 0x6920
    camera_table: int = 0x10474BA8
    camera_yaw: int = 0x2B4
    player_camera_index: int = 0x69BC
    trig_table: int = 0x104A44F8
    chest_lighting: int = 0x780
    # j3dSys globals written by d_camera's draw (0x024FFC40): the 3x4 view matrix that
    # J3DModel::viewCalc reads, and the sead device projection copied at j3dSys+0x14C.
    view_matrix: int = 0x104B45F8
    projection_matrix: int = 0x104B470C
    # dSv_event_c (story flags) = *save_pointer + 0x644: FUN_0252174c loads 0x101F84DC and
    # adds 0x644 before dSv_event_c::isEventBit (0x025B8B94), which tests mBits[flag >> 8].
    # GameCube: +0x624 (HD's dSv_player_c is 0x20 bytes longer).
    save_event: int = 0x644
    # dBgS collision manager inside g_dComIfG_gameInfo (cBgS::GroundCross caller 0x02113CE0).
    bgs_offset: int = 0x12A0
    # Current stage (dStage_startStage) = game_info + 0x5134, beside next_stage (+0x5140): the
    # setNextStage call in d_stage::dStage_restartRoom (0x025C3D68) uses game_info + 0x5134.
    current_stage: int = 0x1046F0B0 + 0x5134
    # dSv_restart_c = *save_pointer + 0x1148 (dStage_restartRoom reads its room byte there and
    # stores the mode at +0x24); dSv_turnRestart_c = *save_pointer + 0x1278 (dStage_turnRestart,
    # 0x025C3DE4, reads its room at +0x12). Both are GameCube offsets + 0x20.
    save_restart: int = 0x1148
    save_turn_restart: int = 0x1278
    # dStage_stageDt_c is embedded at game_info + 0x5150 (vtable 0x10055DE0); its getSclsInfo
    # (vtable +0x16C -> 0x025C5050) returns the word at +0x4C. Room data: dStage_roomControl_c's
    # status array is static at 0x1047E6CC, stride 0x22C (getStatusRoomDt 0x025C11DC); each
    # starts with a dStage_roomDt_c whose getSclsInfo (0x025C4BD8) returns +0x38. The SCLS info
    # is {s32 num; entry*}, entries 0xC bytes (dLib_setNextStageBySclsNum 0x02587EFC).
    stage_data: int = 0x1046F0B0 + 0x5150
    stage_scls: int = 0x4C
    room_status: int = 0x1047E6CC
    room_status_stride: int = 0x22C
    room_scls: int = 0x38
    # Process layers (f_pc_layer): node_list head at 0x101F3B18 (fpcLy_RootLayer, fpcLy_Create
    # FUN_025DEBF0). Layer: next +8, id +0xC, list array +0x10 (0xC per list), list count
    # +0x14. A process's layer tag is at +0x18 (fpcBs_Create 0x025DD414). Type ids are assigned
    # at boot by fpcBs_MakeOfType into these globals: leaf (+0xB8, 0x025DF394), node (+0xB8,
    # fpcNd_Create), actor (+0xC4, fopAc_IsActor 0x025D4604), kankyo (+0xC4, 0x025DAB14) and
    # message (+0xC4, 0x025DB180).
    layer_list: int = 0x101F3B18
    type_leaf: int = 0x101F3BD8
    type_node: int = 0x101F3D60
    type_actor: int = 0x101F3080
    type_kankyo: int = 0x101F3408
    type_msg: int = 0x101F3468


USA = Profile()


def require_supported():
    """Reject other titles/revisions, even if their address ranges look plausible."""
    import cemu
    info = cemu.get_game_info()
    if not info.get("running"):
        raise UnsupportedBuild("Start Wind Waker HD USA before running this script.")
    actual = (info.get("title_id"), info.get("version"), info.get("rpx_hash"))
    expected = (USA.title_id, USA.version, USA.rpx_hash)
    if actual != expected:
        raise UnsupportedBuild(
            "This port supports WWHD USA v0 / RPX B1C033DD only; "
            f"received title={info.get('title_id')!r}, version={info.get('version')!r}, "
            f"rpx_hash={info.get('rpx_hash')!r}. No memory was written."
        )
    return USA
