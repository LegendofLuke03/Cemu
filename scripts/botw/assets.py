"""Pictures and fonts for scripts, from the game data folder botw/gamedata.py builds from the running game.

    ASSETS = Assets()                                  # one per script, e.g. in the script's own globals
    ASSETS.draw_icon("Weapon_Sword_070", (40, 40), (88, 88))        # True when drawn
    FONT = ASSETS.font("Normal")
    FONT.draw((40, 100), 0xFFFFFFFF, "Hylian Shield", 22)           # like overlay.text; returns the width

Everything loads on first use, a few files per frame (nothing is decoded pixel by pixel here: a picture is one
zlib.decompress and one overlay.load_image), and the least recently used images are freed. Without the decoded
files, or on a Cemu build without overlay.image, pictures report False / None and Font draws overlay.text.
Image ids belong to the script that loaded them, so do not share an Assets between scripts. Every glyph is one
overlay command (about 10 us of Python inside Cemu): fine for titles, labels and button glyphs, but a screen
full of text is cheaper with overlay.text.
"""
from collections import OrderedDict
import json
import math
import os
import time
import zlib

from cemu import event, overlay



def dev_folder():
    """A developer's CEMU/decode folder made by scripts/botw/decode.py from a dump (the first one above this file),
    or None."""
    folder = os.path.dirname(os.path.abspath(__file__))
    while os.path.dirname(folder) != folder:
        folder = os.path.dirname(folder)
        if any(os.path.isfile(os.path.join(folder, "decode", name)) for name in ("pictures.json", "actors.json")):
            return os.path.join(folder, "decode")
    return None


def decode_folder():
    """The menu's game data: CEMU_BOTW_DATA, else the folder botw.gamedata builds from the running game (once it is
    complete), else the developer folder (dev_folder()), else the gamedata folder, still to be built."""
    from . import gamedata
    if os.environ.get("CEMU_BOTW_DATA") or gamedata.is_complete():
        return gamedata.folder()
    return dev_folder() or gamedata.folder()


DECODE = decode_folder()
DEV_DECODE = dev_folder()          # also searched for what the game build does not make (collision, demo names)
ICON, COMPENDIUM, FONT, MAPTEX = "icons", "compendium", "fonts", "maptex"
WHITE = 0xFFFFFFFF


def supported():
    """Whether this Cemu build can draw images."""
    return all(hasattr(overlay, name) for name in ("image", "load_image", "free_image"))


def read_json(path):
    try:
        with open(path, encoding="utf-8") as stream:
            value = json.load(stream)
    except TimeoutError:                                             # the script's time budget, not a file problem
        raise
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def read_json_list(path):
    """A decode/*.json file that holds a list (maps.json), or []."""
    try:
        with open(path, encoding="utf-8") as stream:
            value = json.load(stream)
    except TimeoutError:
        raise
    except (OSError, ValueError):
        return []
    return value if isinstance(value, list) else []


OUTLINE = 0x90000000   # every text's outline (a shadow colour given to draw() takes its place)
OUTLINE_WIDTH = 0.03   # em: how far the outline reaches, kept to 0.6-1 px so it hugs the letters (big headers too)


class LazyJSON(dict):
    """A decode/*.json dict read on first use, so the script start never parses every file in one frame (flags.json
    alone takes about 50 ms, and a frame has 250 ms)."""

    STEP = 300_000                  # characters parsed per load_step (flags.json: 2.9 MB, about 6 ms a step)

    def __init__(self, path):
        super().__init__()
        self.path, self.loaded = path, False
        self._text, self._at = None, 0

    def reset(self, path=None):
        """Forget the cached contents so the next use reads the file again (after the game data builder finishes)."""
        if path is not None:
            self.path = path
        self.loaded, self._text, self._at = False, None, 0
        self.clear()

    def load(self):
        """Read the rest of the file now. Marked loaded only once it is all in, so a frame that runs out of time
        (TimeoutError) leaves it to be read again rather than empty for good."""
        while not self.load_step(None):
            pass
        return self

    def load_step(self, size=STEP):
        """Parse the next part of the file (about `size` characters; None: all of it); True once it is all in. Spread
        over frames, a big file never takes a frame's whole time budget."""
        if self.loaded:
            return True
        if self._text is None:
            try:
                with open(self.path, encoding="utf-8") as stream:
                    text = stream.read().strip()
            except OSError:
                text = ""
            if not (text.startswith("{") and text.endswith("}")):
                super().update(read_json(self.path))          # not a flat dict: the plain way (or nothing)
                self.loaded = True
                return True
            self._text, self._at = text[1:-1], 0
        text, at = self._text, self._at
        end = len(text) if size is None else text.find('],"', at + size)
        end = len(text) if end < 0 else end + 1           # through the "]" closing one entry's list
        try:
            part = json.loads("{" + text[at:end] + "}") if text[at:end].strip() else {}
        except ValueError:                                # a split that is not between entries: all at once
            part, end = read_json(self.path), len(text)
        super().update(part)
        self._at = end + 1                                # past the "," before the next key
        if self._at >= len(text):
            self.loaded, self._text = True, None
        return self.loaded

    def __getitem__(self, key):
        return super(LazyJSON, self.load()).__getitem__(key)

    def __contains__(self, key):
        return super(LazyJSON, self.load()).__contains__(key)

    def __iter__(self):
        return super(LazyJSON, self.load()).__iter__()

    def __len__(self):
        return super(LazyJSON, self.load()).__len__()

    def get(self, key, default=None):
        return super(LazyJSON, self.load()).get(key, default)

    def keys(self):
        return super(LazyJSON, self.load()).keys()

    def values(self):
        return super(LazyJSON, self.load()).values()

    def items(self):
        return super(LazyJSON, self.load()).items()


class Picture:
    """A loaded image: id (for overlay.image), width, height, bytes, and the frame it was last used in."""
    __slots__ = ("id", "width", "height", "bytes", "used")

    def __init__(self, number, width, height, used):
        self.id, self.width, self.height, self.bytes, self.used = number, width, height, width * height * 4, used


class Assets:
    """Lazy, budgeted image cache over the decode folder.

    max_bytes / max_images bound what stays loaded (Cemu allows 64 MiB and 4096 images per script);
    loads / load_bytes / load_seconds bound what one frame may load (the first load of a frame always runs)."""

    def __init__(self, root=DECODE, actors=None, max_bytes=32 << 20, max_images=1024, loads=6, load_bytes=2 << 20,
                 load_seconds=0.004):
        self.root = root
        self.max_bytes, self.max_images = max_bytes, max_images
        self.loads, self.load_bytes, self.load_seconds = loads, load_bytes, load_seconds
        self.enabled = supported()
        self.index = read_json(os.path.join(root, "pictures.json"))
        self.problem = ""                                            # why there are no pictures, "" = there are
        if not self.enabled:
            self.problem = "This Cemu build cannot draw images (overlay.image is missing)"
        elif not self.index:
            self.problem = "No pictures yet: the game data is read from the running game (see the script output)"
        self._actors = actors
        self._cache, self._bytes, self._hooked = OrderedDict(), 0, False
        self._broken, self._resolved, self._fonts = set(), {}, {}
        self._frame, self._spent, self._count, self._loaded, self._pause = None, 0.0, 0, 0, 0
        self.waiting = 0                                             # pictures this frame's budget put off

    def reload(self, root=None, actors=None):
        """Re-read pictures.json from disk and drop cached images / name lookups (after the game data builder
        finishes). Keeps the same Assets object so pages that hold it see the new index without a script restart."""
        if root is not None:
            self.root = root
        if self.enabled and self._cache:
            self.free()
        self.forget()
        self.index = read_json(os.path.join(self.root, "pictures.json"))
        self.problem = ""
        if not self.enabled:
            self.problem = "This Cemu build cannot draw images (overlay.image is missing)"
        elif not self.index:
            self.problem = "No pictures yet: the game data is read from the running game (see the script output)"
        self._actors = actors
        self._resolved.clear()
        self._fonts.clear()
        self._broken.clear()

    # ------------------------------------------------------------------------------------ names
    def actor(self, name):
        """The actor's fields in decode/actors.json, or {}."""
        if self._actors is None:
            self._actors = read_json(os.path.join(self.root, "actors.json"))
        value = self._actors.get(name)
        return value if isinstance(value, dict) else {}

    def names(self, kind=ICON):
        return self.index.get(kind, {})

    def resolve(self, name, kind=ICON, dye=0):
        """The picture's own name, or None when there is none.

        As in the game (FUN_03084370 in v208), an actor's itemUseIconActorName comes before its own name, and
        dye 1-15 (an armour PouchItem's value) selects the dyed picture."""
        key = name, kind, dye
        if key not in self._resolved:
            known, chosen = self.index.get(kind, {}), None
            alias = self.actor(name).get("itemUseIconActorName") if kind in (ICON, COMPENDIUM) else None
            order = (alias, name) if kind == ICON else (name, alias)
            if kind == ICON and dye > 0:
                order = tuple(f"{base}.{dye:02d}" for base in order if base) + order
            for candidate in order:
                if candidate and candidate in known:
                    chosen = candidate
                    break
            if len(self._resolved) > 8192:
                self._resolved.clear()
            self._resolved[key] = chosen
        return self._resolved[key]

    def has(self, name, kind=ICON, dye=0):
        """Whether get() can return a picture (now or in a later frame)."""
        found = self.resolve(name, kind, dye) if self.enabled else None
        return found is not None and (kind, found) not in self._broken

    # ------------------------------------------------------------------------------------ cache
    def _begin(self):
        frame = event.get_frame_count()
        if frame != self._frame:
            self._frame, self._spent, self._count, self._loaded, self.waiting = frame, 0.0, 0, 0, 0
        return frame

    def get(self, name, kind=ICON, dye=0):
        """The loaded Picture, or None when it does not exist or is still waiting for its turn to load."""
        if not self.enabled:
            return None
        found = self.resolve(name, kind, dye)
        return None if found is None else self._load(kind, found)

    def _load(self, kind, name):
        frame, key = self._begin(), (kind, name)
        picture = self._cache.get(key)
        if picture is not None:
            picture.used = frame
            self._cache.move_to_end(key)
            return picture
        if key in self._broken:
            return None
        entry = self.index[kind][name]
        try:
            width, height, path = int(entry["width"]), int(entry["height"]), os.path.join(self.root, entry["file"])
        except (KeyError, TypeError, ValueError, OverflowError):
            return self._fail(key, "its entry in pictures.json is damaged")
        size = width * height * 4
        if not 1 <= width <= 2048 or not 1 <= height <= 2048:
            return self._fail(key, "its size in pictures.json is out of range")
        busy = self._count and (self._count >= self.loads or self._loaded + size > self.load_bytes
                                or self._spent >= self.load_seconds)
        if busy or frame < self._pause or not self._room(size, frame):
            self.waiting += 1
            return None
        started = time.perf_counter()
        self._count += 1
        self._loaded += size
        try:
            with open(path, "rb") as stream:
                inflate = zlib.decompressobj()
                pixels = inflate.decompress(stream.read(), size + 1)
            if len(pixels) != size or not inflate.eof:
                return self._fail(key, "its size does not match pictures.json")
            number = overlay.load_image(width, height, pixels)
        except TimeoutError:                                         # the script's time budget (an OSError)
            raise
        except (OSError, zlib.error, ValueError) as problem:
            return self._fail(key, problem)
        except RuntimeError as problem:                              # Cemu's own image limit: make room, try later
            self._evict(frame)
            self._pause = frame + 60
            self.waiting += 1
            print(f"{kind}/{name}: {problem}")
            return None
        finally:
            self._spent += time.perf_counter() - started
        if not self._hooked:
            self._hook()
        picture = self._cache[key] = Picture(number, width, height, frame)
        self._bytes += picture.bytes
        return picture

    def _hook(self):
        """Cemu frees a stopping script's images itself; only forget them, in case this module lives on."""
        try:
            event.on_stop(self.forget)
            self._hooked = True
        except (AttributeError, RuntimeError):
            pass

    def _fail(self, key, problem):
        self._broken.add(key)
        print(f"{key[0]}/{key[1]}: {problem}")

    def _evict(self, frame):
        """Free the least recently used image, unless it is drawn in this frame or the one before."""
        for key, picture in self._cache.items():
            if picture.used >= frame - 1:
                return False
            del self._cache[key]
            self._bytes -= picture.bytes
            overlay.free_image(picture.id)
            return True
        return False

    def _room(self, size, frame):
        while self._cache and (self._bytes + size > self.max_bytes or len(self._cache) >= self.max_images):
            if not self._evict(frame):
                return False
        return True

    def forget(self):
        """Drop every loaded image without freeing it (Cemu has done that, or is about to)."""
        self._cache.clear()
        self._broken.clear()
        self._bytes, self._frame, self._pause, self._hooked = 0, None, 0, False

    def free(self):
        """Free every loaded image now."""
        for picture in self._cache.values():
            overlay.free_image(picture.id)
        self._cache.clear()
        self._bytes = 0

    def stats(self):
        return {"images": len(self._cache), "bytes": self._bytes, "waiting": self.waiting}

    # ------------------------------------------------------------------------------------ drawing
    def draw(self, name, a, b, color=WHITE, kind=ICON, dye=0):
        """Draw a picture centred in the canvas box a..b, keeping its shape. False when there is nothing (yet)."""
        picture = self.get(name, kind, dye)
        if picture is None:
            return False
        (left, top), (right, bottom) = a, b
        scale = min((right - left) / picture.width, (bottom - top) / picture.height)
        x, y = (left + right - picture.width * scale) / 2, (top + bottom - picture.height * scale) / 2
        overlay.image(picture.id, (x, y), (x + picture.width * scale, y + picture.height * scale), color=color)
        return True

    def draw_icon(self, name, a, b, color=WHITE, dye=0):
        return self.draw(name, a, b, color, ICON, dye)

    def draw_compendium(self, name, a, b, color=WHITE):
        return self.draw(name, a, b, color, COMPENDIUM)

    def font(self, name="Normal"):
        """A Font: Normal, NormalS (with a dark border), Special (titles), Caption (small), Ancient, External
        (button glyphs in the private use area). An unknown name gives a Font that draws overlay.text."""
        if name not in self._fonts:
            known = self.index.get(FONT, {})
            stem = next((s for s in (name, name + "_00") if s in known), None)
            self._fonts[name] = Font(self, stem)
        return self._fonts[name]


_FORMAT = []                             # [bootstrap globals, or None] once its image command format is checked


def glyph_sink(image_id):
    """(commands, bootstrap globals) to append image commands to the running script's overlay list directly, or
    None.

    overlay.image checks every call in Python (about 80 traced lines); a menu page draws ~800 glyphs a frame, so
    Font.draw appends a string's glyphs itself. That is used only after one real overlay.image call has produced
    exactly the command this builds (the bootstrap's format); anything else keeps the per-glyph calls. The list
    is looked up every call: modules outlive a script restart and are shared by every running script."""
    try:
        if not _FORMAT:
            names = overlay.image.__globals__
            commands = names["_context"]()["overlay"]
            before = len(commands)
            overlay.image(image_id, (1.0, 2.0), (3.0, 4.0), (0.25, 0.5), (0.75, 1.0), 0x12345678)
            made = commands[before:]
            del commands[before:]
            same = made == [(names["_KIND_IMAGE"], 1.0, 2.0, 3.0, 4.0, 0.25, 0.5, 0x12345678, 1.0, None, 0.75, 1.0,
                             image_id)] and isinstance(names.get("_OVERLAY_LIMIT"), int)
            _FORMAT.append(names if same else None)
        names = _FORMAT[0]
        return None if names is None else (names["_context"]()["overlay"], names)
    except Exception:                    # another bootstrap, or not inside a script: no direct path
        if not _FORMAT:
            _FORMAT.append(None)
        return None


class Font:
    """Text drawn from a glyph atlas. Sizes are line heights in canvas pixels, like overlay.text sizes."""
    LAYOUTS = 2048

    def __init__(self, assets, name):
        self.assets, self.name = assets, name
        metrics = read_json(os.path.join(assets.root, FONT, f"{name}.json")) if name and assets.enabled else {}
        try:
            self.line = float(metrics["line_height"])
            self.feed, self.drop = float(metrics["line_feed"]), float(metrics["ascent"] - metrics["baseline"])
            self.ascent, self.default = float(metrics["ascent"]), float(metrics["default_advance"])
            self.border = bool(metrics.get("border"))
            across, down = metrics["width"], metrics["height"]
            self.glyphs = {int(code): ((x / across, y / down), ((x + w) / across, (y + h) / down), w, h, left, advance)
                           for code, (x, y, w, h, left, advance) in metrics["glyphs"].items()}
            self.kerning = {int(first): {int(second): value for second, value in pairs.items()}
                            for first, pairs in metrics.get("kerning", {}).items()}
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            self.line = self.feed = self.ascent = 1.0
            self.drop, self.default, self.border, self.glyphs, self.kerning = 0.0, 0.5, False, {}, {}
        self._layouts = OrderedDict()

    @property
    def available(self):
        """Whether text will be drawn with the game's glyphs (once the atlas has loaded)."""
        return bool(self.glyphs) and self.assets.has(self.name, FONT)

    def line_height(self, size=16.0):
        return size * self.feed / self.line

    def _layout(self, text, size):
        """(width, [(x0, y0, x1, y1, uv0, uv1)]) relative to the top left corner; remembered."""
        key = text, size
        found = self._layouts.get(key)
        if found is not None:
            self._layouts.move_to_end(key)
            return found
        scale, top, width, quads = size / self.line, self.drop * size / self.line, 0.0, []
        for line in text.split("\n"):
            x, pairs = 0.0, None
            for character in line:
                code = ord(character)
                if pairs:
                    x += pairs.get(code, 0)
                pairs = self.kerning.get(code)
                glyph = self.glyphs.get(code)
                if glyph is None:
                    x += self.default
                    continue
                uv0, uv1, w, h, left, advance = glyph
                if w:
                    at = (x + left) * scale
                    quads.append((at, top, at + w * scale, top + h * scale, uv0, uv1))
                x += advance
            width = max(width, x * scale)
            top += self.feed * scale
        found = self._layouts[key] = width, quads
        if len(self._layouts) > self.LAYOUTS:
            self._layouts.popitem(last=False)
        return found

    def measure(self, text, size=16.0):
        """The width of the widest line, in canvas pixels (an estimate when the font is not available)."""
        text = str(text)
        if not self.available:
            return max(len(line) for line in text.split("\n")) * size * 0.5
        return self._layout(text, size)[0]

    def draw(self, pos, color, text, size=16.0, shadow=0, align=0.0):
        """Draw text with its top left corner at pos and return its width.

        shadow: an ARGB colour drawn one step down and right first (0 = none). align: 0 left, 0.5 centred,
        1 right of pos. While the atlas loads, or without it, this is overlay.text."""
        text = str(text)
        picture = self.assets.get(self.name, FONT) if self.available else None
        edge = shadow if shadow else OUTLINE           # every text gets a dark outline (it reads over the game)
        offset = min(1.0, max(0.6, size * OUTLINE_WIDTH))
        around = ((-offset, 0.0), (offset, 0.0), (0.0, -offset), (0.0, offset))     # left, right, up, down
        if picture is None:
            width = self.measure(text, size)
            at = pos[0] - width * align, pos[1]
            if text:
                height = min(128.0, max(4.0, size))
                if edge:
                    for dx, dy in around:
                        overlay.text((at[0] + dx, at[1] + dy), edge, text, height)
                overlay.text(at, color, text, height)
            return width
        width, quads = self._layout(text, size)
        x, y = pos[0] - width * align, pos[1]
        image, number = overlay.image, picture.id
        shifts = around if edge else ()
        sink = glyph_sink(number) if quads else None
        if sink is not None and isinstance(color, int) and 0 <= color <= 0xFFFFFFFF and math.isfinite(x) \
                and math.isfinite(y) and isinstance(edge, int) and 0 <= edge <= 0xFFFFFFFF:
            commands, names = sink
            if len(commands) + (1 + len(shifts)) * len(quads) <= names["_OVERLAY_LIMIT"]:
                kind, x, y = names["_KIND_IMAGE"], float(x), float(y)
                # the whole outline first, then the letters: no outline covers the letter before it
                commands.extend([(kind, x + x0 + dx, y + y0 + dy, x + x1 + dx, y + y1 + dy, u0, v0, edge, 1.0, None,
                                  u1, v1, number)
                                 for dx, dy in shifts for x0, y0, x1, y1, (u0, v0), (u1, v1) in quads])
                commands.extend([(kind, x + x0, y + y0, x + x1, y + y1, u0, v0, color, 1.0, None, u1, v1, number)
                                 for x0, y0, x1, y1, (u0, v0), (u1, v1) in quads])
                names["_overlay_dirty"] = True
                return width
        for dx, dy in shifts:
            for x0, y0, x1, y1, uv0, uv1 in quads:
                image(number, (x + x0 + dx, y + y0 + dy), (x + x1 + dx, y + y1 + dy), uv0, uv1, edge)
        for x0, y0, x1, y1, uv0, uv1 in quads:
            image(number, (x + x0, y + y0), (x + x1, y + y1), uv0, uv1, color)
        return width
