"""Game state of the BotW menu: is Link loaded, is the game loading, which stage (map folder and map unit) is
current, and when that changes, so pages and the world view drop what belongs to the previous stage.

Stage: the folder the scene change request stores (0x02DA7DB4 writes it into *(0x10463F64) + 0x11C, a FixedSafeString
{text, vtable, capacity, buffer}); the map unit is the MainField section under Link (A-1 ... J-8) or, in other
folders, the first FixedSafeString of the same object that names a map (Dungeon000, RemainsFire, FinalTrial, A-1 ...).
MainField and AocField are read by the section under Link. A shrine (Dungeon###) or Divine Beast / Final Trial map
name settles the folder even when the folder string is empty or stale, so MainField objects never show inside them.
The stage object does not always hold the map name (not in shrines or Divine Beasts): then the save-position flags
PlayerSavePosMapType / PlayerSavePosMapName (CDungeon / Dungeon000, MainFieldDungeon / RemainsFire), which follow Link,
name it (stage_map).
"""
import re

from cemu import event, memory
from . import game, world

STAGE_INFO = 0x10463F64
MAP_NAME = re.compile(r"^(Dungeon\d{3}|Remains\w+|FinalTrial|[A-J]-[1-8]|[A-Z]-\d)$")


DUNGEON_MAP = re.compile(r"^(Remains\w+|FinalTrial)$")


def stage_map(folder, map_name, save_type, save_name):
    """(folder, map) from the stage object's strings and the save-position flags. The flags win when they name a
    shrine / dungeon and the stage folder agrees, is empty or still says MainField (the stage string can be stale);
    in a field (MainField, AocField) the section comes from Link's position, so the flags are not needed there."""
    save_type, save_name = save_type or "", save_name or ""
    if save_type and save_name and save_type not in world.FIELDS and folder in ("", "MainField", save_type):
        return save_type, save_name
    if not folder and save_type:
        return save_type, map_name or save_name
    if folder and not map_name and save_type == folder:
        return folder, save_name
    return folder, map_name


def scene_of(folder, map_name):
    """The map folder, settled by the map name when that names a shrine or a Divine Beast / Final Trial."""
    if map_name.startswith("Dungeon") and map_name[7:].isdigit():
        return "CDungeon"
    if DUNGEON_MAP.match(map_name or ""):
        return "MainFieldDungeon"
    if folder in ("", "MainField"):
        return "MainField"
    return folder


def fixed_strings(base, size=0x400):
    """[(offset, text)] of the FixedSafeStrings in an object: {pointer to the buffer at +0xC, vtable, capacity}."""
    if not memory.is_valid_address(base, size):
        return []
    found = []
    import struct
    words = struct.unpack(f">{size // 4}I", memory.read_bytes(base, size))
    for index in range(len(words) - 3):
        pointer, capacity = words[index], words[index + 2]
        if pointer == base + 4 * index + 0xC and 8 <= capacity <= 512 and memory.is_valid_address(pointer, capacity):
            raw = memory.read_bytes(pointer, min(capacity, 64)).split(b"\0", 1)[0]
            if raw and all(32 <= c < 127 for c in raw):
                found.append((4 * index, raw.decode("ascii")))
    return found


class GameState:
    """Updated every frame (cheap); `changed` is True for one frame after the stage or map unit changes."""

    def __init__(self):
        self.player = None
        self.position = None
        self.loading = False
        self.loading_frames = 0
        self.folder = ""
        self.map = ""
        self.strings = []
        self.stage_folder, self.stage_name, self.save_type, self.save_name = "", "", "", ""
        self.changed = False
        self.key = None
        self.frame = 0
        self.listeners = []

    def on_change(self, callback):
        self.listeners.append(callback)

    @property
    def in_game(self):
        return self.player is not None and not self.loading

    @property
    def scene(self):
        """The current map folder: MainField, AocField, CDungeon, MainFieldDungeon, ... ('' read as MainField unless
        the map name says otherwise)."""
        return scene_of(self.folder, self.map)

    @property
    def field(self):
        """True in a sectioned field (MainField, AocField)."""
        return self.scene in world.FIELDS

    @property
    def unit(self):
        """The map unit objects are loaded from: (folder, map) or None."""
        scene = self.scene
        if scene in world.FIELDS:
            if self.position is None:
                return None
            section = world.section_of(self.position[0], self.position[2])
            return (scene, section) if section else None
        return (scene, self.map) if scene and self.map else None

    def update(self):
        self.frame = event.get_frame_count()
        info = game.pointer(game.PLAYER_INFO)
        self.player = info and game.pointer(info + 0x30)
        self.position = game.player_position() if self.player else None
        self.loading = self.player is None
        self.loading_frames = self.loading_frames + 1 if self.loading else 0
        if self.frame % 30 == 0 or self.key is None:
            stage = game.pointer(STAGE_INFO)
            text = game.pointer(stage + 0x11C) if stage else None
            folder = memory.read_bytes(text, 64).split(b"\0", 1)[0].decode("ascii", "replace") if text else ""
            self.strings = fixed_strings(stage) if stage else []                # re-read: the map can change alone
            names = [t for _o, t in self.strings if MAP_NAME.match(t)]
            self.stage_folder, self.stage_name = folder, names[0] if names else ""
            self.save_type = game.flag_text("PlayerSavePosMapType") or ""
            self.save_name = game.flag_text("PlayerSavePosMapName") or ""
            self.folder, self.map = stage_map(self.stage_folder, self.stage_name, self.save_type, self.save_name)
        key = (self.scene, self.map, self.unit if not self.field else None)
        self.changed = self.key is not None and key != self.key and not self.loading
        if self.key is None or self.changed:
            self.key = key
            if self.changed:
                for callback in self.listeners:
                    callback(self)
        return self

    def rows(self):
        unit = self.unit
        return [("Link", "loaded" if self.player else "not loaded"),
                ("Loading", f"yes ({self.loading_frames} frames)" if self.loading else "no"),
                ("Scene", f"{self.scene} / {self.map or '-'}"),
                ("Map unit", "/".join(unit) if unit else "-"),
                ("Stage folder", self.stage_folder or "?"), ("Stage map", self.stage_name or "-"),
                ("Save pos map", f"{self.save_type or '?'} / {self.save_name or '?'}")]
