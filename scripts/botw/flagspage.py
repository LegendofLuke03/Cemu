"""Flags page of the BotW menu: every game data flag loaded in RAM right now (GameDataMgr's TriggerParam tables), by
kind, with its live value. Names come from decode/flags.json by hash.

Tables: TriggerParam = **(GameDataMgr + 0x710); kind k at param + 4 + 0xC * k {count, capacity, flag pointers}, sorted
by CRC32 hash (k: 0 bool, 1 s32, 2 f32, 3 string, 4 string64, 5 string256, 6 vec2, 7 vec3, 8 vec4). Value offsets
(docs/BotW/MenuTool/botw-port.md): bool 7, s32 / f32 14, string 8C, string64 EC, string256 32C, vec2 20, vec3 2C, vec4 38. The hash
offset of each kind is found from the first flags (the offset whose words are known hashes in ascending order).

Controls: L / R kind, Up / Down flag, ZL / ZR page, Plus search, A edit (bool: toggle; numbers: Left / Right, A types;
strings: keyboard; vectors: per component), X lock / unlock (bool, s32, f32: written back every frame), Y only flags
changed from their initial value, R hold watch, right stick click copy the name, left stick click clear the quest / map filter,
B back.

Quick Set (the last tab, botw.quickset): whole groups of flags on (A) or off (X), and the quest / map type filters.
"""
import struct

from cemu import memory, overlay
from ww.menu import Field, Text
from . import form as forms, game, quickset, theme
from .pages import BOTTOM, LEFT, RIGHT, SPLIT, TOP, Grid
from .theme import BLUE, DIM, GOLD, RULE_FAINT, TEXT


class GameFlagField(Field):
    """A bool / s32 / f32 flag row whose writes go through the game's flag setter (game.set_flag), so the game
    records the change and saves it; a plain memory write is lost on reload."""

    def __init__(self, label, address, kind, digest, flag_kind, **options):
        super().__init__(label, address, kind, **options)
        self.digest, self.flag_kind = digest, flag_kind

    def write(self, value):
        if self.flag_kind == "f32":
            value = float(value)
        else:
            value = max(self.lo, min(self.hi, int(value)))
        game.set_flag(self.flag_kind, value, digest=self.digest)

KINDS = (("bool", 0, 0x07, 1), ("s32", 1, 0x14, 4), ("f32", 2, 0x14, 4), ("string", 3, 0x8C, 32),
         ("string64", 4, 0xEC, 64), ("string256", 5, 0x32C, 256), ("vector2f", 6, 0x20, 8),
         ("vector3f", 7, 0x2C, 12), ("vector4f", 8, 0x38, 16))
TAB_NAMES = ("Bool", "S32", "F32", "String", "String64", "String256", "Vec2", "Vec3", "Vec4", "Quick Set")
QUICK = len(KINDS)                              # the Quick Set tab
VISIBLE = 17


def tables():
    manager = game.pointer(game.GAME_DATA)
    outer = manager and game.pointer(manager + game.TRIGGER_PARAM)
    return outer and game.pointer(outer)


class FlagRow:
    __slots__ = ("name", "key", "hash", "flag", "address", "initial", "reset", "save")


class FlagsPage(Grid):
    title, tabs = "Flags (RAM)", TAB_NAMES

    def __init__(self, style, assets, flags):
        super().__init__(style, assets)
        self.flags = flags                      # str(hash) -> [name, kind, reset, save, initial]
        self.lists, self.hash_offsets, self.query, self.changed_only = {}, {}, "", False
        self.builders, self.progress = {}, {}      # kind -> loading generator / its progress text
        self.layouts = {}
        self.form, self.problem, self.shown = None, "", []
        self.cursor = [0] * len(TAB_NAMES)
        self.selected = {}                     # kind -> name of the selected flag (kept across opens and restarts)
        self._names = None                     # (rows, {name: index}) for finding the selected flag again
        self._index = {}                       # kind -> (rows, {name: row}) for watches saved in an earlier run
        self.saved_at, self.dirty = 0, False
        self.filter = None                     # (label, test(name)): a quest's or a map type's flags only
        self.quick_index, self.job = 0, None   # Quick Set: selected row, the group being set (quickset.SetJob)
        self.quest, self.map_type, self._quests = "", quickset.MAP_TYPES[0], None
        self._groups, self._counts = {}, {}    # group key -> its rows / (frame, flags on)
        self.restore()

    # ------------------------------------------------------------------ reading
    def kind(self):
        return KINDS[min(self.tab, len(KINDS) - 1)]

    def hash_offset(self, pointers, value_at, size):
        known = self.flags
        best, best_score = None, 0
        sample = pointers[:24]
        for offset in range(0, max(value_at + size + 0x40, 0x60), 4):
            words = [memory.read_u32(p + offset) for p in sample if memory.is_valid_address(p + offset, 4)]
            score = sum(1 for w in words if str(w) in known) + sum(1 for a, b in zip(words, words[1:]) if a < b)
            if score > best_score:
                best, best_score = offset, score
        return best if best_score >= len(sample) else None

    CHUNK = 1200                               # flags read per frame while a kind loads (the frame budget)

    def load(self):
        """The rows of the current kind. A kind is read over several frames (42,000 bool flags in one frame took
        the script past its 250 ms budget); [] with self.problem = "Loading ..." until it is done."""
        rows = self.load_kind(self.kind())
        self.problem = self.progress.get(self.kind()[0], "")
        return rows

    def load_kind(self, kind, chunk=None):
        """The rows of any kind (the flag watcher reads them all): one step of its loading per call until done.
        chunk: flags read per step (CHUNK; the watcher, loading in the background, asks for fewer)."""
        name, index, value_at, size = kind
        if name in self.lists:
            return self.lists[name]
        builder = self.builders.get(name)
        if builder is not None:
            try:
                next(builder)
            except StopIteration:
                self.builders.pop(name, None)
            return self.lists.get(name, [])
        # flags.json names must be in before rows are built; otherwise every flag shows as 0xHASH until restart.
        if hasattr(self.flags, "loaded") and not self.flags.loaded:
            self.flags.load_step()
            if not self.flags.loaded:
                self.progress[name] = "Loading flag names..."
                return []
        param = tables()
        if not param:
            self.progress[name] = "game data is not loaded"
            return []
        count, table = memory.read_u32(param + 4 + 12 * index), game.pointer(param + 12 + 12 * index)
        if not table or not 0 < count < 60000 or not memory.is_valid_address(table, 4 * count):
            self.progress[name] = f"no {name} flags"
            return []
        pointers = struct.unpack(f">{count}I", memory.read_bytes(table, 4 * count))
        layout = game.flag_layout(name if name in game.FLAG_KINDS else f"k{index}", pointers[0]) if pointers else None
        if layout and layout[1]:
            hash_of = lambda p: game.follow_steps(p, layout[0])                         # noqa: E731
            value_of = lambda p: game.follow_steps(p, layout[1]) or p                     # noqa: E731
            self.hash_offsets[name], self.layouts[name] = layout[0][-1][1], layout
        else:
            digest = self.hash_offsets.get(name)
            if digest is None:
                digest = game.getter_offset(pointers[0]) if pointers else None
            if digest is None:
                digest = self.hash_offset(list(pointers[:24]), value_at, size)
                if digest is None:
                    self.progress[name] = f"the {name} flag layout was not recognised"
                    return []
            self.hash_offsets[name] = digest
            hash_of = lambda p, d=digest: p + d                                           # noqa: E731
            value_of = lambda p, v=value_at: p + v                                        # noqa: E731
        self.builders[name] = self.build(name, pointers, hash_of, value_of, chunk or self.CHUNK)
        self.progress[name] = f"Loading {name} flags 0 / {count}"
        return []

    def build(self, name, pointers, hash_of, value_of, chunk=None):
        """Generator: CHUNK flags per step, then the sort (by a precomputed key, so it runs without Python calls)."""
        from operator import attrgetter
        rows, total, valid = [], len(pointers), memory.is_valid_address
        chunk = chunk or self.CHUNK
        for start in range(0, total, chunk):
            for pointer in pointers[start:start + chunk]:
                at = hash_of(pointer)
                value = memory.read_u32(at) if at and valid(at, 4) else 0
                info = self.flags.get(str(value))
                row = FlagRow()
                row.name = info[0] if info else f"0x{value:08X}"
                row.key = row.name.lower()
                row.hash, row.flag, row.address = value, pointer, value_of(pointer)
                row.reset, row.save, row.initial = (info[2], info[3], info[4]) if info else (None, None, None)
                rows.append(row)
            self.progress[name] = f"Loading {name} flags {min(total, start + chunk)} / {total}"
            yield
        rows.sort(key=attrgetter("key"))
        self.lists[name] = rows
        self.progress[name] = ""

    def read(self, row, kind=None):
        """The value of a flag; kind is its KINDS entry (the open tab's when None)."""
        name, _index, _value_at, size = kind or self.kind()
        if not memory.is_valid_address(row.address, size):
            return None
        if name == "bool":
            return memory.read_u8(row.address)
        if name == "s32":
            return memory.read_s32(row.address)
        if name == "f32":
            return memory.read_f32(row.address)
        if name.startswith("string"):
            at = row.address
            inner = memory.read_u32(at) if memory.is_valid_address(at, 4) else 0
            if inner and 0 <= inner - at < 0x400 and memory.is_valid_address(inner, size):
                at = inner                               # a SafeString {text pointer, vtable}: its text
            return memory.read_bytes(at, size).split(b"\0", 1)[0].decode("ascii", "replace")
        return game.floats(row.address, size // 4)

    def text(self, value):
        if value is None:
            return "n/a"
        if isinstance(value, tuple):
            return "  ".join(f"{v:.2f}" for v in value)
        if isinstance(value, float):
            return f"{value:g}"
        return str(value)

    def changed(self, row, value):
        initial = row.initial
        if initial is None or value is None:
            return False
        if isinstance(value, tuple) or isinstance(initial, list):
            return False
        if isinstance(value, float):
            return abs(value - float(initial)) > 1e-6
        return value != initial

    def entries(self):
        """The rows of this kind matching the search. With "changed only", values are re-read CHUNK rows per frame
        and the last complete pass is shown (the first pass fills in as it goes)."""
        rows = self.load()
        flag_filter = self.filter
        key = (self.tab, self.query, len(rows), flag_filter[0] if flag_filter else None)
        cached = getattr(self, "_cache", None)
        if not cached or cached[0] != key:
            needle = self.query.lower()
            matched = [r for r in rows if needle in r.key] if needle else rows
            if flag_filter:
                test = flag_filter[1]
                matched = [r for r in matched if test(r.name)]
            self._cache = cached = (key, matched)
            self._scan = None
        matched = cached[1]
        if not self.changed_only:
            self.shown = matched
            return matched
        scan = getattr(self, "_scan", None)
        if scan is None or scan[0] != key:
            scan = self._scan = [key, 0, [], None]           # key, position, found this pass, last full pass
        _key, position, found, finished = scan
        for row in matched[position:position + self.CHUNK]:
            if self.changed(row, self.read(row)):
                found.append(row)
        position += self.CHUNK
        if position >= len(matched):
            scan[1], scan[2], scan[3] = 0, [], found
        else:
            scan[1] = position
        self.shown = scan[3] if scan[3] is not None else found
        return self.shown

    def invalidate(self):
        """Forget loaded flag rows (stage / save change, or flags.json hot-reload). Next draw rebuilds them."""
        self.lists.clear()
        self.builders.clear()
        self.progress.clear()
        self._cache = self._scan = None
        self._groups.clear()
        self._counts.clear()
        self._names = None
        self._index.clear()

    def opened(self):
        """Page shown again: keep lists when the stage has not changed (rebuilding ~42k FlagRows each visit hitchs).
        Soft-refresh filters / changed-only scan only."""
        self._cache = self._scan = None

    def closed(self):
        """Left the page: builders / Quick Set only advance while draw() runs, so closing pauses them for free."""
        return

    # ------------------------------------------------------------------ quick set
    def group_rows(self, group):
        """The loaded flags of a quick-set group, or None while its kind is still loading."""
        key, _label, kind_name = group[:3]
        kind = next(k for k in KINDS if k[0] == kind_name)
        rows = self.load_kind(kind)
        if kind_name not in self.lists:
            return None
        cached = self._groups.get(key)
        if cached is None or cached[0] is not rows:
            test = group[3]
            cached = self._groups[key] = (rows, [row for row in rows if test.match(row.name)])
        return cached[1]

    COUNT_STEP = 3000                          # flags counted a frame (a map type has tens of thousands)

    def group_count(self, group, frame):
        """(flags on, flags) of a group, re-read twice a second (COUNT_STEP flags a frame); None while loading
        or before the first count is complete."""
        rows = self.group_rows(group)
        if rows is None:
            return None
        state = self._counts.get(group[0])
        if state is None or state["rows"] is not rows:
            state = self._counts[group[0]] = dict(rows=rows, shown=None, at=0, on=0, since=frame)
        if state["shown"] is not None and 0 <= frame - state["since"] < 15:
            return state["shown"]
        kind = next(k for k in KINDS if k[0] == group[2])
        part = rows[state["at"]:state["at"] + self.COUNT_STEP]
        state["on"] += sum(1 for row in part if self.read(row, kind))
        state["at"] += len(part)
        if state["at"] >= len(rows):
            state.update(shown=(state["on"], len(rows)), at=0, on=0, since=frame)
        return state["shown"]

    def quest_names(self):
        if self._quests is None:
            self._quests = quickset.quests(self.flags)
            if self._quests and self.quest not in self._quests:
                self.quest = self._quests[0]
        return self._quests

    def quick_rows(self):
        """[(label, kind of row, payload)]: the groups, then the filters."""
        rows = [(label, "values", (key, label, flags, note)) for key, label, flags, note in quickset.VALUES]
        for group in quickset.GROUPS:
            rows.append((group[1], "group", group))
            if group[0] == "warp":
                rows += [(raised[1], "group", raised) for raised in quickset.appearance_groups()]
            if group[0] == "shrines":
                rows.append(("  DungeonClearCounter", "counter", "DungeonClearCounter"))
        rows += [("Quest", "quest", None)]
        rows += [(group[1], "group", group) for group in quickset.quest_groups()]
        rows += [("Map type", "map", None),
                 ("  set its map flags", "group", quickset.map_group(self.map_type)),
                 ("Clear the filter", "clear", None)]
        return rows

    @staticmethod
    def counter(name, kind="s32"):
        """An s32 / f32 flag's value (DungeonClearCounter, MaxHartValue, StaminaMax), or None when not loaded."""
        found = game.flag_address(name, kind)
        if not found or not memory.is_valid_address(found[0], 4):
            return None
        return memory.read_f32(found[0]) if kind == "f32" else memory.read_s32(found[0])

    def start_job(self, menu, group, on):
        rows = self.group_rows(group)
        if rows is None:
            menu.toast(f"{group[1]}: the {group[2]} flags are still loading", theme.BAD)
            return
        if self.job is not None and not self.job.finished:
            menu.toast(f"Still busy: {self.job.text()}", theme.BAD)
            return
        kind = next(k for k in KINDS if k[0] == group[2])
        # a row with one value (group[5] None): A and X both write it, and no flag is bounced
        value, other = (group[4], group[5]) if on or group[5] is None else (group[5], group[4])
        if len(group) > 7 and group[7]:                     # an order to set them in (quest steps)
            order = group[7]
            rows = sorted(rows, key=lambda row: order.get(row.name, len(order)))
        self.job = quickset.SetJob(group[1], group[2], rows, value, other, lambda row, k=kind: self.read(row, k))
        self._counts.pop(group[0], None)
        menu.toast(f"{group[1]}: setting {len(rows)} flags to {self.job.value}", theme.OK)

    def show_filter(self, menu, flag_filter):
        self.filter, self._cache = flag_filter, None
        self.tab, self.dirty = 0, True                              # the Bool tab: most quest / map flags
        self.cursor[0] = 0
        menu.toast(f"Showing {flag_filter[0]} (left stick click: clear)", theme.OK)

    def handle_quick(self, menu):
        pad = menu.pad
        rows = self.quick_rows()
        if pad.hit("Down", True):
            self.quick_index = (self.quick_index + 1) % len(rows)
        if pad.hit("Up", True):
            self.quick_index = (self.quick_index - 1) % len(rows)
        _label, what, group = rows[self.quick_index]
        step = (1 if pad.hit("Right", True) else -1 if pad.hit("Left", True) else 0) * (10 if pad.down("Y") else 1)
        if pad.hit("StickL") and self.job is not None and not self.job.finished:
            self.job.stop()
            menu.toast(self.job.text(), theme.DIM)
            return
        if what == "group":
            if pad.hit("A"):
                self.start_job(menu, group, True)
            elif pad.hit("X"):
                self.start_job(menu, group, False)
        elif what == "values":
            pick = 2 if pad.hit("A") else 3 if pad.hit("X") else None
            if pick is not None:
                done = []
                for entry in group[2]:
                    try:
                        game.set_flag(entry[1], entry[pick], name=entry[0])
                        done.append(f"{entry[0]} = {entry[pick]:g}")
                    except RuntimeError as error:
                        done.append(str(error))
                menu.toast(", ".join(done), theme.OK)
        elif what == "counter":
            value = self.counter(group)
            target = None
            if step and value is not None:
                target = max(0, value + step)
            elif pad.hit("A"):
                shrines = next(g for g in quickset.GROUPS if g[0] == "shrines")
                from cemu import event
                count = self.group_count(shrines, event.get_frame_count())
                if count is None:
                    menu.toast("Shrines cleared: still counting", theme.BAD)
                else:
                    target = count[0]
            elif pad.hit("X"):
                target = 0
            if target is not None:
                try:
                    menu.toast(game.set_flag("s32", int(target), name=group), theme.OK)
                except RuntimeError as error:
                    menu.toast(str(error), theme.BAD)
        elif what == "quest":
            names = self.quest_names()
            if names and step:
                index = names.index(self.quest) if self.quest in names else 0
                self.quest = names[(index + step) % len(names)]
            if pad.hit("Plus"):
                def typed(text):
                    found = [n for n in names if text.strip().lower() in n.lower()] if text.strip() else []
                    if found:
                        self.quest = found[0]
                    else:
                        menu.toast(f"No quest matches '{text}'", theme.BAD)
                self.form.open_keyboard("Find a quest", "", 40, typed)
            elif pad.hit("A") and self.quest:
                self.show_filter(menu, quickset.quest_filter(self.quest))
        elif what == "map":
            types = quickset.MAP_TYPES
            if step:
                index = types.index(self.map_type) if self.map_type in types else 0
                self.map_type = types[(index + (1 if step > 0 else -1)) % len(types)]
            if pad.hit("A"):
                self.show_filter(menu, quickset.map_filter(self.map_type))
        elif what == "clear" and pad.hit("A"):
            self.filter, self._cache = None, None
            menu.toast("Filter cleared", theme.OK)

    def draw_quick(self, menu):
        from cemu import event
        frame = event.get_frame_count()
        rows = self.quick_rows()
        self.quick_index = max(0, min(self.quick_index, len(rows) - 1))
        _label, what, group = rows[self.quick_index]
        if what == "group":
            prompts = [("A", "All ON"), ("X", "All OFF")] if group[5] is not None else [("A", "All OFF")]
        elif what == "values":
            prompts = [("A", "Set"), ("X", "Back to the start")]
        elif what == "counter":
            prompts = [("Pad", "Change"), ("Y", "Hold: x10"), ("A", "= shrines cleared"), ("X", "0")]
        elif what == "quest":
            prompts = [("Pad", "Quest"), ("Y", "Hold: x10"), ("Plus", "Find"), ("A", "Show its flags")]
        elif what == "map":
            prompts = [("Pad", "Map type"), ("A", "Show its flags")]
        else:
            prompts = [("A", "Clear")]
        if self.job is not None and not self.job.finished:
            prompts.append(("StickL", "Stop"))
        prompts += [(("L", "R"), "Kind"), ("B", "Back")]
        status = f"filter: {self.filter[0]}" if self.filter else "no filter"
        self.frame(menu, status, prompts, "")
        style, left, right = self.style, LEFT + 20, SPLIT - 28
        first = max(0, min(self.quick_index - VISIBLE // 2, len(rows) - VISIBLE))     # scrolls like the flag list
        filters = next(i for i, row in enumerate(rows) if row[1] == "quest")
        for index, (label, kind, payload) in enumerate(rows[first:first + VISIBLE], first):
            y = TOP + 14 + (index - first) * 29
            selected = index == self.quick_index
            if index == filters and index > first:                                # the filters start here
                overlay.line((left, y - 2), (right, y - 2), GOLD, 1.0)
            if selected:
                theme.fill(left - 8, y - 3, right + 8, y + 25, 4, theme.fade(GOLD, 0.14 + 0.06 * menu.pulse))
                theme.outline(left - 8, y - 3, right + 8, y + 25, 4, GOLD, 1.2)
            if kind == "group":
                count = self.group_count(payload, frame)
                value = "loading..." if count is None else f"{count[0]} / {count[1]} on"
                color = BLUE if count and count[0] == count[1] and count[1] else TEXT
            elif kind == "values":
                found = [self.counter(flag, flag_kind) for flag, flag_kind, _on, _off in payload[2]]
                value = "not loaded" if found[0] is None else "  ".join(
                    f"{flag.replace('Value', '')} {number:g}" for (flag, *_r), number in zip(payload[2], found)
                    if number is not None)
                color = BLUE if found[0] is not None and found[0] == payload[2][0][2] else TEXT
            elif kind == "counter":
                number = self.counter(payload)
                value, color = ("not loaded" if number is None else str(number)), TEXT
            elif kind == "quest":
                names = self.quest_names()
                value = f"{self.quest or '-'}  ({names.index(self.quest) + 1 if self.quest in names else 0}" \
                        f" / {len(names)})"
                color = TEXT
            elif kind == "map":
                value, color = self.map_type, TEXT
            else:
                value, color = (self.filter[0] if self.filter else "-"), DIM
            style.text((left, y), GOLD if selected else TEXT, label, 17)
            style.text((right, y), color, style.fit(value, (right - left) * 0.6, 17), 17, align=1.0)
            overlay.line((left, y + 26), (right, y + 26), RULE_FAINT, 1.0)
        if len(rows) > VISIBLE:
            menu.scroll_bar(SPLIT - 15, TOP + 14, BOTTOM - 14, first, VISIBLE, len(rows))
        middle = (SPLIT + 4 + RIGHT) / 2
        style.text((middle, TOP + 18), TEXT, style.fit(rows[self.quick_index][0], RIGHT - SPLIT - 40, 22), 22,
                   align=0.5)
        theme.rule(SPLIT + 22, RIGHT - 18, TOP + 52)
        if what == "group":
            note = f"{group[6]}. A: all {group[4]}" + (f", X: all {group[5]}" if group[5] is not None else "") + \
                   ", through the game's setter (saved)."
        elif what == "values":
            note = f"{group[3]}. Through the game's setter (saved)."
        elif what == "counter":
            note = "DungeonClearCounter (s32): the game's count of cleared shrines. Left / Right change it (Y: x10), " \
                   "A sets it to the number of Clear_Dungeon### flags on, X to 0; through the game's setter."
        elif what == "quest":
            note = "The flags named after a quest (<Quest>_...). Quests: every flag ending in _Activated. " \
                   "A shows them in the Bool tab (also S32 and the other kinds); a left stick click there clears the filter."
        elif what == "map":
            note = "The flags named after a map type (MainField_..., CDungeon_...): the map objects' own flags. " \
                   "A shows them in the Bool tab; a left stick click there clears the filter."
        else:
            note = "Show every flag again."
        y = TOP + 66
        for line in style.wrap(note, RIGHT - SPLIT - 48, 16, lines=8):
            style.text((SPLIT + 24, y), DIM, line, 16)
            y += 21
        if self.job is not None:
            style.text((SPLIT + 24, y + 12), BLUE if self.job.finished else GOLD,
                       style.fit(self.job.text(), RIGHT - SPLIT - 48, 16), 16)
        if self.form is not None:
            self.form.draw_overlay(menu.pulse)
        self.finish(menu)

    # ------------------------------------------------------------------ remembered place
    @staticmethod
    def state_file():
        from ww import paths
        return paths.ensure("botw") / "flags_page.json"

    def restore(self):
        """Tab, selected flag per kind, search and filter from the last time (scripting data folder)."""
        import json
        try:
            data = json.loads(self.state_file().read_text(encoding="utf-8"))
        except (OSError, ValueError, AttributeError):
            return
        if isinstance(data.get("tab"), int) and 0 <= data["tab"] < len(TAB_NAMES):
            self.tab = data["tab"]
        if isinstance(data.get("selected"), dict):
            self.selected = {str(k): str(v) for k, v in data["selected"].items()}
        if isinstance(data.get("query"), str):
            self.query = data["query"][:40]
        if isinstance(data.get("changed_only"), bool):
            self.changed_only = data["changed_only"]

    def remember(self, force=False):
        """Write the place at most once a second (and when the page is left)."""
        from cemu import event
        import json
        frame = event.get_frame_count()
        if not self.dirty or not force and 0 <= frame - self.saved_at < 30:
            return
        try:
            self.state_file().write_text(json.dumps(dict(tab=self.tab, selected=self.selected, query=self.query,
                                                         changed_only=self.changed_only)), encoding="utf-8")
        except OSError:
            pass
        self.saved_at, self.dirty = frame, False

    def place_of(self, rows):
        """The cursor for these rows: on the remembered flag when it is in them, else the last index."""
        if not rows:
            return 0
        place = self.cursor[self.tab]
        name = self.selected.get(self.kind()[0])
        if name and (place >= len(rows) or rows[place].name != name):
            if self._names is None or self._names[0] is not rows:
                from operator import attrgetter
                self._names = (rows, dict(zip(map(attrgetter("name"), rows), range(len(rows)))))
            found = self._names[1].get(name)
            if found is not None:
                place = found
        place = max(0, min(place, len(rows) - 1))
        self.cursor[self.tab] = place
        return place

    def select(self, rows, place):
        self.cursor[self.tab] = place
        name = rows[place].name
        if self.selected.get(self.kind()[0]) != name:
            self.selected[self.kind()[0]] = name
            self.dirty = True

    # ------------------------------------------------------------------ editing
    def field(self, row, kind=None):
        """A row for the Watches panel and the editor. It keeps the flag's own kind: a watch must not read with
        whichever tab is open later."""
        kind = kind or self.kind()
        name = kind[0]
        if name == "bool":
            return GameFlagField(row.name, row.address, "u8", row.hash, "bool", lo=0, hi=1, key=f"flag:{row.name}")
        if name in ("s32", "f32"):
            return GameFlagField(row.name, row.address, name, row.hash, name, key=f"flag:{row.name}")
        return Text(f"{row.name} ({name})", lambda r=row, k=kind: self.text(self.read(r, k)), key=f"flag:{row.name}")

    def resolve(self, path):
        """The watch row for a saved path ("Flags (RAM)", kind, name) once that kind's table is loaded, else None."""
        if len(path) != 3:
            return None
        kind = next((k for k in KINDS if k[0] == path[1]), None)
        rows = self.lists.get(path[1]) if kind else None
        if not rows:
            return None
        index = self._index.get(path[1])
        if index is None or index[0] is not rows:
            index = self._index[path[1]] = (rows, {row.name: row for row in rows})
        row = index[1].get(path[2])
        return self.field(row, kind) if row else None

    def path(self, row):
        return "Flags (RAM)", self.kind()[0], row.name

    def edit(self, menu, row):
        name, _index, _value_at, size = self.kind()
        if name == "bool":
            value = self.read(row)
            try:
                game.set_flag("bool", 0 if value else 1, digest=row.hash)
                menu.toast(f"{row.name} = {0 if value else 1}", theme.OK)
            except RuntimeError as error:
                menu.toast(str(error), theme.BAD)
        elif name in ("s32", "f32"):
            menu.edit(self.field(row), self.path(row))
        elif name.startswith("string"):
            def done(text):
                memory.write_bytes(row.address, text.encode("ascii", "replace")[:size - 1].ljust(size, b"\0"))
                return f"{row.name} = {text}"
            self.form.open_keyboard(row.name, self.read(row) or "", size - 1, lambda text: self.form.apply(
                lambda: done(text)))
        else:
            count = size // 4
            fields = [forms.Number("XYZW"[i], lambda i=i: round(game.floats(row.address, count)[i], 3),
                                   lambda v, i=i: memory.write_f32(row.address + 4 * i, float(v)),
                                   -1e6, 1e6, 1.0, 10.0) for i in range(count)]
            self.form.set_fields(fields)
            self.form.active, self.form.index = True, 0
            self.form.vector = row

    # ------------------------------------------------------------------ input
    def handle(self, menu):
        pad = menu.pad
        if self.form is None:
            self.form = forms.Form(menu, self.style, self.assets)
            self.form.vector = None
        if menu.editor is not None:
            menu.handle_edit()
            return
        if self.form.overlay is not None or self.form.active:
            self.form.handle(pad)
            if not self.form.active:
                self.form.vector = None
            return
        kind, name = menu.shoulder.update(pad)
        if pad.hit("B"):
            self.dirty = True
            self.remember(force=True)
            menu.leave()
            return
        if kind == "tap":
            self.turn(1 if name == "R" else -1)
            self.dirty = True
            return
        if self.tab == QUICK:
            self.handle_quick(menu)
            return
        if pad.hit("StickL") and self.filter is not None:
            self.filter, self._cache = None, None
            menu.toast("Filter cleared", theme.OK)
            return
        rows = self.entries()
        count = len(rows)
        place = self.place_of(rows)                       # still loading: the remembered place is kept
        if count:
            moved = place
            if pad.hit("Down", True):
                moved = (place + 1) % count
            if pad.hit("Up", True):
                moved = (place - 1) % count
            if pad.hit("ZR", True):
                moved = min(count - 1, place + VISIBLE)
            if pad.hit("ZL", True):
                moved = max(0, place - VISIBLE)
            if moved != place:
                place = moved
                self.select(rows, place)
        self.remember()
        if pad.hit("Plus"):
            def search(text):
                self.query, self.cursor[self.tab], self.dirty = text.strip(), 0, True
            self.form.open_keyboard("Search flags", self.query, 40, search)
            return
        if pad.hit("Y"):
            self.changed_only, self.dirty = not self.changed_only, True
            menu.toast("Only flags changed from their initial value" if self.changed_only else "All flags", theme.OK)
            return
        if not count:
            return
        row = rows[place]
        if kind == "hold" and name == "R":
            menu.toggle_pin(self.field(row), self.path(row))
        elif pad.hit("A"):
            self.edit(menu, row)
        elif pad.hit("X"):
            field, path = self.field(row), self.path(row)
            if self.kind()[0] not in ("bool", "s32", "f32"):
                menu.toast("Only bool, s32 and f32 flags can be locked", theme.BAD)
            else:
                menu.toggle_lock(field, path)
        elif pad.hit("StickR"):
            menu.copy(row.name)

    # ------------------------------------------------------------------ drawing
    def draw(self, menu):
        if self.job is not None and not self.job.finished:
            self.job.step()
        if self.tab == QUICK:
            self.draw_quick(menu)
            return
        rows = self.entries()
        place = self.place_of(rows)
        status = f"{place + 1} / {len(rows)}" if rows else "0"
        if self.query:
            status = f"'{self.query}'  " + status
        if self.filter:
            status = f"{self.filter[0]}  " + status
        if self.changed_only:
            status = "changed  " + status
        if menu.editor is not None:
            prompts = theme.EDIT_PROMPTS
        elif self.form is not None and self.form.active:
            prompts = [("Pad", "Component / change"), ("Y", "Hold: bigger steps"), ("B", "Done")]
        else:
            prompts = [("A", "Edit"), ("X", "Lock"), ("Plus", "Search"), ("Y", "Changed only"), ("R", "Hold: watch"),
                       ("StickR", "Copy"), (("L", "R"), "Kind"), (("ZL", "ZR"), "Page"), ("B", "Back")]
            if self.filter:
                prompts.insert(-1, ("StickL", "Clear filter"))
        self.frame(menu, status, prompts, self.problem)
        if not rows:
            self.draw_note(self.style.wrap(self.problem or "No flag matches", 700, 20))
        first = max(0, min(place - VISIBLE // 2, len(rows) - VISIBLE))
        style, left, right = self.style, LEFT + 20, SPLIT - 28
        for index, row in enumerate(rows[first:first + VISIBLE]):
            y = TOP + 14 + index * 29
            selected = first + index == place
            if selected:
                theme.fill(left - 8, y - 3, right + 8, y + 25, 4, theme.fade(GOLD, 0.14 + 0.06 * menu.pulse))
                theme.outline(left - 8, y - 3, right + 8, y + 25, 4, GOLD, 1.2)
            value = self.read(row)
            changed = self.changed(row, value)
            pinned = any(pin[0] == self.path(row) for pin in menu.pins)
            style.text((left, y), GOLD if selected else TEXT, style.fit(row.name, (right - left) * 0.62, 17), 17)
            style.text((right, y), BLUE if changed else TEXT, style.fit(self.text(value), (right - left) * 0.36, 17),
                       17, align=1.0)
            if pinned:
                overlay.circle_filled((left - 14, y + 10), 3.5, BLUE)
            if self.path(row) in menu.locks:
                theme.lozenge(left - 14, y + 10, 4, theme.LOCK)
            overlay.line((left, y + 26), (right, y + 26), RULE_FAINT, 1.0)
        if len(rows) > VISIBLE:
            menu.scroll_bar(SPLIT - 15, TOP + 14, BOTTOM - 14, first, VISIBLE, len(rows))
        if rows:
            self.draw_details(menu, rows[place])
        if self.form is not None:
            self.form.draw_overlay(menu.pulse)
        self.finish(menu)

    def draw_details(self, menu, row):
        style, middle = self.style, (SPLIT + 4 + RIGHT) / 2
        style.text((middle, TOP + 18), TEXT, style.fit(row.name, RIGHT - SPLIT - 40, 22), 22, align=0.5)
        theme.rule(SPLIT + 22, RIGHT - 18, TOP + 52)
        value = self.read(row)
        editing = menu.editor is not None
        rows = [("Kind", self.kind()[0], TEXT),
                ("Value", menu.editor.display(menu.editor.node) if editing else self.text(value), BLUE),
                ("Initial", "-" if row.initial is None else str(row.initial), TEXT),
                ("Changed", "yes" if self.changed(row, value) else "no", BLUE if self.changed(row, value) else DIM),
                ("Hash", f"0x{row.hash:08X}", TEXT), ("Address", f"0x{row.address:08X}", TEXT),
                ("Saved", {1: "yes", 0: "no"}.get(row.save, "?"), TEXT),
                ("Reset type", "?" if row.reset is None else str(row.reset), TEXT),
                ("Locked", "yes (X)" if self.path(row) in menu.locks else "no", theme.LOCK
                 if self.path(row) in menu.locks else DIM),
                ("Table", f"{len(self.lists.get(self.kind()[0], []))} flags, hash at "
                          f"+0x{self.hash_offsets.get(self.kind()[0], 0):X}", DIM),
                ("Getters", " / ".join("+".join(f"{op} {d:#x}" for op, d in steps or ())
                                       for steps in self.layouts.get(self.kind()[0], ())) or "-", DIM)]
        y = self.draw_rows(rows, TOP + 66, BOTTOM - 150)
        if editing:
            style.text((SPLIT + 24, y + 6), BLUE, style.fit(menu.editor.step_text(), RIGHT - SPLIT - 48, 15), 15)
        if self.form is not None and self.form.active and self.form.vector is row:
            self.form.draw(SPLIT + 24, BOTTOM - 140, RIGHT - 20, BOTTOM - 30, "Edit vector")
