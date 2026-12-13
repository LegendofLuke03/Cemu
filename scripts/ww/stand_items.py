"""Windfall pedestal items (daStandItem_c, "Fobj") and the Fountain Idol's stale BCK pointer.

The bug: daStandItem_c::CreateInit (0x02117168) calls J3DModel::calc for the Pinwheel (item 0x92)
and the Fountain Idol (item 0x95) without first calling mDoExt_bckAnm::entry. entry
(0x025E86B8) is what points the shared model data's root joint at this actor's animation:
    modelData->mJointTree[0].mMtxCalc = &bckAnm + 0x10      (lwz 0x8(modelData); stw 0x14(joint))
so the root joint keeps pointing at the BCK of whichever stand item last ran entry. Once that actor is
deleted its BCK is freed, and the next CreateInit's calc goes through the dangling pointer:
J3DModel::calc (0x027F4D5C) calls joint[i].mMtxCalc->vtbl[0x24] for every non-null mMtxCalc.

HD layout (all checked in cking.rpx):
  daStandItem_c (proc 462 STANDITEM, 0x7E4 bytes; created by daDai_c::CreateInit as proc 0x1CE)
      +0x734 item number (0x92 Pinwheel, 0x95 Fountain Idol), +0x735 its table index
      +0x3BC J3DModel*             (FUN_02116B10 stores mDoExt_J3DModel__create's result)
      +0x3C0 mDoExt_bckAnm*        (HD allocates the 0x8C-byte animation with operator new
                                    in the actor's heap; GameCube embedded it at +0x6D8 / +0x6E8)
  mDoExt_bckAnm: +0x10 the embedded J3DMtxCalc (J3DMtxCalcMayaAnm) the joint points at
  J3DModel +0xAC mpModelData; J3DModelData +0x4 joint count, +0x8 joint array (0x1C each);
  J3DJoint +0x8 calc callback, +0x14 mMtxCalc

What the vtable word calls: J3DModel::calc (0x027F4DDC) does `lwz r11,0(mMtxCalc); lwz r0,0x24(r11);
bctrl` with r3 = mMtxCalc, r4 = the model, so it calls *(vtable + 0x24) (the real vtable 0x1000CCC4 ->
0x1000CCE8 -> 0x027F3BD0). A vtable word of 0x101E3A74 + 4*N therefore lands on entry N of
d_item's item_func_ptr table (0x101E3A98, 256 entries, read by execItemGet 0x0254DA38) and calls item
N's get function once; the get-check table (0x101E3E98, checkItemGet 0x0254DA50) follows it.
describe_vtable() names that target.

When it is called: only while a new idol's CreateInit runs (0x021175A8 builds the BCK in
fopAcM_entrySolidHeap, then CreateInit calls calc). If the new idol's animation is built at the stale
address itself (its old heap block was reused), the constructor writes the real vtable back first and
the overwritten value is never called; only when it lands elsewhere does calc go through the old
memory.
"""
from . import heap, memory, process
from .inventory import ITEM_NAMES

STANDITEM_PROC = 462
ITEM, MODEL, BCK = 0x734, 0x3BC, 0x3C0
MTX_CALC_IN_BCK = 0x10
MODEL_DATA = 0xAC
JOINT_COUNT, JOINT_TREE, JOINT_SIZE, JOINT_MTX_CALC = 0x4, 0x8, 0x1C, 0x14
FOUNTAIN_IDOL, PINWHEEL = 0x95, 0x92
NAMES = {FOUNTAIN_IDOL: "Fountain Idol", PINWHEEL: "Pinwheel"}
CALC_SLOT = 0x24                      # J3DModel::calc calls *(vtable + 0x24)
ITEM_FUNC_TABLE, ITEM_GETCHECK_TABLE, ITEM_TABLE_SIZE = 0x101E3A98, 0x101E3E98, 0x400
ITEM_FUNC_EMPTY = 0x02551AC4          # `blr`: the item_func_ptr entry for unused item numbers
PICKUP_NAMES = {0x00: "Heart", 0x01: "Green Rupee", 0x02: "Blue Rupee", 0x03: "Yellow Rupee",
                0x04: "Red Rupee", 0x05: "Purple Rupee", 0x06: "Orange Rupee", 0x07: "Piece of Heart",
                0x08: "Heart Container", 0x09: "Small Magic Jar", 0x0A: "Large Magic Jar",
                0x0B: "5 Bombs", 0x0C: "10 Bombs", 0x0D: "20 Bombs", 0x0E: "30 Bombs",
                0x0F: "Silver Rupee", 0x10: "10 Arrows", 0x11: "20 Arrows", 0x12: "30 Arrows"}


def item_name(item):
    return NAMES.get(item) or ITEM_NAMES.get(item) or PICKUP_NAMES.get(item, f"item 0x{item:02X}")


def describe_vtable(vtable, expected=None):
    """What J3DModel::calc would call through a J3DMtxCalc whose vtable word is `vtable`."""
    if expected is not None and vtable == expected:
        return "the real J3DMtxCalcMayaAnm calc (harmless)"
    slot = (vtable + CALC_SLOT) & 0xFFFFFFFF
    target = memory.read_u32(slot) if memory.is_valid_address(slot, 4) else None
    for base, label in ((ITEM_FUNC_TABLE, "item_func"), (ITEM_GETCHECK_TABLE, "item_getcheck_func")):
        if base <= slot < base + ITEM_TABLE_SIZE:
            number = (slot - base) // 4
            text = f"{label}[0x{number:02X}] ({item_name(number)})"
            if slot % 4:
                return text + f", unaligned: reads 0x{target or 0:08X} - crash"
            if label == "item_func" and target == ITEM_FUNC_EMPTY:
                return text + " - empty stub, does nothing"
            return text + (f" at 0x{target:08X}" if target else "")
    if target is None:
        return f"reads *0x{slot:08X}: unmapped - crash"
    if target == 0:
        return f"reads *0x{slot:08X} = 0: jumps to 0 - crash"
    return f"function 0x{target:08X} (from *0x{slot:08X})"


def model_data_of(actor):
    model = memory.read_pointer(actor + MODEL, MODEL_DATA + 4)
    return memory.read_pointer(model + MODEL_DATA, JOINT_TREE + 4) if model else None


def root_joint(model_data):
    """Address of joint 0 of a J3DModelData, or None."""
    if not model_data or not memory.is_valid_address(model_data, JOINT_TREE + 4):
        return None
    return memory.read_pointer(model_data + JOINT_TREE, JOINT_SIZE)


def joint_mtx_calc_address(model_data):
    joint = root_joint(model_data)
    return None if joint is None else joint + JOINT_MTX_CALC


def stand_items():
    """Every live daStandItem_c: dict(address, item, name, model, bck, mtx_calc, model_data)."""
    out = []
    for address in process.actor_queue():
        if memory.read_s16(address + 8) != STANDITEM_PROC:
            continue
        item = memory.read_u8(address + ITEM)
        bck = memory.read_u32(address + BCK)
        out.append(dict(address=address, item=item, name=item_name(item), model=memory.read_u32(address + MODEL),
                        bck=bck, mtx_calc=bck + MTX_CALC_IN_BCK if bck else 0,
                        model_data=model_data_of(address) or 0))
    return out


class StandItemWatch:
    """Remembers each item's shared model data, so its root joint can be watched after every actor
    using it is gone, and classifies the joint's mMtxCalc pointer."""

    def __init__(self):
        self.model_data = {}       # item -> J3DModelData address
        self.vtables = {}          # item -> the J3DMtxCalcMayaAnm vtable seen in a live BCK
        self.live = []
        self._heaps, self._heaps_frame = [], -1000

    def refresh(self):
        self.live = stand_items()
        for s in self.live:
            if s["model_data"]:
                self.model_data[s["item"]] = s["model_data"]
            if s["mtx_calc"] and memory.is_valid_address(s["mtx_calc"], 4):
                self.vtables[s["item"]] = memory.read_u32(s["mtx_calc"])
        return self.live

    def heaps(self, frame):
        if frame - self._heaps_frame >= 30:
            self._heaps_frame = frame
            try:
                self._heaps = heap.read_heaps()
            except (RuntimeError, ValueError):
                self._heaps = []
        return self._heaps

    def status(self, item, frame):
        """(state, text) for the item's model data root joint: state 'none', 'null', 'ok' or 'stale'."""
        model_data = self.model_data.get(item)
        address = joint_mtx_calc_address(model_data)
        if address is None:
            return "none", "model data not seen yet (place / load one)"
        pointer = memory.read_u32(address)
        if pointer == 0:
            return "null", "null (calc skips the joint: safe)"
        owner = next((s for s in self.live if s["mtx_calc"] == pointer), None)
        if owner is not None:
            return "ok", f"OK: live {owner['name']} 0x{owner['address']:08X}"
        heap_info, block = heap.owner_of(pointer, self.heaps(frame))
        where = "outside the game heaps"
        if heap_info is not None:
            where = (f"in {heap_info['label']} used block 0x{block['data']:08X}" if block
                     else f"in {heap_info['label']} free space")
        vtable = memory.read_u32(pointer) if memory.is_valid_address(pointer, 4) else None
        expected = self.vtables.get(item)
        vt = "" if expected is None or vtable is None else (
            "  vtable OK" if vtable == expected else f"  vtable 0x{vtable:08X} != 0x{expected:08X}")
        return "stale", f"STALE (no live owner) {where}{vt}"
