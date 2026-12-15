"""BotW in-game menu (USA v208): L + R + left stick click.

Pages: Inventory (icons, item editor, watches), Compendium (pictures; A spawns), World view (map collision by part
and material, actor colliders, object origins by type, trigger areas with contact, respawn / save / horse points,
shrine radii, free camera), Map
(the game's map tiles, respawn and horse points, markers, objects; warp), Player (live state, hearts, stamina,
rupees and more; warp, teleport, Move Link), Scene (Demo_ChangeScene to any stage), Flags (every game data flag in
RAM), Flag watcher (what just got set or unset, also as a feed over the game), Event flows (flowcharts; X runs an
entry point).
Pictures, fonts and data are read from the running game the first time the menu runs (botw/gamedata.py, into this
user's own folder) and loaded into the menu when that build finishes; nothing from the game ships with the scripts.

Button combinations (also while the menu is closed; see Options > Button combinations)
  L + R + left stick click               open / close the menu (hold L and R first)
  D-pad Down + L + R + X                 Move Link (left stick, ZR / ZL up / down, hold Y faster)
  D-pad Down + L + R + B                 free camera (left stick moves, right stick looks, ZR / ZL, hold Y)
  D-pad Down + L + R + ZR                only the centre object's generation group (or only that live actor)
  D-pad Down + L + R + ZL                keep only the centre object or live actor (focus): other map objects and
                                         live actors are hidden, its details stay up when looking away
  D-pad Down + L + R + Minus             despawn the centre object's live actor (or the centre live actor)
  D-pad Down + L + R + Plus              spawn the centre map object at its map place (position, yaw, scale)
  L + R + Minus / L + R + Plus           the same despawn / spawn while the free camera is on

List: D-pad, A, B, ZL / ZR page, Y lock, R (tap) watch, X copy address. Pages: L / R (tap) tab or category,
B back; the prompts at the bottom of each page list the rest. While a page or Move Link / the free camera is on the
game's input is held neutral; it comes back once every button is released, and when the script stops.
"""
import json
import os
import time

import cemu
from cemu import controller, event, overlay
from botw import (actors, actorview, assets, calls, combos, editor, eventpage, eventpanel, flagspage, flagwatch,
                  game, gamedata, ground, groundinfo, hud, inputs, livepause,
                  pages, physlayers, playerstate, quickset,
                  scenepage, selectmove, settings, state, theme, world, worldview)
from ww import paths

ACTORS = assets.read_json(os.path.join(assets.DECODE, "actors.json"))
if not ACTORS:
    print("actors.json is missing or damaged: the game data is not built yet (it is read from the running game by "
          "itself; see the script output); it loads by itself when the build finishes")
STATIC = assets.LazyJSON(os.path.join(assets.DECODE, "static.json"))          # read on first use: see LazyJSON
FLAG_DATA = assets.LazyJSON(os.path.join(assets.DECODE, "flags.json"))
STATIC_FOLDERS = assets.LazyJSON(os.path.join(assets.DECODE, "static_folders.json"))

ASSETS = assets.Assets(assets.DECODE, ACTORS)
STYLE = theme.Style(ASSETS)
POUCH = game.Pouch(ACTORS)
COMBOS = combos.Combos()
MENU = theme.Menu("BotW Menu", [], STYLE, toggle=COMBOS.buttons["menu"])
SESSION = editor.Session(MENU, POUCH, ACTORS)
WORLD = world.World(assets.DECODE, STATIC)
WARP = world.Warp()
SCENE = calls.SceneChange()
EVENTS = calls.EventCall()
MOVER = calls.MoveLink()
FREECAM = calls.FreeCamera()
WORLD_VIEW = worldview.WorldView(assets.DECODE, ACTORS)
SELECT_MOVE = selectmove.SelectMove(FREECAM, WORLD_VIEW)
STATE = state.GameState()
LIVE = actors.Actors()
WORLD_VIEW.live, WORLD_VIEW.state = LIVE, STATE
WORLD_VIEW.grounds = ground.Grounds(LIVE)
WORLD_VIEW.ground_info = groundinfo.Ground(assets.DECODE)
GROUND_PANEL = hud.GroundPanel(STYLE, WORLD_VIEW)
INPUTS = inputs.InputDisplay(STYLE)
EVENT_PANEL = eventpanel.EventPanel(assets.DECODE)
SETTINGS = settings.Settings(MENU, INPUTS, WORLD_VIEW, COMBOS, EVENT_PANEL)
SETTINGS.ground_panel = GROUND_PANEL
PLAYER_STATE = playerstate.PlayerState(STYLE)
SETTINGS.player_state = PLAYER_STATE
LIVE_PAUSE = livepause.LivePause()
SETTINGS.live_pause = LIVE_PAUSE



INVENTORY_PAGE = pages.InventoryPage(POUCH, STYLE, ASSETS, ACTORS)
COMPENDIUM_PAGE = pages.CompendiumPage(STYLE, ASSETS, ACTORS)
INVENTORY_PAGE.session, INVENTORY_PAGE.session_folder, COMPENDIUM_PAGE.session = SESSION, editor.EDITOR, SESSION
WORLD_VIEW_PAGE = pages.WorldViewPage(STYLE, ASSETS, WORLD_VIEW, FREECAM)
EVENT_PAGE = eventpage.EventFlowPage(STYLE, ASSETS, assets.DECODE)
EVENT_PAGE.caller = EVENTS
EVENT_PAGE.panel = EVENT_PANEL
MAP_PAGE = pages.MapPage(STYLE, ASSETS, WORLD, WARP)
FLAGS_PAGE = flagspage.FlagsPage(STYLE, ASSETS, FLAG_DATA)
ACTOR_VIEWER = actorview.ActorViewer(LIVE, FREECAM)
ACTOR_VIEW_PAGE = actorview.ActorViewerPage(STYLE, ASSETS, ACTOR_VIEWER)
FLAG_WATCHER = flagwatch.FlagWatcher(FLAGS_PAGE)
FLAG_WATCH_PAGE = flagwatch.FlagWatchPage(STYLE, ASSETS, FLAG_WATCHER, FLAGS_PAGE)
PLAYER_PAGE = pages.PlayerPage(STYLE, ASSETS, WARP, MOVER)
PLAYER_PAGE.game_state = STATE
PLAYER_PAGE.world_view = WORLD_VIEW
PLAYER_PAGE.ground_panel = GROUND_PANEL
PLAYER_PAGE.player_state = PLAYER_STATE
PLAYER_PAGE.select_move = SELECT_MOVE
SELECT_MOVE.close_menu = ACTOR_VIEWER.close_menu = lambda: MENU.close()       # the sticks move things once it is shut
SELECT_MOVE.stop_others = lambda _me: ACTOR_VIEWER.driving and ACTOR_VIEWER.stop_drive()   # one mover at a time
ACTOR_VIEWER.stop_others = lambda _me: SELECT_MOVE.on and SELECT_MOVE.stop()
SETTINGS.flag_watcher = FLAG_WATCHER
GAME_DATA = gamedata.Builder()           # the menu's data, read from the running game into this user's folder
SCENE_PAGE = scenepage.ScenePage(STYLE, ASSETS, assets.DECODE, STATIC,
                                 assets.read_json_list(os.path.join(assets.DECODE, "maps.json")), SCENE,
                                 STATIC_FOLDERS)
MENU.root = [
    pages.Open("Inventory", INVENTORY_PAGE, "your items: edit, add, durability, pouch tabs"),
    pages.Open("Compendium", COMPENDIUM_PAGE, "every creature, item, weapon; A spawns it"),
    pages.Open("World view", WORLD_VIEW_PAGE, "3D overlay: collision, actors, prompt triggers"),
    pages.Open("Map", MAP_PAGE, "top-down map: markers, objects; warp anywhere"),
    pages.Open("Player", PLAYER_PAGE, "Link: stats, ground, body; Move Link, part moves"),
    pages.Open("Actor viewer", ACTOR_VIEW_PAGE, "loaded actors nearby: camera, move, scale them"),
    pages.Open("Scene", SCENE_PAGE, "load any map, shrine or Divine Beast"),
    pages.Open("Flags (RAM)", FLAGS_PAGE, "every game flag: search, edit, watch"),
    pages.Open("Flag watcher", FLAG_WATCH_PAGE, "flags as they change, newest first"),
    pages.Open("Event flows", EVENT_PAGE, "event and demo flowcharts; X runs one"),
    SETTINGS.folder(),
]
MENU.resolvers = {"Flags (RAM)": FLAGS_PAGE.resolve,          # watches of flags, also from the last run
                  pages.PLAYER_WATCH: PLAYER_PAGE.resolve,      # and of the Player page's rows and fields
                  pages.POUCH_WATCH: INVENTORY_PAGE.resolve}    # and of the Inventory page's Pouch Flags tab
MENU.movers["Input display"] = (lambda: INPUTS.origin, lambda value: setattr(INPUTS, "origin", value))
MENU.movers["Ground panel"] = (lambda: GROUND_PANEL.origin, lambda value: setattr(GROUND_PANEL, "origin", value))
MENU.movers["Event panel"] = (lambda: EVENT_PANEL.origin, lambda value: setattr(EVENT_PANEL, "origin", value))
MENU.movers["Player State"] = (lambda: PLAYER_STATE.origin, lambda value: setattr(PLAYER_STATE, "origin", value))
MENU.movers["Flag feed"] = (lambda: FLAG_WATCHER.origin,
                            lambda value: (setattr(FLAG_WATCHER, "origin", value), FLAG_WATCHER.save()))
SETTINGS.load()


def underlay(state, menu_open):
    """The world view under everything, except behind full-screen pages that do not own its toggles. Player page
    keeps drawing: Link ragdoll / normal / controller switches live there, and hide() would leave them inert
    until the menu closed. World view page also draws. Other pages hide the overlay. Info panels stay hidden
    while the menu is open, except the one being moved (Options > Move ...)."""
    begin = time.perf_counter()
    keep_draw = MENU.page is WORLD_VIEW_PAGE or MENU.page is PLAYER_PAGE
    if menu_open and MENU.page is not None and not keep_draw:
        WORLD_VIEW.hide()
    else:
        WORLD_VIEW.panels_hidden = menu_open
        WORLD_VIEW.draw(STYLE)
    start = WORLD_VIEW.lap("world view draw", begin)
    moving = MENU.moving[0] if MENU.moving is not None else None
    for name, draw in (("Input display", lambda on: INPUTS.draw(state, on)), ("Ground panel", GROUND_PANEL.draw),
                       ("Event panel", EVENT_PANEL.draw), ("Player State", PLAYER_STATE.draw),
                       ("Flag feed", FLAG_WATCHER.draw_feed)):
        if not menu_open or moving == name:
            draw(moving == name)
    WORLD_VIEW.lap("world view + panels", begin)    # "menu + world view" less this: the open page
    if menu_open and MENU.page is not None:
        # Page draw itself is timed inside Menu.draw; this marks that a page was up (for perf.json after close).
        WORLD_VIEW.lap("menu page open", start)


def toggle_tool(tool):
    message = tool.toggle()
    if tool.on and MENU.open:
        MENU.close()
    return message


COMBOS.on("move_link", lambda: toggle_tool(MOVER))
COMBOS.on("freecam", lambda: toggle_tool(FREECAM))
COMBOS.on("isolate", WORLD_VIEW.toggle_isolate)
COMBOS.on("focus", lambda: WORLD_VIEW.toggle_focus_camera(FREECAM, ACTOR_VIEWER))
COMBOS.on("despawn", WORLD_VIEW.despawn_aimed)
COMBOS.on("spawn", lambda: WORLD_VIEW.spawn_aimed(SESSION.spawner))
COMBOS.on("despawn_freecam", lambda: WORLD_VIEW.despawn_aimed() if FREECAM.on else None)
COMBOS.on("spawn_freecam", lambda: WORLD_VIEW.spawn_aimed(SESSION.spawner) if FREECAM.on else None)
def stage_changed(game_state):
    """A new stage or map: drop what belonged to the old one, stop the tools that hold Link or the camera."""
    WORLD_VIEW.reset()
    FLAGS_PAGE.invalidate()               # flags move with the stage: read them again
    if MOVER.on:
        MOVER.on = False
    if SELECT_MOVE.on or SELECT_MOVE.holds:
        SELECT_MOVE.stop(keep_locks=False)          # the old stage's bodies are gone
    ACTOR_VIEWER.stop_drive()
    if FREECAM.on:
        FREECAM.stop()
    MENU.toast(f"Stage: {game_state.folder or '?'} {game_state.map}".strip(), theme.OK)


STATE.on_change(stage_changed)
MENU.underlay = underlay
def capture_request():
    """Hold the game's input: on a page, during Move Link / the free camera, and while L + R are held with the menu
    closed (the start of every combination: L + R + left stick click opens the menu), so the stick click that opens
    it never makes Link crouch."""
    if (MENU.open and MENU.page is not None) or MOVER.on or FREECAM.on or SELECT_MOVE.on \
            or ACTOR_VIEWER.driving:
        return True
    return not MENU.open and MENU.pad.down("L") and MENU.pad.down("R")


MENU.capture_request = capture_request
SUPPORTED = game.supported()
if not SUPPORTED:
    print("botw_menu: needs Breath of the Wild USA v208. Nothing was read or written.")


AUDIT_SWITCH = "text_audit.on"         # put this file in <scripting data>/botw/ to run the text audit
PERF_SWITCH = "perf.on"                 # put this file there to write the stage timings to perf.json every 2 s
AUDIT_FILE = [False]                    # the audit was switched on by that file


def audit_text():
    """While <scripting data>/botw/text_audit.on exists: note texts that overflow their place on each page / tab
    (theme.Style.audit_frame) and write them to text_audit.json every 2 seconds."""
    if STATE.frame % 120 == 0:
        on = (paths.ensure("botw") / AUDIT_SWITCH).exists()
        if on and STYLE.audit is None:
            STYLE.audit, AUDIT_FILE[0] = {}, True
        elif not on and AUDIT_FILE[0]:
            STYLE.audit, AUDIT_FILE[0] = None, False
        if STYLE.audit and AUDIT_FILE[0]:
            (paths.ensure("botw") / "text_audit.json").write_text(json.dumps(
                {label: sorted(found) for label, found in STYLE.audit.items() if found}, indent=1), encoding="utf-8")
    if STYLE.audit is None:
        return
    page = MENU.page
    if page is not None:
        tabs = getattr(page, "tabs", ()) or ()
        tab = getattr(page, "tab", 0)
        label = getattr(page, "title", type(page).__name__) + (f" / {tabs[tab]}" if tabs and tab < len(tabs) else "")
    else:
        label = "main menu" if MENU.open else "over the game"
    STYLE.audit_frame(label)


def write_timings():
    """While <scripting data>/botw/perf.on exists: the menu's stage timings (WorldView.timings: running average and
    recent worst, ms) to perf.json every 2 seconds."""
    if STATE.frame % 60 or not (paths.ensure("botw") / PERF_SWITCH).exists():
        return
    timings = {stage: [round(avg, 3), round(worst, 2), n] for stage, (avg, worst, n) in WORLD_VIEW.timings.items()}
    if hasattr(overlay, "mesh_stats"):    # Cemu's render thread: the world meshes projected and drawn last frame
        project, draw, primitives, frames, reused = overlay.mesh_stats()
        timings["cemu render: project meshes"] = [round(project, 3), round(project, 2), frames]
        timings["cemu render: draw meshes"] = [round(draw, 3), round(draw, 2), frames]
        timings["cemu render: primitives, frames reused"] = [primitives, reused, frames]
    (paths.ensure("botw") / "perf.json").write_text(json.dumps(timings, indent=1), encoding="utf-8")


TIMEOUTS = []                             # seconds the frames that ran out of time had used


GAME_DATA_STATE = ["idle", False]        # the builder's last state, and whether the start was tried
# Counts last applied by reload_decoded_data / progressive_reload_check (so Inventory updates during the build).
GAME_DATA_SEEN = {"icons": 0, "compendium": 0, "maptex": 0, "flows": 0, "flags_meta": None}
_PROGRESSIVE_AT = [0.0]                  # monotonic time of the last mid-build reload attempt


def _file_meta(path):
    try:
        stat = os.stat(path)
        return stat.st_mtime_ns, stat.st_size
    except OSError:
        return None


def reload_decoded_data():
    """Pick up pictures, flags, actors and map data from disk after the background builder finishes. Pages keep
    their Assets / World objects; only the folder contents are refreshed (no script restart).

    Flag lists are cleared only when flags.json actually changed. Progressive picture reloads used to call
    FlagsPage.opened() every time, forcing the flag watcher to rebuild ~42k FlagRows under GIL pressure from the
    collision builder and blowing Cemu's 250 ms frame budget (TimeoutError in FlagRow)."""
    root = gamedata.folder()
    assets.DECODE = root
    actors = assets.read_json(os.path.join(root, "actors.json"))
    ACTORS.clear()
    ACTORS.update(actors)
    ASSETS.reload(root, ACTORS)
    STYLE._fits.clear()
    flags_path = os.path.join(root, "flags.json")
    flags_meta = _file_meta(flags_path)
    flags_changed = flags_meta != GAME_DATA_SEEN.get("flags_meta")
    if flags_changed:
        FLAG_DATA.reset(flags_path)
    STATIC.reset(os.path.join(root, "static.json"))
    STATIC_FOLDERS.reset(os.path.join(root, "static_folders.json"))
    WORLD.decode, WORLD.static = root, STATIC
    WORLD.cache.clear()
    WORLD._markers = None
    WORLD_VIEW.decode, WORLD_VIEW.actors = root, ACTORS
    WORLD_VIEW.ground_info.decode = root
    WORLD_VIEW.ground_info.quarters.clear()
    WORLD_VIEW.ground_info.loaded.clear()
    WORLD_VIEW.ground_info.problem, WORLD_VIEW.ground_info.last = "", None
    EVENT_PANEL.flow_events.decode = root
    EVENT_PANEL.flow_events.cache.clear()
    EVENT_PAGE.decode = root
    EVENT_PAGE.flows = EVENT_PAGE.demos = None
    EVENT_PAGE.graphs.clear()
    if hasattr(EVENT_PAGE, "_demo_names"):
        EVENT_PAGE._demo_names = None
    SCENE_PAGE.decode, SCENE_PAGE.static, SCENE_PAGE.folders = root, STATIC, STATIC_FOLDERS
    SCENE_PAGE.maps = assets.read_json_list(os.path.join(root, "maps.json"))
    SCENE_PAGE.groups = None
    COMPENDIUM_PAGE.groups = None
    MAP_PAGE._placed = None
    FLAGS_PAGE.flags = FLAG_DATA
    if flags_changed:
        FLAGS_PAGE.invalidate()
        FLAGS_PAGE.hash_offsets.clear()
        FLAGS_PAGE.layouts.clear()
        FLAG_WATCHER.reset()
    POUCH.actors = ACTORS
    SESSION.actors = ACTORS
    SESSION.spawner.actors = ACTORS
    INVENTORY_PAGE.actors = ACTORS
    COMPENDIUM_PAGE.actors = ACTORS
    SESSION.key_items.reset(os.path.join(root, "key_items.json"))
    SESSION._change_lists = None
    weapons = sorted(name for name, info in ACTORS.items()
                     if info.get("profile") in game.PROFILE_TYPE and not name.endswith(("_Far", "_Demo")))
    SESSION.equipment = {index: name for index, name in enumerate(weapons)}
    quickset.clear_caches(root)
    physlayers.clear_cache()
    icons = len(ASSETS.names("icons"))
    comps = len(ASSETS.names("compendium"))
    tiles = len(ASSETS.names("maptex"))
    flows = len(assets.read_json_list(os.path.join(root, "eventflows.json")))
    GAME_DATA_SEEN.update(icons=icons, compendium=comps, maptex=tiles, flows=flows, flags_meta=flags_meta)
    print(f"botw_menu: loaded game data from {root} ({icons} icons, {comps} compendium, {tiles} map tiles)")
    return icons, comps, tiles


def progressive_reload_check():
    """While the builder is still running, pick up pictures / event flows as soon as they appear on disk.

    Hot-reload used to wait for state 'collision' (after every icon, photo and map tile). Inventory then sat empty
    for the whole multi-minute decode even though icons were written in the first half. pictures.json is saved
    every 200 images; we reload when counts grow past the last applied snapshot (throttled)."""
    if GAME_DATA.state != "running":
        return
    now = time.monotonic()
    if now - _PROGRESSIVE_AT[0] < 1.5:
        return
    _PROGRESSIVE_AT[0] = now
    root = gamedata.folder()
    index = assets.read_json(os.path.join(root, "pictures.json"))
    icons = len(index.get("icons") or {})
    comps = len(index.get("compendium") or {})
    tiles = len(index.get("maptex") or {})
    flows = len(assets.read_json_list(os.path.join(root, "eventflows.json")))
    seen = GAME_DATA_SEEN
    if icons <= seen["icons"] and comps <= seen["compendium"] and tiles <= seen["maptex"] and flows <= seen["flows"]:
        return
    reload_decoded_data()


def collision_build_wanted():
    """Offline ground.z decode only while something on screen needs it (Ground panel or ground triangle)."""
    return GROUND_PANEL.enabled or WORLD_VIEW.ground_triangle


def game_data_status():
    """Build the game data by itself, in the background, when there is none for this game version yet (or it was
    stopped half way). Reload pictures / flags / maps in place as they appear (and again when the build finishes)."""
    if not GAME_DATA_STATE[1] and STATE.frame >= 300 and not STATE.loading:
        GAME_DATA_STATE[1] = True
        if gamedata.wanted(cemu.get_game_info()) and GAME_DATA.start():
            print(f"botw_menu: building the game data from the game into {gamedata.folder()} (in the background)")
    # Pause an orphan offline-collision build (e.g. started from a brief Player glance before request= was gated).
    if (GAME_DATA.running() and GAME_DATA.state == "collision" and not collision_build_wanted()
            and STATE.frame % 30 == 0):
        GAME_DATA.stop()
        print("botw_menu: paused offline collision build (Ground panel / ground triangle off)")
    if GAME_DATA.state != GAME_DATA_STATE[0]:
        previous, GAME_DATA_STATE[0] = GAME_DATA_STATE[0], GAME_DATA.state
        if GAME_DATA.state in ("collision", "done"):
            # Collision-only finish: ground.z appeared; do not wipe Flags / Assets / world caches again.
            if GAME_DATA.state == "done" and getattr(GAME_DATA, "last_build", "") == "collision-only":
                if WORLD_VIEW.ground_info is not None:
                    WORLD_VIEW.ground_info.quarters.clear()
                    WORLD_VIEW.ground_info.loaded.clear()
                    WORLD_VIEW.ground_info.problem, WORLD_VIEW.ground_info.last = "", None
                print("botw_menu: offline collision files ready")
            else:
                # "collision": pictures/flags are already complete; "done" from a full build: everything.
                reload_decoded_data()
                print("botw_menu: " + GAME_DATA.status())
                if GAME_DATA.state == "collision" or previous != "collision":
                    MENU.toast("Game data loaded", theme.OK)
        elif GAME_DATA.state == "failed":
            print("botw_menu: " + GAME_DATA.status())
            MENU.toast(GAME_DATA.status()[:100], theme.BAD)
        elif GAME_DATA.state == "stopped" and previous == "collision":
            print("botw_menu: offline collision build paused")
    else:
        progressive_reload_check()


@event.on_frameadvance
def update():
    if not SUPPORTED:
        return
    begin = time.perf_counter()
    GAME_DATA.frame_begin()               # the game data builder waits while this frame runs
    try:
        STATE.update()
        start = WORLD_VIEW.lap("state", begin)
        MENU.update()
        start = WORLD_VIEW.lap("menu + world view", start)
        if not MENU.open:
            for message in COMBOS.update(MENU.pad):
                MENU.toast(message, theme.OK)
        state = MENU.state or {}
        held = MENU.pad.held
        if not MENU.open and not STATE.loading:
            MOVER.update(state, held)
            if WORLD_VIEW.focus_camera_on(FREECAM) and MENU.pad.hit("X") \
                    and not held & (controller.BUTTONS["L"] | controller.BUTTONS["R"] | controller.BUTTONS["Down"]):
                try:                                  # X in the focus camera: observe <-> move it
                    MENU.toast(WORLD_VIEW.toggle_focus_move(FREECAM, ACTOR_VIEWER), theme.OK)
                except RuntimeError as error:
                    MENU.toast(f"Cannot move it: {error}", theme.BAD)
            for mover in (SELECT_MOVE.update, ACTOR_VIEWER.drive):          # their sticks are not the camera's
                message, state, held = mover(state, held, MENU.pad)
                if message:
                    MENU.toast(message, theme.OK)
            WORLD_VIEW.follow_focus(FREECAM)
            FREECAM.update(state, held)
        elif not STATE.loading:
            SELECT_MOVE.keep()
            ACTOR_VIEWER.armed = False
        if STATE.frame % 30 == 0 and (STATE.loading or MENU.page is WORLD_VIEW_PAGE):
            FREECAM.prepare()               # code hooks stutter when made: make them where it is not seen
            if STATE.loading:
                SELECT_MOVE.prepare()
        start = WORLD_VIEW.lap("combos + tools", start)
        PLAYER_PAGE.apply_locks()
        INVENTORY_PAGE.apply_locks()
        if not STATE.loading:
            WORLD_VIEW.impulse.track()
            WORLD_VIEW.locked.update(STATE.frame)
            locked = WORLD_VIEW.locked.now
            WORLD_VIEW.soul_parts.update(STATE.frame, locked["classes"][-1] if locked and locked["classes"] else "")
            PLAYER_STATE.update(locked["path"] if locked else None)
        else:
            PLAYER_STATE.update(None)
        start = WORLD_VIEW.lap("player locks", start)
        LIVE_PAUSE.update()
        ACTOR_VIEWER.update()
        start = WORLD_VIEW.lap("pause + actor viewer", start)
        if EVENT_PANEL.enabled or MENU.page is EVENT_PAGE:
            EVENT_PANEL.update()
        if not STATE.loading:
            begin_watch = time.perf_counter()
            FLAG_WATCHER.update(STATE.frame)
            WORLD_VIEW.lap("flag watcher", begin_watch)
        SESSION.update()
        game_data_status()
        for message in (WARP.update(), SCENE.update(), EVENTS.update()):
            if message:
                MENU.toast(message, theme.OK)
        MENU.errors = 0
        audit_text()
        WORLD_VIEW.lap("script total", begin)
        write_timings()
    except TimeoutError:                  # the script's time budget: Cemu stops this frame's API calls, so make
        TIMEOUTS.append(time.perf_counter() - begin)   # none, and go on next frame instead of ending the script
        if len(TIMEOUTS) in (1, 10, 100):
            import traceback
            print(f"botw_menu: frame over Cemu's time budget ({len(TIMEOUTS)} so far, {TIMEOUTS[-1] * 1000:.0f} ms); "
                  "skipped the rest of that frame")
            traceback.print_exc(limit=-4)
    except Exception as error:            # noqa: BLE001 - keep the menu alive across loading screens
        MENU.errors += 1
        if MENU.errors in (1, 300):
            print(f"botw_menu: {type(error).__name__}: {error}")
            import traceback
            traceback.print_exc()
        MENU.toast(f"{type(error).__name__}: {error}"[:100], theme.BAD)
        MENU.leave()                      # never keep the game's input held behind a page that fails
        overlay.clear()
    finally:
        GAME_DATA.frame_end()


@event.on_stop
def stop():
    GAME_DATA.stop()                      # its thread ends at the next file; the pictures continue next time
    WARP.finish()
    SELECT_MOVE.stop(keep_locks=False)
    FREECAM.stop()
    MOVER.on = False
    MENU.stop()
