#!/usr/bin/env python3
"""Build the menu's data from your own decrypted BotW dump into the CEMU/decode folder.

The menu itself builds the same data from the running game (botw/gamedata.py, through cemu.files); this command is
for development, from a dump folder.

    python3 -I scripts/botw/decode.py [--game DIR] [--out DIR] [--no-data] [--no-pictures] [--no-fonts]

Reads the dump (base, update, DLC; later layers win) and never writes to it. Output:
  flags.json     hash -> [name, type, reset type, saved, initial value]
  actors.json    actor -> the ActorInfo fields the menu shows
  events.json    event flow -> {entry point: EventInfo fields}
  maps.json      loadable maps (MainField and AocField sections, shrines, Divine Beasts)
  actor_shapes.json  physics shapes of the air walls placed without a Shape parameter
  objects/*.json placements per map (objects with rotation, scale, hash id and link count)
  static.json    MainField Static lists (markers, start / respawn positions)
  static_folders.json  the same for AocField / CDungeon / MainFieldDungeon (their StartPos names)
  quests.json    the quest pack (Quest/QuestProduct.sbquestpack in TitleBG.pack): [{name, type, steps: [the flag
                 each step sets, in order], requires: the flag the quest waits for (QuestDependencyFlag) or "",
                 triggers: [[flag, the step flag it moves the quest to] (StepDependencyFlags)]}];
                 the last step's flag is the one the Adventure Log counts as cleared
  appearances.json  {"shrines": [...], "towers": [...]}: the SaveFlag of every MainField link tag that creates a
                 shrine entrance or a tower (the flags that make hidden shrines / towers appear)
  demos.json     demo calls (Demo_CallDemo): [demo, entry point, [flows that call it]]
  icons/*.z      item icons (zlib, raw RGBA rows, top first), one per actor (name.NN: dye colour NN)
  compendium/*.z compendium photos, at most 256 pixels wide (needs Pillow to read the JPEG files)
  fonts/*.z      glyph atlases, with their metrics in fonts/*.json
  pictures.json  {"icons" / "compendium" / "fonts": {name: {width, height, file, source}}}
Pictures and fonts already decoded from the same source are skipped, so an interrupted run can be repeated.
"""
import argparse
import glob
import io
import json
import re
import os
import struct
import sys
import time
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from botw import formats, textures                                              # noqa: E402

def find_root():
    """The CEMU folder: the first folder above this file holding the dump (so a copy inside the app works too)."""
    folder = HERE
    while os.path.dirname(folder) != folder:
        folder = os.path.dirname(folder)
        if os.path.isdir(os.path.join(folder, "CGames(ReadOnly)")):
            return folder
    return os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))


ROOT = find_root()
LAYERS = ("Base Game/decrypted/content", "Updates/1.5.0/content", "DLC/3.0/content/0010")
FLAG_TYPES = ("bool", "s32", "f32", "string", "string64", "string256", "vector2f", "vector3f", "vector4f")
ACTOR_FIELDS = ("profile", "generalLife", "attackPower", "weaponCommonGuardPower", "sortKey", "bfres", "mainModel",
                "traverseDist", "itemUseIconActorName", "enemyRank", "itemSellingPrice", "loadDist")
PICTURE_FORMAT, PICTURE_WIDTH, SAVE_EVERY = 1, 256, 200              # raise PICTURE_FORMAT to redo every picture
FONT_CODES = ((0x20, 0x24F), (0x2000, 0x27BF), (0xE000, 0xF8FF))     # Latin, symbols, the button glyphs


LOG = print                                                          # botw.gamedata shows the lines in the menu


def say(text=""):
    LOG(text)


def vector(value):
    if isinstance(value, dict):
        return [round(value.get(axis, 0.0), 4) for axis in "XYZ"]
    if isinstance(value, (list, tuple)):
        return [round(v, 4) for v in value]
    return value


def dump(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    replace(path, json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))   # never half written
    try:
        shown = os.path.relpath(path, ROOT)
    except ValueError:                                  # another drive (Windows)
        shown = path
    say(f"{shown}  {os.path.getsize(path) / 1024:.0f} KiB")


class HostFiles:
    """Files of a dump folder on this computer."""
    join = staticmethod(os.path.join)
    isdir = staticmethod(os.path.isdir)
    isfile = staticmethod(os.path.isfile)

    @staticmethod
    def read(path):
        with open(path, "rb") as stream:
            return stream.read()

    @staticmethod
    def glob(folder, pattern):
        """Paths under folder matching a pattern of '/'-separated parts with * (no ** or ?)."""
        return sorted(glob.glob(os.path.join(glob.escape(folder), *pattern.split("/"))))


class GameFiles:
    """The running game's files, read through Cemu (cemu.files): nothing of the game has to be on this computer
    outside Cemu, and nothing is read from or written to the game's folders. Paths are "/vol/content/...";
    base and update are merged there by Cemu, the DLC is in "/vol/aoc<title id>/0010"."""

    def __init__(self, files):
        self.files, self.folders = files, {}

    @staticmethod
    def join(*parts):
        return "/".join(part.strip("/") if i else part.rstrip("/") for i, part in enumerate(parts) if part)

    def listdir(self, folder):
        if folder not in self.folders:
            if len(self.folders) > 4096:
                self.folders.clear()
            self.folders[folder] = self.files.listdir(folder)
        return self.folders[folder]

    def isdir(self, path):
        return self.listdir(path) is not None

    def isfile(self, path):
        folder, _slash, name = path.rpartition("/")
        return any(entry == name and not is_folder for entry, is_folder in self.listdir(folder) or ())

    def read(self, path):
        data = self.files.read(path)
        if data is None:
            raise FileNotFoundError(path)
        return data

    def glob(self, folder, pattern):
        import fnmatch
        found = [folder]
        parts = pattern.split("/")
        for depth, part in enumerate(parts):
            last, step = depth == len(parts) - 1, []
            for base in found:
                for name, is_folder in self.listdir(base) or ():
                    if is_folder != last and fnmatch.fnmatchcase(name, part):
                        step.append(self.join(base, name))
            found = step
        return sorted(found)


def game_layers(title_id):
    """The running game's layers: content (base + update) and the DLC's 0010 folder."""
    dlc = (title_id & 0xFFFFFFFF) | 0x0005000C00000000
    return ["/vol/content", f"/vol/aoc{dlc:016x}/0010"]


class Dump:
    def __init__(self, game=None, files=None, layers=None):
        """A dump folder (game: holding LAYERS) or the running game (files: GameFiles, layers: game_layers())."""
        self.fs = files or HostFiles()
        self.layers = layers if layers is not None else [os.path.join(game, layer) for layer in LAYERS]

    def path(self, layer, name):
        return self.fs.join(layer, *name.split("/"))

    def find(self, name):
        """The newest layer's copy of a loose file, or None."""
        for layer in reversed(self.layers):
            path = self.path(layer, name)
            if self.fs.isfile(path):
                return path
        return None

    def read(self, name):
        path = self.find(name)
        if path is None:
            raise FileNotFoundError(name)
        return self.fs.read(path)

    def read_path(self, path):
        return self.fs.read(path)

    def glob(self, layer, pattern):
        return self.fs.glob(layer, pattern)

    def relative(self, layer, path):
        """A path below a layer as "Map/MainField/..."."""
        return path[len(layer):].replace(os.sep, "/").strip("/")

    def folder(self, name, extension):
        """{base name: path} of a folder's files in every layer, the newest layer winning."""
        result = {}
        for layer in self.layers:
            for path in self.fs.glob(self.path(layer, name), "*" + extension):
                result[os.path.basename(path.replace("/", os.sep))[:-len(extension)]] = path
        return dict(sorted(result.items()))

    def packs(self, name):
        for layer in self.layers:
            path = self.path(layer, "Pack/" + name)
            if self.fs.isfile(path):
                yield formats.sarc(self.fs.read(path))


def quests(game, out):
    """decode/quests.json from the newest layer's quest pack (the DLC's adds the EX quests)."""
    data = None
    for sarc in game.packs("TitleBG.pack"):
        data = sarc.get("Quest/QuestProduct.sbquestpack", data)
    if data is None:
        say("note: no quest pack found; quests.json not written")
        return
    rows = [{"name": quest.get("Name", ""), "type": quest.get("Type", ""),
             "steps": [step.get("NextFlag", "") for step in quest.get("Steps", [])],
             "requires": quest.get("QuestDependencyFlag", ""),
             "hidden": bool(quest.get("NotPostNote", False)),          # never in the Adventure Log: the minigames
             "triggers": [[dep.get("DependencyFlag", ""), dep.get("NextFlag", "")]
                          for dep in quest.get("StepDependencyFlags", [])]}
            for quest in formats.byml(formats.yaz0(data) if data[:4] == b"Yaz0" else data)]
    dump(os.path.join(out, "quests.json"), rows)


APPEAR_KINDS = (("shrines", ("DgnObj_DungeonEntrance", "DgnObj_Entrance", "DgnObj_DLC_ChampionsDungeonEntrance")),
                ("towers", ("FldObj_MapTower",)))


def appearances(game, out):
    """decode/appearances.json: the SaveFlag of every MainField object linked with Create to a shrine entrance or a
    tower (LinkTagAnd: FourJewel_Dungeon, BalladOfHeroRito_AppearDungeon02, MapTower_07_Demo ...)."""
    objs = {}
    for layer in game.layers:
        for path in game.glob(layer, "Map/MainField/*/*_*.smubin"):
            data = game.read_path(path)
            for obj in formats.byml(formats.yaz0(data) if data[:4] == b"Yaz0" else data).get("Objs", []):
                objs[obj.get("HashId", 0) & 0xFFFFFFFF] = obj
    found = {kind: set() for kind, _prefixes in APPEAR_KINDS}
    for obj in objs.values():
        flag = obj.get("!Parameters", {}).get("SaveFlag")
        if not isinstance(flag, str) or not flag:
            continue
        for link in obj.get("LinksToObj", []):
            dest = objs.get(link.get("DestUnitHashId", 0) & 0xFFFFFFFF)
            if dest is None or link.get("DefinitionName") != "Create":
                continue
            for kind, prefixes in APPEAR_KINDS:
                if dest.get("UnitConfigName", "").startswith(prefixes):
                    found[kind].add(flag)
    dump(os.path.join(out, "appearances.json"), {kind: sorted(flags) for kind, flags in found.items()})


def flags(boot):
    result = {}
    for name, data in formats.sarc(boot["GameData/gamedata.ssarc"]).items():
        for key, entries in formats.byml(data).items():
            kind = key.replace("revival_", "").removesuffix("_data")
            for flag in entries:
                initial = flag.get("InitValue")
                result[str(flag["HashValue"] & 0xFFFFFFFF)] = [
                    flag["DataName"], kind, flag.get("ResetType", 0), int(bool(flag.get("IsSave"))),
                    initial if isinstance(initial, (int, float, str)) else None]
    return result


def objects(units):
    rows = []
    for unit in units:
        for obj in unit.get("Objs", []):
            params = obj.get("!Parameters", {})
            keep = {k: v for k, v in params.items() if isinstance(v, (int, float, str, bool))}
            keep = keep if ("Shape" in keep or obj["UnitConfigName"].endswith(("Area", "Tag"))) and len(keep) <= 16 else {}
            rows.append([obj["UnitConfigName"], vector(obj.get("Translate", [0, 0, 0])), vector(obj.get("Rotate", 0.0)),
                         vector(obj.get("Scale", 1.0)), obj.get("HashId", 0) & 0xFFFFFFFF,
                         len(obj.get("LinksToObj", [])), keep,
                         [[link.get("DefinitionName", ""), link.get("DestUnitHashId", 0) & 0xFFFFFFFF]
                          for link in obj.get("LinksToObj", [])]])
    return rows


def replace(path, data):
    """Write a file so that readers and interrupted runs only ever see a complete one."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".part", "wb") as stream:
        stream.write(data)
    for attempt in range(40):
        try:
            os.replace(path + ".part", path)
            return
        except PermissionError:            # Windows: a virus scanner or a reader holds the file open for a moment
            if attempt == 39:
                raise
            time.sleep(0.05)


class Stopped(Exception):
    """run()'s stop() asked to give up."""


class Index:
    """decode/pictures.json: what was decoded, and the checksum of what it was decoded from."""

    def __init__(self, out, stop=None):
        self.out, self.path, self.stop = out, os.path.join(out, "pictures.json"), stop
        try:
            with open(self.path, encoding="utf-8") as stream:
                self.old = json.load(stream)
        except (OSError, ValueError):
            self.old = {}
        self.new = {kind: {} for kind in ("icons", "compendium", "fonts", "maptex")}
        self.written, self.kept, self.failed = 0, 0, []

    def keep(self, kind):
        """Carry a whole section over: it is not being decoded in this run."""
        self.new[kind] = dict(self.old.get(kind, {}))

    def add(self, kind, name, source, decode, extra=()):
        """Decode one picture (decode() returns width, height, RGBA and a [(file, bytes)] list) unless it is done."""
        if self.stop is not None and self.stop():
            raise Stopped()
        stamp = f"{PICTURE_FORMAT}:{zlib.crc32(source):08x}:{len(source)}"
        file = f"{kind}/{name}.z"
        entry = self.old.get(kind, {}).get(name)
        if (entry and entry.get("source") == stamp and entry.get("file") == file
                and all(os.path.isfile(os.path.join(self.out, part)) for part in (file, *extra))):
            self.kept += 1
        else:
            try:
                width, height, pixels, more = decode()
            except (ValueError, LookupError, OSError, struct.error, ArithmeticError, TypeError, AttributeError,
                    MemoryError, zlib.error) as problem:
                self.failed.append(f"{kind}/{name}: {problem}")
                return
            if len(pixels) != width * height * 4:
                raise AssertionError(f"{kind}/{name}: wrong pixel count")
            replace(os.path.join(self.out, file), textures.pack(pixels))
            for part, data in more:
                replace(os.path.join(self.out, part), data)
            entry = {"width": width, "height": height, "file": file, "source": stamp}
            self.written += 1
            if self.written % SAVE_EVERY == 0:
                self.new[kind][name] = entry
                self.save(partial=True)
        self.new[kind][name] = entry

    def save(self, partial=False):
        """partial: also keep what earlier runs decoded and this one has not reached yet."""
        value = {kind: dict(sorted({**(self.old.get(kind, {}) if partial else {}), **entries}.items()))
                 for kind, entries in self.new.items()}
        replace(self.path, json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))

    def report(self, label):
        say(f"{label}: {self.written} decoded, {self.kept} already up to date, {len(self.failed)} failed")
        for problem in self.failed:
            say("  " + problem)
        self.written, self.kept, self.failed = 0, 0, []


def icon(source):
    found = textures.fres_textures(source)
    if len(found) != 1:
        raise ValueError(f"{len(found)} textures instead of 1")
    texture = next(iter(found.values()))
    return texture.width, texture.height, texture.rgba(), ()


def photo(image, source):
    """A compendium JPEG; image is the PIL.Image module."""
    with image.open(io.BytesIO(source)) as picture:
        picture = picture.convert("RGBA")
        if picture.width > PICTURE_WIDTH:
            height = max(1, round(picture.height * PICTURE_WIDTH / picture.width))
            picture = picture.resize((PICTURE_WIDTH, height), image.Resampling.LANCZOS)
        return picture.width, picture.height, picture.tobytes(), ()


def pictures(game, index):
    for name, path in game.folder("UI/StockItem", ".sbitemico").items():
        source = game.read_path(path)
        index.add("icons", name, source, lambda: icon(source))
    index.report("icons")
    try:
        from PIL import Image
    except ImportError:
        index.keep("compendium")
        say("compendium: skipped. Pillow, which reads the JPEG photos, is not installed for this Python:\n"
              f"  {sys.executable} -m pip install Pillow\n"
              f"  ({len(index.new['compendium'])} photos decoded by earlier runs are kept)")
        Image = None
    if Image is not None:
        for name, path in game.folder("UI/PictureBook", ".jpg").items():
            source = game.read_path(path)
            index.add("compendium", name, source, lambda: photo(Image, source))
        index.report("compendium")
    # The game's map (UI/MapTex/MainField): 12 x 10 tiles of 1000 x 1000 units from (-5000, -5000), columns
    # A-K then Z, rows 0-9; MapTex2 is 200 px a tile, MapTex1 560 px. The plain tiles are the explored map.
    # Map tiles do not need Pillow — do not skip them when compendium photos are unavailable.
    for name, path in game.folder("UI/MapTex/MainField", ".sbmaptex").items():
        level, _line, tile = name.partition("_")
        if level in ("MapTex1", "MapTex2") and re.fullmatch(r"[A-KZ]-\d", tile):
            source = game.read_path(path)
            index.add("maptex", name, source, lambda: icon(source))
    index.report("maptex")


def glyphs(name, source):
    font = textures.Font(source)
    codes = [code for code in font.glyphs if any(low <= code <= high for low, high in FONT_CODES)]
    width, height, pixels, placed = font.atlas(codes)
    kept = {first: {second: value for second, value in pairs.items() if second in placed and value}
            for first, pairs in sorted(font.kerning.items()) if first in placed}
    metrics = {"width": width, "height": height, "file": f"fonts/{name}.z", "line_height": font.height,
               "line_feed": font.line_feed, "ascent": font.ascent, "baseline": font.baseline,
               "border": font.kind == 2, "default_advance": font.default[2],
               "glyphs": placed, "kerning": {first: pairs for first, pairs in kept.items() if pairs}}
    text = json.dumps(metrics, separators=(",", ":"), sort_keys=True)
    return width, height, pixels, [(f"fonts/{name}.json", text.encode("utf-8"))]


def fonts(game, index):
    try:
        archive = formats.sarc(game.read("Font/Font_US.sbfarc"))
    except (OSError, ValueError, LookupError, struct.error) as problem:
        say(f"fonts: the font archive could not be read ({problem}); the fonts decoded before are kept")
        index.keep("fonts")
        return
    for name, source in sorted(archive.items()):
        name, extension = os.path.splitext(os.path.basename(name))
        if extension == ".bffnt":
            index.add("fonts", name, source, lambda: glyphs(name, source), extra=[f"fonts/{name}.json"])
    index.report("fonts")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--game", default=os.path.join(ROOT, "CGames(ReadOnly)", "BotW"))
    parser.add_argument("--out", default=os.path.join(ROOT, "decode"))
    parser.add_argument("--data", action=argparse.BooleanOptionalAction, default=True, help="the JSON lists")
    parser.add_argument("--pictures", action=argparse.BooleanOptionalAction, default=True,
                        help="item icons and compendium photos")
    parser.add_argument("--fonts", action=argparse.BooleanOptionalAction, default=True, help="glyph atlases")
    parser.add_argument("--events", action=argparse.BooleanOptionalAction, default=True, help="event flowcharts")
    parser.add_argument("--shapes", action=argparse.BooleanOptionalAction, default=True,
                        help="air wall shapes from their actor physics (actor_shapes.json)")
    parser.add_argument("--physics", action=argparse.BooleanOptionalAction, default=True,
                        help="which collision layers hit which (physics_layers.json, for naming actor colliders)")
    parser.add_argument("--quests", action=argparse.BooleanOptionalAction, default=True, help="the quest pack")
    parser.add_argument("--appearances", action=argparse.BooleanOptionalAction, default=True,
                        help="the flags that make shrines / towers appear")
    parser.add_argument("--collision", action=argparse.BooleanOptionalAction, default=False,
                        help="MainField collision triangles (about 600 MB, several minutes)")
    args = parser.parse_args()
    game = Dump(args.game)
    if not any(os.path.isdir(layer) for layer in game.layers):
        parser.error(f"no game dump in {args.game} (expected {', '.join(LAYERS)}); nothing was changed")
    run(game, args.out, args)


PARTS = ("data", "quests", "appearances", "events", "shapes", "physics", "collision", "pictures", "fonts")


def run(game, out, args, stop=None):
    """Decode into out. args: an object with a True / False attribute per PARTS name. stop(): True to give up
    between parts (the pictures continue from where they were on the next run)."""
    missing = [layer for layer in game.layers if not game.fs.isdir(layer)]
    for layer in missing:
        say(f"note: {layer} is missing; that layer is skipped")
    game.layers = [layer for layer in game.layers if layer not in missing]
    stop = stop or (lambda: False)
    os.makedirs(out, exist_ok=True)
    for part, work in (("data", data), ("quests", quests), ("appearances", appearances), ("events", eventflows),
                       ("shapes", actor_shapes), ("physics", physics_layers)):
        if getattr(args, part, False) and not stop():
            work(game, out)
    if getattr(args, "collision", False) and not stop():
        collision(game, out, stop)
    if stop():
        return False
    if args.pictures or args.fonts:
        index = Index(out, stop)
        for kind in ("icons", "compendium", "maptex") * (not args.pictures) + ("fonts",) * (not args.fonts):
            index.keep(kind)
        try:
            if args.fonts:
                fonts(game, index)
            if args.pictures:
                pictures(game, index)
            for kind in ("icons", "compendium", "fonts", "maptex"):
                if not index.new[kind] and index.old.get(kind):      # found nothing: keep what was there
                    say(f"{kind}: no source files were found; the {len(index.old[kind])} decoded before are kept")
                    index.keep(kind)
        except Stopped:
            index.save(partial=True)                                 # the next run continues from here
            return False
        except BaseException:
            index.save(partial=True)
            raise
        index.save()
    return True


def actor_pack(game, name):
    """{file: bytes} of an actor's pack (loose in Actor/Pack, or inside TitleBG.pack), or None."""
    path = game.find(f"Actor/Pack/{name}.sbactorpack")
    if path is not None:
        return formats.sarc(game.read_path(path))
    for pack in game.packs("TitleBG.pack"):
        if f"Actor/Pack/{name}.sbactorpack" in pack:
            return formats.sarc(pack[f"Actor/Pack/{name}.sbactorpack"])
    return None


def physics_layers(game, out):
    """physics_layers.json: {"entity": {layer: [layers it collides with]}, "sensor": {...}} from the game's
    Physics/System/EntityLayerTable.bphyslayer and SensorLayerTable.bphyslayer (Bootup.pack): one object per layer,
    one value per other layer (0: no contact). The newest copy wins."""
    import zlib as _zlib
    from botw.physlayers import ENTITY_LAYERS, SENSOR_LAYERS
    tables = {}
    for kind, names in (("entity", ENTITY_LAYERS), ("sensor", SENSOR_LAYERS)):
        crc = {_zlib.crc32(name.encode()): name for name in names}
        data = None
        for pack in game.packs("Bootup.pack"):
            data = pack.get(f"Physics/System/{kind.capitalize()}LayerTable.bphyslayer", data)
        if data is None:
            say(f"physics layers: no {kind} layer table found")
            continue
        if data[:4] == b"Yaz0":
            data = formats.yaz0(data)
        table = {}
        for _path, name, values in formats.aamp(data):
            if name in crc:
                table[crc[name]] = [crc[key] for key, value in values.items() if key in crc and value]
        tables[kind] = table
    if tables:
        dump(os.path.join(out, "physics_layers.json"), tables)


def actor_shapes(game, out):
    """actor_shapes.json: {actor: [[shape, centre, size, radius], ...]} from the bphysics of the air wall actors that
    are placed without a Shape parameter (AirWallHorse, AirWallCreature, AirWallCurseGanon, ...). Box: centre and full
    size (translate_0 / translate_1; checked on the iron boxes, 2x2x2 centred 1 up); the placement's Scale multiplies
    them (a size-2 box scaled (3, 2.5, 1) is 6 x 5 x 2)."""
    import zlib as _zlib
    key = lambda text: _zlib.crc32(text.encode())                       # noqa: E731
    info = formats.byml(game.read("Actor/ActorInfo.product.sbyml"))["Actors"]
    names = sorted(a["name"] for a in info if "AirWall" in a["name"])
    shapes = {}
    for name in names:
        try:
            pack = actor_pack(game, name)
        except (OSError, ValueError):
            pack = None
        physics = [data for file, data in (pack or {}).items() if file.endswith(".bphysics")]
        if not physics:
            continue
        found = []
        for _path, object_name, values in formats.aamp(physics[0]):
            if not any(object_name == key(f"ShapeParam_{i}") for i in range(16)):
                continue
            shape = values.get(key("shape_type"))
            found.append([shape, list(values.get(key("translate_0")) or (0.0, 0.0, 0.0)),
                          list(values.get(key("translate_1")) or (0.0, 0.0, 0.0)), values.get(key("radius"))])
        if found:
            shapes[name] = found
    dump(os.path.join(out, "actor_shapes.json"), shapes)


def key_items(info):
    """{actor: sortKey} of the actors the game's pouch treats as key items. uiPauseMenuDataMgr::getType
    (decomp uiPauseMenuDataMgr.cpp) gives PouchItemType::KeyItem to actors with the Important tag and to the
    HorseReins profile (bridles); the record's use byte then becomes ItemUse::ImportantItem (9)."""
    important = zlib.crc32(b"Important")
    return {a["name"]: a.get("sortKey", 0) for a in info
            if a.get("profile") == "HorseReins" or important in set((a.get("tags") or {}).values())}


def data(game, out):
    boot = {}
    for pack in game.packs("Bootup.pack"):
        boot.update(pack)
    dump(os.path.join(out, "flags.json"), flags(boot))

    events = {}
    for name, info in formats.byml(boot["Event/EventInfo.product.sbyml"]).items():
        flow, _, entry = name.partition("<")
        events.setdefault(flow, {})[entry.rstrip(">")] = {k: v for k, v in info.items()
                                                          if isinstance(v, (int, float, str, bool))}
    dump(os.path.join(out, "events.json"), events)

    info = formats.byml(game.read("Actor/ActorInfo.product.sbyml"))["Actors"]
    dump(os.path.join(out, "actors.json"),
         {a["name"]: {k: a[k] for k in ACTOR_FIELDS if a.get(k) not in (None, "")} for a in info})
    dump(os.path.join(out, "key_items.json"), key_items(info))

    units = {}                                                       # map unit name -> parsed, later layers win
    for name in ("TitleBG.pack", "AocMainField.pack"):
        for pack in game.packs(name):
            units.update({k: v for k, v in pack.items() if k.endswith(("_Static.smubin", "_Dynamic.smubin"))})
    for layer in game.layers:
        for folder in ("MainField", "AocField"):
            for path in game.glob(layer, f"Map/{folder}/*/*_*.smubin"):
                units[game.relative(layer, path)] = game.read_path(path)
    sections = {}                                                    # folder -> {section: [parsed units]}
    for name, data in units.items():
        parts = name.split("/")
        if len(parts) == 4 and parts[1] in ("MainField", "AocField"):
            sections.setdefault(parts[1], {}).setdefault(parts[2], []).append(formats.byml(data))
    maps = [[folder, section, folder] for folder in sorted(sections) for section in sorted(sections[folder])]
    for folder in sorted(sections):
        for section, parsed in sections[folder].items():
            dump(os.path.join(out, "objects", f"{folder}_{section}.json"), objects(parsed))

    seen = {}
    for layer in game.layers:
        for path in game.glob(layer, "Pack/*.pack"):
            name = game.relative(layer, path)[5:-5]
            if name.startswith(("Dungeon", "Remains", "FinalTrial")):
                seen.setdefault(name, {}).update(formats.sarc(game.read_path(path)))
    for name, files in sorted(seen.items()):
        parsed, kind = [], None
        for key, data in files.items():
            parts = key.split("/")
            if key.endswith((f"{name}_Static.smubin", f"{name}_Dynamic.smubin")):
                kind = parts[1]
                parsed.append(formats.byml(data))
        if kind:
            maps.append([kind, name, kind])
            dump(os.path.join(out, "objects", f"{kind}_{name}.json"), objects(parsed))
    dump(os.path.join(out, "maps.json"), maps)

    static = formats.byml(game.read("Map/MainField/Static.smubin"))
    dump(os.path.join(out, "static.json"),
         {k: [{f: (vector(x) if f in ("Translate", "Rotate", "Scale") else x) for f, x in row.items()}
              for row in v if isinstance(row, dict)] for k, v in static.items() if isinstance(v, list)})

    # The other map folders' Static.smubin (loose files, DLC layer): the StartPos names every
    # Demo_ChangeScene / scene change can name, per folder ("AocField", "CDungeon", "MainFieldDungeon").
    folder_static = {}
    for layer in game.layers:
        for folder in ("AocField", "CDungeon", "MainFieldDungeon"):
            path = game.path(layer, f"Map/{folder}/Static.smubin")
            if game.fs.isfile(path):
                parsed = formats.byml(game.read_path(path))
                folder_static[folder] = {k: [{f: (vector(x) if f in ("Translate", "Rotate", "Scale") else x)
                                              for f, x in row.items()} for row in v if isinstance(row, dict)]
                                         for k, v in parsed.items() if isinstance(v, list)}
    if folder_static:
        dump(os.path.join(out, "static_folders.json"), folder_static)


EVFL = os.path.join(ROOT, "tools", "evfl-master")


def event_value(value):
    if isinstance(value, (int, float, str, bool)) or value is None:
        return value
    return str(value)[:80]


DEMO_CALL = "EventSystemActor.Demo_CallDemo"           # the action that starts one demo from another flow


def flowchart_graph(flowchart):
    """{entries: {name: event index}, events: [[name, kind, label, params, [[edge label, index], ...]]]}."""
    events = list(flowchart.events)
    index = {id(event): i for i, event in enumerate(events)}
    rows = []
    for event in events:
        data, kind = event.data, type(event.data).__name__.replace("Event", "")
        edges, label, params = [], "", {}
        if hasattr(data, "params") and data.params is not None:
            source = getattr(data.params, "data", data.params)
            params = {str(k): event_value(v) for k, v in dict(source).items()}
        if kind == "Action":
            label = f"{data.actor.v.identifier}.{data.actor_action.v}" if data.actor else ""
            if data.nxt.v is not None:
                edges.append(["", index[id(data.nxt.v)]])
        elif kind == "Switch":
            label = f"{data.actor.v.identifier}.{data.actor_query.v}" if data.actor else ""
            for value, target in data.cases.items():
                if target.v is not None:
                    edges.append([str(value), index[id(target.v)]])
        elif kind == "Fork":
            label = "fork"
            for target in data.forks:
                edges.append(["", index[id(target.v)]])
            if data.join.v is not None:
                edges.append(["join", index[id(data.join.v)]])
        elif kind == "Join":
            label = "join"
            if data.nxt.v is not None:
                edges.append(["", index[id(data.nxt.v)]])
        elif kind == "SubFlow":
            label = f"{data.res_flowchart_name or '(this flow)'}<{data.entry_point_name}>"
            if data.nxt.v is not None:
                edges.append(["", index[id(data.nxt.v)]])
        rows.append([event.name, kind, label, params, edges])
    entries = {entry.name: index[id(entry.main_event.v)] for entry in flowchart.entry_points
               if entry.main_event.v is not None}
    return {"entries": entries, "events": rows}


def _evfl_search_paths(out):
    """Folders that may hold the evfl package: vendored tree, or the bundled python/Lib/site-packages."""
    prefixes = (sys.prefix, getattr(sys, "base_prefix", sys.prefix), getattr(sys, "exec_prefix", sys.prefix))
    sites = []
    for prefix in prefixes:
        if not prefix:
            continue
        sites.append(os.path.join(prefix, "Lib", "site-packages"))
        sites.append(os.path.join(prefix, "lib", f"python{sys.version_info[0]}.{sys.version_info[1]}",
                                  "site-packages"))
    return (EVFL, os.path.join(os.path.dirname(out.rstrip("/\\")), "evfl-master"), *sites)


def eventflows(game, out):
    """decode/eventflows/<flow>.json from every Event/*.sbeventpack (needs the evfl library: tools/evfl-master, a
    folder named evfl next to the data folder, or the bundled python/Lib/site-packages copy)."""
    for folder in _evfl_search_paths(out):
        if os.path.isdir(folder) and folder not in sys.path:
            sys.path.append(folder)
    try:
        import evfl
    except ImportError:
        say(f"eventflows: skipped, the evfl library was not found (bundled site-packages or {EVFL})")
        return
    seen, failed = {}, []

    def resident(files, depth=0):
        """The flows inside a pack (Bootup.pack, TitleBG.pack: Demo008_1, the Tips and AutoPlacement flows, ...),
        nested event packs included; a later layer's copy wins."""
        for inner, data in files.items():
            if inner.endswith(".bfevfl"):
                seen[os.path.basename(inner)[:-7]] = data
            elif inner.endswith((".sbeventpack", ".pack", ".ssarc", ".sarc")) and depth < 3:
                try:
                    resident(formats.sarc(data), depth + 1)
                except (ValueError, struct.error):
                    pass
    for layer in game.layers:
        for path in game.glob(layer, "Pack/*.pack"):
            try:
                resident(formats.sarc(game.read_path(path)))
            except (OSError, ValueError, struct.error) as problem:
                failed.append(f"{game.relative(layer, path)}: {problem}")
    packed = set(seen)
    for name, path in game.folder("Event", ".sbeventpack").items():
        try:
            files = formats.sarc(game.read_path(path))
        except (OSError, ValueError, struct.error) as problem:
            failed.append(f"{name}: {problem}")
            continue
        for inner, data in files.items():
            if inner.endswith(".bfevfl"):
                flow = os.path.basename(inner)[:-7]
                if flow in packed or flow not in seen:         # Event/<flow>.sbeventpack is the newest copy
                    seen[flow] = data
                    packed.discard(flow)
    folder = os.path.join(out, "eventflows")
    os.makedirs(folder, exist_ok=True)
    names = []
    demo_calls = {}                                    # (demo, entry) -> set of flows calling it
    for flow, data in sorted(seen.items()):
        try:
            parsed = evfl.EventFlow()
            parsed.read(data)
            if parsed.flowchart is None:
                continue
            graph = flowchart_graph(parsed.flowchart)
        except Exception as problem:                                   # noqa: BLE001 - one bad file, keep going
            failed.append(f"{flow}: {type(problem).__name__}: {problem}")
            continue
        for _name, kind, label, params, _edges in graph["events"]:
            if kind == "Action" and label == DEMO_CALL:
                demo, entry = str(params.get("DemoName", "")), str(params.get("EntryPointName", ""))
                if re.fullmatch(r"Demo\d+_\d+", demo):          # skip calls whose name is a flow variable
                    demo_calls.setdefault((demo, entry), set()).add(flow)
        replace(os.path.join(folder, f"{flow}.json"), json.dumps(graph, separators=(",", ":")).encode("utf-8"))
        names.append([flow, len(graph["events"]), sorted(graph["entries"])])
    replace(os.path.join(out, "eventflows.json"), json.dumps(names, separators=(",", ":")).encode("utf-8"))
    demos = [[demo, entry, sorted(flows)] for (demo, entry), flows in sorted(demo_calls.items())]
    replace(os.path.join(out, "demos.json"), json.dumps(demos, separators=(",", ":")).encode("utf-8"))
    say(f"eventflows: {len(names)} flowcharts, {len(demos)} demo calls, {len(failed)} failed")
    for problem in failed[:20]:
        say("  " + problem)


def read_text(path):
    try:
        with open(path, encoding="utf-8") as stream:
            return stream.read()
    except OSError:
        return None


COLLISION_KINDS = ("hkpBvCompressedMeshShape", "hkpCapsuleShape", "hkpCylinderShape", "hkpBoxShape",
                   "hkpConvexVerticesShape", "hkpSphereShape")


GROUND_KINDS = ("hkpBvCompressedMeshShape", "hkpCapsuleShape", "hkpCylinderShape", "hkpBoxShape",
                "hkpConvexVerticesShape", "hkpSphereShape")
GROUND_CELL = 8.0


def ground_file(triangles):
    """decode/collision/MainField/<quarter>/ground.z (zlib, little-endian): every triangle with its Havok material word
    and collision filter, and a grid over X / Z so the menu finds the triangles under a point without a scan.
    Header "GRD1", count, cell size, min x, min z, columns, rows; then count x 9 float32 vertices, count u32 material
    words, count u32 filter words, count u8 kind indices (GROUND_KINDS), (columns * rows + 1) u32 cell starts and the
    u32 triangle indices of every cell."""
    import math
    from array import array
    count = len(triangles)
    xs = [v[0] for t in triangles for v in t[0]] or [0.0]
    zs = [v[2] for t in triangles for v in t[0]] or [0.0]
    min_x, min_z = math.floor(min(xs)), math.floor(min(zs))
    columns = max(1, int((max(xs) - min_x) // GROUND_CELL) + 1)
    rows = max(1, int((max(zs) - min_z) // GROUND_CELL) + 1)
    cells = [[] for _ in range(columns * rows)]
    vertices, materials, filters, kinds = array("f"), array("I"), array("I"), array("B")
    for index, (triangle, user, filter_info, kind) in enumerate(triangles):
        vertices.extend(c for v in triangle for c in v)
        materials.append(user & 0xFFFFFFFF)
        filters.append(filter_info & 0xFFFFFFFF)
        kinds.append(GROUND_KINDS.index(kind) if kind in GROUND_KINDS else 255)
        c0 = int((min(v[0] for v in triangle) - min_x) // GROUND_CELL)
        c1 = int((max(v[0] for v in triangle) - min_x) // GROUND_CELL)
        r0 = int((min(v[2] for v in triangle) - min_z) // GROUND_CELL)
        r1 = int((max(v[2] for v in triangle) - min_z) // GROUND_CELL)
        for row in range(max(0, r0), min(rows - 1, r1) + 1):
            for column in range(max(0, c0), min(columns - 1, c1) + 1):
                cells[row * columns + column].append(index)
    starts, indices = array("I"), array("I")
    for cell in cells:
        starts.append(len(indices))
        indices.extend(cell)
    starts.append(len(indices))
    parts = [vertices, materials, filters, starts, indices]
    if sys.byteorder != "little":
        for part in parts:
            part.byteswap()
    header = struct.pack("<4sIfffII", b"GRD1", count, GROUND_CELL, min_x, min_z, columns, rows)
    return zlib.compress(header + vertices.tobytes() + materials.tobytes() + filters.tobytes() + kinds.tobytes()
                         + starts.tobytes() + indices.tobytes(), 6)


def collision(game, out, stop=None):
    """decode/collision/MainField/<quarter>/<shape kind>.z: zlib little-endian float32 triangles (x, y, z per
    vertex) of every rigid body in Physics/StaticCompound/MainField, one file per Havok shape kind, so the menu can
    hand each to overlay.mesh as one colour without a Python loop, and ground.z for the ground panel. Files made
    from the same source before are skipped.

    Yields the GIL between heavy steps (yaz0 / body parse / zlib): a single dense quarter used to hold the lock for
    hundreds of ms and hitch the menu after the page that requested the build was already closed."""
    from botw import hkpack, hkshape                                  # the Havok packfile reader (pure Python)
    from array import array

    def paused():
        if stop is not None and stop():
            return True
        time.sleep(0)                         # give the menu frame the GIL back between file steps
        return stop is not None and stop()

    files = game.folder("Physics/StaticCompound/MainField", ".shksc")
    folder = os.path.join(out, "collision", "MainField")
    done, failed = 0, []
    for name, path in files.items():
        if paused():
            break
        target = os.path.join(folder, name)
        stamp = os.path.join(target, "source")
        source = game.read_path(path)
        mark = f"{zlib.crc32(source):08x}:{len(source)}"
        if os.path.isfile(os.path.join(target, "ground.z")) and read_text(stamp) == mark:
            continue
        if paused():
            break
        try:
            data = formats.yaz0(source)
            if paused():
                break
            pack = hkpack.Pack(data, 0)
            pack = hkpack.Pack(data, pack.u32(0))
            groups, everything = {}, []
            for index, body in enumerate(hkshape.bodies(pack)):
                for triangle, user, filter_info, kind in hkshape.body(pack, body, {}):
                    groups.setdefault(kind, array("f")).extend(c for v in triangle for c in v)
                    everything.append((triangle, user or 0, filter_info or 0, kind))
                if index % 32 == 31 and paused():
                    raise Stopped()
        except Stopped:
            break
        except Exception as problem:                                     # noqa: BLE001 - keep going
            failed.append(f"{name}: {type(problem).__name__}: {problem}")
            continue
        if paused():
            break
        os.makedirs(target, exist_ok=True)
        for kind, values in groups.items():
            if sys.byteorder != "little":
                values.byteswap()
            replace(os.path.join(target, f"{kind}.z"), zlib.compress(values.tobytes(), 6))
            if paused():
                break
        else:
            replace(os.path.join(target, "ground.z"), ground_file(everything))
            replace(stamp, mark.encode())
            done += 1
            if done % 20 == 0:
                say(f"collision: {done} files")
            continue
        break
    stopped = " (stopped)" if stop is not None and stop() else ""
    say(f"collision: {done} decoded, {len(failed)} failed{stopped}")
    for problem in failed[:20]:
        say("  " + problem)


if __name__ == "__main__":
    main()
