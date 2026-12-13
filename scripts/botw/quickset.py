"""Quick Set tab of the Flags (RAM) page: whole groups of game data flags switched on or off at once, and filters
that narrow the flag lists to one quest or one map type.

Groups (by flag name, decode/flags.json):
  Warp points      Open_Dungeon### (a shrine's travel point), MapTower_## (an activated tower), Open_HatenoLabo,
                   Open_AncientLabo (the two Ancient Tech Labs), Open_StartPoint (the Shrine of Resurrection)
  Raise Towers     MapTower_07_Demo (creates the Sheikah Towers); from decode/appearances.json
  Raise All Shrines  the flags that create the hidden shrines; from decode/appearances.json
  Locations        Location_* (s32: 1 discovered, 0 not)
  Map sections     MapTower_## (an activated tower reveals its region of the map)
  IsGet flags      IsGet_* (the item has been picked up once: no first-time get demo)
  Shrines cleared  Clear_Dungeon###
  Divine Beasts    Clear_RemainsWind / Water / Fire / Electric
  Final Trial      Clear_FinalTrial
  Game cleared     GameClear
  Shrine treasure  CompleteTreasure_Dungeon###
  Koroks found     MainField_Npc_HiddenKorokGround / Fly_<hash> (900; the seed count is not changed)
  Memories         IsPlayed_Demo126_0 - 138_0, 150_0 - 153_0, 109_1 (18); DLC IsPlayed_Demo660_0 - 664_0
  Compendium       IsRegisteredPictureBook_* (no photos)
  Quests           every quest's first step / every step flag, from decode/quests.json (the quest pack); without
                   it every <Quest>_Activated / <Quest>_Finish (test quests left out)
  30 Hearts        MaxHartValue / CurrentHart 120 (X: 12)
  3 Stamina Wheels StaminaMax / StaminaCurrentMax 3000 (X: 1000)

Every flag goes through the game's own setter (game.set_flag), so the change is recorded and saved. Those are queued
guest calls (at most 32 may wait per script, two per flag), so a group is set over several frames: SetJob.step()
does BATCH flags a frame, retrying a flag whose call could not be queued yet.

Filters: a quest's flags are those named <Quest>_... (quests: every flag ending in _Activated names one); a map
type's flags are those named <MapType>_... (MainField_Enemy_..., CDungeon_..., ...). A map type's bool flags (its
map objects' own flags; the few s32 counters are left alone) can be set in bulk too (map_group): MainField's
~32,800 take about 70 seconds; a left stick click stops a running set.
"""
import re

from . import game

GROUPS = (
    ("warp", "Warp points", "bool",
     re.compile(r"^(Open_Dungeon\d{3}|MapTower_\d\d|Open_HatenoLabo|Open_AncientLabo|Open_StartPoint)$"), 1, 0,
     "Open_Dungeon### (shrines), MapTower_## (towers), Open_HatenoLabo / Open_AncientLabo (the Hateno and Akkala "
     "Ancient Tech Labs) and Open_StartPoint (the Shrine of Resurrection)"),
    ("locations", "Locations", "s32", re.compile(r"^Location_"), 1, 0,
     "Every Location_* flag (discovered places, shown on the map): 1 / 0"),
    ("map", "Map sections", "bool", re.compile(r"^MapTower_\d\d$"), 1, 0,
     "The towers' MapTower_## flags: an activated tower reveals its region of the map"),
    ("isget", "IsGet flags", "bool", re.compile(r"^IsGet_"), 1, 0,
     "Every IsGet_* flag: the item has been picked up before (no first-time get demo)"),
    ("shrines", "Shrines cleared", "bool", re.compile(r"^Clear_Dungeon\d{3}$"), 1, 0,
     "Every shrine's Clear_Dungeon### flag"),
    ("beasts", "Divine Beasts cleared", "bool", re.compile(r"^Clear_Remains(Wind|Water|Fire|Electric)$"), 1, 0,
     "Clear_RemainsWind / Water / Fire / Electric"),
    ("finaltrial", "Final Trial cleared", "bool", re.compile(r"^Clear_FinalTrial$"), 1, 0,
     "Clear_FinalTrial (The Champions' Ballad's final Divine Beast)"),
    ("gameclear", "Game cleared", "bool", re.compile(r"^GameClear$"), 1, 0,
     "GameClear: Calamity Ganon defeated (the save's star, the post-game title screen)"),
    ("memories", "Memories unlocked", "bool",
     re.compile(r"^IsPlayed_Demo(1(2[6-9]|3[0-8]|5[0-3])_0|109_1)$"), 1, 0,
     "The 18 recovered memories: IsPlayed_Demo126_0 - 138_0 (Subdued Ceremony ... Zelda's Awakening), 150_0 - 153_0 "
     "(Daruk's Mettle, Revali's Flap, Mipha's Touch, Urbosa's Hand) and 109_1 (the Master Sword flashback)"),
    ("dlcmemories", "Champions' memories (DLC)", "bool", re.compile(r"^IsPlayed_Demo66[0-4]_0$"), 1, 0,
     "IsPlayed_Demo660_0 - Demo664_0: The Champions' Ballad memories (Revali, Daruk, Mipha, Urbosa, Hyrule Castle)"),
    ("compendium", "Hyrule Compendium", "bool", re.compile(r"^IsRegisteredPictureBook_"), 1, 0,
     "Every IsRegisteredPictureBook_* flag (394 entries). No photos are added: PictureBookSize_* stays as it is"),
    ("treasure", "Shrine treasure taken", "bool", re.compile(r"^CompleteTreasure_Dungeon\d{3}$"), 1, 0,
     "Every shrine's CompleteTreasure_Dungeon### flag (its chests opened)"),
    ("koroks", "Koroks found", "bool", re.compile(r"^MainField_Npc_HiddenKorok(Ground|Fly)_\d+$"), 1, 0,
     "The 900 Korok flags (MainField_Npc_HiddenKorokGround / Fly_<hash>): found Koroks show on the map. The "
     "seed count (KorokNutsNum) is not changed"),
)
_APPEAR = {}


def appearance_groups(decode=None):
    """The "Raise Towers" and "Raise All Shrines" rows, from decode/appearances.json (decode.py): the SaveFlag of
    every link tag that creates a tower / a shrine entrance. () when the file is missing."""
    import json
    import os
    from . import assets
    folder = decode or assets.DECODE
    if folder not in _APPEAR:
        try:
            with open(os.path.join(folder, "appearances.json"), encoding="utf-8") as stream:
                found = json.load(stream)
        except (OSError, ValueError):
            return ()
        towers, shrines = found.get("towers", []), found.get("shrines", [])
        _APPEAR[folder] = (
            ("towers", "Raise Towers", "bool", NameSet(towers), 1, 0,
             "MapTower_07_Demo: the one flag that creates the Sheikah Towers (raised, not activated: Warp points "
             "does that)"),
            ("raiseshrines", "Raise All Shrines", "bool", NameSet(shrines), 1, 0,
             f"The {len(shrines)} flags that create the hidden shrines (FourJewel_Dungeon, "
             f"BalladOfHeroRito_AppearDungeon02 ...). Some are quest steps too: X can set those quests back"))
    return _APPEAR[folder]


class NameSet:
    """A group's names as a set (has .match like the patterns)."""

    def __init__(self, names):
        self.names = frozenset(names)

    def match(self, name):
        return name in self.names


_QUESTS = {}                               # decode folder -> (quest pack, its groups)


def clear_caches(decode=None):
    """Drop cached appearances / quests (after the game data folder is rebuilt)."""
    if decode is None:
        _APPEAR.clear()
        _QUESTS.clear()
        return
    _APPEAR.pop(decode, None)
    _QUESTS.pop(decode, None)


def quest_pack(decode=None):
    """decode/quests.json (decode.py): [{name, type, steps: [flag set by each step]}], [] when missing."""
    import json
    import os
    from . import assets
    folder = decode or assets.DECODE
    if folder not in _QUESTS:
        try:
            with open(os.path.join(folder, "quests.json"), encoding="utf-8") as stream:
                _QUESTS[folder] = [json.load(stream), None]
        except (OSError, ValueError):
            return []
    return _QUESTS[folder][0]


def quest_groups(decode=None):
    """The rows under the Quest filter. From the quest pack: every quest's first step flag (activated) / every
    step's flag in order (finished: the last one is what the Adventure Log counts, and it is not always
    <Quest>_Finish: GanonQuest_Finished, Wind_Relic_Finished, ShieldofKolog_mini_Goal ...). Without quests.json,
    the flags named <Quest>_Activated / _Finish."""
    pack = quest_pack(decode)
    if not pack:
        return FALLBACK_QUEST_GROUPS
    from . import assets
    cached = _QUESTS[decode or assets.DECODE]
    if cached[1] is not None:
        return cached[1]
    # The minigames are quests the Adventure Log never lists ("hidden": NotPostNote). They have no finished state to
    # keep (their last flag is mostly unsaved) and their steps switch talking and examining off (AttentionOff):
    # with MiniGame_ParasailArchery_Activated / _Playing on and its unsaved _Finish gone after a reload, the game
    # thinks that game is being played, and no one can be talked to, no shrine lift or terminal used.
    games = [quest for quest in pack if quest.get("steps") and quest_hidden(quest)]
    quests = [quest for quest in pack if quest.get("steps") and not quest_hidden(quest)]
    # TutorialDungeon is hidden too, but a real one-time quest with a saved _Finish: never cleared
    stuck = NameSet(flag for quest in games if quest["name"] != "TutorialDungeon" for flag in quest["steps"] if flag)
    owner = {flag: quest["name"] for quest in quests for flag in quest["steps"]}
    # A quest stays hidden until its QuestDependencyFlag is on, so those go first and each quest after the quest
    # that sets its dependency. HasAoCVer2 / 3 are the game's own (unsaved) DLC flags: left alone.
    needs = [quest.get("requires", "") for quest in quests]
    # ... and the flags a step waits for (StepDependencyFlags: NPC_Goron023_Go, RevivalGreatFairy3 ...)
    triggers = [pair[0] for quest in quests for pair in quest.get("triggers", []) if pair and pair[0]]
    outside = [flag for flag in dict.fromkeys(needs + triggers)
               if flag and flag not in owner and not flag.startswith("HasAoC")]
    # Depth: 0 for a quest that waits for nothing a quest sets, else 1 + its dependency's quest's depth. Quests go
    # depth by depth, so each comes after the quest that sets its dependency (Kakariko_Ch_Cooking3 after
    # Kakariko_Ch_Cooking2_Finish ...).
    by_name = {quest["name"]: quest for quest in quests}
    depth = {}

    def depth_of(quest, seen=()):
        name = quest["name"]
        if name not in depth:
            parent = owner.get(quest.get("requires", ""))
            depth[name] = 0 if parent is None or parent in seen else 1 + depth_of(by_name[parent], seen + (name,))
        return depth[name]

    ordered = sorted(quests, key=depth_of)                          # stable: pack order within a depth
    # <Quest>_Ready: the Adventure Log lists only quests whose _Ready flag is on (By Firefly's Light, Legendary
    # Rabbit Trial and Wild Horses were the 3 left out with every step flag on). Set just before the quest's steps.
    first = outside + [flag for quest in ordered for flag in (quest["name"] + "_Ready", quest["steps"][0])]
    every = outside + [flag for quest in ordered for flag in [quest["name"] + "_Ready"] + quest["steps"] if flag]
    order = {}
    for flag in every:
        order.setdefault(flag, len(order))
    cached[1] = (("quests_activated", "  all quests activated", "bool", NameSet(first), 1, 0,
                  f"Every quest's first step flag ({len(quests)} quests in the quest pack, decode/quests.json), "
                  f"after the {len(outside)} flags quests wait for (Clear_RemainsWind, IsGet_Obj_Camera ...)",
                  {flag: i for i, flag in enumerate(dict.fromkeys(first))}),
                 ("quests_finished", "  all quests finished", "bool", NameSet(every), 1, 0,
                  f"Every step flag of every quest ({len(order)}), quest by quest in step order (a quest moves on "
                  f"only when its current step's flag changes), after the flags quests wait for; the last step's "
                  f"is what the Adventure Log counts as cleared (not always <Quest>_Finish)", order),
                 ("minigames_end", "  end all minigames", "bool", stuck, 0, None,
                  "Turns every minigame's quest flags off. For when nobody can be talked to and no shrine terminal "
                  "works: the game thinks a minigame is being played (the quest rows used to cause it). "
                  "Then save and load that save", {}))
    return cached[1]


def quest_hidden(quest):
    """True for a quest the Adventure Log never lists (a minigame); by name in a quests.json without "hidden"."""
    return quest.get("hidden", quest["name"].startswith("MiniGame"))


# Without decode/quests.json: every quest's _Activated / _Finish flag (the developers' test quests and the minigames,
# see quest_groups, left out)
_LEFT_OUT = (r"^(?!.*[Tt][Ee][Ss][Tt])(?!MiniGame|TutorialDungeon_|(Gerudo_CarryIce|GoronCamp|ShieldofKolog|"
             r"SunazarashiRace)_mini_)")
FALLBACK_QUEST_GROUPS = (
    ("quests_activated", "  all quests activated", "bool", re.compile(_LEFT_OUT + r".+_Activated$"), 1, 0,
     "Every <Quest>_Activated flag (about 195; the developers' test quests, names with 'test', are left out)"),
    ("quests_finished", "  all quests finished", "bool", re.compile(_LEFT_OUT + r".+_Finish$"), 1, 0,
     "Every <Quest>_Finish flag (about 180; the developers' test quests, names with 'test', are left out)"),
)

# Rows that write fixed values: (key, label, [(flag, kind, value on A, value on X)], note)
VALUES = (
    ("hearts", "30 Hearts", [("MaxHartValue", "s32", 120, 12), ("CurrentHart", "s32", 120, 12)],
     "MaxHartValue / CurrentHart in quarter hearts: A 120 (30 hearts, full), X 12 (the starting 3)"),
    ("stamina", "3 Stamina Wheels", [("StaminaMax", "f32", 3000.0, 1000.0), ("StaminaCurrentMax", "f32", 3000.0, 1000.0)],
     "StaminaMax / StaminaCurrentMax, 1000 a wheel: A 3000 (3 wheels), X 1000 (the starting one)"),
)
MAP_TYPES = ("MainField", "AocField", "CDungeon", "MainFieldDungeon")
BATCH = 16                 # flags a frame: two guest calls each, the 32 that may wait (a full queue is retried)


def map_group(map_type):
    """A quick-set group of a map type's bool flags (<MapType>_...)."""
    return (f"map:{map_type}", f"{map_type} map flags", "bool", re.compile(f"^{re.escape(map_type)}_"), 1, 0,
            f"Every bool flag named {map_type}_... (its map objects' own flags; s32 counters are left alone)")


def quests(flags):
    """Quest names: every flag ending in _Activated names one (sorted, case-insensitive)."""
    names = {info[0][:-len("_Activated")] for info in flags.values()
             if info and isinstance(info[0], str) and info[0].endswith("_Activated")}
    return sorted((name for name in names if name), key=str.lower)


def quest_filter(quest):
    """(label, test) of a quest's flags: <Quest> and <Quest>_..."""
    prefix = quest + "_"
    return f"quest {quest}", lambda name: name == quest or name.startswith(prefix)


def map_filter(map_type):
    """(label, test) of a map type's flags: <MapType>_..."""
    prefix = map_type + "_"
    return f"map {map_type}", lambda name: name.startswith(prefix)


class SetJob:
    """One group set to a value, BATCH flags a frame through the game's setter.

    The game's setter records nothing when a flag already holds the value, and some screens (the Hyrule Compendium)
    only take a flag in when they see it change: a flag already at the value (read(row) == value) is set to `other`
    first, then to the value, so the game sees the change either way."""

    def __init__(self, label, kind, rows, value, other=None, read=None):
        self.label, self.kind, self.value, self.other, self.read = label, kind, value, other, read
        self.todo = list(rows)                 # FlagRow (hash) still to set
        self.bounced = 0                       # flags already at the value: set to `other` and back
        self.total, self.done, self.failed = len(self.todo), 0, 0
        self.error = ""

    @property
    def finished(self):
        return not self.todo

    def step(self, batch=BATCH):
        """Set up to `batch` flags; a flag whose guest call cannot be queued yet stays for the next frame."""
        budget = batch
        while self.todo and budget > 0:
            row = self.todo[0]
            again = self.other is not None and self.read is not None and self.read(row) == self.value
            budget -= 2 if again else 1
            try:
                if again:
                    game.set_flag(self.kind, self.other, digest=row.hash)
                    self.bounced += 1
                game.set_flag(self.kind, self.value, digest=row.hash)
            except RuntimeError as error:
                if "guest calls can wait" in str(error):
                    return                     # the queue is full: go on next frame
                self.failed += 1
                self.error = str(error)
            else:
                self.done += 1
            self.todo.pop(0)

    def stop(self):
        self.todo, self.stopped = [], True

    def text(self):
        state = "stopped" if getattr(self, "stopped", False) else "done" if self.finished else "setting"
        failed = f", {self.failed} not set ({self.error})" if self.failed else ""
        again = f" ({self.bounced} already set: off and on again)" if self.bounced else ""
        return f"{self.label} = {self.value}: {state} {self.done} / {self.total}{again}{failed}"
