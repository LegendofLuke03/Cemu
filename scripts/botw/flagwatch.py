"""Flag watcher of the BotW menu: every game data flag in RAM is compared with its last value, and what just got set,
unset or changed is logged (Flag watcher page) and shown for a few seconds over the game (the feed).

How it stays cheap: the flags of each kind (botw.flagspage loads them, all kinds, a step a frame) are grouped by
address into spans of nearby memory. A span is read with one read_bytes and compared with its last copy as a whole;
only a span that differs is looked at flag by flag. Up to BYTES_PER_FRAME bytes are compared a frame, so a full pass
over the ~60,000 flags takes a frame or a few. A flag that changes again within COALESCE frames (a timer such as
PlayTime) updates its row and counts up instead of adding rows; the feed leaves out such busy flags.

Settings and muted flags: <scripting data folder>/botw/flag_watch.json.
"""
import json
import struct
import time
from collections import deque

from cemu import memory, overlay
from . import form as forms, theme
from .flagspage import KINDS
from .pages import BOTTOM, LEFT, RIGHT, SPLIT, TOP, Grid
from .theme import BAD, BLUE, DIM, GOLD, OK, RULE_FAINT, TEXT

GAP = 0x40                      # flags closer than this share a span
MAX_SPAN = 0x10000
BYTES_PER_FRAME = 0x80000
COALESCE = 90                   # frames: a change this soon after the last one of the same flag updates that row
LOG_SIZE = 400
LOAD_CHUNK = 400                # flags read a frame while the watcher loads a kind in the background
STEP = 800                      # flags a frame while their spans are built
SPANS_PER_FRAME = 600
RETRY = 300                     # frames before a kind that could not be read is tried again
MIN_LOAD_CHUNK = 80             # after a TimeoutError, shrink toward this for the next attempt
BUSY = 3                        # changes in a row after which a flag is left out of the feed
VISIBLE = 17
KIND_SETS = {"All kinds": tuple(kind[0] for kind in KINDS), "Bool only": ("bool",),
             "Bool and numbers": ("bool", "s32", "f32")}
SIZES = {kind[0]: kind[3] for kind in KINDS}


def decode(kind, raw):
    if kind == "bool":
        return raw[0]
    if kind == "s32":
        return struct.unpack(">i", raw)[0]
    if kind == "f32":
        return round(struct.unpack(">f", raw)[0], 4)
    if kind.startswith("string"):
        return raw.split(b"\0", 1)[0].decode("ascii", "replace")
    return tuple(round(v, 3) for v in struct.unpack(f">{len(raw) // 4}f", raw))


def text(value):
    if isinstance(value, tuple):
        return "  ".join(f"{v:g}" for v in value)
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


class Change:
    __slots__ = ("frame", "when", "kind", "name", "old", "new", "count")

    def verb(self):
        if self.kind == "bool":
            return "SET" if self.new else "UNSET"
        return "CHANGED"

    def color(self):
        if self.kind == "bool":
            return OK if self.new else BAD
        return BLUE

    def line(self):
        if self.kind == "bool":
            return f"{self.verb()}  {self.name}"
        return f"{self.name}  {text(self.old)} -> {text(self.new)}"


def spans_of(kind, rows, out):
    """Generator: fills `out` with [start, length, [(offset, row)], last bytes or None, size] for a kind's flags, by
    address, STEP flags a step (42,000 bool flags in one frame went past the script's time budget)."""
    from operator import itemgetter
    size, items, valid = SIZES[kind], [], memory.is_valid_address
    for first in range(0, len(rows), STEP):
        for row in rows[first:first + STEP]:
            at = row.address
            if kind.startswith("string") and valid(at, 4):
                inner = memory.read_u32(at)
                if inner and 0 <= inner - at < 0x400:
                    at = inner                    # a SafeString {text pointer, vtable}: watch its text
            items.append((at, row))
        yield
    items.sort(key=itemgetter(0))
    yield
    start, end, entries = None, 0, []
    for first in range(0, len(items), STEP):
        for at, row in items[first:first + STEP]:
            if start is None or at - end > GAP or at + size - start > MAX_SPAN:
                if start is not None:
                    out.append([start, end - start, entries, None, size])
                start, end, entries = at, at, []
            entries.append((at - start, row))
            end = max(end, at + size)
        yield
    if start is not None:
        out.append([start, end - start, entries, None, size])


class FlagWatcher:
    def __init__(self, flags_page):
        self.page = flags_page
        self.enabled, self.feed, self.kinds, self.feed_seconds = False, True, "All kinds", 8.0
        self.feed_rows = 6
        self.origin = (20.0, 150.0)
        self.muted = set()
        self.log, self.latest = deque(maxlen=LOG_SIZE), {}
        self.watched = {}                      # kind -> (rows list it was built from, spans)
        self.queue, self.cursor, self.frame, self.status, self.flags = [], 0, 0, "", 0
        self.failed = {}                       # kind -> frame its loading last failed (no flags of that kind)
        self.building = None                   # (kind, rows, spans, generator) while a kind's spans are built
        self.load_chunk = LOAD_CHUNK           # shrinks after TimeoutError; recovers after a clean step
        self.restore()

    # ------------------------------------------------------------------ settings
    @staticmethod
    def state_file():
        from ww import paths
        return paths.ensure("botw") / "flag_watch.json"

    def restore(self):
        try:
            data = json.loads(self.state_file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            try:                                          # nothing saved yet: the installation defaults
                from .settings import defaults_file
                with open(defaults_file("flag_watch.json"), encoding="utf-8") as source:
                    data = json.load(source)
            except (OSError, ValueError):
                return
        if not isinstance(data, dict):
            return
        for key in ("enabled", "feed"):
            if isinstance(data.get(key), bool):
                setattr(self, key, data[key])
        if data.get("kinds") in KIND_SETS:
            self.kinds = data["kinds"]
        if isinstance(data.get("feed_seconds"), (int, float)) and not isinstance(data.get("feed_seconds"), bool):
            self.feed_seconds = max(2.0, min(60.0, float(data["feed_seconds"])))
        if isinstance(data.get("feed_rows"), int) and not isinstance(data.get("feed_rows"), bool):
            self.feed_rows = max(1, min(30, data["feed_rows"]))
        if isinstance(data.get("muted"), list):
            self.muted = {name for name in data["muted"] if isinstance(name, str)}
        origin = data.get("origin")
        if isinstance(origin, list) and len(origin) == 2 and all(isinstance(v, (int, float)) for v in origin):
            self.origin = (float(origin[0]), float(origin[1]))

    def save(self):
        try:
            self.state_file().write_text(json.dumps(dict(
                enabled=self.enabled, feed=self.feed, kinds=self.kinds, feed_seconds=self.feed_seconds,
                feed_rows=self.feed_rows,
                muted=sorted(self.muted), origin=list(self.origin))), encoding="utf-8")
        except OSError:
            pass

    def set(self, name, value):
        setattr(self, name, value)
        if name == "kinds":
            self.reset()
        self.save()

    def mute(self, name):
        if name in self.muted:
            self.muted.discard(name)
        else:
            self.muted.add(name)
        self.save()
        return name in self.muted

    def reset(self):
        """Forget the snapshots: the next pass only takes new ones (nothing is reported for it)."""
        self.watched, self.queue, self.cursor, self.failed, self.building = {}, [], 0, {}, None

    def clear(self):
        self.log.clear()
        self.latest.clear()
        return "Flag changes cleared"

    # ------------------------------------------------------------------ watching
    def update(self, frame):
        if not self.enabled:
            return
        self.frame = frame
        names = getattr(self.page, "flags", None)               # decode/flags.json (~50 ms in one go)
        if getattr(names, "loaded", True) is False:
            first = self.__dict__.setdefault("first_frame", frame)
            if frame - first >= 30 and hasattr(names, "load_step"):    # not in the script's busy first frames,
                names.load_step()                                        # and a part a frame
            return
        wanted = [kind for kind in KINDS if kind[0] in KIND_SETS[self.kinds]]
        loading = next((kind for kind in wanted if kind[0] not in self.page.lists
                        and frame - self.failed.get(kind[0], -RETRY) >= RETRY), None)
        if loading is not None:                           # one loading step a frame (the frame budget)
            try:
                self.page.load_kind(loading, self.load_chunk)
            except TimeoutError:
                # Budget already spent (often by a background builder holding the GIL). Smaller chunks next frame.
                self.load_chunk = max(MIN_LOAD_CHUNK, self.load_chunk // 2)
                self.status = f"loading {loading[0]} flags (slowing to {self.load_chunk}/frame)"
                raise
            self.load_chunk = min(LOAD_CHUNK, self.load_chunk + 40)
            progress = self.page.progress.get(loading[0], "")
            if loading[0] not in self.page.lists and not progress.startswith("Loading"):
                # no such flags now: try again later (soon while the game data is not loaded yet: title screen)
                self.failed[loading[0]] = frame - (RETRY - 30 if "not loaded" in progress else 0)
            self.status = progress or f"loading {loading[0]} flags"
        changed = False
        for kind in wanted:
            rows = self.page.lists.get(kind[0])
            if rows is None:
                if self.watched.pop(kind[0], None) is not None:
                    changed = True
                continue
            entry = self.watched.get(kind[0])
            if entry is not None and entry[0] is rows:
                continue
            building = self.building
            if building is not None and building[0] == kind[0] and building[1] is rows:
                try:
                    next(building[3])                      # its spans, a step a frame
                except StopIteration:
                    self.watched[kind[0]] = (rows, building[2])
                    self.building = None
                    changed = True
            elif building is None or building[0] == kind[0]:
                if self.watched.pop(kind[0], None) is not None:   # re-read (stage change, Flags page opened)
                    changed = True
                spans = []
                self.building = (kind[0], rows, spans, spans_of(kind[0], rows, spans))
        if changed:
            self.queue = [(kind, span) for kind, (_rows, spans) in self.watched.items() for span in spans]
            self.cursor = 0
            self.flags = sum(len(rows) for rows, _spans in self.watched.values())
        if loading is None and self.building is None:
            self.status = f"watching {self.flags:,} flags" if self.flags else "waiting for the game data"
        elif loading is None:
            self.status = f"preparing {self.building[0]} flags"
        self.scan()

    def scan(self):
        queue, budget, valid, read = self.queue, BYTES_PER_FRAME, memory.is_valid_address, memory.read_bytes
        if not queue:
            return
        visited = 0
        while budget > 0 and visited < min(len(queue), SPANS_PER_FRAME):
            kind, span = queue[self.cursor]
            self.cursor = (self.cursor + 1) % len(queue)
            visited += 1
            start, length, entries, last, size = span
            budget -= length
            if not valid(start, length):
                span[3] = None
                continue
            data = read(start, length)
            if last is None:
                span[3] = data
                continue
            if data == last:
                continue
            span[3] = data
            for offset, row in entries:
                new = data[offset:offset + size]
                old = last[offset:offset + size]
                if new != old:
                    before, after = decode(kind, old), decode(kind, new)
                    if before != after:
                        self.record(kind, row.name, before, after)

    def record(self, kind, name, old, new):
        if name in self.muted:
            return
        now = time.time()
        change = self.latest.get(name)
        if change is not None and self.frame - change.frame <= COALESCE:
            try:
                self.log.remove(change)
            except ValueError:
                change = None
        if change is None:
            change = Change()
            change.kind, change.name, change.old, change.count = kind, name, old, 0
            self.latest[name] = change
        change.new, change.frame, change.when, change.count = new, self.frame, now, change.count + 1
        self.log.appendleft(change)

    # ------------------------------------------------------------------ the feed over the game
    def recent(self, limit=None):
        limit = self.feed_rows if limit is None else limit
        now = time.time()
        rows = []
        for change in self.log:
            if now - change.when > self.feed_seconds:
                break
            rows.append(change)
            if len(rows) >= limit:
                break
        return rows

    def draw_feed(self, highlight=False):
        if not (self.enabled and self.feed) and not highlight:
            return
        rows = self.recent()
        if not rows and not highlight:
            return
        x, y = self.origin
        width, step = 430, 19
        lines = [(change.line(), change.color()) for change in rows] or [("Flag changes show here", DIM)]
        theme.panel(x, y, x + width, y + 12 + step * len(lines), theme.PANEL, 7)
        if highlight:
            theme.outline(x - 5, y - 5, x + width + 5, y + 17 + step * len(lines), 10, BLUE, 2.0)
        for index, (line, color) in enumerate(lines):
            overlay.text((x + 11, y + 7 + step * index), theme.SHADOW, line[:60], 15.0)
            overlay.text((x + 10, y + 6 + step * index), color, line[:60], 15.0)


class FlagWatchPage(Grid):
    """The log of flag changes (newest first) and the watcher's settings."""
    title, tabs = "Flag watcher", ("Changes", "Settings")

    def __init__(self, style, assets, watcher, flags_page=None):
        super().__init__(style, assets)
        self.watcher, self.flags_page = watcher, flags_page
        self.form, self.cursor = None, 0

    def entries(self):
        return list(self.watcher.log)

    def fields(self):
        w = self.watcher

        def toggle(label, name, note=""):
            return forms.Toggle(label, lambda: getattr(w, name), lambda on: w.set(name, on), note)
        return [toggle("Watch flags", "enabled", "Compares every flag in RAM with its last value, every frame or few; "
                                                 "keeps running while the menu is closed"),
                forms.Choice("Kinds", lambda: w.kinds, lambda v: w.set("kinds", v), lambda: list(KIND_SETS),
                             note="The feed over the game (on / off, place, rows, seconds) is in Options"),
                forms.Button("Clear the log", w.clear),
                forms.Button(f"Unmute all ({len(w.muted)})",
                             lambda: (w.muted.clear(), w.save(), "Every flag is watched again")[2])]

    def opened(self):
        self.cursor = 0

    def handle(self, menu):
        pad, self.menu = menu.pad, menu
        if self.form is None:
            self.form = forms.Form(menu, self.style, self.assets)
        if self.form.overlay is not None:
            self.form.handle(pad)
            return
        kind, name = menu.shoulder.update(pad)
        if pad.hit("B"):
            menu.leave()
            return
        if kind == "tap":
            self.turn(1 if name == "R" else -1)
            return
        if self.tab == 1:
            self.form.set_fields(self.fields())
            self.form.active = True
            self.form.handle(pad)
            return
        rows = self.entries()
        if not rows:
            return
        place = max(0, min(self.cursor, len(rows) - 1))
        if pad.hit("Down", True):
            place = (place + 1) % len(rows)
        if pad.hit("Up", True):
            place = (place - 1) % len(rows)
        if pad.hit("ZR", True):
            place = min(len(rows) - 1, place + VISIBLE)
        if pad.hit("ZL", True):
            place = max(0, place - VISIBLE)
        self.cursor = place
        change = rows[place]
        if pad.hit("X"):
            muted = self.watcher.mute(change.name)
            menu.toast(f"{'Muted' if muted else 'Unmuted'} {change.name}", DIM if muted else OK)
        elif pad.hit("Y"):
            menu.toast(self.watcher.clear(), OK)
            self.cursor = 0
        elif pad.hit("StickR"):
            menu.copy(change.name)
        elif pad.hit("A") and self.flags_page is not None:
            self.open_flag(menu, change)

    def open_flag(self, menu, change):
        """The Flags page, on this flag (all flags of its kind, no search)."""
        page = self.flags_page
        tab = next(i for i, kind in enumerate(KINDS) if kind[0] == change.kind)
        page.tab, page.query, page.changed_only = tab, "", False
        page.selected[change.kind] = change.name
        page.cursor[tab] = 0
        page.dirty = True
        menu.show(page)

    def draw(self, menu):
        w = self.watcher
        rows = self.entries()
        status = w.status if w.enabled else "off: Settings (R)"
        if self.tab == 1:
            prompts = [("Pad", "Field / change"), ("A", "Press"), (("L", "R"), "Tab"), ("B", "Back")]
        else:
            prompts = [("A", "Open in Flags"), ("X", "Mute"), ("Y", "Clear"), ("StickR", "Copy"),
                       (("ZL", "ZR"), "Page"), (("L", "R"), "Tab"), ("B", "Back")]
        self.frame(menu, status, prompts)
        if self.tab == 1:
            if self.form is None:
                self.form = forms.Form(menu, self.style, self.assets)
            self.form.set_fields(self.fields())
            self.form.active = True
            self.form.draw(LEFT + 24, TOP + 18, SPLIT - 28, BOTTOM - 44, "Watcher")
            self.draw_rows([("Watching", w.status if w.enabled else "off", BLUE if w.enabled else DIM),
                            ("Logged", f"{len(w.log)} (newest first, up to {LOG_SIZE})", TEXT),
                            ("Muted", f"{len(w.muted)} flags", TEXT),
                            ("Colours", "green set, red unset", DIM), ("", "blue: new value", DIM)],
                           TOP + 20, BOTTOM - 20)
            self.form.draw_overlay(menu.pulse)
            self.finish(menu)
            return
        if not rows:
            self.draw_note(self.style.wrap("No flag changed yet" if w.enabled else
                                           "The watcher is off: turn it on in Settings (R)", 700, 20))
            self.finish(menu)
            return
        place = max(0, min(self.cursor, len(rows) - 1))
        first = max(0, min(place - VISIBLE // 2, len(rows) - VISIBLE))
        style, left, right, now = self.style, LEFT + 20, SPLIT - 28, time.time()
        for index, change in enumerate(rows[first:first + VISIBLE]):
            y = TOP + 14 + index * 29
            selected = first + index == place
            if selected:
                theme.fill(left - 8, y - 3, right + 8, y + 25, 4, theme.fade(GOLD, 0.14 + 0.06 * menu.pulse))
                theme.outline(left - 8, y - 3, right + 8, y + 25, 4, GOLD, 1.2)
            ago = now - change.when
            style.text((left, y), DIM, f"{ago:.0f}s" if ago < 600 else f"{ago / 60:.0f}m", 15)
            style.text((left + 52, y), change.color(), change.verb() if change.kind == "bool" else change.kind, 15)
            count = f"  x{change.count}" if change.count > 1 else ""
            style.text((left + 140, y), GOLD if selected else DIM if change.name in w.muted else TEXT,
                       style.fit(change.name + count, (right - left - 140) * 0.62, 17), 17)
            style.text((right, y), change.color(), style.fit(text(change.new), (right - left - 140) * 0.36, 17),
                       17, align=1.0)
            overlay.line((left, y + 26), (right, y + 26), RULE_FAINT, 1.0)
        if len(rows) > VISIBLE:
            menu.scroll_bar(SPLIT - 15, TOP + 14, BOTTOM - 14, first, VISIBLE, len(rows))
        change = rows[place]
        middle = (SPLIT + 4 + RIGHT) / 2
        style.text((middle, TOP + 18), TEXT, style.fit(change.name, RIGHT - SPLIT - 40, 22), 22, align=0.5)
        theme.rule(SPLIT + 22, RIGHT - 18, TOP + 52)
        self.draw_rows([("Kind", change.kind, TEXT), ("Change", change.verb(), change.color()),
                        ("Before", text(change.old), TEXT), ("Now", text(change.new), change.color()),
                        ("Times in a row", str(change.count), TEXT if change.count < BUSY else DIM),
                        ("When", f"{now - change.when:.1f} s ago", TEXT),
                        ("Muted", "yes (X)" if change.name in w.muted else "no", DIM)], TOP + 66, BOTTOM - 20)
        self.finish(menu)
