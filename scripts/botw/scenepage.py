"""Scene page of the BotW menu: pick any stage and start the game's own scene change, as the EventSystemActor action
Demo_ChangeScene does it (botw.calls.SceneChange), with every parameter editable: WarpDestMapName, WarpDestPosName,
FadeType, StartType, EvflName and EntryPointName.

Tabs: Field (every StartPos of MainField), Shrines (CDungeon), Dungeons (Divine Beasts, Final Trial and other
MainFieldDungeon maps), DLC / other maps, and the Demo_ChangeScene calls found in the decoded event flows (presets with
real parameter sets).

Controls: L / R tab, Up / Down stage, ZL / ZR page, A take the stage into the form, Plus edit the form (A on a text
types it, Left / Right change numbers, A on "Change scene" starts it), X copy, B back.
"""
import glob
import json
import os

from cemu import overlay
from . import form as forms, theme
from .pages import BOTTOM, LEFT, RIGHT, SPLIT, TOP, Grid
from .theme import BLUE, DIM, GOLD, RULE_FAINT, TEXT

VISIBLE = 17
FADE_TYPES = {-1: "none", 0: "0 (black)", 1: "1 (white / standard)", 2: "2"}


def presets(decode):
    """[(label, params)] from the Demo_ChangeScene actions in decode/eventflows."""
    found, seen = [], set()
    for path in sorted(glob.glob(os.path.join(decode, "eventflows", "*.json"))):
        try:
            with open(path, encoding="utf-8") as stream:
                text = stream.read()
            if "Demo_ChangeScene" not in text:
                continue
            events = json.loads(text).get("events", [])
        except (OSError, ValueError, AttributeError):
            continue
        for event in events:
            if isinstance(event, list) and len(event) > 3 and str(event[2]).endswith("Demo_ChangeScene"):
                params = event[3] if isinstance(event[3], dict) else {}
                key = tuple(str(params.get(k, "")) for k in ("WarpDestMapName", "WarpDestPosName", "EvflName",
                                                               "EntryPointName", "FadeType", "StartType"))
                if key not in seen:
                    seen.add(key)
                    flow = os.path.basename(path)[:-5]
                    found.append((f"{flow}: {key[0]} {key[1]}", params))
    return found


class ScenePage(Grid):
    title, tabs = "Scene", ("Field", "Shrines", "Dungeons", "DLC / other", "From event flows")

    def __init__(self, style, assets, decode, static, maps, scene, folders=None):
        super().__init__(style, assets)
        self.decode, self.scene, self.form, self.groups = decode, scene, None, None
        self.static, self.maps = static, maps
        self.folders = folders if folders is not None else {}   # decode/static_folders.json: other maps' StartPos
        self.params = dict(WarpDestMapName="MainField/F-5", WarpDestPosName="", FadeType=1, StartType=-1,
                           EvflName="", EntryPointName="")
        self.cursor = [0] * len(self.tabs)

    def entries(self):
        if self.groups is None:
            field = sorted(((f"{row.get('PosName')}  ({row.get('Map')})",
                             dict(WarpDestMapName=f"MainField/{row.get('Map')}", WarpDestPosName=row.get("PosName", "")))
                            for row in self.static.get("StartPos", []) if row.get("Map") and row.get("PosName")),
                           key=lambda entry: entry[0].lower())
            shrines, dungeons, other = [], [], []
            lists = {"CDungeon": shrines, "MainFieldDungeon": dungeons}
            named = set()
            for kind in ("CDungeon", "MainFieldDungeon", "AocField"):     # every StartPos of the other map folders
                rows = (self.folders.get(kind) or {}).get("StartPos", []) if hasattr(self.folders, "get") else []
                for row in sorted(rows, key=lambda r: (str(r.get("Map")), str(r.get("PosName")))):
                    if row.get("Map") and row.get("PosName"):
                        named.add((kind, row["Map"]))
                        lists.get(kind, other).append((f"{row['Map']}  {row['PosName']}" + ("" if kind != "AocField"
                                                       else "  (AocField)"),
                                                       dict(WarpDestMapName=f"{kind}/{row['Map']}",
                                                            WarpDestPosName=row["PosName"])))
            for kind, name, _folder in self.maps:
                if kind == "MainField" or (kind, name) in named:
                    continue
                entry = (f"{kind}/{name}", dict(WarpDestMapName=f"{kind}/{name}", WarpDestPosName="Entrance_1"))
                (shrines if kind == "CDungeon" else dungeons if kind == "MainFieldDungeon" else other).append(entry)
            other += [(f"AocField  {row.get('UniqueName', '')}", dict(WarpDestMapName="AocField/A-1",
                                                                     WarpDestPosName="Entrance_1"))
                      for row in self.static.get("DLCRestartPos", [])[:1]]
            self.groups = [field, shrines, dungeons, other, None]
        if self.groups[self.tab] is None:
            self.groups[self.tab] = presets(self.decode)          # only when that tab is first shown
        return self.groups[self.tab]

    def fields(self):
        p = self.params

        def text(name, note=""):
            return forms.TextField(name, lambda: p[name], lambda value: p.__setitem__(name, value.strip()), 63, note)
        return [text("WarpDestMapName", "Folder/map, e.g. MainField/F-5, CDungeon/Dungeon000, "
                                        "MainFieldDungeon/RemainsFire, AocField/A-1"),
                text("WarpDestPosName", "A StartPos name of that map (Entrance_1 in shrines and dungeons)"),
                forms.Number("FadeType", lambda: p["FadeType"], lambda v: p.__setitem__("FadeType", int(v)), -1, 2, 1, 1,
                             fmt=lambda v: FADE_TYPES.get(v, str(v)), note="-1: no fade before the change"),
                forms.Number("StartType", lambda: p["StartType"], lambda v: p.__setitem__("StartType", int(v)), -1, 3,
                             1, 1, note="-1 in almost every event flow"),
                text("EvflName", "Event flow to play after loading (empty: none)"),
                text("EntryPointName", "Its entry point; without an EvflName, the loading screen (Field, WarpMarker, "
                                       "Remains, CDungeon_Tower)"),
                forms.Button("Change scene", self.start, note="Runs the game's own scene change; save first")]

    def start(self):
        p = self.params
        return self.scene.start(p["WarpDestMapName"], p["WarpDestPosName"], p["StartType"], p["FadeType"],
                                p["EvflName"], p["EntryPointName"])

    def take(self, entry):
        _label, params = entry
        for key in self.params:
            if key in params:
                value = params[key]
                self.params[key] = int(value) if key in ("FadeType", "StartType") else str(value)
        if "EvflName" not in params:
            self.params.update(EvflName="", EntryPointName="")

    def handle(self, menu):
        pad = menu.pad
        if self.form is None:
            self.form = forms.Form(menu, self.style, self.assets)
        self.form.set_fields(self.fields())
        if self.form.handle(pad):
            return
        kind, name = menu.shoulder.update(pad)
        if pad.hit("B"):
            menu.leave()
            return
        if kind == "tap":
            self.turn(1 if name == "R" else -1)
            return
        rows = self.entries()
        place = self.cursor[self.tab]
        if rows:
            if pad.hit("Down", True):
                place = (place + 1) % len(rows)
            if pad.hit("Up", True):
                place = (place - 1) % len(rows)
            if pad.hit("ZR", True):
                place = min(len(rows) - 1, place + VISIBLE)
            if pad.hit("ZL", True):
                place = max(0, place - VISIBLE)
        self.cursor[self.tab] = place = max(0, min(place, len(rows) - 1))
        if pad.hit("Plus"):
            self.form.active, self.form.index = True, 0
        elif rows and pad.hit("A"):
            self.take(rows[place])
            self.form.active, self.form.index = True, len(self.fields()) - 1
            menu.toast(f"{self.params['WarpDestMapName']} / {self.params['WarpDestPosName']}: A again to go", theme.OK)
        elif rows and pad.hit("X"):
            menu.copy(f"{self.params['WarpDestMapName']} {self.params['WarpDestPosName']}")

    def draw(self, menu):
        rows = self.entries()
        place = max(0, min(self.cursor[self.tab], len(rows) - 1))
        if self.form is not None and self.form.active:
            prompts = [("Pad", "Field / change"), ("A", "Type / change scene"), ("B", "Back to the list")]
        else:
            prompts = [("A", "Use"), ("Plus", "Edit parameters"), ("X", "Copy"), (("L", "R"), "Tab"),
                       (("ZL", "ZR"), "Page"), ("B", "Back")]
        self.frame(menu, f"{place + 1} / {len(rows)}" if rows else "0", prompts, self.scene.state
                   if self.scene.state != "idle" else "")
        style, left, right = self.style, LEFT + 20, SPLIT - 28
        first = max(0, min(place - VISIBLE // 2, len(rows) - VISIBLE))
        for index, (label, _params) in enumerate(rows[first:first + VISIBLE]):
            y = TOP + 14 + index * 29
            if first + index == place:
                theme.fill(left - 8, y - 3, right + 8, y + 25, 4, theme.fade(GOLD, 0.14 + 0.06 * menu.pulse))
                theme.outline(left - 8, y - 3, right + 8, y + 25, 4, GOLD, 1.2)
            style.text((left, y), GOLD if first + index == place else TEXT, style.fit(label, right - left, 17), 17)
            overlay.line((left, y + 26), (right, y + 26), RULE_FAINT, 1.0)
        if not rows:
            self.draw_note(["Nothing here yet: the game data is read from the running game (see the script output)"])
        if len(rows) > VISIBLE:
            menu.scroll_bar(SPLIT - 15, TOP + 14, BOTTOM - 14, first, VISIBLE, len(rows))
        if self.form is None:
            self.form = forms.Form(menu, self.style, self.assets)
        self.form.set_fields(self.fields())
        style.text((SPLIT + 24, TOP + 16), TEXT, "Demo_ChangeScene", 22)
        theme.rule(SPLIT + 22, RIGHT - 18, TOP + 48)
        self.form.draw(SPLIT + 24, TOP + 62, RIGHT - 20, BOTTOM - 120)
        last = self.scene.log or "none yet"
        style.text((SPLIT + 24, BOTTOM - 70), DIM, style.fit(f"Last: {last}", RIGHT - SPLIT - 48, 15), 15)
        style.text((SPLIT + 24, BOTTOM - 48), BLUE if self.scene.state != "idle" else DIM,
                   f"State: {self.scene.state}", 15)
        self.form.draw_overlay(menu.pulse)
        self.finish(menu)
