"""Item editor, actor spawner and keyboard window of the BotW menu.

Item editor (Plus on the inventory grid, or the "Item editor" folder): value, item changer (any weapon, bow,
shield or armour in ActorInfo from any tab - the category tab follows the new actor), name typed with the D-pad or
the keyboard window, weapon modifier bits and value, and the item's place: earlier / later, or a whole tab (20
items) at a time. After each change the game's own updateAfterAddingItem runs (botw.calls.update_pouch): it
re-sorts, rebuilds the tabs and saves the inventory to game data, as when an item is picked up. An equipped item
keeps its old model until it is equipped again.

Spawner (Compendium A, or the "Spawn actor" folder): asks the game's ActorCreator for an actor in front of Link,
optionally holding a given weapon, bow or shield (the EquipItem1-4 map-unit parameters, as enemy placements in
the map carry them). The keyboard window (cemu.gui) takes an actor name for the spawner or a new name for the item
being edited.
"""
import os

from cemu import gui
from ww import menu as base
from ww.menu import Action, Folder, Text, Toggle, Value
from . import assets, calls, game

TAB = 20                                  # items per inventory tab
EDITOR, SPAWNER = "Item editor", "Spawn actor"
EQUIP_SLOTS = (("EquipItem1", "Weapon 1"), ("EquipItem2", "Weapon 2"), ("EquipItem3", "Weapon 3"),
               ("EquipItem4", "Weapon 4"))   # AIDef_Game MapUnitInstParams: what a spawned enemy holds


class Session:
    """What the editor and spawner work on, shared by the pages, the list rows and the keyboard window."""

    def __init__(self, menu, pouch, actors):
        self.menu, self.pouch, self.actors = menu, pouch, actors
        self.target = None                       # (slot, name) of the item being edited
        self.spawner = calls.Spawner(actors)
        self.spawn_name, self.count, self.distance = "Item_Fruit_A", 1, 4.0
        self.spawn_scale = None                  # None: the actor's own scale
        self.equip = {key: "Default" for key, _label in EQUIP_SLOTS}   # map-unit params sent with every spawn
        self.arrow = "Default"
        self.allow_unknown = False
        self.any_category = False                # the item editor may switch items across tabs
        self.queue = []                          # names still to spawn (count > 1)
        self.update_call = None
        self.window = self.entry = self.spawn_button = self.rename_button = None
        weapons = sorted(name for name, info in actors.items()
                         if info.get("profile") in game.PROFILE_TYPE and not name.endswith(("_Far", "_Demo")))
        self.equipment = {index: name for index, name in enumerate(weapons)}
        self.key_items = assets.LazyJSON(os.path.join(assets.DECODE, "key_items.json"))   # {actor: sortKey}

    CHANGE_TABS = (("Weapons", (game.SWORD,)), ("Bows", (game.BOW,)), ("Shields", (game.SHIELD,)),
                   ("Arrows", (game.ARROW,)), ("Armor", game.ARMOR), ("Materials", (game.MATERIAL,)),
                   ("Food", (game.FOOD,)), ("Key items", (game.KEY_ITEM,)))

    def change_lists(self):
        """[(tab label, [actor names])] of everything an item can become, by the tab it lands in, each sorted as the
        game sorts its tabs (sortKey). Built once."""
        if getattr(self, "_change_lists", None) is None:
            keys = set(self.key_items)
            by_kind = {}
            for name, info in self.actors.items():
                if name.endswith(("_Far", "_Demo")):
                    continue
                kind = game.item_kind(info, name, keys)
                if kind is not None:
                    by_kind.setdefault(kind, []).append(name)
            for name in keys:                                  # key items missing from ActorInfo
                if name not in self.actors and not name.endswith(("_Far", "_Demo")):
                    by_kind.setdefault(game.KEY_ITEM, []).append(name)
            order = lambda n: ((self.key_items.get(n) or self.actors.get(n, {}).get("sortKey") or 0), n)  # noqa
            self._change_lists = [(label, sorted({n for kind in kinds for n in by_kind.get(kind, ())}, key=order))
                                  for label, kinds in self.CHANGE_TABS]
        return self._change_lists

    def change_names(self, kind):
        """The names of the tab an item of this pouch type is in (Left / Right on Change to)."""
        return next((names for label, names in self.change_lists()
                     if kind in dict(self.CHANGE_TABS)[label]), [])

    def change(self, new_name):
        """Change to anything from the Change to tabs: another category is allowed (the type follows the actor)."""
        keep, self.any_category = self.any_category, True
        try:
            return self.rename(new_name)
        finally:
            self.any_category = keep

    def key_names(self):
        """All key item actors (the game's Important tag and bridles), sorted like the game sorts its tabs."""
        return sorted((name for name in self.key_items if not name.endswith(("_Far", "_Demo"))),
                      key=lambda name: (self.key_items[name] or 0, name))

    def weapon_names(self, kind=None, name=None):
        """Equipment actors (weapons, bows, shields, armour) by pouch type, sorted like the game's tabs.
        kind: a pouch type to filter by; name: an actor that supports it decides what kinds are offered."""
        kinds = (kind,) if kind is not None else game.WEAPONS + game.ARMOR
        return sorted((n for n, info in self.actors.items()
                       if game.PROFILE_TYPE.get(info.get("profile"), (None,))[0] in kinds
                       and not n.endswith(("_Far", "_Demo"))),
                      key=lambda n: (self.actors[n].get("sortKey", 0), n))

    def supports_equipment(self, name):
        """Whether the actor can be spawned holding something: the AI definitions list EquipItem1-4 as map-unit
        params for enemies (Enemy_*, and the profiles that use the enemy AI), so offer equipment for those."""
        info = self.actors.get(name, {})
        profile = info.get("profile", "")
        return name.startswith("Enemy_") or profile in ("Enemy", "EnemySwarm", "GelEnemy", "GiantEnemy", "LastBoss",
                                                         "Sandworm", "SiteBoss", "Guardian", "Dragon", "NPC")

    def spawn_params(self, name):
        """The (key, value) pairs sent for a spawn of `name`: equipment for actors that can hold it."""
        if not self.supports_equipment(name):
            return []
        params = [(key, self.equip[key]) for key, _label in EQUIP_SLOTS
                  if self.equip.get(key, "Default") != "Default"]
        if self.arrow != "Default":
            params.append(("ArrowName", self.arrow))
        return params

    # ------------------------------------------------------------- item editing
    def item(self):
        if self.target is None:
            return None
        return self.pouch.find(*self.target, max_age=6)

    def edit(self, item):
        self.target = (item.slot, item.name)

    def changed(self, text, new_name=None):
        """After a write: follow the record and let the game rebuild and save the inventory."""
        if new_name is not None and self.target is not None:
            self.target = (self.target[0], new_name)
        self.menu.toast(text, base.C_OK)
        try:
            self.update_call = calls.update_pouch()
        except RuntimeError as error:
            self.menu.toast(str(error), base.C_ERR, 240)

    def run(self, action):
        item = self.item()
        if item is None:
            raise RuntimeError("pick an item first (Plus on the inventory grid)")
        return action(item)

    def rename(self, new_name):
        def act(item):
            kind = self.pouch.rename(item.slot, item.name, new_name, self.allow_unknown, self.key_items,
                                     self.any_category)
            note = "" if not item.equipped else "; equip it again to see it"
            self.changed(f"{item.name} -> {new_name} ({game.TYPES[kind]}){note}", new_name)
        self.run(act)

    def set_bit(self, bit, on):
        self.run(lambda item: (self.pouch.set_modifier(item.slot, item.name, bits=item.modifier | bit if on
                                                       else item.modifier & ~bit),
                               self.changed("Modifier changed")))

    def set_modifier_value(self, value):
        self.run(lambda item: (self.pouch.set_modifier(item.slot, item.name, value=value),
                               self.changed("Modifier value changed")))

    def move(self, steps):
        def act(item):
            moved = self.pouch.move(item.slot, item.name, steps)
            if moved:
                self.changed(f"Moved {moved:+d} places")
            return f"Moved {moved:+d}" if moved else "Already there"
        return self.run(act)

    def move_to_tab(self, tab):
        """To any tab (0-based, Pouch.tab_choices): a page of its own category (kept); another category's tab or
        a category without a tab (until the game sorts the inventory again; a tab the game has not discovered
        stays hidden)."""
        def act(item):
            moved, keeps, label = self.pouch.move_to_choice(item.slot, item.name, tab)
            if not moved:
                return "Already in that tab"
            if keeps:
                self.changed(f"Moved to tab {tab + 1} ({label})")
                return f"Tab {tab + 1}"
            try:
                self.update_call = calls.rebuild_tabs()
            except RuntimeError as error:
                self.menu.toast(str(error), base.C_ERR, 240)
            return f"In tab {tab + 1} ({label}) until the game sorts the inventory again"
        return self.run(act)

    def place_text(self):
        item = self.item()
        if item is None:
            return "n/a"
        group = [entry for entry in self.pouch.items
                 if game.KIND_GROUP.get(entry.type) == game.KIND_GROUP.get(item.type)]
        index = next((i for i, entry in enumerate(group) if entry.slot == item.slot), 0)
        return f"tab {index // TAB + 1} / {(len(group) - 1) // TAB + 1}, place {index % TAB + 1}  ({index + 1} of {len(group)})"

    def editor_rows(self):
        item = self.item()
        if item is None:
            return [Text("No item", "Plus on the inventory grid picks one")]
        from .pages import ItemField               # avoid an import cycle
        life = self.actors.get(item.name, {}).get("generalLife")
        rows = [Text("Item", f"{item.name}  ({game.TYPES[item.type]})"),
                Text("Read only", self.pouch.refusal(item)) if self.pouch.refusal(item) else Text("Slot", item.slot),
                ItemField(self.pouch, item, life),
                Text("Place", self.place_text),
                Action("Move earlier", lambda: self.move(-1)), Action("Move later", lambda: self.move(1)),
                Action("Previous tab", lambda: self.move(-TAB)), Action("Next tab", lambda: self.move(TAB))]
        if self.equipment:                         # any record: switching may move it to another tab
            current = next((i for i, name in self.equipment.items() if name == item.name), 0)
            rows.append(Value("Change to", lambda: next((i for i, n in self.equipment.items() if n == self.target[1]),
                                                         current),
                              lambda index: self.rename(self.equipment[index]), kind="enum",
                              options=self.equipment, key="change"))
        keys = self.key_names()                    # any record can become a key item (cross-tab)
        if keys:
            options = dict(enumerate(keys))
            current = next((i for i, name in options.items() if name == item.name), 0)
            rows.append(Value("Key item", lambda: next((i for i, n in options.items() if n == self.target[1]),
                                                       current),
                              lambda index: self.rename(options[index]), kind="enum", options=options,
                              key="keyitem"))
        rows.append(Value("Name (D-pad)", lambda: self.target[1], self.rename, kind="text", length=63, key="name"))
        rows.append(Action("Name (keyboard window)", self.open_window))
        if item.type in game.WEAPONS:
            for bit, label in game.MODIFIER_BITS:
                rows.append(Toggle(label, lambda bit=bit: bool((self.item() or item).modifier & bit),
                                   lambda on, bit=bit: self.set_bit(bit, on), key=f"bit{bit:x}"))
            rows.append(Value("Modifier value", lambda: (self.item() or item).modifier_value,
                              self.set_modifier_value, lo=0, hi=game.S32_MAX, key="modvalue"))
        rows.append(Toggle("Allow names not in ActorInfo", lambda: self.allow_unknown,
                           lambda on: setattr(self, "allow_unknown", on)))
        rows.append(Toggle("Switch to any category", lambda: self.any_category,
                           lambda on: setattr(self, "any_category", on),
                           "Off: weapons / armour keep and change only their own kind. On: any item can become "
                           "any weapon, armour or key item (materials, food and arrows too); the type follows the "
                           "new actor. Unequip first: an equipped item cannot change category"))
        rows.append(Action("Rebuild tabs and save (game)", lambda: self.changed("Rebuilt") or "Rebuilding"))
        return rows

    # ------------------------------------------------------------- spawning
    def spawn(self, name=None, count=None):
        name, problem = self.spawner.check(self.spawn_name if name is None else name)
        if problem:
            return problem
        self.queue.extend([name] * max(1, min(20, int(self.count if count is None else count))))
        return f"Spawning {name}" + (" with equipment" if self.spawn_params(name) else "")

    def spawner_rows(self):
        rows = [Value("Actor name (D-pad)", lambda: self.spawn_name, lambda text: setattr(self, "spawn_name", text),
                      kind="text", length=63, key="actor"),
                Action("Actor name (keyboard window)", self.open_window),
                Value("Count", lambda: self.count, lambda n: setattr(self, "count", n), lo=1, hi=20, key="count"),
                Value("Distance in front", lambda: self.distance, lambda d: setattr(self, "distance", d),
                      kind="float", lo=0.0, hi=100.0, key="distance"),
                Value("Scale", lambda: self.spawn_scale if self.spawn_scale is not None else 0.0,
                      lambda s: setattr(self, "spawn_scale", None if s <= 0 else float(s)),
                      kind="float", lo=0.0, hi=20.0, key="scale",
                      note="0: the actor's own scale; otherwise the @S parameter (works while spawning)")]
        if self.supports_equipment(self.spawn_name):
            rows.append(Text("Equipment", "what it holds when it appears (enemy AI)"))
            for key, label_text in EQUIP_SLOTS:
                names = self.weapon_names()
                options = dict(enumerate(["Default"] + names))
                rows.append(Value(label_text, lambda k=key: self.equip[k],
                                  lambda index, k=key: setattr(self, "equip", {**self.equip, k: options[index]}),
                                  kind="enum", options=options, key=f"equip{key[-1]}",
                                  note="Default: what its AI picks; a Weapon_ / Armor_ actor name holds that item"))
            arrow_options = dict(enumerate(["Default", "NormalArrow", "FireArrow", "IceArrow", "ElectricArrow",
                                            "BombArrow_A", "AncientArrow"]))
            rows.append(Value("Arrows", lambda: self.arrow,
                              lambda index: setattr(self, "arrow", arrow_options[index]),
                              kind="enum", options=arrow_options, key="arrow"))
        else:
            rows.append(Text("Equipment", "not for this actor (enemy AI only)"))
        rows += [Action("Spawn", lambda: self.spawn()),
                 Text("Recent", lambda: "; ".join(f"{n}: {t}" for n, t in self.spawner.log[-3:]) or "none")]
        return rows

    # ------------------------------------------------------------- keyboard window
    def open_window(self):
        if self.window is None:
            self.window = gui.window("BotW Menu: keyboard")
            self.entry = self.window.input_text("Name", self.spawn_name, group="Actor or item name")
            self.spawn_button = self.window.button("Spawn this actor", group="Actor or item name")
            self.rename_button = self.window.button("Rename the item being edited", group="Actor or item name")
        return "Type in the 'BotW Menu: keyboard' window"

    def update(self):
        """Every frame: keyboard window buttons, queued spawns, finished calls."""
        menu = self.menu
        if self.window is not None:
            if self.spawn_button.clicked:
                self.spawn_name = self.entry.value.strip()
                menu.toast(self.spawn(), base.C_TEXT)
            if self.rename_button.clicked:
                try:
                    self.rename(self.entry.value.strip())
                except (RuntimeError, ValueError) as error:
                    menu.toast(str(error), base.C_ERR)
        if self.queue and not self.spawner.pending:
            try:
                position, yaw = calls.in_front(self.distance)
            except RuntimeError as error:
                menu.toast(str(error), base.C_ERR)
                self.queue.clear()
            else:
                try:
                    problem = self.spawner.spawn(self.queue[0], position, yaw, scale=self.spawn_scale,
                                                 params=self.spawn_params(self.queue[0]))
                except (RuntimeError, ValueError, MemoryError) as error:
                    problem = f"spawn failed: {error}"
                if problem and problem != "busy":
                    menu.toast(problem, base.C_ERR)
                    self.queue.clear()
                elif not problem:
                    self.queue.pop(0)
        for name, ok, text in self.spawner.update():
            menu.toast(f"{name}: {text}", base.C_OK if ok else base.C_ERR)
        if self.update_call is not None and self.update_call.done:
            try:
                self.update_call.result()
            except RuntimeError as error:
                menu.toast(f"Rebuilding the inventory failed: {error}", base.C_ERR, 240)
            self.update_call = None
            self.pouch.refresh()

    def folders(self):
        return [Folder(EDITOR, self.editor_rows, ttl=6), Folder(SPAWNER, self.spawner_rows)]
