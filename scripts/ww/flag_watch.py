"""Flag watcher: reports every save flag the game sets (or clears) as it happens.

Each frame it reads the flag blocks of dSv_info_c (see ww/flags.py for the verified layout) and
compares them bit by bit with the previous frame:
  event      dSv_event_c (0x100 bytes): story flags 0x00-0x6F as 0xBBMM codes with their zsr.gg names,
             event registers 0x70-0xFF as cell values (multi-bit cells report old -> new)
  scene      the current stage's live dSv_memory_c (chests, switches 0-127, items, visited rooms, small
             keys, dungeon items) and mDanBit switches 128-191
  zone       every loaded dSv_zone_c: switches 192-239, items 0x40-0x4F and (optionally, they change
             whenever an enemy dies) actor setIDs
A stage change (mDanBit.mStageNo) or a different save re-baselines silently, because loading a stage
copies its whole bank into the live block.
"""
from . import flags, memory

EVENT_SIZE, SCENE_SIZE, DAN_SIZE = 0x100, 0x24, 8
ZONE_COUNT, ZONE_SIZE = flags.ZONE_COUNT, flags.ZONE_SIZE
SCENE_NAMES = {0x00: ("Chest", 0x00, 4, 0), 0x04: ("Switch", 0x04, 16, 0), 0x14: ("Item", 0x14, 4, 0),
               0x18: ("Room visited", 0x18, 8, 0)}


def _word_bit(offset, first, word, start, bit):
    """Flag number of `bit` (0 = mask 0x01) in byte `offset` of a big-endian bit-word array."""
    index = offset - first
    return start + index // word * word * 8 + (word - 1 - index % word) * 8 + bit


def _scene_label(offset, bit):
    for first, (name, start, count, base) in SCENE_NAMES.items():
        if start <= offset < start + count:
            return f"{name} {_word_bit(offset, start, 4, base, bit)}"
    if offset == 0x21:
        names = flags.DUNGEON_ITEMS
        return names[bit] if bit < len(names) else f"Dungeon item bit {bit}"
    return f"+0x{offset:02X} bit {bit}"


class FlagWatcher:
    def __init__(self, limit=60):
        self.enabled = False
        self.show_cleared = False
        self.watch_actors = False
        self.log = []                  # newest last: dict(frame, text, set)
        self.limit = limit
        self.previous = None
        self.key = None
        self._names = None
        self._cells = None

    # ---------------------------------------------------------------- names
    def _catalog(self):
        if self._names is None:
            self._names, self._cells = {}, {}
            for table in ("story", "registers"):
                for row in flags._catalog()[table]["rows"]:
                    cells = []
                    for cell in row["cells"]:
                        mask = flags.mask(cell["column"], cell["span"])
                        cells.append((cell["column"], cell["span"], cell.get("label") or ""))
                        if cell.get("label"):
                            self._names[(row["offset"] << 8) | mask] = cell["label"]
                    self._cells[row["offset"]] = cells
        return self._names, self._cells

    def event_name(self, code):
        return self._catalog()[0].get(code, "")

    # ---------------------------------------------------------------- reading
    def _read(self):
        info = flags.info_address()
        event = bytes(memory.read_bytes(info + flags.EVENT, EVENT_SIZE))
        scene = bytes(memory.read_bytes(info + flags.LIVE_MEMORY, SCENE_SIZE))
        dan = bytes(memory.read_bytes(info + flags.DAN, 4 + DAN_SIZE))
        zones = bytes(memory.read_bytes(info + flags.ZONES, ZONE_COUNT * ZONE_SIZE))
        return info, dict(event=event, scene=scene, stage=dan[0], dan=dan[4:], zones=zones)

    # ---------------------------------------------------------------- diff
    def _add(self, frame, text, is_set):
        if not is_set and not self.show_cleared:
            return
        self.log.append(dict(frame=frame, text=text, set=is_set))
        del self.log[:-self.limit]
        print(f"[flag {frame}] {'SET' if is_set else 'cleared'} {text}")

    def _bits(self, old, new, frame, label):
        for offset, (a, b) in enumerate(zip(old, new)):
            if a == b:
                continue
            for bit in range(8):
                mask = 1 << bit
                if (a ^ b) & mask:
                    self._add(frame, label(offset, bit), bool(b & mask))

    def _event(self, old, new, frame):
        _names, cells = self._catalog()
        for offset, (a, b) in enumerate(zip(old, new)):
            if a == b:
                continue
            if offset < flags.REGISTER_START:
                for bit in range(8):
                    mask = 1 << bit
                    if (a ^ b) & mask:
                        code = (offset << 8) | mask
                        name = self.event_name(code) or "(unnamed)"
                        self._add(frame, f"Story 0x{code:04X} {name}", bool(b & mask))
                continue
            reported = False
            for column, span, name in cells.get(offset, ()):
                before, after = flags.cell_value(a, column, span), flags.cell_value(b, column, span)
                if before == after:
                    continue
                reported = True
                code = (offset << 8) | flags.mask(column, span)
                if span == 1:
                    self._add(frame, f"Register 0x{code:04X} {name or '(unnamed)'}", bool(after))
                else:
                    self._add(frame, f"Register 0x{code:04X} {name or '(unnamed)'}: {before} -> {after}", True)
            if not reported:
                self._add(frame, f"Register byte 0x{offset:02X}: 0x{a:02X} -> 0x{b:02X}", True)

    def _scene(self, old, new, frame):
        for offset, (a, b) in enumerate(zip(old, new)):
            if a == b:
                continue
            if offset == 0x20:
                self._add(frame, f"Small keys: {a} -> {b}", True)
                continue
            for bit in range(8):
                mask = 1 << bit
                if (a ^ b) & mask:
                    self._add(frame, f"Scene {_scene_label(offset, bit)}", bool(b & mask))

    def _zones(self, old, new, frame):
        for zone in range(ZONE_COUNT):
            base = zone * ZONE_SIZE
            o, n = old[base:base + ZONE_SIZE], new[base:base + ZONE_SIZE]
            if o == n:
                continue
            if o[0] != n[0]:                      # slot reallocated to another room: no diff
                continue
            room = n[0] - 256 if n[0] > 127 else n[0]
            where = f"Zone {zone} (room {room})"
            self._bits(o[2:8], n[2:8], frame,
                       lambda off, bit: f"{where} Switch {_word_bit(off, 0, 2, 192, bit)}")
            self._bits(o[8:10], n[8:10], frame,
                       lambda off, bit: f"{where} Item 0x{0x40 + (1 - off) * 8 + bit:02X}")
            if self.watch_actors:
                self._bits(o[0x0C:0x4C], n[0x0C:0x4C], frame,
                           lambda off, bit: f"{where} Actor setID {_word_bit(off, 0, 4, 0, bit)}")

    def update(self, frame):
        """Read and diff this frame's flags (no-op while disabled or without a save)."""
        if not self.enabled:
            self.previous = None
            return
        try:
            info, current = self._read()
        except (RuntimeError, ValueError):
            self.previous = None                  # title screen / loading
            return
        key = (info, current["stage"])
        old, self.previous = self.previous, current
        if old is None or key != self.key:        # first frame, another save or a stage load
            self.key = key
            return
        self._event(old["event"], current["event"], frame)
        self._scene(old["scene"], current["scene"], frame)
        self._bits(old["dan"], current["dan"], frame,
                   lambda off, bit: f"Stage switch {_word_bit(off, 0, 4, 128, bit)}")
        self._zones(old["zones"], current["zones"], frame)

    def recent(self, frame, age=300):
        return [entry for entry in self.log if frame - entry["frame"] <= age]
