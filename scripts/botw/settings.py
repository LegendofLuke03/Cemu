"""Menu settings of the BotW menu (after the WWHD menu's settings): size, rows, width, position of the menu and the
Watches panel, the input display, world view options and the button combinations, saved as defaults in
<scripting data folder>/botw/settings.json and loaded at every start."""
import json

from ww import paths
from ww.menu import Action, Folder, Text, Toggle, Value
from . import combos as combo_module

MENU_KEYS = ("size", "rows", "width", "value_column", "block_game", "pins_while_open", "pin_width", "pin_rows")
VIEW_KEYS = ("debug_rows", "collision", "collision_other", "collision_filled", "collision_colors", "collision_legend", "origins", "labels", "areas", "inspect",
             "radius", "draw_distance", "fovy_degrees", "opacity", "behind_terrain", "respawn", "save_point", "horses",
             "shrine_radius", "unload_radius", "trigger_contact", "soul", "attention", "prompt_triggers", "load_mode", "loaded_check", "live_actors",
             "live_colliders", "live_labels", "elevator_unload", "ground_link", "ground_horse",
             "ground_triangle", "loaded_only", "areas_loaded", "object_panel", "live_panel", "colliders_by_shape", "fill_areas", "fill_colliders", "fill_player", "fill_shrines", "collider_labels", "body_arrows", "surf_board", "surf_impulse", "horse_slide", "ledge_guard", "locked_state", "link_normal", "link_ragdoll", "link_controller", "link_labels",
             "hardcoded_triggers", "trigger_opacity", "horses")


def settings_file():
    return paths.ensure("botw") / "settings.json"


def defaults_file(name):
    """The installation defaults (botw/data/defaults/<name>), used while no saved file exists."""
    import os
    if os.environ.get("BOTW_NO_DEFAULTS"):            # the tests start from the built-in values
        return os.path.join(os.path.dirname(__file__), "data", "defaults", "-none-")
    return os.path.join(os.path.dirname(__file__), "data", "defaults", name)


class Settings:
    def __init__(self, menu, inputs, view, combos, event_panel=None):
        self.menu, self.inputs, self.view, self.combos = menu, inputs, view, combos
        self.event_panel = event_panel
        self.ground_panel = None               # botw.hud.GroundPanel (set by botw_menu)
        self.player_state = None               # botw.playerstate.PlayerState (set by botw_menu)
        self.flag_watcher = None               # botw.flagwatch.FlagWatcher (set by botw_menu)
        self.live_pause = None                 # botw.livepause.LivePause (set by botw_menu)

    def collect(self):
        menu = self.menu
        return dict(menu=dict({key: getattr(menu, key) for key in MENU_KEYS}, origin=list(menu.origin),
                              pin_origin=list(menu.pin_origin) if menu.pin_origin is not None else None),
                    input_display=dict(enabled=self.inputs.enabled, origin=list(self.inputs.origin),
                                       scale=self.inputs.scale),
                    view={key: getattr(self.view, key) for key in VIEW_KEYS if hasattr(self.view, key)},
                    origin_types=dict(self.view.types_on),
                    live_pause=dict(always=self.live_pause.always, hide_backdrop=self.live_pause.hide_backdrop)
                    if self.live_pause is not None else {},
                    area_kinds=dict(getattr(self.view, "area_on", {})),
                    hardcoded_kinds=dict(getattr(self.view, "hardcoded_on", {})),
                    body_roles=dict(getattr(self.view, "live_roles", {})),
                    board_parts=dict(getattr(self.view, "board_parts", {})),
                    impulse_parts=dict(getattr(self.view, "impulse_parts", {})),
                    link_parts=dict(getattr(self.view, "link_parts", {})),
                    attention_parts=dict(getattr(self.view, "attention_parts", {})),
                    trigger_parts=dict(getattr(self.view, "trigger_parts", {})),
                    collision_parts=dict(getattr(self.view, "collision_parts", {})),
                    collision_shapes=dict(getattr(self.view, "collision_shapes", {})),
                    event_panel=dict(enabled=self.event_panel.enabled, origin=list(self.event_panel.origin))
                    if self.event_panel is not None else {},
                    ground_panel=dict(enabled=self.ground_panel.enabled, origin=list(self.ground_panel.origin))
                    if self.ground_panel is not None else {},
                    player_state=dict(enabled=self.player_state.enabled, origin=list(self.player_state.origin))
                    if self.player_state is not None else {},
                    flag_feed=dict(enabled=self.flag_watcher.feed, origin=list(self.flag_watcher.origin),
                                   seconds=self.flag_watcher.feed_seconds, rows=self.flag_watcher.feed_rows)
                    if self.flag_watcher is not None else {},
                    combos={name: list(buttons) for name, buttons in self.combos.buttons.items()})

    def apply(self, data):
        menu = self.menu
        values = data.get("menu", {})
        for key in MENU_KEYS:
            current = getattr(menu, key)
            if key in values and isinstance(values[key], (int, float)) and type(values[key]) is not bool \
                    and not isinstance(current, bool):
                setattr(menu, key, type(current)(values[key]))
            elif key in values and isinstance(current, bool) and isinstance(values[key], bool):
                setattr(menu, key, values[key])
        if isinstance(values.get("origin"), list) and len(values["origin"]) == 2:
            menu.origin = (float(values["origin"][0]), float(values["origin"][1]))
        if "pin_origin" in values:
            origin = values["pin_origin"]
            menu.pin_origin = (float(origin[0]), float(origin[1])) if isinstance(origin, list) and len(origin) == 2 \
                else None
        shown = data.get("input_display", {})
        if isinstance(shown.get("enabled"), bool):
            self.inputs.enabled = shown["enabled"]
        if isinstance(shown.get("origin"), list) and len(shown["origin"]) == 2:
            self.inputs.origin = (float(shown["origin"][0]), float(shown["origin"][1]))
        if isinstance(shown.get("scale"), (int, float)) and not isinstance(shown.get("scale"), bool):
            self.inputs.scale = max(0.5, min(2.5, float(shown["scale"])))
        view = data.get("view", {})
        if isinstance(view.get("fill_volumes"), bool) and "fill_areas" not in view:   # saved before the split
            self.view.fill_areas = self.view.fill_colliders = view["fill_volumes"]
        for key, value in view.items():
            if key in VIEW_KEYS and hasattr(self.view, key) and isinstance(value, (bool, int, float, str)) \
                    and isinstance(value, str) == isinstance(getattr(self.view, key), str):
                cast = type(getattr(self.view, key))(value)
                if key in ("draw_distance", "radius") and isinstance(cast, float):
                    import math
                    if not math.isfinite(cast) or cast < 0:
                        continue                          # keep the built-in default (NaN broke overlay.mesh)
                setattr(self.view, key, cast)
        panel = data.get("event_panel") or {}
        if self.event_panel is not None and isinstance(panel, dict):
            if isinstance(panel.get("enabled"), bool):
                self.event_panel.enabled = panel["enabled"]
            origin = panel.get("origin")
            if isinstance(origin, list) and len(origin) == 2 and all(isinstance(v, (int, float)) for v in origin):
                self.event_panel.origin = (float(origin[0]), float(origin[1]))
        panel = data.get("ground_panel") or {}
        if self.ground_panel is not None and isinstance(panel, dict):
            if isinstance(panel.get("enabled"), bool):
                self.ground_panel.enabled = panel["enabled"]
            origin = panel.get("origin")
            if isinstance(origin, list) and len(origin) == 2 and all(isinstance(v, (int, float)) for v in origin):
                self.ground_panel.origin = (float(origin[0]), float(origin[1]))
        panel = data.get("player_state") or {}
        if self.player_state is not None and isinstance(panel, dict):
            if isinstance(panel.get("enabled"), bool):
                self.player_state.enabled = panel["enabled"]
            origin = panel.get("origin")
            if isinstance(origin, list) and len(origin) == 2 and all(isinstance(v, (int, float)) for v in origin):
                self.player_state.origin = (float(origin[0]), float(origin[1]))
        feed = data.get("flag_feed") or {}
        if self.flag_watcher is not None and isinstance(feed, dict):
            if isinstance(feed.get("enabled"), bool):
                self.flag_watcher.feed = feed["enabled"]
            origin = feed.get("origin")
            if isinstance(origin, list) and len(origin) == 2 and all(isinstance(v, (int, float)) for v in origin):
                self.flag_watcher.origin = (float(origin[0]), float(origin[1]))
            if isinstance(feed.get("seconds"), (int, float)) and not isinstance(feed.get("seconds"), bool):
                self.flag_watcher.feed_seconds = max(2.0, min(60.0, float(feed["seconds"])))
            if isinstance(feed.get("rows"), int) and not isinstance(feed.get("rows"), bool):
                self.flag_watcher.feed_rows = max(1, min(30, feed["rows"]))
        live = data.get("live_pause") or {}
        if self.live_pause is not None and isinstance(live, dict):
            for key in ("always", "hide_backdrop"):
                if isinstance(live.get(key), bool):
                    setattr(self.live_pause, key, live[key])
        for section, switches in (("origin_types", self.view.types_on), ("area_kinds", getattr(self.view, "area_on", {})),
                                  ("hardcoded_kinds", getattr(self.view, "hardcoded_on", {})),
                                  ("body_roles", getattr(self.view, "live_roles", {})),
                                  ("board_parts", getattr(self.view, "board_parts", {})),
                                  ("impulse_parts", getattr(self.view, "impulse_parts", {})),
                                  ("link_parts", getattr(self.view, "link_parts", {})),
                                  ("attention_parts", getattr(self.view, "attention_parts", {})),
                                  ("trigger_parts", getattr(self.view, "trigger_parts", {})),
                                  ("collision_parts", getattr(self.view, "collision_parts", {})),
                                  ("collision_shapes", getattr(self.view, "collision_shapes", {}))):
            for key, value in (data.get(section) or {}).items():
                if key in switches and isinstance(value, bool):
                    switches[key] = value
        from cemu import controller
        for name, buttons in (data.get("combos") or {}).items():
            if name in self.combos.buttons and isinstance(buttons, list) and buttons \
                    and all(b in controller.BUTTONS for b in buttons):
                if tuple(buttons) in combo_module.OLD.get(name, ()):
                    continue                                   # an old default: keep the current one
                self.combos.buttons[name] = tuple(buttons)
        self.menu.toggle = self.combos.buttons["menu"]

    def load(self):
        """The saved settings, or the installation defaults when nothing was saved yet."""
        for path in (settings_file(), defaults_file("settings.json")):
            try:
                with open(path, encoding="utf-8") as source:
                    self.apply(json.load(source))
                return
            except (OSError, ValueError):
                continue

    def save(self):
        settings_file().write_text(json.dumps(self.collect(), indent=1), encoding="utf-8")
        return "Settings saved as default"

    def reset(self):
        try:
            settings_file().unlink()
        except OSError:
            pass
        return "Saved settings removed; they apply from the next start"

    def folder(self):
        menu, inputs = self.menu, self.inputs

        def number(name, lo, hi, kind="int"):
            return Value(name.replace("_", " ").capitalize(), lambda: getattr(menu, name),
                         lambda v: setattr(menu, name, max(lo, min(hi, v))), kind=kind, lo=lo, hi=hi, key=name)
        rows = [
            Toggle("Hold the game's input in the list", lambda: menu.block_game,
                   lambda on: setattr(menu, "block_game", on), key="block"),
            Toggle("Input display", lambda: inputs.enabled, lambda on: setattr(inputs, "enabled", on), key="inputs",
                   note="the buttons, shoulders and sticks you press, drawn as a GamePad"),
            Value("Input display size", lambda: inputs.scale, lambda v: setattr(inputs, "scale", max(0.5, min(2.5, v))),
                  kind="float", lo=0.5, hi=2.5, key="input_scale", fmt=lambda v: f"{v:.2f}"),
            Action("Move menu", lambda: menu.start_move("Menu"), key="move_menu",
                   note="D-pad moves it (hold Y: fast), A done, B cancel"),
            Action("Move Watches panel", lambda: menu.start_move("Watches"), key="move_watches"),
            Action("Move input display", lambda: menu.start_move("Input display"), key="move_inputs"),
            Toggle("Ground panel", lambda: self.ground_panel.enabled,
                   lambda on: setattr(self.ground_panel, "enabled", on), key="ground_panel",
                   note="Scene, last valid ground, PlayerSavePos and the ground Link is on, over the game")
            if self.ground_panel is not None else None,
            Action("Move ground panel", lambda: menu.start_move("Ground panel"), key="move_ground"),
            Toggle("Player State panel", lambda: self.player_state.enabled,
                   lambda on: setattr(self.player_state, "enabled", on), key="player_state",
                   note="The AI state Link is in, over the game")
            if self.player_state is not None else None,
            Action("Move player state panel", lambda: menu.start_move("Player State"), key="move_player_state")
            if self.player_state is not None else None,
            Toggle("Flag feed", lambda: self.flag_watcher.feed, lambda on: self.flag_watcher.set("feed", on),
                   key="flag_feed", note="The Flag watcher's newest changes over the game")
            if self.flag_watcher is not None else None,
            Action("Move flag feed", lambda: menu.start_move("Flag feed"), key="move_flag_feed",
                   note="D-pad moves it (hold Y: fast), A done, B cancel")
            if self.flag_watcher is not None else None,
            Value("Flag feed rows", lambda: self.flag_watcher.feed_rows,
                  lambda v: self.flag_watcher.set("feed_rows", max(1, min(30, int(v)))), key="flag_feed_rows",
                  lo=1, hi=30) if self.flag_watcher is not None else None,
            Value("Flag feed seconds", lambda: self.flag_watcher.feed_seconds,
                  lambda v: self.flag_watcher.set("feed_seconds", max(2.0, min(60.0, float(v)))), kind="float",
                  key="flag_feed_seconds", lo=2.0, hi=60.0) if self.flag_watcher is not None else None,
            Toggle("Object info panel", lambda: self.view.object_panel,
                   lambda on: setattr(self.view, "object_panel", on), key="object_panel",
                   note="World view: details of the map object or live actor nearest the screen centre (one panel, "
                        "bottom right)"),
            Toggle("Live event panel", lambda: self.event_panel.enabled,
                   lambda on: setattr(self.event_panel, "enabled", on), key="event_panel",
                   note="The event running now, its entry point and sub flows, over the game")
            if self.event_panel is not None else None,
            Action("Move event panel", lambda: menu.start_move("Event panel"), key="move_event_panel")
            if self.event_panel is not None else None,
            Toggle("Live pause screen (always)", lambda: self.live_pause.always,
                   lambda on: setattr(self.live_pause, "always", on), key="live_pause",
                   note="Every pause screen (Plus, also the map) opens without pausing, as the Old Korok's pouch "
                        "screen does: the world and physics keep running behind it")
            if self.live_pause is not None else None,
            Toggle("Hide pause backdrop", lambda: self.live_pause.hide_backdrop,
                   lambda on: setattr(self.live_pause, "hide_backdrop", on), key="hide_backdrop",
                   note="No blur or darkening behind the pause screen (its PauseMenuBG_00 screen is not drawn): the "
                        "world shows as it is")
            if self.live_pause is not None else None,
            number("size", 12, 30, "float"), number("rows", 6, 30), number("width", 480, 1240, "float"),
            number("value_column", 150, 900, "float"),
            Value("Left", lambda: menu.origin[0], lambda v: setattr(menu, "origin", (max(0.0, min(1200.0, v)),
                                                                                      menu.origin[1])),
                  kind="float", key="left"),
            Value("Top", lambda: menu.origin[1], lambda v: setattr(menu, "origin", (menu.origin[0],
                                                                                     max(0.0, min(680.0, v)))),
                  kind="float", key="top"),
            Toggle("Watches while the menu is open", lambda: menu.pins_while_open,
                   lambda on: setattr(menu, "pins_while_open", on), key="pins_open"),
            Value("Watches panel width", lambda: menu.pin_width,
                  lambda v: setattr(menu, "pin_width", max(240.0, min(700.0, v))), kind="float", key="pin_width"),
            Value("Watches panel rows", lambda: menu.pin_rows, lambda v: setattr(menu, "pin_rows", max(4, min(40, v))),
                  key="pin_rows"),
            Action("Watches panel to top right", lambda: (setattr(menu, "pin_origin", None), "Watches panel reset")[1],
                   key="reset_watches"),
            Action("Unwatch everything", menu.clear_pins, key="unpin_all"),
            Action("Clear all locks", lambda: (menu.locks.clear(), "Locks cleared")[1], key="unlock_all"),
            Action("Save settings as default", self.save, key="save",
                   note="menu, Watches, input display, world view and button combinations; loaded at every start"),
            Action("Remove saved settings", self.reset, key="reset"),
            Folder("Button combinations", lambda: [Text(combo_module.LABELS.get(name, name), combo_module.text(b),
                                                        key=f"combo:{name}")
                                                   for name, b in self.combos.buttons.items()], key="combos"),
        ]
        return Folder("Menu", [row for row in rows if row is not None],
                      summary=lambda: "menu settings, panels over the game, combos")
