"""Wind Waker HD game heaps (the Dolphin Inspector's Heaps tab).

HD replaced JKRHeap with sead::ExpHeap (m_Do_ext's JRKExpHeap::create wraps it). Verified in
the USA v0 executable:

  globals (m_Do_ext): gameHeaps[2] 0x1048CF28 (mDoExt_getGameHeapByIndex 0x025E2F64),
      zeldaHeap 0x1048CF34, commandHeap 0x1048CF3C, archiveHeap 0x1048CF44
      (the *SetTotalFreeSize helpers next to each create function)
  sead::Heap (Heap::Heap 0x0275589C): name char* +0x10, start +0x1C, size +0x20,
      parent +0x24, direction +0x50, critical section +0x54, flags +0x90
  sead::ExpHeap (ExpHeap::ExpHeap 0x02752C74): alloc mode +0x94, free list +0x98
      (prev +0x98, next +0x9C, count +0xA0, node offset +0xA4), use list +0xA8
      (next +0xAC, count +0xB0, node offset +0xB4)
  MemBlock (mergeFreeList 0x02752D8C, tryAlloc 0x02753D6C): list node +0/+4, size +8,
      alignment padding +0xC; the user pointer is block + 0x10 + padding, and a block spans
      0x10 + padding + size bytes.

Manual blocks (reserve / release) repeat the game's own list operations, checked in cking.rpx:
  allocating from the top (FUN_02753A34, the backward path of ExpHeap::tryAlloc 0x02753D6C) shrinks a
      free block by size + 0x10, writes a header {prev 0, next 0, size, padding 0} into the freed tail
      and puts it on the use list with FUN_027536B0 (ListNode::insertFront_ 0x0273B2F0 on the list head,
      i.e. append at the tail; count +1).
  ExpHeap::free (0x027540AC) unlinks the block from the use list (count -1), folds its padding into
      its size and calls pushToFreeList_ (0x02752E60): insert in address order, then mergeFreeList
      (0x02752D8C) joins blocks whose end is the next free block's start.
Owners. A block whose data is a process (an actor object) belongs to it. Actors also get a private
solid heap: fopAcM_entrySolidHeap (0x025D6174) builds a sead::FrameHeap at the start of a block of the
parent heap (JKRSolidHeap::create via mDoExt_createSolidHeap 0x025E33A8), names it with the actor's
process name (stw 0x10(heap)) and stores it in the actor (fopAc_ac_c +0xF4, mpHeap). At sea the parent
is GameHeap2 for every actor except procs 0x26, 0xA5 (Ship), 0xA8 (Link), 0x191, 0x1B5-0x1B7 (GameHeap),
0xC2 and 0x1BD (fopAcM_entrySolidHeap_maybe 0x025D63E8); bombs (0x126 BOMB, 0x127 BOMB2) use GameHeap2.
block_owner names a block from those: the live actor, else the heap's own name string.

The game guards these with the heap's critical section, which a script cannot take, so a reserve or
release can race an allocation the game makes on another core at the same moment. Blocks are only
reserved from / released into the heap they belong to; a heap reset (stage change) drops them.
"""

from . import memory

FREE_LIST, USE_LIST, HEADER, MIN_SPLIT = 0x98, 0xA8, 0x10, 0x10

HEAPS = (("GameHeap", 0x1048CF28), ("GameHeap2", 0x1048CF2C), ("ZeldaHeap", 0x1048CF34),
         ("CommandHeap", 0x1048CF3C), ("ArchiveHeap", 0x1048CF44))
MAX_BLOCKS = 20000


def _walk(heap, head, block_kind):
    """Blocks on one ExpHeap list (free or used), bounded and cycle-safe."""
    offset = memory.read_s32(head + 0xC)
    node, blocks, seen = memory.read_u32(head + 4), [], set()
    while node and node != head and node not in seen and len(blocks) < MAX_BLOCKS:
        seen.add(node)
        block = node - offset
        if not memory.is_valid_address(block, 0x10):
            break
        size, pad = memory.read_u32(block + 8), memory.read_u32(block + 0xC)
        blocks.append(dict(kind=block_kind, address=block, data=block + 0x10 + pad, size=size, pad=pad,
                           span=0x10 + pad + size))
        node = memory.read_u32(node + 4)
    return blocks


def read_heap(label, pointer_address, with_blocks=True):
    heap = memory.read_pointer(pointer_address, 0xB8)
    if heap is None:
        return None
    name_ptr = memory.read_u32(heap + 0x10)
    name = memory.read_string(name_ptr, 32) if memory.is_valid_address(name_ptr, 1) else label
    start, size = memory.read_u32(heap + 0x1C), memory.read_u32(heap + 0x20)
    free = _walk(heap, heap + 0x98, "free") if with_blocks else []
    used = _walk(heap, heap + 0xA8, "used") if with_blocks else []
    return dict(label=label, name=name or label, address=heap, start=start, size=size,
                parent=memory.read_u32(heap + 0x24), direction=memory.read_s32(heap + 0x50),
                free_count=memory.read_s32(heap + 0xA0), used_count=memory.read_s32(heap + 0xB0),
                free=free, used=used, free_bytes=sum(b["size"] for b in free),
                largest_free=max((b["size"] for b in free), default=0),
                used_bytes=sum(b["span"] for b in used))


def read_heaps(with_blocks=True):
    return [h for h in (read_heap(label, address, with_blocks) for label, address in HEAPS) if h]


ACTOR_HEAP, HEAP_NAME = 0xF4, 0x10


def actor_heaps():
    """{solid heap (FrameHeap*) address: (actor address, actor label)} for every live actor."""
    from . import process
    from .actor import Actor
    out = {}
    for address in process.actor_queue():
        solid = memory.read_u32(address + ACTOR_HEAP)
        if solid and memory.is_valid_address(solid, 0x20):
            try:
                label = Actor(address).label
            except (RuntimeError, ValueError):
                label = f"0x{address:08X}"
            out[solid] = (address, label)
    return out


def _ascii(address, limit=24):
    if not address or not memory.is_valid_address(address, 1):
        return ""
    raw = bytes(memory.read_bytes(address, limit)).split(b"\0", 1)[0]
    return raw.decode("ascii") if raw and all(32 <= c < 127 for c in raw) else ""


def block_owner(block, owners=None, solid_heaps=None):
    """Who a used block belongs to: an actor object, an actor's solid heap (live or by its heap name)."""
    owners = owners or {}
    data = block["data"]
    if data in owners:
        return owners[data]
    solid_heaps = actor_heaps() if solid_heaps is None else solid_heaps
    for solid, (actor, label) in solid_heaps.items():
        if data <= solid < data + 0x100:                      # FrameHeap at the start of the block
            return f"{label}'s heap (actor 0x{actor:08X})"
    name = _ascii(memory.read_u32(data + HEAP_NAME)) if memory.is_valid_address(data + HEAP_NAME, 4) else ""
    return f"heap '{name}' (its actor is gone)" if name else ""


def owner_of(address, heaps):
    """(heap, block) containing an address, or (heap, None) / (None, None)."""
    for heap in heaps:
        if heap["start"] <= address < heap["start"] + heap["size"]:
            for block in heap["used"]:
                if block["address"] <= address < block["address"] + block["span"]:
                    return heap, block
            return heap, None
    return None, None


# ---------------------------------------------------------------------------------- list operations
def _offset(heap, head):
    return memory.read_s32(heap + head + 0xC)


def _insert_before(anchor, node):
    """sead::ListNode::insertFront_(anchor, node): node goes in front of anchor."""
    prev = memory.read_u32(anchor)
    memory.write_u32(node, prev)                 # node.prev
    memory.write_u32(node + 4, anchor)           # node.next
    memory.write_u32(anchor, node)               # anchor.prev
    if prev:
        memory.write_u32(prev + 4, node)         # prev.next


def _erase(node):
    """sead::ListNode::erase_: unlink node from its neighbours."""
    prev, nxt = memory.read_u32(node), memory.read_u32(node + 4)
    if prev:
        memory.write_u32(prev + 4, nxt)
    if nxt:
        memory.write_u32(nxt, prev)
    memory.write_u32(node, 0)
    memory.write_u32(node + 4, 0)


def _count(heap, head, delta):
    memory.write_s32(heap + head + 8, memory.read_s32(heap + head + 8) + delta)


def heap_by_label(label):
    for name, address in HEAPS:
        if name == label:
            return read_heap(name, address)
    raise ValueError(f"Unknown heap {label}")


def reserve(label, size):
    """Allocate a block of `size` bytes from the top of the heap's largest free block, the way the
    game's backward allocation does. Returns dict(heap, block, data, size)."""
    heap = heap_by_label(label)
    if heap is None:
        raise RuntimeError(f"{label} is not set up")
    size = max(4, (int(size) + 3) & ~3)
    candidates = [b for b in heap["free"] if b["size"] - size > MIN_SPLIT]
    if not candidates:
        raise RuntimeError(f"No free block in {label} can hold 0x{size:X} bytes")
    free = max(candidates, key=lambda b: b["size"])
    new_free = free["size"] - size - HEADER
    block = free["address"] + HEADER + free["pad"] + new_free
    memory.write_bytes(block, bytes(HEADER))                     # {prev, next, size, padding} = 0
    memory.write_u32(block + 8, size)
    memory.write_u32(free["address"] + 8, new_free)               # the tail leaves the free block
    use_offset = _offset(heap["address"], USE_LIST)
    _insert_before(heap["address"] + USE_LIST, block + use_offset)
    _count(heap["address"], USE_LIST, 1)
    memory.write_bytes(block + HEADER, bytes(size))               # clean data
    return dict(heap=label, block=block, data=block + HEADER, size=size)


def is_reserved(record):
    """True while the block is still on its heap's use list with the size it was given."""
    heap = heap_by_label(record["heap"])
    return heap is not None and any(b["address"] == record["block"] and b["size"] == record["size"]
                                    for b in heap["used"])


def _merge_free(heap):
    """sead::ExpHeap::mergeFreeList: join free blocks whose end is the next block's start."""
    offset = _offset(heap, FREE_LIST)
    head = heap + FREE_LIST
    block = memory.read_u32(head + 4) - offset
    for _ in range(MAX_BLOCKS):
        if block + offset == head:
            return
        nxt = memory.read_u32(block + offset + 4) - offset
        if nxt + offset == head:
            return
        end = block + memory.read_u32(block + 0xC) + HEADER + memory.read_u32(block + 8)
        if end == nxt:
            memory.write_u32(block + 8, memory.read_u32(block + 8) + memory.read_u32(nxt + 0xC)
                             + memory.read_u32(nxt + 8) + HEADER)
            _erase(nxt + offset)
            _count(heap, FREE_LIST, -1)
        else:
            block = nxt


def release(record):
    """Give a reserved block back, the way sead::ExpHeap::free does."""
    if not is_reserved(record):
        raise RuntimeError("That block is no longer reserved (the heap was reset?)")
    heap = heap_by_label(record["heap"])["address"]
    block = record["block"]
    _erase(block + _offset(heap, USE_LIST))
    _count(heap, USE_LIST, -1)
    pad = memory.read_u32(block + 0xC)
    memory.write_u32(block + 0xC, 0)
    memory.write_u32(block + 8, memory.read_u32(block + 8) + pad)
    offset = _offset(heap, FREE_LIST)
    head = heap + FREE_LIST
    node = memory.read_u32(head + 4)                              # first free block (address order)
    for _ in range(MAX_BLOCKS):
        if node == head or node - offset > block:
            break
        node = memory.read_u32(node + 4)
    _insert_before(node, block + offset)
    _count(heap, FREE_LIST, 1)
    _merge_free(heap)


# ------------------------------------------------------------------------------------ change tracking
SPARK = " .:-=+*#%@"


def sparkline(values, top=1.0):
    return "".join(SPARK[min(len(SPARK) - 1, max(0, int(v / top * (len(SPARK) - 1) + 0.5)))] for v in values)


class HeapMonitor:
    """Samples every heap's blocks every `interval` frames and logs what was allocated and freed."""

    def __init__(self, interval=30, history=40, limit=200):
        self.enabled = False
        self.interval = interval
        self.history_size, self.limit = history, limit
        self.last = {}            # label -> {data: size}
        self.history = {}         # label -> [used fraction]
        self.log = []             # dict(frame, heap, sign, data, size, owner)
        self.heaps = []
        self.frame = None
        self.owners = {}

    def _owners(self):
        from . import process
        try:
            owners = {p["address"]: p["name"] for p in process.processes()}
        except (RuntimeError, ValueError):
            return {}
        try:
            for solid, (actor, label) in actor_heaps().items():
                owners.setdefault(solid, f"{label}'s heap")
        except (RuntimeError, ValueError):
            pass
        return owners

    def sample(self, frame):
        heaps = read_heaps()
        self.owners = self._owners()
        for heap in heaps:
            label = heap["label"]
            used = {b["data"]: b["size"] for b in heap["used"]}
            hist = self.history.setdefault(label, [])
            hist.append(heap["used_bytes"] / heap["size"] if heap["size"] else 0.0)
            del hist[:-self.history_size]
            old = self.last.get(label)
            self.last[label] = used
            if old is None:
                continue
            added = [(a, used[a]) for a in used if a not in old]
            freed = [(a, old[a]) for a in old if a not in used]
            if len(added) + len(freed) > 40:              # a stage load / heap reset: summarise
                self._add(frame, label, "*", 0, sum(s for _, s in added) - sum(s for _, s in freed),
                          f"{len(added)} allocated, {len(freed)} freed")
                continue
            for address, size in sorted(added):
                self._add(frame, label, "+", address, size, self.owners.get(address, ""))
            for address, size in sorted(freed):
                self._add(frame, label, "-", address, size, self.owners.get(address, ""))
        self.heaps = heaps
        self.frame = frame
        return heaps

    def _add(self, frame, label, sign, address, size, owner):
        self.log.append(dict(frame=frame, heap=label, sign=sign, data=address, size=size, owner=owner))
        del self.log[:-self.limit]

    def update(self, frame):
        if self.enabled and (self.frame is None or frame - self.frame >= self.interval):
            try:
                self.sample(frame)
            except (RuntimeError, ValueError):
                self.frame = frame
