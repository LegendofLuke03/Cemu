# Wind Waker HD script port

The bundled `scripts/ww` package is a guarded port of the useful control and
inspection portions of the original GameCube Wind Waker Python scripts. It is
for **The Wind Waker HD USA, title `0005000010143500`, version 0, Cemu RPX hash
`B1C033DD` only**. The loaded Ghidra program's SHA-256 was matched against
`CGames/TWWHDUSA/code/cking.rpx` before the USA profile was written.

Every public operation calls `ww.profile.require_supported()` before a live
memory access. A title, version, or RPX-hash mismatch stops the script before it
writes memory. PAL (`0005000010143600`) remains intentionally unsupported: it
has a different executable and no guessed address translation is included.

## Included scripts

| Script | What it does |
| --- | --- |
| `tww_inspector.py` | The Inspector's tabbed row/column canvas window. Tabs: Processes, with sub-tabs Processes (every process — actors, kankyo, message processes such as METER, cameras, scenes — including actors only in the actor queue and queued creations/deletions, with kind, name, what its last frame did (Execute: running / skipped / frozen by stopStatus / paused; Draw: drawn / skipped / culled / hide next / paused, '-' for processes that do not draw), lifecycle (active, creating, deleting), bsPCID, layer, proc name and address; sortable on every column and searchable by name, proc, class, state, PID or address; the status line counts processes by kind and how many executed and drew; click a process to expand its instance size and known fields, an actor's execute/draw-skipped condition bits, each status bit, cull type and stopStatus, its create request or delete timer, and its whole decomp class tree — `class daPy_lk_c` with its bases down to `fopAc_ac_c` and `base_process_class` — at HD offsets, all editable inline) Message Manager (HD's MsgMgr singleton: the play-struct message status with the GameCube status names; the current message id and box handler; the lookup state — INF1 entry index, looked-up id and its "%05d" text, the open message's INF1 entry pointer and tact-song flag; the message boxes — each window's menu state (open windows first), message id, flags and its TextBox panes with the decoded text, so talking to a sign shows the sign's text; the window objects each handler uses — talk window, default text box, choice window, message-only screen, the other windows and the dMesg_tControl — shown as live or null; MsgMgr's remaining settings; the open message's INF1 entry bytes with the box type and the three fields copied into play; and the live message processes with their execute/draw state; values editable), and Player (Link's fields with addresses in Position / Velocity and speed / Facing and input / Camera / Save status / Actor folders); Runtime, with sub-tabs Game Info (`g_dComIfG_gameInfo`'s `save` and `play` objects as an expandable tree of the decomp class layouts, primitive values editable inline, the search box filtering by field path, and an HD column saying how each field's HD placement is known — see below), Actor Globals (one folder per HD actor profile: its `g_profile` record, its create/delete/execute/isDelete/draw method table, how it was matched to a GameCube class, and its live instances as class trees) and Game Globals (the HD globals by library: f_pc, f_op, d_com_inf_game, d_stage, m_Do_ext, camera/matrices, d_msg; the profile list follows each pointer to its profile); Flags, with sub-tabs Story Flags (event bytes 0x00–0x6F), Event Registers (bytes 0x70–0xFF; multi-bit cells are values edited inline), Scene Flags (the current stage's live `dSv_memory_c` — chests, switches 0–127, items, visited rooms, small keys, dungeon items — plus stage switches 128–191 from `mDanBit`; the Stage bank drop-down in the sub-tab strip switches to any saved bank 0x00–0x0F (read-only) or back to the current stage) and Zone Flags (every loaded zone, Link's first: switches 192–239, items 0x40–0x4F and actor setIDs 0–511, folded); zsr.gg names where the sheets have them, otherwise generated names; click a bit to toggle it, right-click a row to copy its byte address; Colliders (the cCcS AT/TG/CO lists from this frame's snapshot with types, owners and shapes; click a collider to expand its AT/TG/CO/object/shape fields, each editable); BG (sub-tabs: Meshes — registered background collision meshes; Ti Record — each mesh's triangle property records, expandable into their decoded bit fields, each editable; DZB group — group records with room and water/lava/poison/light flags, expandable and editable; Triangle — the Triangle Inspector for Link's floor triangle or a typed `slot:index`); Stage (Stage Info sub-tabs: Transition — current and next stage (the next stage name editable as text, up to 7 characters), saved restart and turn-restart records, all editable; SCLS — the stage's and every loaded room's exit tables as folders, each exit's stage name, start point, room, wipe and spare bits editable; FILI — each loaded room's parameter word and sea level with every bit field (dark room, Tingle Tuner, dark slot, photo depth, wind, wind line, particle bank, Song of Passing, unknown bits) editable on its own; RTBL — room loading groups with count, reverb, time, their spare bits and each room byte decoded into room number, background and bit 6, all editable; EVNT — the stage's event selectors with every byte and the name editable and the event each resolves to; Events — event_list.dat as a tree: running staff, then each event with its state, variables, live start/finish flags and staff, each staff with its variables and cut chain (the current cut marked), each cut with its variables, flags and property chain, each property with its values and variables, all editable; Loaded — every staff, cut and property record in pages of 64, linked or not; STB — the playing JStudio demo: mode, frame and frame-excluding-suspension (editable), the data pointer and demo archive, then the STB header, blocks (object flags, ID), sequence commands and decoded paragraphs with editable values; Build)); Heaps (GameHeap, GameHeap2, ZeldaHeap, CommandHeap and ArchiveHeap: range, used/free totals and counts, largest free block and a usage bar with process-owned blocks in gold; click a heap to list its blocks with the process that owns each one; read-only). Each tab remembers its last sub-tab. Right-click a row to copy its address. |
| `collision_viewer.py` | The Collision Viewer's background collision, drawn over the game with the game camera in the original's colours (ground dark grey instead of the original's white, slopes, walls, vertical walls, roofs, movable BG), with its Collision and View toggles, opacities, draw radius, collision wireframe (its own opacity and thickness; coloured by surface type — ground dark grey, slopes red, walls green / dark green, roofs blue, movable BG purple — or plain white), Coordinate Dot, Actor Names and movable-BG owner names, the Colliders group (a "Collider wireframes" toggle independent of the collision wireframe, push/attack/target toggles, collider wireframe opacity and thickness, "Filled colliders" with its own fill opacity, "Keep last colliders while none register (pause)" and "Freeze collider list" (shared with the Inspector's Colliders tab), and info/name labels), the Triggers group (load zones — ScnChg scene-change boxes plus, with "Load zone floors", every collision floor whose Ti record names an exit (exit id = Ti word 0 bits 13-18, 0x3F none) drawn as a 400-unit-tall volume labelled with its exit id — event, switch and other tag areas; filled, opacity, on top, names), the Culling group (each cull-checked actor's cull box or sphere, green when the game drew it, red when not, with names; "Filled cull volumes" with its own fill opacity), "Link floor ray (engine result)" and the "Triangle Inspector" (outlines Link's floor triangle and lists its Ti properties on screen). Name and info labels are bold (double-struck over a dark outline) in saturated colours; `ww/draw.py` keeps everything working on Cemu builds without per-group mesh styles or bold text — labels are bolded from plain text commands, collider/cull fills are merged into the trigger fill group and collider lines into the on-top group with their opacities baked into the colours, and all lines share the collider thickness — on builds without `overlay.text(bold=)` / `overlay.mesh(thickness=, opacity=)`. |
| `actor_debug_info.py` | Periodic bounded actor-list snapshots. |
| `warp_to_stage.py` | A one-shot, configurable guarded stage transition. |
| `record_inputs.py` | Writes Cemu GamePad (`VPAD`) samples to a Cemu-specific CSV. |
| `playback_inputs.py` | Replays that Cemu-specific CSV through the script controller override. |
| `ww_server.py` / `wwctl.py` | Local file-backed bridge for status, snapshot, actors, warp, teleport, speed, and health. |
| `predict_position.py` | Angle-easing diagnostic, with its movement assumption printed in output. |
| `windwaker_conduct.py` | Three-beat Wind Waker right-stick helper while the verified procedure is active. |
| `disable_chest_darkness.py` | One-shot loaded-treasure-chest lighting editor. Use only after a manual save; it has no live-game validation yet. |
| `camera_probe.py` | Draws a cross on Link's projected feet and prints the camera matrices. Run it first to confirm the overlay projection. |
| `wwhd_menu.py` | In-game debug menu in Wind Waker's menu style (navy panels, gold frame and name plate, bobbing gold cursor, GameCube-coloured button prompts, dialogue-box messages), driven by the GamePad or a Wii U Pro / Classic controller (hold L, press Minus). The game keeps receiving input while the menu is open unless Menu > Block game input is on. Sections: View (collision mesh, colliders and a free camera toggled from the pad, with opacity, radius, collider roles and names, hide game picture; the free cam is driven by the left / right sticks, ZR / ZL and R while the menu is closed, Link holding still unless "Link keeps control"), Player (Move Link: with the menu closed the left stick moves Link relative to the camera, ZR / ZL raise / lower him, the right stick turns him, hold R for 3x, the game's input held neutral. WWHD updates actors on a different emulated core than GX2SwapScanBuffers, so positions written from a frame callback race with Link's update and are lost; Move Link instead places him with an absolute patch hook at the entry of daPy_lk_c::posMove (0x023FDA70, opcode 0x9421FF28, Link in r3) that writes current / old position +0x314 / +0x300, zeroes speed +0x33C / +0x370 and sets current and shape angle Y +0x322 / +0x32A (16-bit absolute hook writes; posMove reads the shape angle) on his own thread; Link's position, velocity, speed, facing, room and action; health, magic, rupees, wallet; Inventory: the 21 item slots (written the way the game's item-get does it: the slot, its got bits in dSv_player_get_item_c +0x51, the Sail / Swift Sail on item button 5, and the live button items mSelectItem; Use Sail / Use Swift Sail actions), item-button assignments, equipment, ammo and capacity, Spoils / Bait / Delivery bags with counts, songs, Triforce shards, pearls, mCollect; position save/load slots), Stage (current stage, the next-stage request editable and latched, every stage and room exit warpable, room FILI bit fields, the event list), Flags (Story Flags and Event Registers in 16-byte groups with each bit's zsr.gg name and 0xBBMM code, multi-bit registers editable as values; Scene Flags for the current stage, live, or any saved stage bank, read-only; Zone Flags for every loaded zone; a flag-code tool to look up and set any 0xBBMM event flag; a flag watcher (`ww/flag_watch.py`) that diffs the event, scene, stage-switch and zone flag blocks every frame and shows each flag the game sets, by name, at the bottom right, with a log), Collision (meshes, Link's floor query and his floor triangle's Ti bit fields), Colliders (the cCcS registry with each collider's fields; freeze / keep-last), Actor Processes (every process with last-frame execute/draw, editable base/actor/status fields, pause bits, move Link to an actor and back) and Menu. Values edit in place with the D-pad; Y locks a value (re-written every frame); R pins a row or a whole folder to a panel at the top right that stays on screen with the menu closed (pins are saved in the ww data directory and found again by path on the next run). |
| `wwhd_actor_viewer.py` | HD port of the viewer's "Actor Names" view: a marker and label for each loaded actor, Link in green, chests in gold. Its settings window has the Dolphin viewer's checkboxes: markers, names, addresses, Link, current room, chests only, name filter, max distance and Flip Y. |

The probe and actor viewer are read-only and draw with `cemu.overlay`; they also open
`cemu.gui` windows for their settings. The menu draws with `cemu.overlay` and writes memory
only when a value is confirmed, a lock is set or an action is chosen.

Inspector editing and folders: every editable value cell is outlined in gold. Click it and
a text box opens over the cell with the current value; Enter (or clicking elsewhere)
writes it, Escape cancels. Values are range-checked for their type, and bit-field rows
(Ti records, DZB groups, FILI) do a read-modify-write of just their bits. Section headers
are folders: click one to collapse it (`▸ … (N rows)`) or expand it again (`▾`). An
expanded collider's field groups are folders too. Collapsed folders are remembered per tab
for the session. Changing tab, sub-tab or scrolling closes an open editor without writing.

`wwctl.py` runs in host Python. Start `ww_server.py` inside Cemu first, then run
for example:

```sh
python3 scripts/wwctl.py snapshot
python3 scripts/wwctl.py warp sea --room 44
```

The embedded server and host client use `CEMU_WW_DATA_DIR/control` when the
environment variable is set. Otherwise both use a private per-user temporary
directory. Input recordings use the sibling `input-logs` directory. This avoids
writing into the application's bundled `scripts` directory.

## Mapping basis

The port keeps HD mappings separate from the GameCube originals. The USA profile
uses the matched executable's `gComIfG_inf_c` at `0x1046F0B0`, including the
pending-stage structure at `0x104741F0`, Link pointer at `0x10474BE4`, dynamic
save-data pointer at `0x101F84DC`, actor queue at `0x101F3328`, and stay-room
value at `0x1047E6C8`. Actor traversal uses the HD tag layout: next link `+0x8`,
actor pointer `+0xC`, process type `+0x0E`, position `+0x314`, rotation `+0x320`,
room `+0x326`, and velocity `+0x33C`.

The process-name table is read from the verified HD table at runtime. The port
does not assume GameCube numeric `PROC_PLAYER` or `PROC_TBOX` IDs. That table holds
stage object names of at most seven characters (`kusax1`, `takara`, ...), so it can
never contain `PROC_PLAYER` or `PROC_TBOX`. Earlier revisions compared against those
names, which made `Player()` and `TBox()` fail on every call. Link is now identified
by the game's current-player pointer (the same global `d_camera`'s draw reads), and
chests by the process id of the `takara` object name. Actors expose `label` ("Link"
for the player, otherwise the object name) and `is_player`.

Background collision (`ww/collision.py`) uses the same structures as the GameCube
reader; each was checked in the USA executable. The dBgS manager is
`g_dComIfG_gameInfo + 0x12A0` (the `cBgS::GroundCross` call at `0x02113CE0`). Its
256 `m_chk_element` slots are 0x14 bytes: `cBgW*` +0, in-use flags +4, actor id +8 and
actor +0xC (`cBgS::GetBgWPointer`, `GetActorPointer`, `cBgS_ChkElm::init`). In `cBgW`,
the flags byte is +0x6C, the world vertex table +0x90 and the DZB header +0x94
(`cBgW::Set`). The DZB header counts are at the GameCube offsets. Surface classes
and colours follow the original viewer. Story flags are at `*0x101F84DC + 0x644`, read by
`dSv_event_c::isEventBit` with the GameCube bit encoding; GameCube uses +0x624.

Colliders (`ww/colliders.py`) come from the cCcS registry at `game_info + 0x26A4`
(GameCube +0x27A4): AT[256] at +0, TG[768] at +0x400, CO[256] at +0x1000, all[1280] at
+0x1400 and the four counts at +0x2800..+0x280C. In `cCcD_Obj`, AT sprm/rprm/hit object/type/
power are +0/+4/+8/+0x10/+0x14, TG sprm/rprm/type +0x18/+0x1C/+0x28, CO sprm/rprm
+0x2C/+0x30, the object vtable +0x3C, area flags +0x40 and the `cCcD_Stts` pointer +0x44
(owner actor at stts +0xC). The shape vtable is at +0x114 and its data from +0x118. Shapes
are told apart by vtable: capsule `0x1004AF18`/`0x1004AF70`, triangle `0x1004B010`/
`0x1004B068`, cylinder `0x1004B108`/`0x1004B160`, sphere `0x1004B200`/`0x1004B258`
(object/shape).

Registration timing. `cCcS::Set` (`0x0200E240`) registers colliders during actor
execution; `cCcS::Move` (`FUN_0200E558`, called from `dScnPly_Draw` at `0x025AF938`) runs the
checks and then zeroes the four counts at `0x0200E594`. By `GX2SwapScanBuffers`, where scripts
run, the whole registry (counts and arrays) reads 0, so live reads showed nothing.
`ww/colliders.py` arms a code hook (`cemu.memory.add_code_hook`, a script breakpoint type in
Cemu's debugger that copies the registry's 0x2810 bytes when the instruction runs and then
continues) on `0x0200E580` (`lwz r12,0x2850(r31)`, opcode `0x819F2850`): after the three check
passes, before the clear. Measured live: `Set` fires once per registration (3 a frame with Link
alone), every instruction of Move once a frame. Move is reached through a tail-jump thunk
(`0x02518798`: `b 0x0200E558`), and Cemu's recompiler compiles the thunk with its own copy of
Move while recording only the thunk's range; writing the breakpoint invalidated Move's own
compiled function but not that copy, so the hook fired only if something else recompiled the
thunk. Script code hooks now drop all compiled code when they are added or removed. The
registry is decoded once per game frame and shared by every script that reads it (keyed on the
hook's hit count), owner names are re-read every 30 frames, and collider wireframes are cached by
shape, so the Inspector and Collision Viewer together cost about 5 FPS on a busy island instead of
15. The
Inspector and Collision Viewer show the source: "frame snapshot" (hook), "live registry" (the hook
has not fired yet), or "uncleared arrays" (hooks unavailable). The hook checks the opcode before
installing, so another title or revision refuses it instead of patching code.

Runtime (`ww/runtime.py`, layouts in `ww/data/layouts.json`: the 92 GameCube decomp classes
reachable from `dSv_info_c` and `dComIfG_play_c`). `dSv_info_c` is laid out as on GameCube. HD's
`dComIfG_play_c` is 0x4A90 bytes (GameCube 0x4A7C); its constructor (`0x0251FD94`), `ct`,
`itemInit` (`0x025248BC`), `createParticle` and `dScnPly_Execute` place its members relative to
GameCube as follows: same offset up to `mStageData` (HD size 0x80, GameCube 0x84); `mRoomCtrl` gone;
−8 for `mEvtCtrl`/`mEvtManager` (HD 0x540, GameCube 0x53C); −4 for `mAttention` (HD 0x198),
`mVibration`, `mDetect`; an HD-rewritten pointer block 0x4794–0x480C with `mpMenuArchive` 0x47A0,
SafeString `mLkDArc` 0x47B0 (reads "LkD00"), `mParticle` 0x4810, `mDemo` 0x4814; −0x18 from the
packets through `mMesgStatus` (`mpWoodPacket` 0x4820, `mDlstWindow` 0x482C, `mpPlayerPtr` 0x4894,
`mItemLifeCount` 0x48A4); `mSelectItem`/`mSelectEquip` are `u8[5]` at 0x491B/0x4920; −0x16 after them
(`mMetronome` 0x4931, `mGameoverStatus` 0x4943, `mMenuCollect` 0x4944, `mHeapLockFlag` 0x494C);
`mInputPassword` is a `WBufferedSafeString` at 0x4950; +9 for `mMesgBgm`..`m2dShow` (0x4982); +0x10
from `mMesgCamInfo` to the end (`mpAgb` 0x4A34, `mCurrentGrafPort` 0x4A70, `mIkadaLinkPos` 0x4A78,
`mpItemTable` 0x4A84, `mpFmapData` 0x4A88). Fields are marked ✓ (offset read from HD code), GC
(GameCube layout in a block that sits where HD puts it and keeps its size), GC? (inside a class
whose HD size differs, may be off) or HD (HD-only, from the constructor). Live check: `mCurrentWindow`
points at `play.mDlstWindow`, `mShipRoomId` is the current sea room, `mItemNowLife` is the health
in quarters. Not yet mapped: `drawlist`/`mResControl` after `play`, the GameCube archive pointers,
and the GameCube archive pointers.

Processes and Actor Globals (`ww/data/hd_procs.json`, `ww/data/layouts.json` with all 931
GameCube decomp classes). HD has no RELs: every actor is linked into `cking.rpx`, and
`fpcPf_Get` (`0x025E10E0`) indexes `g_fpcPf_ProfileList` at `0x101F3EE0` (486 pointers). An HD
profile is `layer` +0, `listID` +4, `listPrio` +6, `procName` +8, `method` +0xC, `instanceSize`
+0x10, `sizeOther` +0x14, `parameters` +0x18, leaf draw method +0x1C, draw priority +0x20, actor
`sub_method` +0x24 (create, delete, execute, isDelete, draw), `status` +0x28, `group` +0x2C,
`cullType` +0x2D. Each HD proc was matched to a GameCube proc and class by its object name (the HD
object-name table at `0x101EBFDC`, 0x329 × 12 bytes, against the decomp's `l_objectName`; 434
procs), then by order constrained by the `d_a_*.cpp` assert strings and instance sizes (49), with
one left unmatched; examples PLAYER 168 (`daPy_lk_c`), TBOX 292, BK 189, GRASS 435, PLAY_SCENE 7.
`base_process_class` keeps the GameCube offsets up to +0xB0, adds an HD word at 0xB4 and moves
`mSubType` to 0xB8 (size 0xBC); `leafdraw_class` follows at +4 (0xC4). `fopAc_ac_c` (from
`fopAc_Create`) puts GameCube [0xC0, 0x1BC) at +4 (`mAcType` 0xC4, `mAcTg` 0xC8, `mDwTg` 0xDC,
`sub_method` 0xF0, `tevStr` 0x110, HD size 0x1C8) and GameCube [0x1BC, 0x290) at +0x11C, size
0x3AC, so a derived actor's own fields sit at their GameCube offset + 0x11C. They are marked GC when
the HD instance size minus the GameCube size is 0x118–0x120 and GC? otherwise (Link: HD 0x8284,
GameCube 0x4C28). Live check: Link's `current`/`old`/`home` positions, `actor_status`, model
pointers and the method table entries point into code and heap as expected.

Process lifecycle (`ww/process.py`). The creation queue g_fpcCtTg_Queue is 0x101F39A4 {head, tail,
count} (fpcCtRq_Create 0x025DDAD4; a request keeps bsPcId +0x3C, process* +0x40, layer* +0x44, the
GameCube layout) and the deletion queue g_fpcDtTg_Queue is 0x101F3A1C (fpcDtTg_ToDeleteQ 0x025DDE2C
links process + 0x4C and sets its timer +0x18 to 1). fopAc_Execute (0x025D475C) and fopAc_Draw
(0x025D4654), found through the fopAc method table at 0x101F3088, set condition (+0x2E4) bit 0x2 when
they skip the actor's execute and 0x4 when they skip its draw; they skip both while status (+0x2E0) &
stopStatus (*0x101F3084) is non-zero, the draw when status 0x100 asks for a cull check that fails or
0x01000000 hides it, and the execute when status 0x80 is set and the actor was not drawn. Live on
Outset: 173 processes (164 actors, 4 kankyo, 3 scenes, 1 camera, 1 message: METER), 149 actors executing, 109 drawn; palms behind the camera show condition 0xE with status
0x40180.

MsgMgr (`ww/message.py`): MsgMgr::sInstance *0x101F4B5C, 0x9A4 bytes (MsgMgr::MsgMgr 0x025F7500).
FUN_025F7980 opens a message: it formats the id as "%05d" into the lookup substruct (+0x14; id text
+0x140), calls MessageResMgr::getMessage, which leaves the INF1 entry index at +0x12C, the id at +0x130
and the entry pointer at +0x240, stores the id at +0x938, and switches on the entry's +1 type byte to
pick the handler (+0x94C) and its window: 0 talk window +0x95C (types 1/9/0xE), 1 default text box
+0x954, 2/3/4 choice window +0x950 (types 2/7/6), 5 message-only screen +0x960 (ids 0x266,
0xEDC-0xEE3); 6 is the constructor's "none". setMesg_tControl stores the dMesg_tControl at +0x970;
tactMessageSet sets +0x920. Live: message 802 (entry index 393, type 2) in the choice window.

Message boxes (`message.windows()`, the Message Manager tab's "Message boxes" folder). Each window is a
menu object: +4 its class vtable, +0x18 a MenuStateChanger (+4 the state to start in, +8 the holder;
the current state id is holder +8, else changer +4, else NullStateID 0x1020F32C). A state id keeps its
"::StateID_..." name pointer at +4 (the names are registered in FUN_026FFA48). A closed window sits in
StateID_Blank; the sign window is StateID_CloseWait while it waits for A. Window +0x5C is a message id
(FUN_026B696C sets it with +0x84 and the position +0xF8..+0x100), +0x110/+0x111 flag bytes. The text
lives in nw::lyt TextBox panes the window points to (pane +8 vtable 0x1010BE80, name +0x80, UTF-16BE
text pointer +0xA4, capacity u16 +0xCC, length u16 +0xCE); text tags are 0x000E, group, tag, parameter
byte count, parameters (signpost arrows are 3:9 and 3:10). Some panes still hold the layout's Japanese
placeholder text. Live: reading the Outset signpost shows the choice window (+0x950) open with
T_Msg_00 "← Watchtower / Forest of Fairies →".

Message processes. HD keeps only a few fopMsg processes; dialogue boxes are drawn by MsgMgr and are
not processes. The tail of the profile list was re-identified from code (`hd_procs.json` source "code"):
476 CAMERA, 477 CAMERA2 (same profile and size), 478 KYEFF and 479 KYEFF2 (kankyo methods), 480 TIMER
(its create helper checks play.mTimerInfo and creates proc 0x1E0), 481 METER (create = dMeter::create
0x02595C6C, 0x3044 bytes), 482 an HD stub message process (every method returns a constant), 483
GAMEOVER (create = dGameover_c::_create 0x02549BE8). The earlier order alignment had shifted these.

Stage trees (`ww/stage_tree.py`). event_list.dat keeps the GameCube format in HD: dEvent_manager_c
(game_info + 0x52C4) starts with eight pointers {header, events 0xB0, staff 0x50, cuts 0x50, properties
0x40, floats, ints, strings} (`getSubstance` 0x025439E0 reads floats +0x14, ints +0x18, strings +0x1C;
property type/index/count +0x24/+0x28/+0x2C); header counts at slot × 8 − 4. `dEvDtStaff_c::advanceCut`
(0x02540A18) gives the staff fields (current cut +0x38, action +0x3C, wipe +0x40, timer +0x42, advance
+0x46, has-action +0x47); `dEvDtCut_c::startCheck` (0x025408E8) reads start flags from cut +0x28 and the
shared flags (dEvDtFlag_c, 0x140 words) at game_info + 0x5300; `flagSet` (0x02540848) sets bit n & 31 of
word n >> 5. HD's demo manager keeps its state in statics: `dDemo_manager_c::create` (0x02528CEC)
stores the STB data pointer in 0x101D6004 and the update (0x025291C8) advances the frame 0x101D6008 and,
when JStudio is not suspended, 0x101D600C; mode 0x101D6010 is 1 while playing and 2 when finished;
`dStage_roomControl_c::mDemoArcName` is 0x1047E6B8. Idle loaded STB files are not listed: HD loads
archives through ResLoadTask rather than GameCube's dRes_control_c, which is not mapped yet. FVB
(function-value) blocks are shown by size only.

Flags (`ww/flags.py`). `dSv_info_c` is `*0x101F84DC + 0x20`: every caller of
`dSv_info_c::isSwitch` (`0x025BA0C0`) passes save + 0x20, and the offsets inside it are the
GameCube ones. `dSv_event_c` +0x624 (0x100 bytes; story 0x00–0x6F, registers 0x70–0xFF);
saved stage banks `dSv_save_c::mMemory[16]` +0x380, 0x24 each (`getSave` `0x025B9C9C`); the
current stage's `dSv_memory_c` +0x778 (`dSv_memBit_c`: `mTbox` +0, `mSwitch[4]` +4, `mItem` +0x14,
`mVisitedRoom[2]` +0x18, `mKeyNum` +0x20, `mDungeonItem` +0x21; verified in `isTbox`, `isSwitch`,
`isItem`, `onVisitedRoom`, `isDungeonItem`); `dSv_danBit_c` +0x79C (`mStageNo` +0, switches
128–191 at +4); `dSv_zone_c[32]` +0x7A8, 0x4C each (room s8 +0, `-1` when free per `initZone`;
switches 192–239 `u16[3]` +2; items 0x40–0x4F `u16` +8; actor setIDs `u32[16]` +0xC). A room's
zone is `mStatus[room].mZoneNo` at room status + 0x21F. Names come from the zsr.gg sheets in
`ww/data/flags.json` (GameCube sheets; HD may differ in places).

Stage Info (`ww/stage_info.py` and the Inspector's Stage tab). The current stage
(`dStage_startStage_c`) is `game_info + 0x5134`, the pending stage +0x5140
(`dStage_restartRoom`, `0x025C3D68`). Restart data lives in the save block, each 0x20 past
the GameCube offset: `dSv_restart_c` at `*0x101F84DC + 0x1148` (room +0, option byte +1,
option room +2, option point +4, option angle +6, option position +8, angle +0x16, position
+0x18, restart parameters +0x24; `setRoom` `0x025B9810`, `setRestartOption` `0x025B9834`)
and `dSv_turnRestart_c` at +0x1278 (position +0, parameter +0xC, angle +0x10, room +0x12,
ship position +0x24, ship angle +0x30, has-ship +0x34; `dSv_turnRestart_c::set`
`0x025B998C`). The last-scene speed and mode (+0x28/+0x2C) follow the GameCube layout
and are marked so. `dStage_stageDt_c` is embedded at `game_info + 0x5150` (vtable
`0x10055DE0`); its `getSclsInfo` slot (+0x16C) returns +0x4C. Room data is the static
`dStage_roomControl_c` status array at `0x1047E6CC`, stride 0x22C; each room's
`getSclsInfo` returns +0x38. SCLS info is `{s32 count; entry*}` with 0xC-byte entries
(name, start point +8, room +9, wipe = +0xA & 0xF), and the warp button latches the same
next-stage request that `dLib_setNextStageBySclsNum` (`0x02587EFC`) builds.

The other Stage Info tables were located through the chunk loaders' function tables (stage
`0x101EBCC0`, 34 entries; room `0x101EBE58`, 22 entries: `{char tag[8]; init}`) and the
setter each loader calls: RTBL is `dStage_stageDt_c` +0x10 (`{count; entry**}`, entry: room
count +0, reverb +1, time +2, room bytes at *+4), EVNT is `dStage_stageDt_c` +0x64 (as on
GameCube; 0x18-byte entries, name at +1), and FILI is each `dStage_roomDt_c` +0x18 (an
8-byte `{param; sea level}` record; the stage itself has no FILI). The bit layout of the
FILI parameter is the GameCube Inspector's. The event manager (`dEvent_manager_c`) is
`game_info + 0x52C4` (GameCube +0x52CC); its file header, events (0xB0 bytes, name +0,
staff count +0x7C, state +0xA4), staff and cuts pointers come first, as `getEventIdx`
(`0x02543F10`) and `getEventData` show.

Processes (`ww/process.py`). The layer list is a `node_list_class` at `0x101F3B18`
(`fpcLy_RootLayer`, and the layer constructor `FUN_025DEBF0`). Layers chain at +8, with id
+0xC, list array +0x10 (0xC bytes per list) and list count +0x14; a process's layer tag is
at +0x18 and the walk subtracts that. `base_process_class` is laid out as on GameCube
(`fpcBs_Create` `0x025DD414`, `fpcBs_SubCreate`, `fpcPause_Init`): type id +0, bsPcId +4,
proc name +8, pause flag +0xB, init state +0xC (0 creating, 1 created), create result
+0xD, profile name +0xE, profile +0x10 (its size at profile +0x10), layer pointer +0x2C,
method table +0xA8, append data +0xAC, parameters +0xB0. Kinds come from the type ids that
`fpcBs_MakeOfType` hands out at boot: leaf `0x101F3BD8` and node `0x101F3D60` (compared
with +0xB8), actor `0x101F3080` (+0xC4, `fopAc_IsActor`), and two more +0xC4 types at
`0x101F3408` and `0x101F3468` whose creators sit beside `fopKyM` and `fopMsgM`, so they are
labelled kankyo and msg. Non-actor processes have no name table on HD and show their
profile number. The GameCube per-class layouts (`inspector_layouts.json`) do not apply
to HD, so expanded rows list only these verified fields plus the actor fields.

Triggers (`ww/triggers.py`) decode the authored tag actors as the original did, but HD
renumbers processes, so the tag procs are found by their `d_stage.cpp` object names in
the executable's name table: `ScnChg` (load box, half extents |scale| x 100, at least 25),
`Evsw` (switch), `TagEv`/`TagHt`/`TagMsg`/`TagMd`/`TagKf1`/`TagKk1`/`TagKb`/`TagMk`/
`TagMd1`/`TagBa1`/`TagPo` (event) and `TagSo`/`TagIsl` (other; `TagIsl` x 10000), all
cylinders of radius |scale.x| and half height |scale.y| x 100 below their position.
`fopAc_ac_c::mScale` is at +0x330 (`fopAc_Create` `0x025D4C70`; GameCube +0x214). Evsw's
own cylinder collider (GameCube +0x2D8) is not verified on HD, so the scale fallback is
used. Trigger fills share the viewer's global fill opacity, so the trigger opacity is
baked into their colour relative to it (capped at the collision opacity).

The floor ray (`ww/floor.py`) reads Link's `dBgS_Acch` at Link + 0x80C
(`daPy_lk_c::makeBgWait` passes it to `dBgS_Acch::CrrPos`). Its layout matches GameCube
(`GroundCheckInit` `0x024F034C`, the ground step `FUN_024EFF50`): flags +0x28, ground Y
+0x94, ground plane +0x9C, triangle index +0xE8, BG slot +0xEA, query origin +0xF8.

Ti records are the GameCube 16-byte layout (`cBgD_t` +0x2C), decoded with the GameCube
Inspector's bit fields (`ww.collision.PROPERTY_FIELDS`: camera id, sound, exit id, wall /
special / attribute / ground codes, room camera and path, and the pass-through flags); a
bit-field edit is a read-modify-write of its 32-bit word. DZB group records (0x34 bytes) use
the GameCube field list (`ww.collision.GROUP_FIELDS`). There is no click-to-pick on the game
picture, so the Triangle Inspector selects Link's engine floor triangle or a typed one.

Heaps (`ww/heap.py`). HD's game heaps are `sead::ExpHeap`s created by `m_Do_ext`
(`JRKExpHeap::create`), not JKRHeaps: `gameHeaps[2]` at `0x1048CF28`, the Zelda heap at
`0x1048CF34`, the command heap at `0x1048CF3C` and the archive heap at `0x1048CF44`.
`sead::Heap` keeps its name at +0x10, start +0x1C, size +0x20, parent +0x24 and direction
+0x50 (`Heap::Heap` `0x0275589C`); `sead::ExpHeap` adds the free list at +0x98 and the use
list at +0xA8 (each: prev, next, count, node offset; `ExpHeap::ExpHeap` `0x02752C74`). A
memory block has its list node at +0, size +8 and alignment padding +0xC, and its data starts
at block + 0x10 + padding (`mergeFreeList`, `tryAlloc`). A block is attributed to a process
when its data pointer is that process's address. The Dolphin tab's reservation tools
(dragging free space into reserved blocks) and the FopMsg sub-tab are not ported.

Messages (`ww/message.py`). `dComIfG_play_c` sits at `game_info + 0x12A0`, as on
GameCube: `MsgMgr::messageSet` (`0x025F7DB0`) writes play +0x4926 at `game_info + 0x5BC6`.
The message status (`mMesgStatus`) is `game_info + 0x5BB2` (`MsgMgr::getMessageMode`,
`setMessageMode`); 0 is idle and 0xF "continues", matching the GameCube status list. HD
replaced the fopMsg text-box classes with a `MsgMgr` singleton at `*0x101F4B5C`
(`MsgMgr::createInstance`): its current message id is +0x938 and the handler it chose is
+0x94C (`FUN_025F7980`, which also copies the message entry's +4, +0xB and +0xE bytes into
the play struct; those are shown unnamed). The GameCube MSG tab's per-NPC dialogue fields and
message-cut decoding need HD class layouts and are not ported.

Culling (`ww/cull.py`) follows `fopAc_Draw` (`0x025D4654`) and its cull check
(`FUN_025D6CE8`); every actor offset is the GameCube one + 0x11C: cull type +0x2DB,
status +0x2E0 (0x100 = cull-checked), condition +0x2E4 (0x4 = not drawn this frame),
cull matrix pointer +0x348, custom box min / sphere centre +0x34C, box max / sphere radius
+0x358, far scale +0x364 (`fopAcM_setCullSizeBox` `0x025D674C`). Types 0x00-0x0D use the box
table at `0x101F30F0` (0x18 each, same values as GameCube), 0x0E is a custom box,
0x0F-0x16 use the sphere table that follows it, and 0x17 is a custom sphere. The colour is
the game's own verdict (the condition bit); the GameCube viewer also recomputed the clip
test, which would need HD's `J3DUClipper` layout and is not ported, and the HD port has no
free camera to show the game camera's frustum from outside.

Overlay projection reads two `j3dSys` globals written by the camera's draw
(`d_camera::camera_draw_maybe`, `0x024FFC40`): the 3x4 view matrix at `0x104B45F8`,
which `J3DModel::viewCalc` also reads, and the 4x4 device projection copied to
`0x104B470C` (`j3dSys + 0x14C`). `ww.camera.Projector` rejects a view that is not a
rotation or a projection without a `(0, 0, +/-1, 0)` w row, and accepts either row
or column storage for the projection. Whether these values still hold the 3D camera
at `GX2SwapScanBuffers` time, and whether the vertical axis needs flipping, is what
`camera_probe.py` checks in-game; set `FLIP_Y` in the probe and viewer if needed.

`TWWHD.json` from CemuMemoryEngine was used as a secondary memory-viewer preset
reference. It contains session-specific RAM values, so the scripts use the live
save-data pointer above instead of copying those values.

## Deliberately not ported

Still to port, each blocked on HD structure layouts rather than on drawing support:
the Collision Viewer's freecam (and with it the frustum view), its own clip-test
recomputation, leaf-exit projection, seams and click/drag selectors; the Inspector's
the HD-only parts of actor classes,
the Heaps reservation tools and FopMsg view, idle loaded STB files and FVB decoding, the Stage Info event docs and
the MSG tab's per-NPC dialogue and message-cut views;
heap/FopMsg tooling, and movement/glitch automation. The Collision Viewer also has no
freecam window or hardware canvas: collision draws over the game picture instead.
Dolphin-only APIs such as savestates, GameCube controller injection, debugger UI widgets, display/canvas hooks, and the
original GameCube addresses are not emulated. Those scripts are absent rather
than exposed with incompatible address tables.

## Validation boundary

The scripts pass Python syntax compilation, and `scripts/tests/test_wwhd_ports.py`
runs the probe, menu, actor viewer and chest script against a synthetic USA-v0
memory layout. It checks projection (centre, axis directions, behind-camera culling,
row- and column-major storage, an unready camera), Link and chest identification,
the drawn labels and the chest write:

```sh
python3 scripts/tests/test_wwhd_ports.py
```

The static-address evidence above was taken from the
matched USA executable and CemuMemoryEngine preset. Actual game execution,
controller timing, collision behavior, and each writable field still require a
manual USA-v0 session before being treated as gameplay-validated. Make a normal
in-game save before using warp, teleport, speed, health, or chest-lighting
writes.

Holding colliders (`ww/colliders.py`). The cCcS registry lists only what registered this frame, so
pausing the game mid-slash (paused actors register nothing) emptied the viewer and the Inspector.
read_colliders now keeps the last non-empty list while nothing registers (source "held"), and
freeze()/unfreeze() pin a list (source "frozen"). Held records are decoded from memory on every
read, so the Inspector's expanded fields stay live and editable. The Inspector's Colliders tab has
"Freeze collider list" and "Keep last when paused" toggle rows at the top; the Collision Viewer's
Colliders box has the same two checkboxes.

Collision Viewer tools (ported from the Dolphin viewer).
- Damage: Attack Info labels read "SWORD  DMG 2" (cCcD_Obj AT power, +0x14). "Enemy HP bars" draws
  s8 max / current health over the owners of target colliders, read at actor +0x3A0 / +0x3A1
  (GameCube +0x284 / +0x285 + 0x11C; confirmed by d_cc_uty::cc_at_check 0x025192A8, which
  subtracts the hit's damage (CcAtInfo +0x8) from +0x3A1; values outside 1..127 are skipped).
- Hide game picture (Collision and View, any camera): paints the game image dark grey under the
  overlay (mesh_camera background), e.g. for free cam, where the game picture no longer matches.
- Free cam: starts at the game camera (or with "Free cam: start from the game camera"), keeps the
  game's projection, is driven by
  the gamepad (left stick move, right stick look, ZR/ZL up/down, hold R for 3x speed; the pad is
  held neutral for the game while it drives the camera) and by right-dragging over the game.
- Actor Selector: click an actor over the game to select it; drag to move it in the view plane
  (writes current +0x314 and old +0x300 position and zeroes velocity +0x33C); lock its position,
  move it to Link or Link to it.
- Collider Selector: click a collider's centre to select it; its variables (roles, AT type and
  DMG, TG/CO, hit flags, sprm, shape) are listed on screen and it is outlined in white. Dragging
  offsets the collider through a patch hook at cCcS::Set (0x0200E240, opcode 0x80040000, r4 = the
  collider), which translates the shape points (sphere/cylinder +0x118, capsule +0x118/+0x124,
  triangle +0x12C/+0x138/+0x144, plane distance +0x124 by -n.delta) and the AABB (+0xF8/+0x104)
  before the collision checks, so the game's hits use the moved shape; the actor is not moved.
  "Reset selected collider offset" / "Restore all collider offsets" take offsets back out (also
  done when the script stops).
- While a selector is on, main-window clicks are captured (no GamePad touches reach the game).

Controller menu (`wwhd_menu.py`, framework `ww/menu.py`, inventory `ww/inventory.py`). Inventory
offsets are dSv_info_c (`*0x101F84DC + 0x20`) with the GameCube dSv_player_c layout, checked in
`dSv_player_status_a_c::init` (`0x025B4DC0`: life +2, rupees +4, button slot indices +9, equipment
+0xE, wallet +0x12, magic +0x13/+0x14; the slot indices resolve through items +0x3C, spoils +0x76,
bait +0x7E and delivery +0x86), `dSv_player_item_c::setBottleItemIn` (`0x025B51DC`, bottles are slots
14-17), the item record/max inits (`0x025B60EC`, `0x025B61E4`) and `dSv_player_collect_c::isTact`
(`0x025B7B10`, songs at +0xBD). Item numbers are the GameCube ones: HD's item-get function table at
`0x101E3A98` has item_func_camera2 at entry 0x26, item_func_bow at 0x27 and item_func_light_arrow at
0x36. The menu reads the GamePad through `controller.get_physical_state()` (the device state before any
script override) merged with Wii U Pro / Classic controllers from `controller.get_pro_state()`, which
padscore provides from Cemu's emulated WPAD controllers. Holding the game's input neutral (the
menu's block option, or the free cam) uses `set_state` for the GamePad and `block_pro` for the
others; the free cam and collision / collider drawing live in `ww/viewer.py`.

Free camera. d_camera's draw (`camera_draw_maybe` `0x024FFC40`) builds the view with a lookAt
(`0x025F1EAC`, called at `0x024FFD78`) from the camera process in r30: eye +0xDC, center +0xE8,
up +0xF4, bank s16 +0x100 (fovy/aspect/near/far +0xCC..+0xD8), view matrix out +0x144, copied to
j3dSys `0x104B45F8` at the end. The free cam arms an absolute patch hook on `0x024FFD64`
(`lha r7,0x100(r30)`, opcode `0xA8FE0100`) and writes eye, center and up for every live CAMERA /
CAMERA2 process (procs 476/477), so the game picture, culling and the overlay projection follow it.
Turning it off removes the hook and the game camera takes over again.

Sail. HD's item-get functions (table 0x101E3A98) for the Sail (entry 0x78, 0x0254F7D0) and the HD-only
Swift Sail (entry 0x77, 0x0254F5D0) write item slot 1, set got bit 1:0 / 1:1 with onItem (0x025B5CCC) and
point item button 5 (dSv_player_status_a_c +0x0D) at slot 1. daShip_c::setInitMessage (0x02473454) and
checkForceMessage check got bit 1:0 and refuse to sail (message 0x5DE) without it, so filling the slot
alone is not enough; `ww.inventory.set_item` repeats the item-get's writes and refreshes mSelectItem
(game_info + 0x12A0 + 0x491B).

Windfall decoration stands (Kane's flower pots). daDai_c (proc 309, resource "Fdai") is the stand:
daDai_c::_create (0x02116258) returns cPhs_ERROR, so the stand is never created, until
d_item::checkItemGet(Delivery Bag) passes; the Delivery Bag's get-check (item_getcheck_func_ptr
0x101E3E98 entry 0x30, 0x02550768) is dSv_player_get_item_c::isItem(field 18, bit 0). Stand i (its
parameter's low byte) keeps the item placed on it in event register byte 0xF8 - i (table 0x1004BD4C,
registers 0xD1-0xF8, "Pedestal Items" on the flag sheets); daDai_c::CreateInit spawns that item on the
stand (fopAcM_fastCreate 0x1CE) when the register is non-zero. Stands are created when the room loads.

Menu settings. `wwhd_menu.py` loads `ww/data/menu_defaults.json` (the built-in defaults) and then the
settings saved with Menu > Save settings as default (`settings.json` in the ww data directory).

Heaps in the controller menu (`wwhd_menu.py` > Heaps, `ww/heap.py`). Each heap shows usage, a usage
trend, its largest used blocks with the owning process (a block whose data pointer is a process) and
its free blocks; with Track changes a HeapMonitor samples every heap every N frames and logs blocks
allocated (+) and freed (-), summarising a heap reset (stage load). Reserve a block takes size + 0x10
bytes from the top of the heap's largest free block exactly as the game's backward allocation does
(FUN_02753A34: shrink the free block, write the header {0, 0, size, 0}, append to the use list with
FUN_027536B0 / ListNode::insertFront_ 0x0273B2F0); Release repeats sead::ExpHeap::free (0x027540AC:
unlink, fold the padding, pushToFreeList_ 0x02752E60 in address order, mergeFreeList 0x02752D8C). The
script cannot take the heap's critical section, so reserve / release can race an allocation the game
makes on another core; a stage change's heap reset drops reserved blocks.

Actor watcher (`ww/actor_watch.py`, the controller menu's Actor Processes > Actor watcher). Each frame
it walks the actor queue (g_fopAcTg_Queue) and compares it with the previous frame, keying actors by
address and bsPcId (+4) so an actor reusing freed memory still counts as new; new actors (and,
optionally, deleted ones) are shown at the bottom left with name, room and position, logged, and
printed to the script output. More than `burst` creations in one frame (a room / stage load) are
summarised in one line.

Pedestal items and the Fountain Idol crash (`ww/stand_items.py`, the controller menu's Actor Processes
> Pedestal items). daStandItem_c::CreateInit (0x02117168) calls J3DModel::calc (0x027F4D5C) for the
Pinwheel (item 0x92) and the Fountain Idol (item 0x95) without first calling mDoExt_bckAnm::entry
(0x025E86B8), which is what points the shared model data's root joint at this actor's animation
(`modelData +0x8` joint array, joint `+0x14` mMtxCalc = bckAnm + 0x10). J3DModel::calc calls
`mMtxCalc->vtbl[0x24]` for every joint with a non-null mMtxCalc, so after the stand item that last ran
entry is deleted, the next Fountain Idol's CreateInit calls through a freed animation. HD layout of the
stand item (proc 462 STANDITEM, 0x7E4 bytes): item number +0x734, J3DModel* +0x3BC, and a pointer to the
mDoExt_bckAnm at +0x3C0 (FUN_02116B10 allocates the 0x8C-byte animation with operator new in the actor's
heap; GameCube embedded it at +0x6D8 / +0x6E8). J3DModel +0xAC is mpModelData; J3DModelData +0x4 joint
count, +0x8 joint array (0x1C per joint). The menu remembers each item's model data and shows the root
joint's mMtxCalc (pinnable) as OK (a live stand item's BCK), null, or STALE with where it points.
Live crash (Cemu log crash dump): IP 0x027544C8 in sead::ExpHeap::resizeBack (0x02754370), LR 0x027F4D98
(J3DModel::calc's call through the joint's mMtxCalc), called from daStandItem_c::CreateInit (return
0x02117434), r29 = the Fountain Idol model data, r5/r8/r9 = its joint array. The only pointer to resizeBack
is slot +0x24 of the sead::ExpHeap vtable (0x10145A04, slot 0x10145A28), so the stale mMtxCalc address then
held an ExpHeap object: the freed BCK memory had been reused for a heap. Actor solid heaps at sea come from
GameHeap2 (see ww/heap.py), for the stand item (proc 0x1CE) and bombs (0x126 / 0x127) alike, which is why a
bomb's allocations land on the freed idol memory; the Heaps view names a block's owner
from actor +0xF4 (mpHeap) or the solid heap's name string (+0x10, the actor's process name).
Vtable word as an item function: J3DModel::calc (0x027F4DDC) calls *(vtable + 0x24) with r3 = mMtxCalc,
r4 = the model (real vtable 0x1000CCC4 -> 0x1000CCE8 -> 0x027F3BD0). d_item's item_func_ptr table is at
0x101E3A98 (256 entries, execItemGet 0x0254DA38; unused numbers point at the `blr` stub 0x02551AC4) and the
get-check table at 0x101E3E98 (checkItemGet 0x0254DA50), so a vtable word of 0x101E3A74 + 4*N calls item N's
get function. It only runs if the next idol's BCK is built elsewhere: daStandItem_c's create (0x021175A8)
builds the BCK in fopAcM_entrySolidHeap before CreateInit's calc, so an idol rebuilt at the same address
writes 0x1000CCC4 back first. The menu's "Calls" row decodes the current word.
Only the Fountain Idol is affected: CreateInit calls calc for items 0x92 and 0x95 only, and of those only
the idol has a BCK (per-index BCK table 0x1000CE48, item -> index bytes at 0x1000CDF4).
Free cam culling: moving the game camera also moves actor culling. fopAc_Draw's cull check
(0x025D6CE8) tests each actor in two stages: J3DUClipper (0x1048CFF0) against j3dSys's view matrix
(0x104B45F8, also the render view); then, when that says "outside", the shadow layer's DepthShadow box /
sphere test (layer *(*(*0x101F95D0 + 0x1024)) + 0x610; member pointers at +0x1CC / +0x1D4 -> 0x027991D0 /
0x027993A4, looping over the cascade count at +0x254), which keeps actors that cast into a shadow cascade
drawn. With "Culling stays at game camera" (View > Free cam options, on by default) a patch hook at
0x025D6D18 (r3 = 0x104B45F8) writes the game camera's view matrix and a cascade count of 0, and hooks on the
eight `lmw r25` exits (r25 = 0x1048CFF0) write the free camera's view and the count back. The game camera's
own eye / center / up come from its dCamera_c: center +0x258 (+ shake +0x7B4), eye +0x264 (+ +0x7C0),
up +0x270 (camera execute FUN_024F8430 copies them to +0xDC / +0xE8 / +0xF4). These writes reach beyond
0x10000 from the hook's register, so absolute patch offsets now wrap around the address space.
Cutscene cameras and bank roll are not followed, and off-screen shadow casters count as culled.
