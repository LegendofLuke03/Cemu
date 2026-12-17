# BotW menu port notes (USA v208, RPX FB7911AD, Ghidra U-King.rpx md5 55514b38...)

Verified statically in Ghidra; not yet checked against the running game.

- Instances: PauseMenuDataMgr 10469978, PlayerResetPosMgr 10463DC0, PlayerInfo 10463F38, GameDataMgr 1046D5B0,
  BaseProcMgr 1047C244, Camera 1046CF88, PlacementMgr 1047C318, SaveMgr 1046D618, Resetter 10463EE8 (last four
  inferred from the disposer pointer 4 bytes after them).
- PauseMenuDataMgr (constructor 02EADAAC / 02EAD6CC, list walks 02EAF158 and 02EBEFFC): item list at manager+4C
  {prev, next, count, link offset = 0}, free list at +5C, 420 PouchItem of 0x220 bytes at +6C, first item per
  category at +37CEC. The list head's next (+50) is the first item and each item's +4 the next one; the last points
  back to manager+4C.
- PouchItem: list node 0, type 8, use C, value 10 (weapons: durability x100, armour: dye, else quantity), equipped 14,
  in inventory 15, name 18 (a fixed 64 byte string: pointer = item+24, vtable 1021B524, size 40, text at 24),
  three words at 64 (weapon: modifier value 64, modifier 6C), vtable at 21C = 1021B5D4. Types 0-9: sword, bow, arrow,
  shield, head, upper, lower, material, food, key item. Modifier bits are from the public decompilation, unchecked.
- PlayerResetPosMgr: count 10, 64 entries of x,y,z,angle at 14, override flag 418 / pos 41C, state 434 (1 starts a
  respawn). Stage start position 1051365C, rotation 10513668.
- PlayerInfo: player 30, cached position 4C. Actor: name 0, state 54, vtable E8.
- GameDataMgr: TriggerParam = **(+70C). Flag arrays at param+4+0xC*type {count, capacity, pointers}, sorted by CRC32.
  Value offsets: bool 7, s32/f32 14, string 8C, string64 EC, string256 32C, vec2 20, vec3 2C, vec4 38.
- Camera (FUN_03191b70): eye 34, target 40, up 4C. Projection / FOV not found yet.
- Warp: FUN_02da8d70 resolves map + StartPos name (pairs in decode/static.json). Caller not traced yet.
- Icons: UI/StockItem *.sbitemico = Yaz0 FRES with one FTEX, 96x96, format 41A; decoded by botw/decode.py.

## Menu (scripts/botw_menu.py)

- botw/theme.py: the look, as a subclass of ww.menu.Menu (the WWHD menu is not changed), with full-screen pages. All
  ornament is plain abstract shapes; text uses the decoded fonts when they are there and overlay.text otherwise.
- botw/pages.py: the inventory icon grid and the compendium. Names are made from actor names (the game's own item names
  are not decoded). Compendium categories come from actor names, then profiles. Spawning is not available: A says so.
- Controls are in the docstring of botw_menu.py. On the pages L / R are taps that count on release, so they never clash
  with L + R + left stick click (toggle) or with watching (R held on a page, R tapped in the list). The pages hold the game's input; it comes
  back once all buttons are released, or at once when the script stops.
- Inventory safety (game.Pouch): one copy of the whole item array per reading, shared for 6 frames. The list must have
  link offset 0, aligned items inside the array, no loop, and the stated count; a record must have a type of 0-9, the
  PouchItem vtable, its own 64 byte name buffer, an actor name that fits its type (and is in decode/actors.json when
  there), 0 / 1 flags and a value of 0-1000000. Anything else is shown with the reason and refuses edits and locks.
  Writes check again in the same frame and only hit the same name in the same slot.
- Not checked on the running game: the layout above, the modifier names, what a page looks like in Cemu, and whether the
  game reacts to L, R and the left stick click itself before the menu takes the input.
- Tests: python3 scripts/tests/test_botw_menu.py (real bootstrap.py, synthetic memory, 420 items). Measured in the real
  runtime built for the host (Python 3.14, 420 items, game fonts and icons, busy machine): 4-10 ms per frame with a page
  open, up to 20 ms while pictures load (94 ms once), about 60 ms of script start without cached modules; at most 1,200
  overlay commands and 182,000 trace events in a frame (limits 250 ms, 50,000 and 1,000,000).

## Added: guest calls, item editor, spawner, map, flags, save editor

Cemu side (needs a rebuild): `memory.call(address, ints, floats, expected_opcode)` queues a call of a game function;
`GX2SwapScanBuffers` runs the queue after the scripts, with no scripting lock and without the GIL, on the emulated
CPU thread, saving and restoring every register (ScriptCodeHooks.cpp). Only game code addresses with a matching first
instruction are accepted. `memory.scratch(size)` gives guest memory (system heap, 1 MiB per script) for arguments.

Addresses (USA v208, Ghidra):
- `0x037B5E8C` ActorCreator::requestCreateActor(this = *0x1047C2B8, name, heap = *(*0x10463F6C + 0x10), handle 0,
  InstParamPack*, map object 0, lane 0); found at the call 0x02A005D8 in the auto-placement spawner 0x029FFA58.
  InstParamPack: +0 owner process, +4 {u16 count, s16 used, data[0xC0]}; entry = key pointer, type byte, value.
  Keys are compared as strings in 0x037B6594: @P, @R (radians, via 0x02000AFC), @S, @M, @W ...
- `0x02EB3D38` PauseMenuDataMgr::updateAfterAddingItem(mgr, only_sort): lock, stable sort (0x02EC28D4 with
  predicate 0x02EB2768: category rank, arrows by their own order), updateInventoryInfo 0x02EB2884, updateListHeads
  0x02EB3460, saveToGameData 0x02EB3764 (420 slots: PorchItem name / equip / value, sword 0x0249C8E4, bow
  0x0249C984, shield 0x0249C934 modifier flags via WeaponModifierInfo 0x0249C700 = {+0x6C bits, +0x64 value}).
- PlayerResetPosMgr override: +0x418 flag, +0x41C x, y, z, yaw (degrees); +0x434 = 1 starts the respawn sequence
  (FUN_02C1E504) that also reloads the area. The game never clears +0x418; botw.world.Warp does.
- Shield surf start state FUN_02CCC830 writes player +0x12FC (3 floats), +0x18B0 (3 floats), +0x1AE4 / +0x1AE8
  (speed) and flags +0x8DC-+0x8E4. Which keeps the last surf angle is not confirmed: the menu shows them live.
- Link's Havok / ragdoll ("soul") position: not confirmed statically (found later: see "Soul view"). "Link positions (live scan)" lists every float
  triple near the cached position in his actor and the objects it points to, with offset chains.

Menu additions: Item editor (Plus on the inventory grid): weapon / armour changer, D-pad and keyboard-window names,
modifier bits and value, move within the category or a whole tab; every change ends with the game's
updateAfterAddingItem. Spawner: Compendium A, or Spawn actor with any ActorInfo name (D-pad or keyboard window).
Map page: respawn points, stage start, override, save position, horse positions, map markers, object origins
(decode/objects), inspect the nearest, Plus twice warps. Flags (live), Event flows (decode/events.json), Save editor
(game_data.sav values only, backup first).

Not done: 3D collision / origin overlay (needs the camera projection; Havok parsing research is in
tools/botw-havok-research), drawing on the game's own Minus map screen, loading other maps (shrines, Divine
Beasts: needs the stage change call), and which event flows are loaded right now.

## Round 3: pages instead of lists, map tiles, world view, flowcharts

- Spawner fix: `memory.scratch` blocks live in Cemu's private system heap (0x0E000000 CEMU_AREA), which the memory guard
  refused ("unmapped or emulator-private memory"). GuestMemory now allows exactly the blocks handed to the calling
  script (`AllowRange`), removed again when the script stops; the host test allocates in the private region.
- Item editor is a form in the inventory page (Plus): durability, weapon/armour changer with a picture picker, name
  with an on-screen keyboard, modifier bits and value, place and tab. Spawner is a form in the compendium (Plus):
  count, distance, spawn selected, spawn by typed name. botw/form.py holds the form, keyboard and picker.
- Map page draws the game's own map: UI/MapTex/MainField BC1 tiles (format 0x431), 12 x 10 tiles A-K, Z by 0-9, each
  1000 x 1000 units from (-5000, -5000); MapTex2 (200 px) zoomed out, MapTex1 (560 px) zoomed in. Checked against
  Hyrule Castle and Death Mountain. Decoded to decode/maptex.
- Player page: live position, respawn and horse data every frame; hearts through the actor's life field (offset read
  from the getter at actor vtable +0x2BC that PlayerInfo::setLifeForPlayerActor 0x02D49A0C uses), max hearts,
  stamina, rupees, mons (game data flags), warp to typed coordinates.
- Event flows page: decode.py writes decode/eventflows (935 flowcharts via tools/evfl-master); list with search,
  chart per entry point with sub flows followed.
- Save editor page: slot tabs, search, value form, write with backup (tested on a copy of slot 0). Removed later
  (redundant): botw/savepage.py and botw/flags.py are gone.
- World view page + per-frame drawing: object origin spheres, trigger areas (Area / tag Shape from placements),
  labels, inspect the centre object, and collision (decode.py --collision: StaticCompound MainField triangles per
  shape kind). View matrix = sead::LookAtCamera +0x00 (vtable after the data on the Wii U); the field of view is
  searched near the camera (angle followed by its half-angle sin, cos, tan), else the page's value.
- Shield surf candidates removed from the menu: they were not confirmed and looked wrong in game.
- Not done: loading other maps (shrines, Divine Beasts; the stage change request is not found yet), live loaded
  event flows, drawing on the game's own Minus map screen.

## Round 4: combos, scene change, events, flags in RAM, world view types, Move Link, free camera

Addresses (USA v208, Ghidra):
- Demo_ChangeScene (EventSystemActor, vtable 0x1002A5D0, constructor 0x02138574): params FadeType +0x28,
  WarpDestMapName +0x2C, WarpDestPosName +0x34 (loader 0x02138848); base StartType +0x10, EvflName +0x14,
  EntryPointName +0x1C (loader 0x021399F4). enter 0x0213869C fades with 0x02C345AC(&type); calc 0x021387CC waits for
  the fade, sets the event to play after loading with 0x02C2D878(&EvflName, &EntryPointName) (no EvflName: the
  loading kind Field / WarpMarker / Remains / CDungeon_Tower, 0x02139DB8) and calls 0x0338C5FC(&map, &pos,
  StartType, 0), which jumps to the scene change callback RootTask::calc installs (0x02C3BDB0 -> 0x02C3A6C4).
  Strings are sead::SafeString {text, vtable 0x10263910}; maps are "Folder/Map" (MainField/D-6, CDungeon/Dungeon000,
  MainFieldDungeon/RemainsFire, AocField/A-1). The 42 Demo_ChangeScene calls in the event flows are the presets.
- Event call: 0x02DDF744(actor or 0, &flow, &entry, bool, bool) -> bool (EventMgr), as 0x030480C4 starts Demo042_1.
- Link teleport: 0x02D377BC(player, Matrix34f*) copies the matrix to player +0x1208 and sets +0x8D4 | 0x80; the
  respawn manager (0x02C1E504) uses it. Move Link calls it every frame.
- Free camera: a patch hook (absolute writes of eye / target / up) on the LookAtCamera's doUpdateMatrix, found at run
  time from the camera's vtable (+0x30): the virtual whose code loads this+0x34, +0x40 and +0x4C.

Menu: open / close is D-pad Down + L + right stick click (hold L first: D-pad Down does nothing while L is held, so
the cursor stays put). Combinations while the menu is closed: Down + L + R + X Move Link, Down + L + R + B free camera,
Down + L + R + ZR + B / A / Y / X unload radius / area / only the generation group / names of the centre object; when
two fire together the superset wins. Removed: Pictures row, Flags (live), Saved positions, Link positions (live scan),
Inventory list and Player (list) folders. New pages: Scene, Flags (RAM). Options: menu size / rows / width / position,
Watches panel, input display (BotW style), button combinations; saved to <scripting data>/botw/settings.json.
Inventory: A always opens the item editor; watches at the bottom of the details; items with names that are not
Weapon_ / Armor_ but are in ActorInfo (torches, branches...) are editable. World view: colliders without terrain,
radius up to 5000, show-through-terrain toggle (off: hidden behind the decoded terrain via mesh_occluder), origin
types with colours and toggles, names in the same colours, trigger shapes coloured by kind and green while Link is
inside (geometric test on the placement shape, not the game's own state), respawn / save / horse points as discs and
pillars, shrine entrance cylinder (100 m XZ) and elevator unload radii (64 / 528 / 1500 m), inspect shows the
generation group's unload radius (largest traverseDist of the objects linked together; decode.py now keeps link
targets as the 8th object field). Not done: colliders of live (moving) actors (needs the BaseProcMgr actor list),
Link's soul (physics body) position and the shield surf tilt (still not identified).

## Round 5: live actors, game state, map-unit mode

- BaseProcMgr (*0x1047C244) process lists (0x0378EC20, 0x03791FCC, 0x037920D8, 0x0379201C): +0x64 job count,
  +0x68 job groups of 0xC0 = 8 priorities x 2 sead lists {prev, next, count}; node {prev, next, proc}, the list ends
  at its head. Process vtable at +0xE8. botw/actors.py walks every job and keeps each process once.
- Found at run time (botw/actors.py; to be confirmed with scripts/probes/botw_probe.py, which writes
  <scripting data>/botw/probe.json): Link's actor matrix (3x4 whose translation is PlayerInfo +0x4C), per actor class
  the paths (up to 3 pointers) to hkpRigidBody objects (signature: +0x18 == body + 0xE0, +0x1C == 0, shape at +0x10;
  transform columns +0xF0/+0x100/+0x110, translation +0x120), the map object HashId offset (two actors must agree).
  Shapes by hkcdShapeType byte at +8 (sphere, cylinder, box, capsule, convex AABB, list, convex translate/transform).
- Stage: 0x02DA7DB4 stores the scene change folder in *(0x10463F64) + 0x11C (FixedSafeString); botw/state.py reads it,
  takes the map name from the object's other FixedSafeStrings, and the MainField section from Link's position.
- World view: "Objects from" radius / unit (the whole MainField section, shrine or dungeon), loaded check (objects
  without a live actor are dimmed; inspect says which actor), live actors (markers and * names, moving ones
  included), live colliders (rigid body shapes every second frame, nearest 48 actors). Everything pauses while
  loading; a stage change resets the world view, live actor caches, flag lists, Move Link and the free camera.
- Checked in game with scripts/probes/botw_probe.py (F-2, Great Plateau): 613 processes, 508 actors; name = FixedSafeString at
  actor +4 (text +0x10); matrix +0x1F8 (copy +0x1568); map object HashId +0x408 (479 actors matched to placements);
  hkpRigidBody signature is collidable.m_motion (+0x18) == body + 0xF0 (the motion state), parent (+0x1C) 0; Link
  has 4 bodies (capsule), plants spheres / boxes. Cemu puts the game's heaps at 0x6A000000 - 0x72000000, so pointer
  checks accept up to 0xC0000000.

## Round 6: last valid ground

- Link's last valid ground is the player actor's +0x1D14 (copies +0x1D20, +0x1D34; set in 0x02D5A948 with PlayerInfo's
  position history ring at PlayerInfo +0x78 {buffer, capacity +0x7C, head +0x80, count +0x84}, 12-byte points).
  Checked with botw_probe.py: jumping off a ledge, +0x1D14 stops while Link falls (the ring keeps following him), and a
  save made mid-air wrote PlayerSavePos within 0.2 of it ((-572.41, 247.34, 1698.49) vs (-572.58, 247.39, 1698.56)).
- Vector flags: their CRC32 is not at the documented offset on the running game (PlayerSavePos and the horse flags
  were never found); game.flag_address now finds each kind's hash offset from the first flags of its table.
- Horses: no ground field known; botw/ground.py keeps the horse's position whenever its height is steady.
- Player page: last valid ground circle (green on the ground, orange and left behind in the air, with a line down from
  Link), horse ground circle, save position and horse position markers (moved from the World view page).
- Everything that sets or uses Link's last valid ground (found by scanning U-King.rpx for +0x1D14..+0x1D3C accesses,
  see botw/ground.py for the details): the per-frame updater FUN_02D635FC (called from the player update FUN_02D64980;
  on foot = Link's position, riding = a ray cast down from the horse only on frames where its foot checks pass, moving
  platforms in platform space at +0x1D34, a one-shot forced point at +0x1170/+0x1174/+0x1180, pending scene change
  0x104698F8 + 0x37E, a map grid of no-update cells at 0x1046D688), the Great Plateau fallback in FUN_02D164E8
  ((-1021.7, 253.3, 1792.6) outside x -1600..-350 / z 1400..2400), the player reset 0x02D5A948; FUN_02D633B8 writes
  PlayerSavePos from +0x1D20 (the previous frame's point) every frame saving is allowed; FUN_02D6DBF4 respawns Link (and
  his horse) at +0x1D14; PlayerInfo::getLastSafePos 0x02D4A1C8 returns it. +0x844 & 0x20000 = the point may update
  this frame (the circle's colour). Correction: on foot the point follows every frame; only riding is intermittent.

## Round 7: ground under Link

- decode.py --collision now also writes decode/collision/MainField/<quarter>/ground.z: every static triangle with its
  Havok material word and collision filter, plus an 8-unit X/Z grid (format in decode.ground_file).
- Material word = ksys::phys MaterialMask: bits 0-5 material (enum string at 0x102B29D0), 6-9 sub-material (per
  material, from Bootup.pack Physics/System/PhysicsSubMaterialTable.bphyssubmat), 10-14 floor code (0x102B2B64),
  15-19 wall code (0x102B2BF4), bits 23 / 28 flags. Checked: tree capsules are Wood with TopBroadleafTree /
  TopConiferousTree floors; open ground is mostly Stone 0x2, Wood 0x7, Grass 0x6 with sub-materials.
- botw/groundinfo.py finds the highest triangle at or below Link's feet + 1.5 (header-only reads of the section's
  quarters, then the one quarter under him loaded). Player page: material / sub-material, floor / wall code, word,
  triangle (quarter, index, shape kind, filter), normal and slope, height; "Ground triangle under Link" draws it.
- Not covered: actors Link stands on (bridges, platforms, boxes), water surfaces and shrines / dungeons (their
  collision is not decoded). The player's own ground-contact data is not mapped (its vtable +0x41C returns 0; the
  horse's returns a contact struct: flags +0, point +0x160).

## Round 8: game data flags, stamina, locks

- Game data flags never resolved in the running game: the TriggerParam the game's getters use is **(GameDataMgr + 0x710)
  (0x02E146A4; +0x700 is the other one), not +0x70C. With that the Flags (RAM) page names all 42,025 bool flags and
  the Player page reads every flag (hearts, max hearts, stamina max, rupees, mons, korok seeds, PlayerSavePos).
  A flag's hash is read through vtable (+0) slot +0x14 and its value through slot +0x8C (binary search 0x03208CD4,
  getS32 0x03234B08); game.parse_getter / flag_layout follow those getters when their code is simple loads.
- Stamina: current = PlayerInfo +0x68 (read 0x02D49DC0, written 0x02D49D70 by the update FUN_02D90A74), maximum =
  player +0x1324 (0x02D49E9C / 0x02D49E88). PlayerInfo +0x6C: probably the extra stamina (unconfirmed).
- Menu combination: D-pad Down + L + Plus; Down and Plus are inert on pages while L is held, and holding Down + L with
  the menu closed holds the game's input so Plus does not open the game's pause menu.
- X locks: Player page fields (Form.locks, applied every frame even with the page closed) and bool / s32 / f32 flags on
  the Flags (RAM) page (the menu's own locks).
- Checked in game: locking Stamina (PlayerInfo +0x68) with X keeps it full while sprinting.

## Round 9: repairs, Scene StartPos, Actor viewer, live event panel
- Repaired after the later sessions: spawn equipment (`Session.spawn_params` read an undefined name), labels were drawn
  with Object names off and hidden for anything nearer than 50 m (a depth test), key items refused by ActorInfo.
- Scene page: every StartPos of CDungeon, MainFieldDungeon and AocField from decode/static_folders.json (no longer
  Entrance_1 only).
- Actor viewer page (botw/actorview.py): live actors by distance; position written to the actor matrix
  (+0x1F8, translation +0x0C/+0x1C/+0x2C) and each rigid body (+0x120), "Hold here" rewrites it every frame;
  scale +0x274/+0x278/+0x27C; free camera on the actor (FreeCamera.look_at) and following it; Link to it.
- Live event panel (botw/eventpanel.py): EventMgr *(0x1046D3AC); running event +0x175B0 (0 = none, FUN_031CA674);
  event +0x34 flowchart file SafeString, +0x04 flow count, +0x0C flow array, +0x184 stack of flow indices (bytes),
  +0x18C depth (current = array[stack[depth]], FUN_031CB354); flow +0x08 flow name, +0x54 entry name
  ("[evt:%s<%s>]", FUN_031D3C64), +0x234 steps. 0x1046D3D0 / 0x1046D3D4 hold the flow only during its update.
- Checked in game (round 9b): item changer sword -> bow -> shield (the game's own inventory and its "Change Shield"
  tip agree); Event flows tabs Flows / Running / Demo calls; the Running tab reads 100enemy<Active_Talk> and right
  stick click ends it through EventMgr's end-all (FUN_031CA080(EventMgr), the call the respawn sequence makes; it
  marks every event's current flow finished via FUN_031D80EC); the pinned panel draws over the game.
- Actor viewer moves actors through the game's Actor::setTransform (0x03798AE8(actor, Matrix34f*, scale or 0):
  +0x1F8 and the home matrix +0x22C); a plain matrix write is put back by the game the next frame.
- Free camera: BotW's LookAtCamera vtable is 0x1028BFC0; its doUpdateMatrix (vtable +0x24) is 0x030BF280, called from
  FUN_0318FF5C. It reads eye/target/up through r30 (mr r30, r3), so the finder now accepts any base register and
  psq_l / addi. Installing the hook drops all recompiled code, which took longer than a script's 250 ms frame; Cemu
  now gives that time back to the script (Scripting.cpp InstallHookUntimed), which needs a rebuilt Cemu.
- BotW Menu window: removed later (2026-12-12) with its page buttons and button presses; the keyboard window for
  names is opened from the editor pages.

## Round 10: menu combo, panels, installation defaults, Change to tabs
- Menu: L + R + left stick click (combos.py; a saved Down + L + Plus or Down + L + right stick click is treated as an
  old default and replaced). While the menu is open every other panel is hidden (input display, ground panel, event
  panel, flag feed, object / live actor info); a panel being moved from Options is the exception.
- Options (global): Ground panel / Move ground panel, Flag feed / Move flag feed / Flag feed rows (1-30) / Flag feed
  seconds, Object info panel, Live actor info panel. The flag watcher page keeps only what it watches.
- Installation defaults: botw/data/defaults/settings.json and flag_watch.json (taken from the author's settings) load
  when <scripting data>/botw/ has no saved file. BOTW_NO_DEFAULTS=1 skips them (the tests set it).
- Item editor: "Key item" merged into "Change to", whose picker has L / R category tabs: Weapons, Bows, Shields,
  Arrows, Armor, Materials, Food, Key items (game.item_kind; sorted by sortKey like the game). Materials are
  Item / CapturedActor actors with sortKey 30000-39999 (rupees, dye bottles and world arrows have sortKey < 0 or 0
  and are left out); food is CookResult or Item with sortKey 60000-69999 (50000-59999 are key-item-like: photos,
  seals, Korok seeds). The Tab field reads a material next to shields as Materials.
- Event panel: the history rows are gone; "New events" says whether EventMgr takes a call now (FUN_031C80B4: blocked
  while +0x174B7 is set by the respawn sequence or flag 0x20000 of +0x175D0; with an event running only a call that
  outranks it). Each flow shows its player's phase: flow +0xE0 is made by the factory at EventMgr+0x175B8
  (FUN_02DC9D54 -> FUN_02DCF780, vtable 0x101ED734 at +4); +0x18 is the phase that FUN_02DD7E78 names from the game's
  table at 0x101ECED8 (Idle, Loading resources, Setup, Playing, Removing, Restoring, Ending, Continue); +0x5C holds
  that name.
- Current node (found in game with scripts/probes/event_probe.py, read-only): flow +0xE8 -> +0x08 -> +0x04 is the flowchart
  runner; runner +0x184 is the head {prev, next} of the list of nodes being run, each {+0 prev, +4 next, +0x1C u16
  flowchart event index}. Demo480_0<Matome_Zenhan> went 20 (GameROMPlayer.Demo_PlayerWait), 13 (Demo_WaitFrame 30),
  26 (a caption message), the indices of decode/eventflows/Demo480_0.json. The panel and the Running tab show it as
  "Doing: Event85 Action: EventSystemActor.Demo_WaitFrame (Frame 30)" (more than one row inside a fork).
- New events, Link's part: after EventMgr's own checks, FUN_031C7F7C refuses every event that is not marked
  is_startable_air (string at 0x102910EC; priority 500 calls skip it) when Link's event starter says no:
  EventMgr +0x174A4 = the player +0x838, whose vtable +0xB4 is a thunk (0x02D58C04, r3 -= 0x838) to FUN_02D32FDC
  (no while in the air / swimming / climbing / hit...: +0x8E0, +0x8E4, +0x894, +0x8DC, the on-ground bit +0x8EC & 1
  and several virtuals). That check is read-only, so the panel calls it (memory.call) every 15 frames and shows
  "blocked: Link can't start events now" when it answers 0. Seen in game on the pause screen.
- Text: label / value rows share the line (theme.Style.pair: the shorter side keeps its whole width), form notes
  shrink to 12 px before they are cut, compendium names shrink to fit their cell, the page status takes what the
  title leaves, save paths show their end (".../80000001/0/game_data.sav"). Brighter DIM / FAINT, more opaque
  panels; a dark shadow (theme.SHADOW) under text drawn over the game (panels, feed, toasts, Watches, labels).
  Text audit: tests TextAudit walks every page and tab with the real decode folder; in game, create
  <scripting data>/botw/text_audit.on and botw_menu writes what overflows to text_audit.json.
- Inventory > Sheikah Slate tab (pages.SLATE): the map (IsGet_PortableUnit), paraglider (IsGet_PlayerStole2) and the
  runes and their upgrades (IsGet_Obj_RemoteBomb / Lv2 / Ball / Cube / Ball2 / Cube2, Magnetglove, StopTimer / Lv2,
  IceMaker, Camera, SheikSensor / Lv2, PictureBook, Album, AmiiboItem, SheikPadLv2, Motorcycle, WarpDLC). A toggles the
  bool flag (byte at flag +7). Icons are the item icons (decode/icons); the map, sensor, compendium, album, slate
  upgrade and medallion have none there (their pause-menu art is in Layout/Common.sblarc bflims) and get a badge.
- Flag watcher: decode/flags.json is read 30 frames after the script starts, alone in its frame (on the first frames it
  pushed the script over its 250 ms budget).
- Item editor: values and the modifier value go up to the s32 limit (2147483647; armour dyes above 15 untested); A on
  a number field types it. Items are no longer refused as damaged for a value above 1,000,000.
- Flags are written through the game's setters so the save keeps them (a plain write is lost on reload):
  FUN_0321095C bool / FUN_03210A70 s32 (TriggerParam, value, index, check permission, force) and FUN_032118F0 f32
  (value in f1). They call FUN_03210780, which records the change. The by-name wrappers are FUN_032163CC / 03216440
  / 032164B4. game.set_flag is used by the Sheikah Slate tab, Flags (RAM) (A, edits, locks) and the Player page.
- Facing arrows: PlayerSavePosAngleYDegree (f32, degrees) at the save point; the last valid ground's facing is player
  +0x1D2C, an s32 binary angle (2^32 = a full turn) that FUN_02D633B8 saves a frame late from +0x1D30. 0 deg faces
  +Z, 90 deg +X. Drawn in the world view (save diamond and ground circle) and on the Map (Save and the new Ground
  point); the ground panel lists both. Checked in game: the ground facing equals Link's facing while he stands.
- World view, stale shapes: unload() now forgets the trigger / bound rows (load_areas put them back after a feature
  was switched off); reset() (a new stage) clears every mesh; loading screens hide the meshes; a new script run clears
  what the last run left in the overlay; and every frame sweep() empties each mesh group whose feature is off
  (worldview.SHOWING tracks the groups that show something).
- Map objects and live actors: an actor that belongs to a shown map object (same hash) gets no marker or name of its
  own: the object's name gets a "*" and a line goes from its origin to where the actor is now when it moved; the live
  panel is skipped when the object panel shows the same actor. Names never overlap (WorldView.take_place, nearest
  first). The World view page shows sub-options only under switched-on features; actor search and timings are behind
  "Debug details".

## Round 11: one info panel, collider roles, trigger kinds

- **Body roles.** A live actor's hkpRigidBody keeps its ksys RigidBody in userData (+0x0C); that object's +0x64 points
  to a SafeString with the body's name from the actor's physics file. Seen in game (scripts/probes/body_probe.py): `Body`,
  `BodyContact`, `Tgt`, `TgtContact`, `AttackCommon`, `ChemicalObject`; Link's and the camera's bodies have none.
  `actors.body_role` sorts them into attack / target / push / chemistry / other (`BODY_ROLES`). The collidable's
  filter info (+0x2C) holds the contact layer too, but its bit layout is not settled, so the names are used.
- **Live colliders** are coloured by role, and each role can be switched off (World view > Live colliders);
  "colour by shape instead" brings back the old shape colours. The stats panel counts bodies by role.
- **Trigger areas** are sorted into kinds (`AREA_KINDS`: event, warp, location, music, weather, culling, air walls,
  other areas, other tags), each with its own colour and switch. The old table matched `Area` before `AreaCulling`,
  so culling areas were drawn pink. The static Colliders layer is now coloured by shape kind.
- **One info panel.** The object panel and the `live:` panel are merged (`WorldView.draw_panel`): whatever is nearer
  the screen centre, a map object or a live actor, gets the same rows (name, position and distance, type and hash,
  unload distance, shape and contact, actor address and vtable, body names, params or ActorInfo profile). A map object
  whose actor is loaded shows both in one panel. Menu > "Live actor info panel" is gone; "Object info panel"
  switches the one panel.

## Round 12: saved flags, live combos, map-wide air walls, near plane

- **Two flag buffers.** GameDataMgr +0x6FC is a TriggerParamRef {TriggerParam** mParam, TriggerParam** mParam1,
  check +0x704, propagate +0x705, once +0x706}; +0x70C is a second ref to the same pair (check +0x714). The game's
  setters (FUN_0313b9e8, the inventory's saveToGameData through FUN_02e179e0) write *mParam (buffer A, compact
  {vtable, info, value} flags, at 0xA0000238 in game) and copy to *mParam1 only when propagate is set (it is 0).
  The getters read *mParam1 (buffer B, **(+0x710)). The menu used to write B only, so a change showed in game and was
  gone after saving and loading. `game.set_flag` now calls the setter on both (same index: both tables hold the
  same flags in the same order). Checked in game with scripts/probes/gdt_probe.py: IsGet_Obj_RemoteBomb (index 4215)
  changed in A as well. The old Flags folder's rows write through set_flag too, and an inventory list edit now runs
  updateAfterAddingItem (PorchItem_* flags) like the item editor does.
- **Map-wide unit.** MainField__DistanceView (world-edge air walls such as 0xF760AB15, 5000 x 900 x 25 at
  (0, 900, 4000); big Areas; weather tags) belongs to no section, so the world view never loaded it.
  `World.objects_near` now includes it, a row counting as near when its shape (scale turned by its yaw) is.
- **Near plane.** src/scripting/MeshProjector.cpp clipped everything closer than 5 m to the camera (kNear); it is
  0.1 m now, as in the scripts' projection. Needs a Cemu rebuild. Names and the centre pick now take the objects and
  live actors nearest the camera (the free camera too), not the nearest to Link.
- **Combos on live actors.** Focus, isolate and unload radius act on what the info panel shows: a map object (as
  before) or a live actor that is no map object (focus / isolate show only it; the unload ring is its ActorInfo
  traverseDist around where it is now). Focusing or isolating hides the other live actors (markers, names,
  colliders) too. The "area of the centre object" and "names on / off" combos are gone (the area shape stays a
  World view switch).

## Round 13: camera actor, trigger names, filled volumes

- GameRomCamera (the game camera's own actor, two bodies at the eye) is never drawn as a live actor.
- Trigger area names were only drawn when no map object was shown; now the nearest areas (to the camera) are named
  together with the map objects, in their trigger kind's colour.
- "filled" (World view, under Trigger areas and Live colliders; one setting) also draws trigger areas and live
  colliders as see-through triangles in their colour (mesh group 11; the ground triangle moved into the ground
  markers' group 10 to free it). Live collider fills are built once per body transform, like their lines.

## Round 14: spawn / despawn combos, generation group combo

- Combos: generation group (isolate) is D-pad Down + L + R + ZR (a saved Down + L + R + ZR + Y moves to it); the
  unload radius combo is gone (still a World view switch). D-pad Down + L + R + Minus despawns, + Plus spawns.
  L + R held with the menu closed already holds the game's input, so Plus / Minus do not open the game's menus.
- **Despawn**: BaseProc::deleteLater is FUN_0378A374(proc, reason): it returns 0 when the proc is already deleting
  (state byte +0x54 == 3, or bit 0 of the state flags +0x64), sets that bit through the state flag setter
  FUN_0378A1B8(proc, bit) (lock BaseProcMgr +0x80, atomic OR) and calls the proc's vtable (+0xE8) slot +0x5C
  (onDeleteRequested). Found with scripts/probes/code_scan.py (atomic OR sites: lwarx / dcbst / ori / stwcx.) and Ghidra.
  The combo calls it on the live actor of what the info panel shows; Link, EventSystemActor, SignalFlowchart and the
  GameRom* system actors are refused. A map object can come back when its area reloads.
- **Spawn**: the info panel's map object is created at its map place through ActorCreator (calls.Spawner): position,
  yaw, uniform scale, and the EquipItem* / ArrowName it carries. It is a new actor without the placement's hash.
- Map object markers are now built within ~6 ms per frame (the build hit Cemu's 250 ms script budget in game with a
  large radius).

## Round 15: free-camera spawn combos, body / surf angles, pause screen research

- With the free camera on, L + R + Minus despawns and L + R + Plus spawns (the D-pad Down combos still work).
- **Body angles** (botw/body.py, Ground panel, Player page "Body facing / moving arrows"): from a 30 s recording of
  shield surfing (scripts/probes/research_probe.py): player +0x19D4 is the body's facing yaw in degrees (always equal to the
  matrix yaw); +0x19E4 changes only on the shield (-25 .. +33 seen; called "surf lean", unconfirmed); the matrix
  pitches / rolls with the slope while surfing (0 on foot). The movement direction is taken from the position every
  4 frames (+0x1B94 / +0x1B9C look like a direction but did not follow the movement); drift = facing - moving.
- **Pause screen** (not built yet): of the 6 MiB of data / bss and three managers, 16 words differ between the
  running world and the pause screen (four presses, consistent). BaseProcMgr +0x118 goes 0 -> 0x007F0000 (job groups
  16-22: likely the groups that stop updating) and +0x110 0x100 -> 0x101; also 0x1046F57C 0 -> 1, GameDataMgr +0x738
  0 -> 2. Clearing +0x118 while the pause screen was open (scripts/probes/pause_test.py) stuck (the game sets it once), but
  the pause screen shows a blurred still of the world, so whether the world ran could not be seen.

## Round 16: stored shield-surf angle, live pause screen

- **Stored shield-surf angle** (Player page, left column and the "Shield surf angle (stored)" / "Clear stored shield
  surf angle" fields): player +0x1B94 (Vector3f, flat). Found by recording a surf: it was 0 before, set while the
  shield touched things, and kept after the surf ended. A code scan for loads / stores at +0x1B94 (scripts/
  code_scan.py) led to Link's surf code FUN_02D858D0: when the shield's contact passes its tests it stores the
  reversed contact direction there and sets bit 0x10000 of +0x894; its other path writes the reset value (0, 0, 0)
  from 0x10549DD0. Shown as a yaw (atan2(x, z)); setting it writes (sin, 0, cos); clearing writes zeros and drops
  the bit. That this is the value behind the skew / snap glitch is the working theory: set an angle and surf to
  check it. The Ground panel body rows from round 15 are gone (the body arrows stay on the Player page).
- **Live pause screen** (Menu > "Open live pause screen", "Live pause screen (always)"; botw/livepause.py): the pause
  screen sets BaseProcMgr +0x118 = 0x007F0000 once when it opens (+0x110 low byte 1 while it is up). Writing 0 there
  leaves the screen up and the world running: Link's player object changed 2 words per 30 frames on the normal pause
  screen and 21-30 with the mask cleared (scripts/probes/world_motion.py), checked in game through the Menu action. The
  action closes this menu, presses Plus for the game and clears the mask for that one pause screen; the next one
  pauses as usual (checked). The Old Korok's Demo_OpenPouchAddStockNum opens the same screen (state
  "::StateID_AddStockNum", next to "PauseMenu_00" in FUN_02FF7FDC); its action class is only a hash in this build,
  so its call was not traced.

## Round 17: live pause screen, the game's own way

- With the Old Korok's pouch screen up (snap_now.py), every word that differs between the running world and the
  pause screen had its running value except 0x105A46F8 / 0x105A4BF8 (2: the screen is up). So that screen never
  asks for the pause.
- The pause manager (requests at 0x105296B4 {on +0, off +4, now +8}, one bit per kind 0-9; applied every frame by
  FUN_02E35A34 -> FUN_02E352DC): empty -> not empty freezes far more than the job mask (FUN_02E350FC: BaseProcMgr
  job groups 0x7F via FUN_0378F1B0 = +0x118 0x007F0000, +0x113 = 1, FUN_037FFEC0(*0x1047C3D8, 1), Awareness,
  Attention, *0x1047B444 +0x6B4, EventMgr +0x1752C | 2, effects, a graphics flag); not empty -> empty undoes it
  (FUN_02E34F90). The pause screen asks for kind 1 (now = 2); 0x1046F57C follows (FUN_02E3596C).
- botw/livepause.py now asks for kind 1 to be turned off (0x105296B8 |= 2) as soon as it is on, so the game's own
  unfreeze runs; round 16 only cleared the job mask and left physics, Awareness, Attention ... paused.
- Checked in game (scripts/probes/world_motion.py, every 30 frames): Menu > Open live pause screen -> the pause screen
  is up with pause kinds 0x0, 0x1046F57C 0, job mask 0, world pause byte (*0x1047C3D8 +0x40) 0 and Link's player
  object changing 105-136 words; the game did not ask for the pause again over 10+ s. The next Plus pause screen:
  kinds 0x2, state 1, mask 0x007F0000, world byte 1, 2 words (a normal pause).

## Round 18: live pause screen with the live world behind it

- Round 17 let the pause start and then asked for it to end; the world ran, but the screen kept the dark backdrop it
  draws once a pause has started. The Old Korok's screen never asks for a pause.
- What asks: the UI manager (*0x1046BDD8). FUN_03058688 (called each frame through FUN_0307104C): when its state
  (+0x40808) is 3 it asks the pause manager (FUN_02E34E28(mgr, &kind, on)) for kind 1 (2 when the mode +0x40804 is
  3 / 4) unless bit 0x2 of +0x40814 is set; state 5 asks for it to end. FUN_03049C68 clears bits 0x1 / 0x2.
- botw/livepause.py sets that bit (armed: for the next pause screen; always: kept set, the game clears it when a menu
  closes). Checked in game: with the bit set, Plus opened the pause screen with no pause kind on (0x105296BC 0),
  the flags went 0x9000002 -> 0x9000006 while it was up, Link's saved position kept changing and the live world was
  behind the menu. The cancel of round 17 stays as a fallback.
- Seen in that test: the screen's 3D Link (PauseMenuPlayer, which exists and calcs, state 1) was not drawn; setting
  the freeze's graphics flag (*(*0x1046F428 + 0x1F0) + 4 bit 0) did not bring it back during the test (reverted).
  Not checked against the Old Korok screen, which showed it.

## Round 19: hide the pause backdrop

- The blur / darkening behind the pause screen is its own screen, PauseMenuBG_00 (type 29). Screen manager
  *0x1047E650: +0x14 count (99), +0x18 array of screens by type; names at 0x1047B24C (FUN_036097EC name -> type);
  a screen's name SafeString at +0x78, its type at +0x74, vtable at +0xC.
- The u16 at +0x96 of a screen: 0x200 on screens being drawn (PauseMenu_00 0 -> 0x200 when the pause screen opened,
  AppMap_00 0x200 -> 0); PauseMenuBG_00 keeps 0x200. Held at 0 (scripts/probes/pause_test.py), the pause screen was drawn
  straight over the world with its 3D Link; written back to 0x200 it was as before.
- Menu > "Hide pause backdrop" (botw/livepause.py) holds it at 0 and writes the game's value back when switched off.

## Round 20: live pause screen that closes on its own

- Reported: after a normal pause or a quick menu, the live pause screen sometimes closes at once, and the script then
  kept the no-pause bit, so later pauses were live too.
- Open live pause screen now follows the screen: UI flags (+0x40814) bit 0x4 is set while the pause screen is up
  (0x9000000 -> 0x9000004 normal, 0x9000006 live). Once it was up and is gone again (closed by you or on its own),
  or after 120 frames without it opening, the no-pause bit is cleared, so the next pause pauses.
- Likely cause of the close: FUN_03057D74 sends the pause screen 0x6800008 (close) once it is up while flag 0x80000
  is set (and sets 0x100000). Arming now clears 0x80000 / 0x100000 when no pause screen is up. Not yet seen in game;
  world_motion.py logs the UI manager's fields (+0x40800 .. +0x40814) and the pause kinds when they change.

## Round 21: custom shield-surf skew

- Player page: "Shield surf skew (vs facing)" shows and sets the stored surf direction (+0x1B94) relative to where
  Link's body faces (+0x19D4): written as facing + skew. "Keep shield surf skew" keeps it: when the surf code clears
  it the skew is written again, and while Link moves slower than 2 m/s (on foot, not surfing) it follows the facing,
  so every surf starts with that skew and the direction is left alone during the surf (botw/body.py apply_keep,
  run every frame from PlayerPage.apply_locks). "Shield surf angle (stored)" still sets the world yaw directly.

## Round 22: watch anything on the Player page

- R held (Shoulder hold, 15 frames) on the Player page watches the selected field on the right; ZL switches to the
  live rows on the left (D-pad picks a row, a scroll bar when they do not fit), where R held watches that row. Again
  on a watched one unwatches it. A blue dot marks watched live rows.
- Watches are paths ("Player", "info" / "field", label) found again through MENU.resolvers (PlayerPage.resolve), so
  they come back after a restart; their value is read from the page each time the Watches panel is drawn.

## Round 23: the shield-surf snap value is player +0x19E4
- Rounds 19 / 21 guessed wrong: the stored contact direction (+0x1B94) and a skew from facing are not the glitch.
  Recording the glitch (scripts/probes/surf_glitch_probe.py, L + R + Y saves the last 60 s of Link and the shield) showed
  the f32 at player +0x19E4 (degrees): 1.06 at rest, -53.5 while surfing onto a slope, kept at -36.6 after the
  shield was put away (unchanged while standing), and the next surf started from it (-36.45 on its first frame).
- Player page: "Shield surf body angle" edits it (X locks it), "Keep shield surf body angle" writes it back whenever
  Link moves slower than 2 m/s (so every surf starts from it, and the surf itself is left alone), and "Reset shield
  surf body angle" writes 0. The live row turns red when it is more than 5 degrees off.
- The +0x1B94 contact row is gone from the Ground panel's body rows.

## Round 24: the snap glitch is the surf object's stored tilt, not +0x19E4
- Round 23 was wrong: +0x19E4 follows slopes whenever Link moves (running too), and writing it did not change the
  surf. It stays on the Ground panel as "Body lean (+0x19E4)".
- Link's surf physics are their own object: player +0x1328 (physics controller, FUN_03359438) +0x6C, 0x148 bytes,
  vtable 0x102B516C (FUN_0335DCA4, from the "SurfingBody" / "SurfingCharacter" rigid bodies). +0xBC is the ground
  normal under the shield (surf update FUN_0335E468) and +0xC8 the board's up direction; both start at (0, 1, 0).
- Recorded with scripts/probes/surf_body_probe.py: a surf onto a slope left both at (0.345, 0.875, 0.341), 29 deg toward
  yaw 45, after the surf ended; the next surf started from it; a normal shield put-away wrote (0, 1, 0) back. Cutting
  the put-away short skips that reset: the snap.
- Player page: "Shield surf stored tilt" (0-89 deg) and "... tilt direction" (yaw it leans toward) write both
  vectors (X locks), "Keep shield surf stored tilt" writes them back whenever Link is not surfing (+0x1AC4 <= 0.05),
  "Reset shield surf stored tilt" writes straight up. The live row turns red above 3 deg.
- Follow-up: every later surf reset the set tilt, contact or not. The game writes +0xBC as exactly (0, 1, 0) when a
  surf starts or ends (+0x5C bit 0x1, +0x58 going -2 / 1) and when an update finds no contact points (FUN_0335E468),
  and the touched surface's normal on a contact. "Keep shield surf stored tilt" now writes the kept tilt back over
  those exact straight-up values only; any other value the game writes is a contact, and becomes the kept tilt (the
  glitch's own storing). A perfectly level, axis-aligned floor also gives exactly (0, 1, 0), so touching one does
  not store "level".

## Round 25: flag names load a part a frame
- In game the flag watcher's one-go read of decode/flags.json (2.9 MB, ~55 ms alone) ran past the script's 250 ms
  frame budget (TimeoutError), and LazyJSON had already marked itself loaded: flag names stayed empty until the menu
  restarted. LazyJSON.load_step now parses about 300,000 characters per call, split between entries (10 steps, the
  slowest ~17 ms), and is marked loaded only once all of it is in; the watcher calls it once a frame. load() still
  reads the rest at once where a page needs the names right away.

## Round 26: the stored skew is the surf object's +0x18 pose
- Round 24's +0xBC / +0xC8 normal is reset to straight up while the game still keeps the skew. Recorded with
  scripts/probes/surf_store_probe.py (Link 0x3000, controller, surf object, its rigid bodies, the shield; D-pad Down marks):
  after a slope surf and an early unequip Link stood rolled 43.9 deg, and the surf object's +0x18 3x4 matrix had its
  up axis tilted 44.0 deg the same way. It kept that after Link stood straight again and after +0xBC went back to
  (0, 1, 0); before the surf it was upright (Identity when made, FUN_0335DCA4). +0x70 and SurfingBody RigidBody
  +0x1A0 hold the rigid body's own transform, which stays upright.
- The Player page's stored tilt / direction now read and write +0x18 (its rotation rebuilt around the new up axis,
  keeping the way it faces; translation untouched), and +0xBC / +0xC8 to match.
- Keep: the game's changes to the pose are turned back, except while the shield touches something (a new contact
  normal in +0xBC, until +0xBC is exactly straight up again): then the game's tilt is followed and kept.

## Round 27: the snap that is left is the board's frozen spin
- With the +0x18 pose held at 0, an early unequip on a slope still rolled Link. scripts/probes/tilt_scan.py (rotations tilted
  5 - 85 deg within two pointers of Link, the controller and the surf object) and scripts/probes/surf_havok_probe.py (every
  frame: Link's matrix, the surf object, both surf Havok bodies) found it in the SurfingCharacter rigid body's Havok
  body (surf object +0x8 -> +0x4): rotation at +0x30C (3 columns of 4 floats), swept rotations at +0x36C / +0x37C,
  delta angle at +0x39C, angular velocity at +0x3DC.
- The early put-away on a slope leaves that body spinning (11.2 rad/s about X recorded), frozen while the surf object
  +0x5C has bit 0x100. Each surf start / put-away (+0x5C bit 0x1) sets its rotation from the pose (0 here), then
  steps it: it turns by spin x step (+0x39C: 0.245 and 0.382 rad = 14 and 21.9 deg), and Link's matrix copies the
  turn the same frame (27.9 and 40 deg after two steps), easing back upright over ~45 frames.
- Keep shield surf stored tilt, an X lock on the stored tilt / direction, and Reset now zero +0x3DC while bit 0x100 is
  set (never while surfing). The Player page shows it as "Shield surf stored spin" (deg a frame at 30 fps, and the
  way it tips the board).
- Follow-up: the spin is its own setting. "Shield surf stored spin" / "... spin direction" on the Player page (deg a
  frame, the yaw it tips the board toward; X lock) write +0x3DC as a level axis, only while the board is frozen.
  Keep holds the spin with the tilt (the game's new one taken only on contact), and Reset zeroes both; the old
  "Keep / tilt lock stops the spin" is gone. "Shield surf next snap (tilt + spin)" shows the pose's up axis turned by
  the spin for one and two frames (recorded snaps took 1.3 - 1.9 frames: a cleared pose at 5.6 deg plus a 6.2 rad/s
  spin gave 26.6 deg).
- Spin limit raised to 3600 deg a frame: a bullet-time surf on a slope can leave 300+ ("skew bounce", which launches Link).
- Player page trimmed: the warp target (Warp X / Y / Z / yaw, Use Link's position, Warp to the target, Teleport to the target) and "Keep shield surf stored tilt" are gone (X locks on the tilt / spin fields remain).
- The game clamps the stored spin at 385.9 deg a frame (202 rad/s): the board's hkMotionState maxAngularVelocity, an hkUFloat8 byte at Havok body +0x3B7 (0x7F; +0x3B6 = 0x5A is the linear one). "Shield surf spin cap" edits the byte (0xFF: Havok's top); its value in rad/s per byte is not decoded beyond 0x7F.
- The cap byte went back to 0x7F: the board keeps a saved motion (Havok body +0x5DC, transform +0x5EC, found by scripts/probes/spin_cap_probe.py looking for the motion-state tail 3F 80 5A 7F) that Havok swaps in when it switches between frozen and active; its cap byte is +0x697. The spin cap field writes both. (The 200 rad/s default is hkpRigidBodyCinfo's, FUN_0407EFCC.)
- hkUFloat8 decoded: FUN_03F76E4C (the encoder the game calls on rigid body +0x19A / +0x19B, max linear / angular velocity) binary-searches a 256-entry u16 table at 0x103FEB30; a byte decodes to the float with bits entry * 0x1000 + 0x3B800000 (entry 0: 0). 0x7F = 202.81 rad/s = 387.3 deg a frame (the clamp measured 385.9), 0x80 = 216.75, 0xFF = 999936. The spin cap field now reads and sets deg a frame through that table (raising picks the step at or above, lowering the step at or below).
- The Player page button "Reset shield surf stored tilt" is now "Reset Skews" (tilt and spin).
- "Only while not surfing" removed: surf object +0x5C bit 0x100 is only set after a shield put-away; after a surf with the shield still out the flags sit at 0x2 / 0x0 (+0x58 0 - 4) for hundreds of frames with the board idle, so the check refused writes while not surfing. The spin is now written at any time (during a surf it changes that surf).
- Player page renames: "Shield Tilt" / "Tilt Direction" (the +0x18 pose: the board's physical tilt while surfing), "Shield Skew (Spin)" / "Skew Direction" (the board's spin, the skew). The "next snap (tilt + spin)" row is gone.
- "Shield surf spin cap" renamed "Skew Cap".
- Shield surf board view (Player page, "Shield surf board (rigid body)"): draws the SurfingCharacter Havok body in the
  world. scripts/probes/surf_shape_probe.py found its hkpRigidBody at Havok +0x21C (vtable 0x10409FA8), so the collidable's
  shape pointer is at +0x22C and the motion pointer at +0x234 (= +0x30C). The shape is an hkpCapsuleShape (vtable
  0x10401B14, type byte 4 at +0x8): radius 0.55 at +0x10, local vertices (0, 0.55, 0) and (0, 0.9, 0) at +0x20 / +0x30.
  The centre of mass (+0x34C) sits 0.725 above the position (+0x33C), the capsule's middle. Drawn: the capsule (red at
  the skew cap), the axes, the spin arrow and arc, the capsule one step of spin on (the next snap), the velocity, the
  pose's up, and a line to Link when the frozen board is elsewhere. Also fixed: WorldView.enabled now counts
  body_arrows, so the body arrows draw when no other layer is on.
- The board view's parts can be shown on their own: while "Shield surf board (rigid body)" is on, indented switches
  under it (Capsule, Axes, Spin arrow + arc, Next snap ghost, Velocity, Shield Tilt up, Line to Link) pick what is drawn
  (WorldView.board_parts, saved as "board_parts" in settings.json).
- Player page "Board Velocity" (m/s, X: lock): the board's Havok linear velocity (+0x3CC), set keeping its direction
  (from still: the board's Z axis, level). The body's max linear velocity byte (+0x3B6) is 0x5A, which the hkUFloat8
  table decodes to 17.36 m/s: Havok clamps the board's speed to that when it steps.
- Link's own Havok physics in the world view (Player page, under the shield surf board: "Link normal physics",
  "Link ragdoll", "Link character controller", "Link body names"; botw/linkphysics.py). Names come from
  hkpWorldObject m_name (hkStringPtr at entity +0x78, low bit = owned), which names every body, unlike the ksys name
  (userData +0x64). Player_Link.bphysics (GameROMPlayer pack in TitleBG.pack) lists the rigid bodies, CharControl
  forms Standing / Crouching / Climbing, Ragdoll Link.hkrg, Cloth Link.hkcl. In memory, from the physics controller
  (player +0x1328): +0x8 the character controller (CCFixedBody form prisms at +0x788 / +0xE58, kept at the origin),
  +0x10 Cleaning / ClimbEndCheck / SurfingCharacter, +0x14 the ragdoll, +0x18 ClimbEndCheckS / ClimbMoveCheck(Back),
  +0x24C SurfingBody / RollingBody, +0x250 Body / Head, +0x254 InDoorSensor, +0x258 Riding. The 15 Ragdoll_ bodies are
  also at player +0x330 -> +0x4 -> +0x118, +0x30 - +0x68. Paragliding has no body: PlayerParashawlGlide is a player
  action moving him with the character controller, and the paraglider actor (PlayerStole2) has no physics.
  Probes: scripts/probes/link_bodies_probe.py, charcon_probe.py.
- Link physics search: memory around the physics controller (lowest to highest address it and the ragdoll list point
  at, +-256 KB, ~1.8 MB) is read 512 KB a frame and searched for hkpRigidBody's vtable, so the bodies show within a
  few frames (the old pointer walk read 3 objects a frame and took about a minute). Bodies kept: named in the file,
  Ragdoll_, or owned by Body's / the ragdoll's owner (ExtendEmitterSensor, anything new: "Other"). Each body has its
  own switch under its group (WorldView.link_parts, saved as "link_parts"). Labels add the body's speed (Havok
  linear velocity, entity +0x1B0) while it is in the world.
- Character controller (physics controller +0x8): three forms by address +0x788 Standing, +0xE58 Crouching, +0x1528
  Climbing (CharacterController Form_0 - 2); +0x1E0 is the form in use (u32 index; scripts/probes/form_probe.py: 0 standing,
  1 crouching), drawn bright with the controller velocity that follows it (+0x1E4, m/s, world; a copy at +0x538).
  The byte at +0x290 is 1 while the controller moves him and 0 while he holds a wall (ClimbBody takes over, the
  index reads 0): then every form is dim and the label says "controller off". (+0x5F4, a shape pointer, stays on
  the Standing prism whatever he does.) Player +0x25C is how far Link moved last frame (m).
- Speed caps (scripts/probes/link_motion_probe.py): all of Link's bodies and the 15 ragdoll bones have Havok max linear /
  angular velocity bytes 0x7F = 202.81 m/s / 202.81 rad/s (the file's 200 / 198.97 through hkUFloat8); RollingBody
  0x75 / 0x68 = 104.38 m/s / 44.00 rad/s; the surf bodies 0x5A = 17.36 m/s (the file says 100 / 200: the game sets
  it). The character controller's own body is capped too: its init (0x03448D34) asks for 100, stored as 0x75 =
  104.375 m/s (docs/BotW/Systems/PlayerSoul.md). Below that, his walking, running, gliding and falling speeds come from his actions.

## Round 28: 30 fps with every Link physics view on

Measured in game with `perf.on` in the scripting data folder (`botw/perf.on`; the menu then writes `perf.json`,
average / worst ms per stage over 60 frames, every 60 frames). Before: 20.5 fps with Link's normal bodies and the surf
board shown. After, with every Link group, body names, surf board and body arrows on: 30.00 fps, script ~4 ms average,
~6 ms worst with the menu closed (link physics ~1 ms, surf board ~0.8 ms).
- Link physics (botw/linkphysics.py): one 0x1C0-byte read per body (vtable, world, collidable, transform, velocity);
  a shape's lines are built once in its body's space and a body's world lines are kept until its transform (Link's
  matrix for the controller forms) changes; the transform runs as C-level map() over arrays (actors.transformed).
  A body whose vtable / collidable no longer match is dropped and the search runs again; there is no periodic rescan.
- The surf board's shape and ghost use the same cached shape lines (worldview.local_shape).
- The Link / ground mesh (GROUP_GROUND) is uploaded only when its lines or colours change; overlay.clear() leaves
  meshes alone, and every overlay.clear_mesh() forgets the last upload.
- The loaded-objects check (on by default) refreshed the live actor list every 20 frames (~9 ms) even with no map
  objects shown; it now runs only when objects are (WorldView.wants_live).
- Menu text: Font.draw appends a string's glyph images to the script's overlay list itself (assets.glyph_sink)
  instead of one overlay.image call per glyph (~80 traced lines each in bootstrap.py). It is used only after one real
  overlay.image call has produced exactly the command it builds, and the list is looked up every call (modules
  outlive a restart and are shared by scripts). Open pages cost 2-5x fewer trace events (Player 109k -> 39k, Map
  63k -> 40k, Inventory 83k -> 46k a frame in the test harness). The Map page is still the heaviest in game
  (~10 ms while open). "world view + panels" in perf.json separates the open page from the world view.

## Round 29: the broken ragdoll after shield surf, unequip, warp

scripts/probes/ragdoll_probe.py (read-only) records the 15 Ragdoll_ bones and the ragdoll objects every frame and writes
ragdoll_<n>.txt when the ragdoll starts or ends. The physics controller's +0x14 object is one 0x2B0-byte wrapper per
ragdoll bone (same order as the body list): +0x54 request flags, +0x5C the hkpRigidBody, +0x260 queued linear
velocity, +0x270 queued angular velocity (applied by the next physics step, then cleared).
- A normal bomb ragdoll queues one launch velocity for every bone (flags 0x41: all bones e.g. (-3.1, 6.6, -8.4) m/s,
  no spin), the bones enter compact at ~12 m/s and the ragdoll lasts ~55 frames; 0x02 is set on its last frame.
- After shield surf + unequip + warp, the start takes the per-bone path (flags 0xC1, bit 0x80 = angular velocity):
  each bone gets its own linear velocity (8-15 m/s, plausible) and an angular velocity of 1e5 - 1.4e6 rad/s, all
  15 parallel (about (0.53, 0.56, -0.65)) and growing down the hierarchy (root 1x, spine 0.6x, legs 1.4-3.4x, arms
  3.7-4x, head 4.8x, wrists 13.8x). Havok clamps them to 202.81 rad/s, one step flings the bones up to 6 m apart at up
  to 202.81 m/s, and the game sets 0x02 on that same frame: the ragdoll ends after 1 frame and the bones stay out of
  the world in the stretched pose. A real start spin is ~1 rad/s (a warped, keyframed ragdoll: flags 0x34C1).
- Source (found, confirmed in game): a stale queued impulse from shield surfing, applied at a stale world point.
  - Link's player physics controller ([player+0x1328]) keeps a pending ragdoll impulse: +0xB4 impulse, +0xC0 the
    world-space point it acts at. FUN_0335D254 stores both; its only callers are in the shield-surf action
    FUN_02CCCFA8 (vtable slot at 0x101D7928, next to the Surfing* / CutShieldRide strings), which takes the point from
    the surf body's transform.
  - The only reader is the ragdoll start FUN_0335C990: after setting every bone's velocity it calls
    RigidBody::applyImpulseAt (FUN_0348C8FC -> motion FUN_034A00E0, which edits the cached hkpMotion and raises 0x40
    and 0x80) on the rolling body and all 15 ragdoll bones with that impulse and point, then zeroes +0xB4..+0xC8.
    Nothing else clears it, so ending the surf by unequipping leaves it queued.
  - After a warp the point is kilometres away, so each bone gets w = I^-1 ((p - c) x P): huge, parallel, and largest
    on the bones with the smallest inertia (wrists). The fit to one impulse at one point matches to 2% (same P for all
    bones: the per-bone linear velocities are v0 + P/m_i).
  - pending_impulse_watch.py run: queued at frame 1356 while surfing at (-4446, 343, -3801), 1 m from Link; still
    there after unequip and warp; consumed by the bomb ragdoll at frame 2308 with Link at (2736, 337, 2142), ~9.3 km away.
  - angvel_probe.py and motion_dump.py are the probes used on the way (motion vtable 0x102CB260: +0x74
    setAngularVelocity, +0x5C setLinearVelocity; request flag 0x80 = angular, 0x40 = linear).
- Fix options: clear controller +0xB4..+0xC8 (or just +0xB4..+0xBC) whenever Link is not surfing, or skip the
  impulse when its point is far from Link (a script can do either: the slot is plain memory read once per ragdoll start).

## Round 30: map collision from game memory, by part and material

The world view reads the map's static collision from the running game (botw/livecollision.py) instead of
decode.py --collision's files (still selectable: World view > Map collision > read from).
- **Where it is.** World 0 of the physics system (*(0x1047C3D8)) has a fixed island with one hkpStaticCompoundShape
  body per loaded layer of each map quarter ("E-7-0_EntityGround_0", ..._EntityTree_0, ...). Havok packfiles are
  loaded in place, so the shapes are read with their file layout; the triangle counts match the decoded files exactly.
- **Terrain heightmap.** Nine "TerrainHeightField" bodies in the same island: four ground ones (vtable 0x1032214C) and
  five water ones (vtable 0x10322224), all over the same terrain object (shape +0x80). Heights come from guest calls
  of their collideSpheres (ground 0x038187B8, water 0x03818B44), 2048 points a call, every 2 m within 96 m of Link.
  The water map has heights nearly everywhere (the game masks dry vertices with flag 0x80 at +6 and lies under dry
  land, up to ~150 m under cliffs), so a point is water where the water is above the ground.
- **Materials.** Meshes: per primitive, the tree's data runs (+0x78) pick an entry of the user data palette (+0x2C);
  other shapes: their user data (+0xC). Terrain: 0x038161F4(ground shape, &point) (terrain texture under the point ->
  material via env +0x638); water: 0x0381855C(water shape, &point) (water type -> Water, Water_Hot, Water_Poison,
  Lava, Water_Ice, Bog via env +0x30D8; env = *(*(*0x1047BF14 + 0x2C0) + 0x4A4C)). One call per point, so these are
  asked on a 4 m grid, 24 a frame, nearest to Link first.
- **Page.** "Map collision (static)" with: refetch now, colour by (shape /
  part / material), legend + what is under Link, a switch per part (terrain heightmap, water surfaces, ground meshes,
  objects, trees, climbable walls, other layers) and per shape kind. "Live colliders" is now "Actor colliders (live)":
  the rigid bodies of live actors, a different thing. Colouring 500k triangles must stay in C loops (map with a dict's
  __getitem__): a Python call per triangle exceeded the 1M trace-event frame budget in game.
- Probes: terrain_material_probe.py (the material calls and tables), terrain_water_probe.py (water above / below the
  ground around Link).

## Round 31: collision drawn in the camera's view only

Map collision and actor colliders are drawn only inside the game camera's view frustum (the sead LookAtCamera's view
and the projection the world view already uses), up to "Collision draw distance" metres in front of it (World view
page, default 300 m; map objects, areas and markers keep Radius).
- **Native.** MeshProjector used to transform, clip and project every primitive of every group each frame and only
  then drop what fell off screen. Now each upload (overlay.mesh, mesh_occluder) is cut into chunks of 64 primitives
  with a bounding sphere (Scripting::ChunkBounds); each frame a chunk wholly outside a side of the projection
  (Gribb-Hartmann planes of rows 3 +/- 0 and 1), behind the eye, or past its group's draw distance is skipped with
  one transform. Occluder chunks are skipped past every group's draw distance. overlay.mesh takes max_distance= per
  group (0 = the camera's). Host test: runtime_host_test "Frustum".
- **Scripts.** worldview.upload passes the draw distance to the map collision and actor collider groups and keeps
  their last upload, so a new distance is sent again without reading or colouring anything. With an older Cemu
  (no max_distance in overlay.mesh) it falls back to drawing them as before.
- Needs a Cemu build (bootstrap.py is compiled in).
- Later: the "read from: decoded files" choice is gone; the world view always reads the map collision from game
  memory (decode.py --collision's files are still used by the Player page's ground triangle, botw.groundinfo).
- Occluder ("show through terrain" off): it is the heightmap, then the ground meshes, cut at Cemu's 2,000,000-triangle
  limit (more raised "Occluder positions must be whole ... (at most 2,000,000)" now and then). mesh_camera takes
  occluder_distance=: occluder triangles past it are not rasterized (chunks, then each triangle); the world view
  passes the collision draw distance, so the terrain far beyond what is drawn costs nothing per frame. Mesh groups are
  cut at the same limit (worldview.upload, reported once).
- Occluder budget: with a 5000 m draw distance and "show through terrain" off the game dropped from 30 to ~15 FPS
  (Korok Forest): the occluder is the heightmap plus every loaded ground mesh, and all of it in view was rasterized each
  frame. MeshProjector now sorts the occluder chunks in view by distance and rasterizes at most 25,000 triangles a frame (first 60,000: ~26 FPS),
  nearest first (host test "Occluder budget").

## Round 32: Horse Slide (the ledge guard's plane outlives a ride)

Horse Slide: hold ZL at a ledge on a slope, jump or shield-jump onto the horse, ride off, get off: Link slides fast
back toward where he got on. Cause (found in Ghidra, confirmed in game with scripts/probes/horse_slide_probe.py, read-only):
- Ledge guard: each frame the player update FUN_02D61180 sets bit 0x400 of the player physics controller's flags
  ([player+0x1328] +0xB0) when FUN_02D60824 says the guard applies (ZL guard among others), else clears it, and calls
  FUN_0335A008. Unless the ground's floor code is NoPreventFall (12), with the ground contact flagged as an edge it
  stores a plane in the character controller (cc = [controller+8]) through FUN_0344F078: [cc+0x1C] +0x28 armed byte,
  +0x2C point, +0x38 normal (the contact normal reversed).
- The controller step FUN_0344CECC: if armed and Link's capsule is past the plane (radius minus distance > 0), his
  velocity becomes normal x (how far past) per second. At a real ledge that is a few centimetres: the nudge back.
- FUN_0344DF94 clears the armed byte only at the end of a step that runs; the early return (controller inactive:
  cc +0xE4 / +0xE8 / +0xFC checks) leaves it armed, and nothing else clears it.
- Riding: u16 at player +0x1F74 +0x18, bit 0 (vtable 0x101E5FFC +0x414 returns player +0x1F74, FUN_02D32E50 tests it).
- Probe run (horse_slide.txt): mounted with the guard on at frame 262, armed 1; still armed through the whole ride; at
  the dismount (frame 464) Link was 57.3 m past the plane; the first step after it used and cleared the plane and
  Link left at 58.9 m/s along the plane normal ((0.51, 0, 0.86)), slowed by ground friction and stopped after ~34 m
  (frame ~580). A mount without the guard (frame 1) left nothing armed and nothing happened.
- So Link is pushed toward the plane through the mount point, along its normal, not to the point itself; the start
  speed in m/s is the distance in metres, and dismounting on the safe side of the plane does nothing (the plane is used
  up). Fix options: clear [cc+0x1C]+0x28 when Link mounts (or whenever the step is skipped), or ignore a plane whose
  point is more than a few metres from Link.
- Player page "Horse slide plane" (botw/horseslide.py, world view, on top): while the plane is armed, a yellow cross
  where it was armed, a blue 8 x 3 m patch of the plane around the spot Link is pushed toward (his position moved
  along the normal until his capsule touches it) with a line back to the armed point, and a red arrow from Link to
  that spot labelled with the push speed (radius - distance, m/s) and "when Link gets off" while he rides; on the safe
  side the patch is grey and says no push. The capsule radius is read from cc +0x18 (shape list, 0x24 per entry,
  radius +0xC) at cc +0x1E0. Ground friction stops Link short of the target (34 m of 57 in the probe run).
- Player page "Ledge protection" (botw/horseslide.py ledge / ledge_lines): every frame the game counts Link as on a
  ledge, i.e. the ground check object [controller +0x74] has +0x1B8 bit 0x2 (edge contact, set in FUN_0334F790) or
  0x800 (the cliff rays, FUN_0334BA7C), it draws the edge point (+0x170), a 3 x 1.2 m patch of the plane the guard
  would arm there (normal = -(+0x17C), back onto the ground) and an arrow the way it pushes. Green = protected
  (controller +0xB0 bits 0x1 and 0x400, floor code under him, cc +0x20 -> +0x10 bits 10-14, not NoPreventFall), with a
  red arrow for the push back when his capsule is past the plane; orange = on a ledge but not protected, with the
  reasons (guard off / controller off / NoPreventFall ground). Read from the code, not yet checked in game.
- Which other states keep a plane (scripts/probes/ledge_hold_probe.py, writes memory: arms its own plane 1000 m below Link
  each frame and checks next frame whether the step cleared it; ~6800 frames, botw/ledge_hold.txt). player +0x91C
  turned out to be the hand item state (None / Sword / Bow / Bomb / ShiekahStone), not Link's action, so runs are
  told apart by the controller words. Held: (1) riding, e4 3C29 (bit 0 without the step's escape bits), whole ride;
  (2) e4 bit 3 set with fc 0 (3C08 / 3C09 / 3C18 / 3C19 / 3C38), runs of 6 to 60 frames on foot with Link standing
  still, and 185 and 260 frames with the remote bomb rune out; (3) a 200-frame run each way across a shrine entry and
  exit with e4 3C00 fc 1 (words that normally clear: the whole physics step is paused through the load), so a plane
  armed when a load starts is used at the destination. Never held with a sword, bow or Sheikah Stone out on foot.
- Second run, keyed by the animations Link plays (A = [player +0x394]: A +0x94 slot count, [A +0x98] slots of 0x34;
  slot +0x18 layer count, [+0x1C] layers of 0x68; a layer with +0xC != 0 plays the name at [[layer] +4]; read the
  same way by FUN_0370E458 in the shield surf start FUN_02CCC830), ~12900 frames. The plane is kept by:
  - Riding, from the mount to the dismount: RideonWaitHorse / JumpWaitHorseRide / JumpHorseRide, HorseWait,
    HorseRun_Gear2/3, DismountHorse, and the Master Cycle (MotorcycleMove / Wait / Slide / Turn), all e4 3C29.
  - Loads that move Link: the Warp animation (fast travel, also from horseback), the shrine entrance demo
    (Demo008_1), and a save load that puts Link on his horse 4 km away: e4 3C00 fc 1 or 3C08 fc 0 throughout. The
    probe's "cleared" at the destination cannot tell the step using the plane from a rebuilt controller, and in game
    (user tests) a guarded ledge then a save load or a warp gives no slide, nor does warping while riding; warping
    near the end of the dismount animation does. horse_slide_probe.py (player / controller objects, animation, every
    frame after a teleport) showed why; the player and controller objects stayed the same through every warp:
    - Opening the map or a menu runs the controller step once more as the game pauses, unless the step is still
      switched off from the ride (e4 3C29) at that moment. A ledge guard plane on foot is used up there (frame 147:
      armed 1 -> 0 as e4 went to 3C18 fc 0), so a ledge warp or save load carries nothing.
    - Warping from horseback: the warp start turns the step back on while Link is still on the horse (e4 3C29 ->
      3C20, HorseWait + Warp) and the next step uses the plane, before the load.
    - The dismount: e4 stays 3C29 through DismountHorse, flickers 3C20 / 3C29 for a frame or two as Link lands. A
      pause that starts in a 3C29 frame keeps the plane (frame 8080); one that starts a frame later finds it used
      (frame 7623). The kept plane rode through the warp (2298 m) and was used on the first step after the load:
      Link left at 104 m/s along the plane normal and slid ~190 m. A warp during the mount animation
      (RideonWaitHorse, plane armed by a ledge mount) did the same after the dismount at the destination.
    - The launch speed is capped near 104.4 m/s (3.48 m a frame) when Link is thousands of metres past the plane;
      the 57 m Horse Slide was under the cap (58.9 m/s).
  - Frozen frames: e4 3C18 / 3C38 fc 0 runs of 5 to 170 frames with Link's position exactly still, whatever he was
    doing (Wait, Move, Land, Jump, Step, CutCharge, SurfingOff, the rune wheel's ItemCommonReady, GrabPouchUpper):
    the game is paused (menus, quick select). Link does not move, so the plane does nothing new when play resumes.
  Never kept: climbing, ParashawlGlide, shield surfing (SurfingSlide / SurfingAir), WakeBoarding, Talk and demos
  (only their first frozen frames), squatting, sword and bow actions, rolls, falls. Swimming was not tried.
- World view projection: the overlay built its projection from the field of view alone (16:9, no frustum offset).
  It now reads the aspect and offset from the game's own projection matrix, found within 0x140 bytes before the
  field of view (row w = 0 0 -1 0). If there is no matrix, it reads the aspect word after the angle's tangent, and
  otherwise falls back to 16:9. A projection that isn't 16:9 or has an offset is printed once on the console. The
  World view page's "Debug details" adds a Projection row: field of view, aspect, offset, source and address.
  Confirmed in game: this fixed the ledge and slide drawings drifting from the scene when the camera turned while
  they were far from Link.
- The projection is now read every frame and follows the active camera. Each camera the game switches to keeps
  its own projection (field of view address and matrix offset), and when the camera changes the overlay searches
  for its projection at once. When the game's matrix is current (its y scale matches the live field of view), the
  overlay uses it as is. While the game has a new field of view but hasn't rebuilt the matrix yet, the overlay
  rebuilds it from the live angle with the matrix's aspect and offset, plus sead's near / far (the two floats
  before the angle). The page has a "Camera delay (frames)" option (0-3, default 0) that draws with an older
  frame's camera, in case the drawing runs ahead of the picture during camera motion. The debug Projection row
  shows near / far and how many cameras have been seen.
- Projection matrix pick: in game, objects to the side were drawn about 1.5x too far from the screen centre
  horizontally (the Obj_LiftRockWhite collider beside the rock). The search had taken the first matrix found from
  0x140 bytes before the field of view, which can be a neighbouring projection with another aspect. It now takes
  the nearest matrix before the angle whose y scale matches the live field of view. It never takes a matrix
  narrower than 4:3, and it searches again if the kept matrix hasn't matched for 30 frames. Each projection found
  is printed on the console with its camera, address, aspect and matrix offset. In game, Camera delay 0 was right.
- World view menu: the Camera delay option is gone; the camera as read was right. The inspect panel's "its area
  shape" option is gone too. Filled is now one section at the bottom of the menu. "Filled (all views)" switches
  every fill on or off, and "map collision", "actor colliders" and "trigger areas and object bounds" each switch
  one fill. fill_volumes splits into fill_areas and fill_colliders, and settings saved before the split load into
  both.
- Actor colliders, "collider names" (botw/physlayers.py): each collider nearest the camera (40 at most) is labelled
  "owner actor / body name: layer, what that layer hits or senses [filter word]". The filter word is hkpRigidBody
  +0x2C. The layer names are the game's own enum strings (0x102B2640 for layers, 0x102B2AD4 for ground hit types),
  and FUN_0332EC50 sets the layer base (entity 0, sensor 32). The word's layout follows KingSystem's
  EntityCollisionMask: the layer is in bits 0-4. With bit 31 set, the word is a ground hit mask instead: the layer is
  in bits 24-28 and bits 8-22 are the ground hit types it stops, which marks a wall that only stops Animal (horses).
  That layout is unconfirmed on the Wii U; the raw word is shown with each name so it can be checked. A body counts
  as a sensor or an entity by its Havok world (+8): each world collects votes from its Tgt / Attack / Chemical
  bodies (sensor) and Body / RigidBody bodies (entity). What each layer collides with comes from decode.py --physics
  (on by default), which writes decode/physics_layers.json from Bootup.pack's Entity/SensorLayerTable.bphyslayer.
- Scope zoom: the Sheikah Slate scope narrows the field of view below 0.3 rad, which projection_angle refused. The
  overlay then thought the projection was lost and searched again, and the search picked up another projection
  with the wrong aspect (stretched colliders, wrong positions). Now:
  - a projection already found is kept down to 0.005 rad, with a tolerance that scales with the angle;
  - it is shared across camera switches;
  - a search happens only once it stops reading as a projection;
  - aspect and offset are learned once, from a matrix that matches the live field of view exactly, and kept,
    since the screen's aspect doesn't change with zoom;
  - the loose matrix match and the aspect word after the angle are no longer used for drawing.
- Collider names, checked against the Switch decomp (tools/botw-master (switchdecomp), physDefines.h,
  physRigidBody.h). Two corrections:
  - EntityCollisionMask with bit 31 set has the layer in bits 25-29 (not 24-28) and ground hit types in bits 8-23. A
    regular word's own ground hit type is in bits 26-29.
  - Entity vs sensor is the ksys RigidBody's IsSensor flag: bit 0 of the +0x50 flags word, the same word whose bit
    0x8 (IsAddedToWorld) the Horse Slide notes use. The Havok world vote is gone.
  tools/botw-re-notes/tools/havok_reflection_info.json is the Switch (64-bit) Havok reflection: its member names and
  order help, its offsets don't apply on the Wii U. tools/botw-re-notes/game_files/wiiu_rstb_150.csv lists resource
  sizes by path.
- Trigger areas have their own "loaded only" switch, on by default: only areas whose actor is loaded are drawn and
  named. Map objects' "loaded only" now covers just origins, names and object bounds. Nothing is hidden until the
  live actor list has found the map object hash (loaded_known).
- Filled moved above Debug details and gained "player page shapes" and "shrine entrance cylinders". Player page
  shapes covers Link's physics bodies (actors.shape_fill, kept per placement), the surf board shape, the ledge
  guard and slide plane patches, and the ground triangle. Cemu has only 12 mesh groups, so the player fills share
  GROUP_DISCS with the respawn discs, and the shrine cylinders share GROUP_FILL.
- Fills and the collision draw distance: every fill shares one Cemu triangle budget (the camera's max_triangles,
  nearest first; lines get three times as many). At 35,000, filled map collision ran out well inside the draw
  distance while its lines went on, and the edge moved with Link. The budget is now 35,000 with no fill, 120,000 with
  fills, and 200,000 (Cemu's cap) with filled map collision. Actor collider fills share GROUP_FILL, which has no
  per-group draw distance, so they are now cut in the script at the collision draw distance from the camera, as
  their lines are. A draw distance too large for 200,000 filled triangles still ends the fill short of the lines;
  the field's note says to lower it.
- Trigger areas' "loaded only" hid nothing unless Map objects showed origins. The live list learns where actors keep
  their map object hash (hash_path) by matching actors with placements of the same name, and it was given only the
  origins shown (self.objects), which is empty with origins off, so loaded_known() stayed false. Every placement
  near Link (near_rows) now takes part. While it is still searching, the switch reads "(finding loaded actors...)".
- "Show through terrain" moved from under Map collision to a global toggle above Filled. It always was global (Cemu occludes every mesh group the same way; it reads the loaded static collision even with Map collision off), but it only showed while Map collision was on. Names (2D text) are not occluded.
- Area and air wall shapes are drawn only by Trigger areas: the Map objects option "with their bounds (air walls, areas)" (type_bounds, bound_rows, BOUND_TYPES) is gone, and the inspect / focus shape of a picked object shows only while Trigger areas is on. Map objects still draw origins and names for those types.
- Placement rotations are radians, not degrees. Rotate values reach 6.28, objmap tests them against PI / 2, and the
  decomp's PlacementAreaMgr turns areas with sead Matrix33::makeR (R = Rz * Ry * Rx). yaw_of converted them from
  degrees, so every turned area and air wall was drawn at nearly 0 degrees. Seen in game: a Box AirWall turned
  -0.88 rad (-50.5 degrees) that Link stood on "past" its drawn box; turned right, he is on its top corner (local
  244.6, 899.9, 299.7 in a 250 x 900 x 300 half box). Areas now take the full rotation (world.rotation_matrix; most
  vector rotations tilt in X / Z too):
  - drawing (area_lines / area_triangles);
  - the inside test;
  - actor-shape offsets;
  - world.reach.
  Spawning at a map place now passes the radians as they are.
- Other uses of map object rotations, checked for the same degrees / yaw-only mistake:
  - Spawn at map place passes the unit's whole Rotate (x, y, z radians) and its full (x, y, z) Scale. Spawner.spawn
    accepts both as well as a plain yaw.
  - Map page: object rotations are shown in degrees per axis.
  - Warping to an object or marker faces the way it faces (world.facing_degrees: its local +Z turned by its Rotate).
  - Air wall physics shapes have a `rotate` field, but it is (0, 0, 0) on every one, so they need nothing more.
  - Live colliders use the Havok body matrices, which already hold the full rotation.
- Objects just over a section border were missing until Link crossed it. section_rows_near looked at the sections
  +/- radius away, so with a 1e6 radius only Link's own section was read. Seen in game: Link stood on AirWall
  0xD2E42FEB (MainField_A-5, top Y 1826.1) from A-4, 143 m from the border, and it was not drawn. Now every section
  within NEIGHBOURS (600 m) is read, nearest first, whatever the radius. Rows count when their origin, or their shape
  (world.reach), is within the radius, and the nearest are kept at the row limit. The section cache holds 12.

## Round 33: Link's whole-body flip (shield jump + big skew + early unequip)
- A forward shield jump along the stored velocity with a 90 deg/frame stored skew, unequipping mid air, rolls Link's
  whole body; the game eases him back upright, except from exactly 180 deg, where he stays upside down (and the save /
  last-known position follow his feet in the air). This rotation is not the SurfingCharacter board's.
- Player page: "Body Flip" (his matrix's up axis from straight up, 0 - 180), "Flip Direction" (the yaw his head leans
  toward), "Body Pitch", "Body Roll" (Body.body_flip, from player +0x1F8). Shown only: the matrix is rebuilt by the
  game every frame, so a lock needs the value it is built from.
- scripts/probes/upside_probe.py (read-only): with Link flipped, D-pad Down scans two pointer hops from Link, his physics
  controller, his character controller and the surf object for rotations (rows / Havok columns), quaternions (xyzw /
  wxyz) and unit vectors whose up matches his matrix's within 3 deg, then records them all for 600 frames
  (upside_scan_<n>.json, upside_track_<n>.json in the scripting data folder's botw/).
- upside_probe run 1: Link's matrix went upright -> 90 (up (0, 0, 1)) -> 180 -> upright on three straight frames (a
  90 deg/frame turn, then a snap back, no easing this time). Only copies of his matrix followed it (player +0x1F8,
  player +0x1568 one frame, and a copy in the physics controller block at 0x6EECDFE4); no stored rotation led it. The scan stopped at its
  600-candidate cap (mostly chance quaternion matches) before reaching the surf board's Havok body, and it took
  seconds, so Link was upright again by the time it recorded.
- scripts/probes/upside_ring.py (read-only) replaces it: the last 240 frames of Link's player object, physics controller,
  character controller, surf object, SurfingCharacter RigidBody and its Havok body, saved on D-pad Down
  (upside_ring_<n>.bin / .json), for an offline diff of what changes with the flip.
- upside_ring run 1 (240 frames; the game itself held still between 3-frame bursts, position frozen too): Link's
  up turned about one level axis (his X): +89.7 in one step (the 90 deg/frame skew), then -9, -13.5, ... a steady
  -17 deg/frame while the board's Havok body spun (its +0x39C delta angle and +0x3D0 follow it), past 180, then
  -3.6, -4.2, -4.7 ... -17, -9.2 to exactly upright after a full turn. That last part is the game turning him back
  up: about 0.145 x (180 - flip) deg a frame, capped near 17 (0.3 rad): it grows away from 180, and is 0 at
  exactly 180, which is why a perfect 180 stays upside down.
- No stored angle, quaternion or spin follows the flip (correlation over every float of the six recorded blocks): the
  only rotations that match on every flipped frame are his matrix (player +0x1F8) and the physics controller's copy
  (+0x80), written the same frame. The game turns him from his current rotation each frame.
- Player page: "Body Flip" (0 - 180) and "Flip Direction" now write the rotation (Body.set_body_flip: the tip about
  the level axis across the direction, applied to his facing yaw +0x19D4) to both copies, position kept, and lock
  with X. "Body Spin" (deg on the last game frame that turned him), "Body Pitch" and "Body Roll" are shown only. Not
  yet checked in game whether a held flip holds against the game's turn or only at exactly 180.
- In game, a set / locked Body Flip only held briefly. Second look at upside_ring run 1: player +0x268 / +0x26C / +0x270
  is Link's own angular velocity (rad a frame, world axis; next to +0x25C, how far he moved): (-0.2985, 0, 0) during the
  steady 17.1 deg/frame turn, decaying 0.0005 a frame, then -0.0636, -0.0728 ... -0.2962, -0.1613, 0 through the pull
  back upright, equal to every recorded step. Link copies the board's rotation only on the board's own steps (frames
  23, 24, 33, 47); in between, his matrix turns by this spin. It was missed by the first correlation (signed speed held
  through the frozen frames) and found by searching for the steady rate in rad / deg / per second.
- Body.set_body_flip now also zeroes the spin, so a written flip is not turned away the next frame. "Body Spin" /
  "Spin Direction" read and write it (deg a frame about the level axis that tips his head toward the direction; X lock).
  Still to check in game: whether flip + zero spin holds at angles other than 180 (the pull may refill the spin
  each frame) and outside the post-surf state.
- Locks only showed while the menu was open (game paused): playing, the game sets his matrix every frame before the
  script's once-a-frame write. Why: Actor::updateMtxFromPhysics (FUN_0379DD70, Wii U vtable entry 84 of the player's
  Actor vtable at +0xE8 = FUN_02D67CF4, which calls it unless its vtable +0xB3C check says otherwise) copies the main
  rigid body (FUN_037966A8: *(actor +0x3A0) +0x50; the ksys RigidBody's +0x4 -> +0x70 -> Havok entity, transform at
  +0xF0..+0x128, linear / angular velocity +0x1B0 / +0x1C0) into +0x1F8, and its velocities x 1/30 into +0x25C /
  +0x268. These are the decomp's Actor mMtx (Switch 0x398), mPhysicsMtx (0x3C8 -> Wii U +0x228), mHomeMtx (+0x22C),
  mVelocity (+0x25C) and mAngVelocity (+0x268). So +0x268 is a result, not the source: Link's flip lives in that body.
- Body Flip / Flip Direction locks (X) now arm a patch hook at 0x02D67D28 (lwz r0,0x14(r1), opcode 0x80010014, just
  after the player's call of FUN_0379DD70; r31 = the player). Every time it runs it writes the held rotation into his
  matrix and the physics controller's copy (+0x80, a wrapped offset) and zeroes +0x268, for Link only. Changing the
  flip while held moves the hold; releasing both locks removes the hook (form.Field.on_lock, new). The physics body
  itself keeps the game's rotation: what is drawn, his feet and what follows his matrix turn.
- The patch-hook hold did not stop the turn back upright: it rewrote only the copy (his matrix), while the turn
  lives in his main Havok body. Removed. Body.write_rotation now writes that body: player +0x3A0 -> +0x50 (ksys
  RigidBody) -> +0x4 (or +0x230 with flags +0xE8 bit 16) -> +0x70 (or +0x21C) -> hkpRigidBody (vtable 0x10409FA8).
  Its motion state, from the surf board's layout (Havok body +0x30C = hkpRigidBody +0x21C + 0xF0):
  - rotation columns +0xF0 / +0x100 / +0x110;
  - swept centres of mass +0x130 / +0x140, set from translation +0x120 and local +0x170;
  - swept rotations +0x150 / +0x160 (xyzw);
  - delta angle +0x180;
  - angular velocity +0x1C0 (the +0x268 source; the read is FUN_034AAAFC).
  Also his matrix and the physics controller's copy. Body Flip / Flip Direction use it.
- Player page "Upside-down Link (180)": rolls his body exactly 180 about the way he faces and, every frame (Player
  page apply_locks, also with the menu closed), puts it back at exactly 180 with no spin if anything turned it.
  Exactly 180 is the angle the game never turns him from. Not yet checked in game.
- Checked in game: Upside-down Link stays upside down. It is now "Body Lock" (Off / 90 on his side / 180 upside
  down): Body.set_body_lock rolls his main body by the angle about the way he faces, and update_body_lock (every
  frame) writes it back when his up axis is off by 0.01 deg or the body has any spin. At 90 the game's pull upright
  is undone each frame. Not yet checked in game at 90.
- The 90 lock did not hold well (the pull upright is ~13 deg a frame there and showed for a frame before the script's
  write). The Body Lock choice is split back into two toggles, "Upside-down Link (180)" and "Sideways Link (90)",
  each turning the other off. A lock now also re-arms the patch hook at 0x02D67D28, which rewrites his matrix, the
  physics controller's copy and +0x268 inside the frame, after the game copies his body. The body itself is still put
  back once a frame. Wall walking is out of reach this way: his collision is the character controller's upright
  prism (controller +0x8), and gravity / ground checks are world -Y. Not yet checked in game.
- Wall standing research. Link's character controller (physics controller +0x8, vtable 0x102C7E3C, 0x238-byte
  constructor FUN_03448470; the decomp's ksys::phys::CharacterController is only stubs) keeps:
  - +0x40: a gravity vector (0, -29, 0), copied from the physics system *(0x1047C3D8) +0x28;
  - +0x4C: its direction (0, -1, 0);
  - +0x70: a 3x3 frame that stays identity whatever way he faces;
  - +0x1D0 / +0x1F0: (0, 1, 0);
  - +0x270: the ground normal, then the contact point (+0x27C).
  scripts/probes/gravity_probe.py (writes while on) points these "down" at the wall in front of Link, in three steps
  (gravity, + frame, + the up vectors). It logs what the game puts back each frame.
- gravity_probe run 1:
  - Neither the gravity (+0x40 / +0x4C) nor the frame (+0x70) is rewritten by the game once set.
  - Sideways gravity did nothing while Link stood on the floor.
  - Writing the frame made him spin. The log fits exactly: Link's matrix (rows) = Ry(facing yaw) x frame. The frame is
    a tilt in his own space, applied before his facing turn, so a world-space frame laid his forward straight down
    and the turn about world Y spun him.
  User note: during the post-skew turn back upright, Link can briefly land on a wall (his body's angle lets the
  ground check find it), and a fall-damage-cancel style "wall jump" also grounds him on walls.
- gravity_probe now tests:
  - gravity toward the wall he faces;
  - gravity + the frame pitched -85 deg about his own X (feet toward the wall, forward up);
  - the pitched frame alone.
  It is used in the air, jumping at a wall. Not yet run.
- gravity_probe run 2 (jumping at a wall):
  - Mode 1 (gravity toward the wall): no movement, tilt 0.
  - Mode 2 (+ frame pitched -85): tilt 85, then ~121; he rose at a steady 0.88 m/frame (26 m/s) and never moved toward
    the wall.
  - Mode 3 (pitched frame, normal gravity): rose, slowed and arced away from the wall (39 m up, 5 m out).
  So the controller applies only the vertical part of its gravity (horizontal gravity = none), and the frame turns
  his movement as well as his body (his forward up the wall sends him up). He was never grounded on the wall.
  Next: what the ground check reads (the fall-damage-cancel "wall jump" grounds him on walls).
- Character controller ground state (upside_ring run 1, recorded for the flip): the bytes at cc +0x290 / +0x291 read 1
  on the ground and 0 in the air (+0x292 stays 1), switching on the jump's first frame and on landing. They stayed 1
  while Link stood flipped upside down. cc +0x270 is the ground normal and +0x27C the ground point, which keep the
  last ground while airborne. The wall-jump recording that would show them on a wall is still to be made (the
  recorder was not running for the first try).
- The game's own wall jump (upside_ring, 9 Dec): Link stays grounded (cc +0x290 / +0x291 = 1) for ~30 frames while
  rising, upright, with the ground normal +0x270 = the wall's (0, 0, 1) and the ground point +0x27C on the wall,
  0.35 m from him (capsule radius) and 0.5 m up; then he lands normally. So grounded-on-a-wall is a state the
  controller already supports. gravity_probe now holds it on the wall he faces (1), + the pitched frame (2),
  + gravity toward the wall (3). Not yet run.
- gravity_probe run 3 (holding the wall-jump ground state from a script): the game rewrites the grounded bytes,
  normal and ground point from its own ground check every frame (back to the floor's normal while standing; grounded
  0 in the air), so they are outputs and writing them after the frame does nothing. To ground Link on a wall the
  ground check itself has to accept the wall (its "up" / slope test), or its result has to be replaced inside the
  frame with a patch hook right after it is written. The writer is not found yet:
  - no store to +0x290 in the controller's own code (0x03400000-0x03500000);
  - 59 stores to +0x290 / +0x291 in all of .text, none yet tied to Link's controller (it may write through a
    pointer to the +0x270 block);
  - Cemu's memory-write breakpoints are Windows-only (x86 debug registers), so they can't find it on this Mac.
- "Sideways Link (90)" is removed from the Player page (it did not help with walls); "Upside-down Link (180)" stays.
  body.set_body_lock still takes any angle.
- Scenes other than MainField (9 Dec):
  - botw.state.scene_of settles the map folder and lets the map name win over an empty or stale folder string:
    - Dungeon### -> CDungeon;
    - RemainsWind / Fire / Electric / Water and FinalTrial -> MainFieldDungeon.
  - GameState.scene / .field / .unit: MainField and AocField (world.FIELDS) are read by the section under Link;
    other scenes use their own unit file. The stage strings are re-read every 30 frames, not only when the folder
    changes, because the map can change alone.
  - world.World.section / field_wide / objects_near / section_rows_near take a field folder. AocField reads
    AocField_<section> and AocField__DistanceView.
  - World view:
    - Map objects and trigger areas come from the current scene, and nothing is shown while the map is unknown
      (they used to fall back to MainField).
    - Shrine radius and elevator unload are fields only (they always read MainField before).
    - Live collision quarters and the heightmap run in both fields.
  - The Map page's object layer follows the scene.
  - Ground info (the decoded collision) says "only in MainField" elsewhere.
- The first scene fix showed nothing in shrines and Divine Beasts: the stage object (*(0x10463F64)) holds no map name
  there, and the old code had been falling back to MainField. The map now also comes from the save-position flags
  PlayerSavePosMapType / PlayerSavePosMapName (string flags, kind 3; game.flag_text reads them, with the string kinds
  added to game.FLAG_KINDS). state.stage_map lets the flags win when they name a non-field map and the stage folder
  agrees, is empty or says MainField. The status rows show the scene, the unit, the stage strings and the flags.
  Confirmed in game (shrine, Divine Beast).
- Flags (RAM) gets a "Quick Set" tab (botw/quickset.py). Groups, set all on (A) or off (X) through the game's setter:
  - Warp points: Open_Dungeon### and MapTower_##.
  - Locations: Location_*, s32 1 / 0.
  - Map sections: MapTower_##.
  - IsGet_*.
  - Shrines cleared: Clear_Dungeon###.
  - Divine Beasts: Clear_RemainsWind / Water / Fire / Electric.
  A group is set over several frames, 14 flags a frame: a script may have only 32 guest calls waiting, and each
  flag takes 2. A flag whose call cannot be queued yet is retried next frame. Each row shows how many of its flags
  are on.
  Filters:
  - Quest: the quests are the names of flags ending in _Activated. Pick one with Left / Right (Y x10) or Plus to
    find it, and A shows its <Quest>_... flags.
  - Map type: MainField / AocField / CDungeon / MainFieldDungeon_... flags.
  A filter applies on the kind tabs; a left stick click clears it (Minus is the menu's own close button).
  Unchecked in game: whether MapTower_## alone reveals the map, and whether Location_* = 1 is what the game writes
  for a discovered place.
- Quick Set: "set its map flags", under Map type, sets every bool flag of that map type at once (MainField ~32,800,
  about 70 s at 16 flags a frame; the s32 counters are left alone). A left stick click stops a running set. Group
  counts are read 3000 flags a frame.
- Quick Set groups added:
  - Shrine treasure taken: CompleteTreasure_Dungeon###, 137.
  - Koroks found: MainField_Npc_HiddenKorokGround_* (567) and MainField_Npc_HiddenKorokFly_* (333), 900 in all.
    Found Koroks show on the map. The seed count (KorokNutsNum) is not changed.
- Quick Set: "Final Trial cleared" (Clear_FinalTrial) and "Game cleared" (GameClear) rows. No seed-count option
  (the user's choice).
- Quick Set: a "DungeonClearCounter" row (s32) under Shrines cleared. Left / Right change it (Y: x10); A sets it
  to the number of Clear_Dungeon### flags that are on; X sets it to 0. It goes through the game's s32 setter.
- Quick Set additions:
  - 30 Hearts: MaxHartValue / CurrentHart = 120 quarter hearts; X sets 12.
  - 3 Stamina Wheels: StaminaMax / StaminaCurrentMax = 3000; X sets 1000.
  - Memories unlocked: IsPlayed_Demo126_0 - Demo138_0, the 13 memories ("demos with no bdemo" on
    zeldamods.org/wiki/Demo). Demo139_0, the true ending, is left out.
  - Champions' memories (DLC): IsPlayed_Demo660_0 - Demo664_0.
  - Hyrule Compendium: IsRegisteredPictureBook_*, 394 entries. No photos are added; PictureBookSize_* is left as it
    is.
  The list (20 rows) now scrolls, with a gold line where the filters start.
- Quick Set: the game's flag setter records nothing when a flag already holds the value, and the Hyrule Compendium
  only takes in flags it sees change. Flags that were already 1 did not show until the user set them off and on
  again by hand. SetJob now sets a flag that is already at the target to the other value first, then to the target
  (2 setter calls; up to 8 such flags a frame).
- Quick Set Memories now covers all 18 album slots. Setting only 126_0 - 138_0 left #2, #4, #6, #10 and #18 empty.
  - The Champions' memories are IsPlayed_Demo150_0 - 153_0: Daruk's Mettle, Revali's Flap, Mipha's Touch, Urbosa's
    Hand.
  - The Master Sword flashback is IsPlayed_Demo109_1.
  - The game's replay table at 0x101F4A8C lists these with 126_0 - 138_0 (and 104_0, 105_0, 154_0, 157_0, 165_0).
- Quick Set rows under Quest:
  - "all quests activated": every <Quest>_Activated flag, 195.
  - "all quests finished": every <Quest>_Finish flag, 179.
  Names containing "test" (the developers' ~22 test quests) are left out; the Quest filter still lists them.
- Quest rows from the quest pack: the first try (every flag named _Activated / _Finish) left 10/20 main, 39/42
  shrine and 73/90 side quests open. The Adventure Log counts a quest as cleared from its last step's NextFlag, which
  is not always <Quest>_Finish:
  - GanonQuest_Finished, and Wind / Fire / Water / Electric_Relic_Finished (the five main quests left open);
  - RitoSongMystery_Finished, Gerudo_CarryIce_Finished, ShieldofKolog_mini_Goal, MiniGame_ShieldSurfing_Exit ...
  decode.py now writes decode/quests.json from Quest/QuestProduct.sbquestpack in TitleBG.pack (newest layer: 170
  quests, 20 Main / 60 Sub / 90 Mini, 627 step flags, all bool).
  - "all quests activated" sets every quest's first step flag.
  - "all quests finished" sets every step flag of every quest.
  Without quests.json the rows fall back to the name patterns.
- After the quest pack rows: shrine quests 42/42, main 16/20, side 83/90. 90 of the 170 quests have step flags
  whose alphabetical order differs from their step order, and the job set them in the flag list's alphabetical
  order. A quest seems to move on only when its current step's flag changes, so a later step set first was missed.
  "all quests finished" now sets each quest's flags in step order (group[7]: flag -> order, used by start_job).
  Also seen: 31 quests have StepDependencyFlags (Clear_RemainsWind -> Wind_Relic_Dungeon ...). Their NextFlags are
  steps, so they are set too.
- 7 side quests never showed in the Adventure Log: each quest has a QuestDependencyFlag and stays hidden until it is
  on. quests.json now keeps it ("requires"). Both quest rows first set the 7 dependency flags no quest step sets:
  IsGet_Obj_Camera, Clear_RemainsWind / Fire / Electric, IsPlayed_Demo104_0, Water_Relic_ArmorSend,
  AncientLabo_AncientAssistant001_SSLv2Get ...
  HasAoCVer2 / 3 are left out: they are the game's own unsaved DLC flags.
  Quests are then ordered so each comes after the quest that sets its dependency (StolenBook after
  Kakariko_Ch_004 ...).
- Side quests went to 87/90 after that. Next guess: the game takes a quest in a little after its dependency turns
  on. Before the first flag of a quest whose dependency another quest sets, SetJob now pauses WAIT = 30 frames
  (group[8]: the first flags to wait before; only when turning on). Examples: Kakariko_Ch_Cooking2 / 3 / 4, and
  Gerudo_Ch_FindingValetta / Poison after Gerudo_Ch_Helmet_Activated. The status reads "waiting for the game".
- The per-quest wait made both quest rows look stuck: 25 pauses of 30 frames is about 760 frames, 25 s at 30 fps,
  mostly showing "waiting". Quests now go by dependency depth instead:
  - depth 0: waits for nothing a quest sets;
  - depth 1: waits for a depth 0 quest's flag;
  - and so on, with 3 levels (Kakariko_Cha_001 -> Cooking2 -> Cooking3 -> Cooking4).
  The job waits 30 frames once before each depth: about 100 frames for "activated" and 130 for "finished". The
  status shows the frames left.
- Still 87/90 side quests with the depth waits, so ordering is probably not the cause. New Quick Set row "check
  every quest's flags": it reads every quest's dependency and step flags live and writes the quests with one off or
  not loaded to decode/quest_check.json. The Bool tab is then filtered to their flags.
- The quest check found every QuestDependencyFlag and step flag on, yet still 87/90.
  - After save + reload, "activated" reads 162/177 and "finished" 549/634. The 15 / 85 lost are unsaved flags
    (IsSave 0): the 15 MiniGame_* / TutorialDungeon quests' flags. These are hidden Sub quests (NotPostNote), not in
    the log.
  - All 90 Mini quests are postable, so the side-quest count is the Mini quests.
  - Next suspect: StepDependencyFlags. 7 Mini quests have one:
    - UMiiMini_MakeVillage: NPC_Goron023_Go, Npc_oasis050_Go ...;
    - GoronMini_WallCrackTBox, GoronCityMini_BeatGolem, HateeluMini_Treasure, MinamihateeluMini_touzoku;
    - TabantaBridgeMini_Sundial: RevivalGreatFairy3;
    - isso_treasure_mini.
  quests.json now keeps them ("triggers"). Both quest rows set them first, with the QuestDependencyFlags (43 flags),
  and the check reads them too.
- The 3 hidden side quests:
  - Found by diffing the user's Adventure Log screenshots with the quests' English names. Those names come from
    Msg_USen.product.ssarc in Bootup_USen.pack, QuestMsg/QL_<Quest>.msbt, label QL_<Quest>_Name.
  - They are By Firefly's Light (Kakariko_Ch_004), Legendary Rabbit Trial (KorokMini_UMAShiren) and Wild Horses
    (HutagoHatago_Ch_001).
  - Their step flags are all on, they have no dependencies, and they are not duplicated in the pack.
  - "[Xenoblade Chronicles 2]" (bf2_collabo, Switch only) shows with a placeholder name and counts.
  The quest check now also writes decode/quest_flags.json: every bool flag named <Quest>_..., such as _Ready,
  _First and _Get, with its value. This lets the hidden quests be compared with shown ones.
- The quest check wrote nothing once it read ~1700 flags. That is over Cemu's per-frame script time budget:
  botw_menu catches the TimeoutError and skips the frame silently, with no toast. The check is now a generator
  (check_steps): CHECK_READS = 150 flag reads a frame, stepped from draw(), about 18 frames. Long work in one frame
  has to be split the same way.
- Found: the Adventure Log lists a quest only when <Quest>_Ready is on. quest_flags.json had _Ready on for 87 of the
  90 side quests and off for exactly the 3 hidden ones, with every step flag on. These are By Firefly's Light,
  Legendary Rabbit Trial and Wild Horses. (Every quest in the pack has a _Ready flag.)
  - Both quest rows now set <Quest>_Ready just before each quest's steps.
  - The dependency waits now come before the _Ready flag.
  - The quest check reads _Ready too.
- Removed, at the user's request, now that the Adventure Log reads 20/20, 42/42 and 90/90:
  - the "check every quest's flags" row (with decode/quest_check.json and quest_flags.json);
  - the SetJob waits: no group[8], no WAIT / pause.
  The quest rows still go depth by depth, each quest after the one that sets its dependency, and set each quest's
  _Ready flag before its steps.
- Quick Set value row "900 Korok Seeds": HiddenKorok_Number (s32) A 900, X 0.
- Removed the Quick Set "900 Korok Seeds" row (HiddenKorok_Number).
- Player page:
  - "Hearts flag" (CurrentHart) is gone; Hearts (quarters) is kept in step with it by the game.
  - Max hearts (quarters) now sits just below Hearts.
  - Stamina max / Stamina current max now sit just below Stamina maximum (HEART_FLAGS / STAMINA_FLAGS).
  - Master Cycle energy stays after Link X / Y / Z. Rupees, Mons, Korok seeds and Koroks found moved to the
    Inventory page's Pouch Flags tab.
- Warp points now also set:
  - Open_HatenoLabo and Open_AncientLabo (the Hateno and Akkala Ancient Tech Labs);
  - Open_StartPoint (the Shrine of Resurrection).
  These were not activated before.
- New Quick Set group "Shrine and tower appearances", just below Warp points.
  - decode.py's new appearances step writes decode/appearances.json. It holds the SaveFlag of every MainField
    object linked with "Create" to a shrine entrance (DgnObj_DungeonEntrance*, DgnObj_Entrance*,
    DgnObj_DLC_ChampionsDungeonEntrance) or a tower (FldObj_MapTower*). All are LinkTagAnd with SaveFlagOnOffType 0.
  - It found 47 shrine flags: quest ones (FourJewel_Dungeon, StatueofZora_Dungeon ...), the 12
    BalladOfHero*_AppearDungeon0#, Lock_OneHitDungeon001-004, Enemy_Dragon_*_DoorOpen ...
  - It found 1 tower flag, MapTower_07_Demo: it creates all 14 placed FldObj_MapTower_A_01 (each has its own
    LinkTagAnd with that SaveFlag). The Great Plateau's tower is a separate actor, FldObj_MapTower_A_01_First.
  - The step takes about 9 s.
- The "Shrine and tower appearances" row is now two rows: "Raise Towers" (MapTower_07_Demo) and "Raise All Shrines"
  (the 47 shrine flags). Both come from quickset.appearance_groups().
- Inventory: new last tab "Pouch Flags" (InventoryPage.flag_fields / flag_rows, its own form, X locks held every frame
  by INVENTORY_PAGE.apply_locks).
  - Slots: WeaponPorchStockNum 8-20, BowPorchStockNum 5-14, ShieldPorchStockNum 4-20. The ranges are the flags' own
    MinValue / MaxValue in gamedata; buttons set all three to the maximum or the start. Hestu's upgrades are separate
    flags (Npc_OldKorok_Weapon## / Bow## / Shield##).
  - mCount0 / mCount1 moved here from the item editor.
  - IsOpenItemCategory[0-6], the discovered tabs, in the order of game.CATEGORY_NAMES (PouchCategory in the decomp).
  - SortTypeWeapon / Bow / Shield / ArmorPouch: which of two orders the next sort uses; the game flips it after a sort.
  - Prohibit toggles: CarryProhibition (Hold), TrashProhibition, EatProhibition, UseProhibition,
    ChangeEquipProhibition, HeroSoulProhibition (Champion abilities). Unsaved, ResetType 2 (reset when a stage is
    generated). Their effects are taken from the names, not tested.
  - Also SaveProhibition / SaveProhibitionArea and WarpProhibition / WarpProhibitionArea /
    WarpProhibitionArea_Fire_Relic: the game refuses a save or a warp while any of its flags is on (gdtSpecialFlags in
    the decomp). The two without "Area" have ResetType 0: no stage load clears them, only events.
  - Only on the Flags page: KillTime (and ...Area), Load, BloodyMoon, EnterDungeon, PlayFlashbackDemo,
    ShowLocationProhibitionInDemo.
  - Counts: CurrentRupee and CurrentMamo (0-999999), KorokNutsNum (0-999, unsaved), HiddenKorok_Number (0-900),
    DungeonClearSealNum (Spirit Orbs, 0-124). The game writes KorokNutsNum and DungeonClearSealNum from the item's own
    count when that item is added and clears both when the pouch is initialised, so the item is what counts.
  - IsTempAddBowPouch, InterchangeGetItemFullPouch, Guide_PouchCarringMode: known by name only.
  - The left panel shows slots used, the list's length, mCount0, mCount1 and their sum against 420.
- Bool array flags (game.bool_array / get_bool_array / set_bool_array): TriggerParam +0x70 count, +0x78 table of
  {count, max, flags}; each element is a bool flag object with the array's hash. Setter FUN_03216690 (param, value,
  array, element, check, force), first word 0x9421FFE0, called for both buffers like set_flag.
- Quest rows and minigames: after "all quests finished", a save and a reload, nobody could be talked to and no shrine
  lift or terminal worked. Cause (from the quest pack and the save): the 18 quests with NotPostNote (minigames, never in
  the Adventure Log) have steps with AttentionOff, which switches talking and examining off while that step runs.
  MiniGame_ParasailArchery saves _Activated and _Playing but not _Succeeded / _Failed / _Finish, so after the reload it
  stood at an AttentionOff step.
  - quests.json has "hidden" (NotPostNote); the quest rows skip those quests. The other 152 are the log's 20 / 42 / 90.
  - New row "end all minigames": their step flags off (not TutorialDungeon, a one-time quest with a saved _Finish), to
    repair a save made before. Save and reload afterwards.
- Pouch Flags tab: R held watches the selected field, ZL goes to the live rows on the left, where R held watches a row
  (InventoryPage.resolve, path ("Pouch Flags", "field" / "info", label)). Form.watched marks watched fields.

## Locked State (stuck on a mount)

Full write-up: docs/BotW/Glitches/LockedState.md. Read from the code; the lock, both forms and the fix recorded in game once.
- PlayerRideHorse (AI) enter FUN_02D225F4 takes Link's body out of the world (FUN_0344A078); leave FUN_02D29AFC unties
  the ride link (FUN_0330556C) and puts the body back (FUN_0344A064), except while an event is active (EventMgr
  +0x175B0) and Link is alive. PlayerIce / PlayerElectric / PlayerLargeDamage untie him only when he is dead, so a
  freeze on the frames an event starts leaves him off the mount, tied to it, with no body: the controller never steps.
- The ride link's update FUN_03305818 unties him when the mount is gone but leaves the body out; mounting and getting
  off again puts it back.
- Link's AI tree can be read by name: player +0x390 root AI, node +0x8 index, +0xC vtable, +0x10 current child, +0x18
  count, +0x1C children; program [player +0x39C] +0x74, entries 0x68 (+0x24 class, +0x28 state). An AI's vtable has
  0x037B8DB4 at +0xD4; an action does not. AI vtable slots: +0x64 enter, +0x74 leave, +0x104 calc.
- AI / action factories are {crc32(class name), create function} tables in the data section.
- scripts/botw/lockedstate.py (reader, rows, drawing), scripts/probes/locked_state_probe.py (log), Player page "Locked state"
  rows and the "Locked state (stuck on a mount)" switch; botw_menu.py updates it every frame.
- Recorded: event and freeze on one frame, event gone the next. While tied, Link's position (actor +0x1F8) stays on the
  mount even while he surfs away; it jumped 26 m to the board when the bike despawned.
- MotorcycleRiddenByPlayer calc 0x02084F30 (vtable 0x1000FBD8) reads the rider's pad itself (player +0x1298).
- Camera fade of Link: FUN_02C06E80 (updatePlayerAlpha), depth FUN_02C06680 from his position; limits 0x10467D14 /
  0x10467D18. Opacity = player +0x334 x +0x338 x +0x33C; vtable +0x45C get, +0x9AC set with equipment, +0x9B4 approach.
  Likely why he turns invisible while surfing away from the mount; not confirmed.

## Soul view (physics body vs model)

What glitch hunters call Link's "soul" is taken to be his main physics body; no written definition was found.
scripts/botw/soul.py, Player page "Soul" rows and the "Soul (physics body vs model)" switch. How it works, its limits and
its pulls: docs/BotW/Systems/PlayerSoul.md.
- Drawn as its true shape (scripts/botw/charprism.py): the 18-point character_prism of the form in use, with the body's own
  rotation, a speed arrow (0.1 s, red from 90 m/s) and its speed against the 104.375 m/s limit. The same prism replaces
  the box in "Link character controller". The new drawing is not yet checked in game.
- Body: player +0x3A0 -> +0x50 main rigid body (body.main_body), translation +0x120. His position (+0x1F8) is copied
  from it every frame by FUN_0379DD70, which reads it whether or not it is in the world.
- Model: player +0x330 = gsys::Model. +0x34 root matrix, copied from his position by FUN_037A6980 (updateModelMatrix),
  +0x1C / +0x24 units. Unit (vtable at +0x74, 0x1034AB98): +0x9C skeleton, +0xE0 a second copy of the world matrices.
  Skeleton: +0x0 FSKL resource, +0xC local poses, +0x10 world matrices (0x30 a bone). getBoneWorldMatrix 0x039968BC.
- Separation = pelvis bone (Skl_Root) to the line from his feet to 1.8 m up at the body; over 1 m for two frames
  counts. The last one is kept: largest distance, frames, what he was doing.

## Horse Moon Jump (two horses at once)

docs/BotW/Glitches/MoonJumpGlitch.md; scripts/botw/moonjump.py (reader), scripts/probes/moon_jump_probe.py (log). Confirmed by one
recorded run; the stuck reason is +0x8EC bit 0 (standing), not the riding bit.
- Mounted Archery finish: Demo_PlayerHorseGetOff only when Horse_Is_LastRidden_Owned is off, then always Demo_RideHorse.
  HorseMgr (*0x1046D780) postCalc FUN_03310B90 sets the flag: +0x10 registered == +0x1C last ridden. HorseRiddenAI sets
  +0x1C at once for nature 0, only after taming for a wild horse.
- Ride link attach FUN_03305188 does not release the horse he is on; rider mark = rideable (+vt 0x41C) +0x100.
- PlayerNormal's fall check from 0x02D19894 is skipped while riding, +0x8EC bit 0 (standing on something) and others;
  FUN_02D1068C (jump) has no ground check. Contacts: player +0x548 -> +0xC, 0x3C each, count +0x1E0.
- FUN_02D635FC (save point): 0x02E1A810 reads the flag PSavePosNotUpdate; FUN_02D633B8's 0x02E1A550 reads
  PlayerUpdateOnlyBottomComebackPos.
- Warp manager *0x104698F8 (created once): +0x37E pending, +0x380 / +0x38C / +0x3D8 / +0x424 the save before a medallion
  warp. Set by FUN_02139DB8 and, on arrival (Demo005_1<WarpMarker>), FUN_02DD4918; cleared by the first open frame of
  FUN_02D635FC, which until then writes the old place into PlayerSavePos and its map flags.
- Stage bytes (0x02C4FE94): 0x10463EC4 CDungeon, EC6 MainFieldDungeon, ED0 Final Trial, ED1 type contains AocField.
- The map load reset FUN_02D5A3E4 puts him back on the last ridden horse when Horse_IsRide is set.
- Chain: attach asks for a calc parent (FUN_0378B094, pending +0x70); the swap at 0x0378B8E0 drops it because +0x68 is
  already the wild horse. isAccessingProcSafe (FUN_0378F2D4) then refuses Epona, so FUN_02D4775C never rebinds and
  +0x328 stays set. FUN_02AF5CD8 runs the ground check FUN_02D4A4D0 (vt +0x50C) only while +0x328 is 0. PlayerMove's enter
  sets +0x8EC bit 0 (0x02CB3284), and nothing clears it.
- Demo_RideHorse users (all event flows searched): MiniGame_HorsebackArchery, MiniGame_HorseRace (no get-off, no flag
  check), OldKorok_Help<InitTalk_OldKorok> and Find_Impa (LastRiddenHorse_ForEvent if CheckPlayerRideHorse, true on the
  Master Cycle too). RideHorseForEventAction FUN_032D63D0 skips the tie if he rides. Actor names resolve in 0x02DC5DE0.
- vanish_motorcycle (EventInfo; event +0x278 bit 0x20000): MotorcycleRoot (calc FUN_02770A14, check FUN_02770274) drops the rider
  and removes the Master Cycle while the event loads. Set on every event that runs Demo_RideHorse.
- Event pause: FUN_031CBCB4 (EventMgr, actor) decides for non-members, stored as actor flag 0x3F (+0x370 bit 31) by vt
  +0xE4; read by FUN_0379E018 (vt +0xB4). FUN_0378AA30 walks the calc parents (+0x68): a paused parent pauses the child.
  Race finish softlock: Link lands on a paused wild horse, becomes its child, never runs Demo_RideHorse.
- Registered horse not mountable afterwards: unride FUN_0330556C gets the horse through FUN_0378DE50, which returns 0 when
  isAccessingProcSafe says no, so her rider type (rideable +0x100, setter FUN_0331DFAC refuses while one is set) and rider
  link (+0x110) stay. HorseRiddenAI (vt 0x102AA580) enter FUN_0331E314 turns the attention points Ride / Ride2 / JumpRide
  off, leave FUN_0331E264 on; its calc ends only at rider 0. Reloading her clears it.
- +0x8D4 bit 0x200 (on the ground) is zeroed before a script sees it: it cannot be read in on_frameadvance.

## Round 34: button prompt triggers, Select Part Move

- World view > Button prompt triggers (botw/prompttriggers.py): the attention clients of the live actors within 40 m,
  read from the game's objects. Actor +0x3D0 holder {+0x8 count, +0xC clients 0x48 each}; client +0x0 owner, +0x4 ->
  +0x54 AttClient resource (+0x240 AttType, +0x244 action code, +0x33C / +0x340 checks), +0x24 the per-check matrices
  calcMtx fills (0x035DFCF8), +0x2C owner scale. Check class from its vtable at +0x48 (Line 0x102EE4B0 ... UnderWater
  0x102EEA80); parameter objects are 0x10 apart from +0xBC. Area check 0x035D67F0: FromPlayer off = area on the owner,
  Link's attention point tested; on = area on Link's matrix, the owner's point tested. Line 0x0339C0E0 runs between the
  two attention points; Angle 0x035DB464 uses Link's matrix for his facing. State checks call the attention manager's
  player object (+0x6AC) virtuals +0x9C / +0xDC / +0xF4 / +0x224 (riding / swimming / carrying / fire), here as guest
  calls. Line of sight here: the decoded map collision (indexed in 16 m cells) and one terrain collideSpheres call.
  The game's verdict: the manager's list of the client's AttType.
- Player > Select Part Move (botw/selectmove.py): the attention point (patch hook on the blr 0x02D4EFFC of Link's routine
  FUN_02D4EFE4, r3 = Link, absolute writes +0x28C..+0x294), the main body or one of Link's other rigid bodies
  (translation +0x120 and swept centres +0x130 / +0x140 moved together, velocity +0x1B0 zeroed, every frame), each held
  where it was put until let go; the free camera circles the selected part.

## Round 35: data from the running game, Actor viewer stick moves, layout

- **Game data from the game.** `cemu.files.read(path)` / `listdir(path)` (new natives `game_file_read` /
  `game_file_list`, ScriptCodeHooks.cpp → `fsc_extractFile` / `fsc_openDirIterator`) read the running title's files
  through Cemu's virtual file system, from any thread. `botw/gamedata.py` runs `decode.run()` on a background thread
  with `decode.GameFiles` (paths `/vol/content/...`, DLC `/vol/aoc0005000c101c9400/0010/...`) and writes to this
  user's folder (see scripting-build.md, "BotW menu game data"), by itself and silently; the collision files come
  last (the Havok reader is now `botw/hkpack.py` / `botw/hkshape.py`; checked byte-identical on A-1-0).
  `assets.DECODE` prefers that folder once complete; a dump-made `CEMU/decode` folder is only a fallback. Checked: decoding through `GameFiles` gives
  byte-identical JSON to decoding the dump folder.
- **Select Part Move** (renamed): the menu closes when it is turned on, and the pad is read only once every button
  is up, so the B that closed the menu no longer turned it straight off.
- **Actor viewer: move with the sticks.** X in the list (or the "Move with the sticks" field): the menu closes, the
  free camera stays on the actor, left stick moves it relative to the camera, ZR / ZL up / down, Y faster, B stops.
  Only one of Select Part Move and this runs at a time.
- **Free camera start.** Adding or removing a code hook makes Cemu drop its compiled code (the stutter). The free
  camera's and Select Part Move's hooks now stay once made (off only stops their writes), and the free camera's is
  made during loading screens or while the World view page is open, where the stutter is not seen.
- **Layout.** Player page: narrower live column, the chosen field's explanation in a box at the bottom right. World
  view page: wider panel, explanations in a box at the bottom right. Event flows: DemoNNN_N flows show their name
  (demo_names.json) beside them, and the search matches those names.

## Round 36: C++ for the time-critical parts, Attention Display, inspect with the free camera

- **C++ helpers** (src/scripting/ScriptFast.cpp, bound in Scripting.cpp; see src/scripting/README.md): batched reads
  `memory.read_many` / `read_u32_many`, and `cemu.fast` with the attention area shapes (`shape_geometry`, the same
  segments and triangles as the Python, checked to 5e-5) and a triangle index for line of sight (`tris_*`). The menu
  stays Python; botw/prompttriggers.py uses these when the build has them and its Python way otherwise. Its reads are
  now batched for every actor at once (holders, clients, resources, one 0x284-byte owner read each, stored matrices),
  where it made ~40 calls per client before (measured in Kakariko: 15 ms of the frame's 24 ms).
- **Crash fixed:** a freed actor's holder pointer plus 0xC ran past 4 GiB and `is_valid_address` raised
  OverflowError. Now such a number is simply not valid (Python check and the native), and batched reads give None.
- **Attention Display** (was Button prompt triggers): Button prompts and Target radius are read and drawn on their own
  (either alone works; what is off is not even read), and Filled shapes draws their areas see-through (GROUP_DISCS).
- **Game data builder** waits at its next file while the menu's frame runs (Builder.check), so it no longer eats into
  Cemu's per-frame time budget (the "Cemu API calls must run in the script's frame callback" error on opening the Map).
- **Inspect only this object** (World view > Inspect centre object, or L + R + right stick click; a saved
  Down + L + R + ZL moves to it): only the centre object or live actor is shown and the free camera circles it (right
  stick turns, left stick zooms, ZR / ZL aim up / down; it follows a moving actor). The same combination again turns
  both off; the free camera turned off another way ends the focus too.

## Round 37: steady frame rate with everything on

Measured with everything on (perf.json): the menu used ~18 ms of each 33 ms frame (worst 37 ms).
- **No more line tracer.** Cemu enforced the 250 ms script budget with `PyEval_SetTrace`; with a trace function set
  CPython 3.11 drops its specialised fast paths and calls C on every line: the same Python ran 3.7x slower (76 ms
  plain, 287 ms traced, measured). A watchdog thread now enforces the budget and Stop (PyThreadState_SetAsyncExc),
  so every Python part of the menu runs at full speed. The host tests (infinite loop → TimeoutError, Stop) pass.
- **C++ for the heavy loops** (src/scripting/ScriptFastGuest.cpp, `cemu.fast`), each checked equal to its Python twin on
  synthetic guest memory (shapes of every kind, a compressed mesh with a palette, an actor list), and the scripts'
  use of them by tests/test_botw_fast_paths.py:
  - `mesh_triangles`: the map collision meshes (livecollision; was 8 ms a frame for seconds after a load, the drop
    to 21 fps); its per-frame slice is now 4 ms and a whole mesh is one call.
  - `botw_actors`: the live actor list walk and every actor's reads (was an 18 ms spike every 20 frames).
  - `havok_shape`: live collider outlines and fills of moving bodies; the bodies' transforms and RigidBody words
    are read in two batched calls, and actor positions (track) in one.
- **Measured after the rebuild (Hyrule Castle, everything on):** every stage under 2 ms except "objects (load)", 31 ms
  on average (worst 174 ms): any change of the terrain grid or the collision version rebuilt everything (map
  objects, all of the collision merged, coloured and uploaded, the occluder). Now load() keeps the map objects apart
  from the collision, and load_collision rebuilds only the part that changed: the static collision (GROUP_MESH /
  GROUP_COLLIDERS) when the game's bodies change, the terrain heightmap and water in a group of their own
  (GROUP_TERRAIN 12; Cemu now has 16 mesh groups, an older build falls back to GROUP_MESH). perf.json gains the
  count of each stage and laps "collision: static rebuild" / "terrain rebuild" / "occluder + legend".
- **Watchdog and Cemu's own work:** installing a code hook makes Cemu drop its recompiled code (496 ms measured in
  game); that time is the emulator's, and the watchdog now does not count it (Untimed), also when it was about to
  fire; a host test with a 400 ms hook install checks it (and fails without the fix).
- **Measured after that (Hyrule Castle):** script 7.9 ms a frame (was 36); the rest of the frame was Cemu drawing the
  script meshes on its render thread (up to 200,000 fills and 62,500 lines a frame with fills on). MeshProjector now
  projects on several threads, sorts by depth with a radix sort of (depth key, index) and copies each primitive once
  (44 -> 12 ms on a synthetic 150,000-primitive scene, identical output); LatteOverlay reuses last frame's projection
  when the meshes and camera are unchanged, writes ImGui vertices in batches (lines as plain quads) and records its
  time: overlay.mesh_stats(), written to perf.json as "cemu render: ...".
- **Focus camera: observe or move (X).** While L + R + right stick click circles an object, X switches to moving it
  with the sticks (the Actor viewer's Move: left stick relative to the camera, ZR / ZL up / down, hold Y faster; the
  right stick still turns the camera, which keeps its distance) and X again back to observing. A map object is moved
  through its live actor, so it must be loaded. The combination again (or the free camera off) ends all of it.
- **Moved trigger areas follow their actor.** A trigger area whose live actor was moved (Actor viewer, focus camera X,
  or the game) is drawn and contact-tested at the actor's position (map rotation and size kept; 5 cm tolerance). The
  live list now also runs when only Trigger areas is on. The game already used the moved place, which is why another
  event fired where the moved one was taken; the overlay used the map file's place until now.
- **Messages at the top left in full.** They wrap onto up to four lines of 900 px (were cut at 560 px) and stay up
  longer the longer they are.
- **Select Part Move: X locks a part.** The part is held where it is, also after B stops Select Part Move, while Link is
  played normally, until X unlocks it, it is given back, or the stage changes. Also a Player page button.
- **Lighter panels.** Every menu, page and panel is more see-through (panel alpha 0xE8 -> 0xB8, page shade 0xC8 ->
  0x96, cells 0x88 -> 0x70) with a slimmer frame (inner line 2 px in, was 4; corner cut at most 6 px). The Event panel
  is 360 px wide (was 440) and wraps its values onto up to four lines (they were cut at 52 characters).
- **A little lighter still, bolder text.** Panel alpha 0xB8 -> 0xA4, page shade 0x96 -> 0x84, cells 0x70 -> 0x64.
  Menu text was made bolder (each glyph twice), which read worse; it now has a dark outline instead: four copies of
  each glyph in assets.OUTLINE (0x90000000, toned down a quarter from 0xC0; or the shadow colour given) 0.03 em (0.6-1 px, so big headers do not get a detached rim) left, right, up and down,
  all drawn before the letters. Text costs 5 overlay commands a glyph (was 2 with a shadow, 1 without).
- **Menu header.** No "game input held / on" and no "Main" line: the title sits lower, just above the rule; inside a
  folder its path shows on the right under the row count.

- Rotation Bug probe: `CONTACT` kind and `touching:` lists. Reads each body's Havok contact list (hkpLinkedCollidable
  collisionEntries, body +0x60), the agent entries, the blocks they point to and the contact atoms, for "not a
  number". `HIDDEN` now covers the Havok body from +0x88 to +0x240.
