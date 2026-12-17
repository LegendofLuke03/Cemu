# Menu Tool Decomp

Decompiled-code companion for the BotW menu (`scripts/botw_menu.py` and `scripts/botw/`). [GlitchDecomp.md](GlitchDecomp.md)
does this for the glitches. This document does it for the game systems the menu is built on. For each system it gives:

- what the menu does with it;
- how the system was found;
- the structs and offsets;
- the game's own code and data from `U-King.rpx`.

The development history (what was tried, measured and changed, round by round) stays in
[MenuTool/botw-port.md](MenuTool/botw-port.md). How each script reads a system is in that script's docstring.

Sources: Ghidra on `U-King.rpx`; [botw-port.md](MenuTool/botw-port.md), rounds 1–37; the module docstrings in `scripts/botw/`.
The Ghidra file is MD5 `55514b38ac653752dabb762f323292d4` (USA v208, game 1.5.0, Cemu RPX hash `FB7911AD`).
Style follows [GlitchDecomp.md](GlitchDecomp.md) and the public BotW decompilation (`zeldaret/botw`).

## Conventions

- **Addresses** are Wii U USA v208 guest addresses. Guest memory is big-endian. The menu refuses to run on any other
  title or executable (`game.supported()`: title `00050000101C9400`, RPX hash `FB7911AD`).
- **Code is Ghidra's.** Each snippet is the decompiler's output for that address, cleaned in three ways only:
  - **Arguments.** The decompiler gives most functions eight extra `double` arguments, `param_1`…`param_8` (the float
    registers f1–f8). They are dropped. The real arguments start at r3 (`this` for methods).
  - **Paired singles.** `psq_l` / `psq_st` loads and stores decompile into `ldexpf` branches on the GQR registers.
    They are written as the plain float reads and writes they are.
  - **Names.** Variables are renamed, and `this->field /* +0x.. */` replaces `*(int *)(param_9 + 0x..)`.

  Constants, offsets, conditions and the order of calls are kept. `// ...` marks lines left out. Where a snippet is raw
  disassembly instead, it is marked as such.
- **Function names.** A few functions are named in this Ghidra project (`PlayerInfo::createInstance`,
  `EventMgr::createInstance`, …): those names are used. A name from the public decompilation that matches by behaviour
  is marked *decomp name*. Every other function keeps its Ghidra name (`FUN_0378A374`), with a description in a comment.
- **Data dumps** are the bytes Ghidra reads from the RPX file, so they are static values. `.bss`, and pointers the game
  fills at run time, read as 0 or `FFFFFFFF` in the file.
- **How sure:** **Code** = read in Ghidra. **Game** = checked on the running game with a probe (`scripts/probes/`).
  **Inferred** = not traced.
- **Wii U vtables** start with an 8-byte header `{0, type info or 0}`. Slot *n* is the 8 bytes `{this adjust, function}`
  at `+8n`, so code loads the function from `+8n+4`. "vtable `+0x2C`" is slot 5. Each class's vtable pointer sits at
  a fixed offset in the object, not always at `+0`: `+0xE8` in processes and actors, `+0x48` in attention checks.
- **sead strings.** `sead::SafeString` is `{+0 const char* text, +4 vtable 0x10263910}`. Code calls vtable `+0x1C`
  (assureTermination) before every read: the `(**(code **)(vt + 0x1c))(&str)` lines all over Ghidra's output. A
  `BufferedSafeString` / `FixedSafeString<N>` adds `+8 capacity`, with the buffer inline after it. String compares stop
  at the byte in `0x10263A00` (sead's NUL) and after `0x80000` characters.

## Contents

0. [The executable, and how the menu reaches it](#0-the-executable-and-how-the-menu-reaches-it)
1. [Processes and actors (BaseProcMgr, ActorCreator)](#1-processes-and-actors-baseprocmgr-actorcreator)
2. [Link: PlayerInfo, the player actor and his AI](#2-link-playerinfo-the-player-actor-and-his-ai)
3. [Inventory (PauseMenuDataMgr)](#3-inventory-pausemenudatamgr)
4. [Game data flags (GameDataMgr, TriggerParam)](#4-game-data-flags-gamedatamgr-triggerparam)
5. [Scene, respawn and the save point](#5-scene-respawn-and-the-save-point)
6. [Events (EventMgr, flowcharts)](#6-events-eventmgr-flowcharts)
7. [The pause screen and the pause manager](#7-the-pause-screen-and-the-pause-manager)
8. [Camera](#8-camera)
9. [Physics world, bodies and collision](#9-physics-world-bodies-and-collision)
10. [Attention: lock-on and button prompts](#10-attention-lock-on-and-button-prompts)
11. [Menu pages and the systems they use](#11-menu-pages-and-the-systems-they-use)
12. [Open points](#12-open-points)

---

## 0. The executable, and how the menu reaches it

### Sections of `U-King.rpx` (Ghidra)

| Section | Range | Size | Holds (for this document) |
|---|---|---|---|
| `.text` | `0x02000020`–`0x04347C2B` | 36,994,060 | all game code |
| `.rodata` | `0x10000000`–`0x10462BBB` | 4,598,716 | vtables, enum strings, constant tables |
| `.data` | `0x10462BC0`–`0x104855CB` | 141,836 | singleton pointers, flag handles, the screen name table |
| `.bss` | `0x10485700`–`0x105DB1A0` | 1,399,457 | pause requests, scene name strings, stage start |

The game's heaps sit at `0x6A000000`–`0x72000000` in Cemu. Every manager, actor and Havok object below lives there.

### The ways in

The menu is Python running inside Cemu. It calls the functions of `scripts/botw/` once per frame, from the frame
callback at `GX2SwapScanBuffers`, on the emulated CPU thread.

| Way | Cemu scripting API | What the menu uses it for |
|---|---|---|
| Read | `memory.read_u32 / f32 / bytes`, batched `read_many` / `read_u32_many` | everything below |
| Write | `memory.write_u8 / s32 / u32 / f32 / bytes` | item records, positions, the pause screen's flags, flag fallback |
| Guest call | `memory.call(address, ints, floats, expected_opcode)` | the game's own setters and requests (flags, spawning, inventory sort, despawn, terrain queries, prompt state checks, the event-start check, scene change, teleport) |
| Patch hook | `memory.add_patch_hook(address, register, ...)` | free camera (`doUpdateMatrix`), Select Part Move (Link's attention routine), Link's body lock (after his matrix copy) |
| C++ helpers | `cemu.fast` (`src/scripting/ScriptFast*.cpp`) | the live actor list, Havok shapes and map meshes in one call each; the prompt line-of-sight index |
| Game files | `cemu.files.read / listdir` | the game data build (`botw/gamedata.py` → `decode.py`) |
| Draw | `overlay` (2D commands, images, world meshes) | the menu, panels, icons and the world view |
| Input | `controller.get_state / get_physical_state / set_state` | the menu's pad; holding the game's input neutral |

The BotW menu uses no `add_code_hook` (copy-on-execute breakpoints); those are for probes. Every optional API is
feature-checked with `hasattr` (or `fast.available()`), and the menu keeps a slower Python path for each.

A guest call is queued, and runs after the scripts at `GX2SwapScanBuffers`. It saves and restores every register.
Each call names the function's first instruction word. A call whose word does not match is refused before it runs, so
a call written for another executable fails safely. Example: the bool flag setter is `(0x0321095C, 0x7C0802A6)`, where
`0x7C0802A6` is `mflr r0`. Arguments go in a private scratch block (`memory.scratch`, 1 MiB per script).

### The frame loop (`scripts/botw_menu.py`)

`update()` runs once per frame (`@event.on_frameadvance`), only when `game.supported()` passed at load. In order:

1. **`GAME_DATA.frame_begin()`**: the game data builder's thread pauses at its next file while the frame runs.
2. **`STATE.update()`** (`state.py`): Link loaded (`*(*0x10463F38 + 0x30)` ≠ 0, else "loading"), his position, and
   every 30 frames the stage: the folder string at `*(*0x10463F64 + 0x11C)`, the map name among that object's
   FixedSafeStrings, else the save flags `PlayerSavePosMapType` / `PlayerSavePosMapName`; in MainField / AocField the
   section under Link. A new (folder, map, unit) calls `stage_changed`: the world view resets, the flag tables are
   read again, and Move Link, Select Part Move, the Actor viewer's drive and the free camera stop.
3. **`MENU.update()`**: reads the pad, draws the open page (pages read what they show while open) and the underlay:
   the world view, then the panels (input display, ground panel, event panel, Player State, flag feed) while the
   menu is shut.
4. **Combinations and tools** (menu shut, not loading): button combinations (`combos.py`), Move Link, the focus
   camera, Select Part Move, the Actor viewer's drive, the free camera. Every 30 frames while loading or on the World
   view page the free camera's hook is prepared (making a hook stutters, so it is made where that is not seen).
5. **Locks:** the Player and Inventory pages write locked values back every frame.
6. **Glitch trackers** (not loading): the surf impulse, Locked State, the soul's parts, the Player State panel.
7. **The live pause screen, the Actor viewer, the event panel** (when shown), **the flag watcher** (not loading).
8. **Queued requests:** the item editor's session, the data build's status, warp, scene change and event calls.
9. **`GAME_DATA.frame_end()`** (in `finally`).

**Time budget.** Cemu gives a script's frame about 250 ms; past it the API raises `TimeoutError`. The menu catches
it, skips the rest of that frame and goes on next frame (logged at the 1st, 10th and 100th). Any other exception
leaves the open page, clears the overlay (so the game's input is never held behind a broken page) and shows a toast.
Heavy work is spread over frames instead: the flag tables load one kind a step, the body search runs 24 steps a
frame, map collision builds in slices, pictures load a few files a frame.

**Input capture.** While a page is open, during Move Link, the free camera, Select Part Move or the Actor viewer's
drive, and while L + R are held with the menu shut (the start of every combination), the menu sets the game's pad to
neutral. The shared menu base (`scripts/ww/menu.py`) does it: `controller.set_state` holds the GamePad and
`block_pro` the Pro / Classic controllers, while the menu reads the real pad with `get_physical_state`. The game gets
its input back once every button is released, and when the script stops (Cemu releases a script's overrides).

**Stop.** `@event.on_stop` stops the builder thread, finishes a warp, releases Select Part Move and the free camera
(Cemu removes a script's hooks when it stops; these use absolute writes, so the game's own code sets those fields
again the next frame), and clears the menu.

### Where each kind of data comes from

| Data | Source | When |
|---|---|---|
| Item names, actor info, flag names, maps, placements, event flows, icons, fonts, map tiles | the game's own files through `cemu.files` (`gamedata.py` → `decode.py`) | once per game version, in the background |
| Map collision for the ground panel | the same files (`decode.collision`) | only while the ground panel or ground triangle is on |
| Link, his bodies, the pouch, flags, events, the camera, the pause state | guest memory (sections 1–10) | per page or panel, see below |
| Live actors and their colliders | BaseProcMgr's lists (§1) and each actor's Havok bodies (§9) | list every 20 frames, positions every other frame |
| Live map collision | the Havok world's islands (§9) | built in slices when the world view shows it |
| Settings, watches, muted flags | `<scripting data>/botw/settings.json`, `flag_watch.json` | at start, and when changed |

**The game data build** (`gamedata.py`). The first time the menu runs (300 frames in, not loading) and whenever the
game's title, version or RPX hash differs from the folder's stamp, `Builder.start()` reads the game's files through
`cemu.files` (base, update and DLC as the game sees them) on a background thread and writes `decode.py`'s output to
`<app data>/Cemu/scripting/botw/gamedata` (`CEMU_BOTW_DATA` overrides it). It sets Python's switch interval to 1 ms
and waits whenever a frame runs, so the game keeps its frame time. The stamp (`complete`) is written when it ends;
a stopped build continues next time. While it runs, the menu reloads pictures and flows as they appear (checked every
1.5 s; `pictures.json` is saved every 200 images), and reloads everything in place when it finishes: actors, flag
names (only if `flags.json` changed), maps, event flows and every page's caches. Nothing from the game ships with the
scripts. Output: `flags.json`, `actors.json`, `events.json`, `maps.json`, `objects/*.json`, `static.json`,
`quests.json`, `demos.json`, `eventflows/`, the pictures (item icons, compendium photos, map tiles; index
`pictures.json`), `fonts/`, and (optionally) `collision/`.

**Live reads.** Reads go straight to guest memory; there is no snapshot. What each part reads, and how often:

| Part | Reads | How often |
|---|---|---|
| Game state | PlayerInfo, Link, his position; the stage strings | every frame; stage every 30 frames |
| Live actors (`actors.py`) | BaseProcMgr job lists, each actor's matrix, name and map hash; one `read_many` for all matrices; C++ `botw_actors` does the whole walk in one call | list every 20 frames; positions every other frame |
| Actor colliders | each body's transform and user word (two `read_many` calls), shapes through C++ `havok_shape` | every other frame, up to 48 actors (24 while collision builds) |
| Loaded map objects | actors' map hashes against the decoded placements | every 60 frames (10 while hiding unloaded ones) |
| Flags page | GameDataMgr's TriggerParam tables (§4), a kind per step | when opened and after a stage change |
| Flag watcher | the same tables, grouped into spans of nearby memory; one `read_bytes` a span, compared whole | a budget of bytes a frame: a full pass over ~60,000 flags takes a frame or a few |
| Event panel | EventMgr's running event and flow stack (§6); the event-start check is a guest call | every frame; the check every 15 frames |
| Prompts (Attention Display) | each nearby actor's attention clients (§10); Link's state through guest calls | every frame; state every 6 frames, line checks every 4 |
| Ground panel | Link's ground point and the decoded collision under it | every 2 frames |
| Player page, Player State | Link's fields (§2), his bodies (§9) | every frame while shown |

**Layouts found at run time.** Some offsets are not hard-coded but found once from the running game and then reused:
Link's matrix (the actor's 3x4 whose translation equals PlayerInfo's cached position), each actor class's paths to
its `hkpRigidBody` objects (pointers up to three deep whose target has `collidable.motion == body + 0xF0`), the map
object hash (the offset two actors agree on), the camera's field of view, and each flag kind's hash offset.

**Writes and calls are checked.** A pouch record that does not look like the layout says is shown but never written
(`Pouch.write` refuses it). Every guest call and patch hook names its first instruction word, so it is refused on
another executable. Calls are queued and run after the scripts; the menu waits for `call.done` the next frame.

### Every game function and hook the menu uses

| Address | First word | What | Module |
|---|---|---|---|
| `0x0321095C` / `0x03210A70` / `0x032118F0` | `7C0802A6` / `9421FDE8` / `9421FDE8` | set a bool / s32 / f32 flag (§4) | `game.py` |
| `0x03216690` | `9421FFE0` | set one element of a bool array flag | `game.py` |
| `0x037B5E8C` | `9421FFD0` | `ActorCreator::requestCreateActor` (§1) | `calls.py` |
| `0x0378A374` | `7C0802A6` | `deleteLater` (despawn, §1) | `worldview.py` |
| `0x03798AE8` | `7C0802A6` | `Actor::setTransform` | `actorview.py` |
| `0x02EB3D38`, `0x02EB2884`, `0x02EB3460`, `0x02EB3764` | | sort the pouch, tabs, list heads, save to flags (§3) | `calls.py` |
| `0x02D377BC` | `7C0802A6` | teleport Link (a matrix to player `+0x1208`, `+0x8D4` \| 0x80) | `calls.py` |
| `0x02C345AC` | `7C0802A6` | start a fade (`Demo_ChangeScene`'s enter) | `calls.py` |
| `0x02C2D878` | `9421FFD8` | set the event to play after loading (flow, entry) | `calls.py` |
| `0x0338C5FC` | `3D801047` | request a scene change (§5) | `calls.py` |
| `0x02DDF744` | `9421FE88` | start an event (§6) | `calls.py` |
| `0x031CA080` | `9421FFE0` | EventMgr: end every running event | `calls.py` |
| `0x038187B8` / `0x03818B44` | | terrain / water `collideSpheres` (§9) | `livecollision.py` |
| `0x038161F4` / `0x0381855C` | `7C0802A6` | ground / water material at a point | `livecollision.py` |
| patch hook, `doUpdateMatrix` of the game camera (found through its vtable `+0x30`, e.g. `0x030BF280`) | | free camera: eye, centre, up written just before the view is built (§8) | `calls.py` |
| patch hook `0x02D4EFFC` (`blr` of `FUN_02D4EFE4`) | `4E800020` | Select Part Move: Link's attention point (§10) | `selectmove.py` |
| patch hook `0x02D67D28`, r31 | `80010014` | Link's body lock: in his `updateMtxFromPhysics` override `0x02D67CF4`, right after its `bl 0x0379DD70`, his matrix (and the controller's) is rewritten and `+0x268` zeroed before anything draws | `body.py` |

### Singletons

Every manager is a sead singleton. A `createInstance` allocates it, puts a `SingletonDisposer` inside it, and stores
the instance in a `.data` word. The disposer pointer goes in the next word. PlayerInfo's, as Ghidra gives it:

```cpp
// 0x02D495D8  PlayerInfo::createInstance(sead::Heap* heap)          (name from this Ghidra project)
void PlayerInfo::createInstance(sead::Heap* heap) {
    PlayerInfo* instance = sInstance;                                // sInstance = *0x10463F38
    if (sInstance == nullptr) {
        u32* mem = operator_new_heap(0x364, heap, 4);                // PlayerInfo is 0x364 bytes
        u32* disposer = mem + 1;                                     // SingletonDisposer at +0x4
        if (disposer != nullptr) {
            sead::IDisposer::IDisposer(disposer, heap, 3);          // 0x030A59D4
            mem[4] = 0x101E486C;                                     // disposer vtable (+0x10)
        }
        instance = nullptr;
        sDisposer = disposer;                                        // 0x10463F3C: the word after sInstance
        if (mem != nullptr)
            instance = PlayerInfo::PlayerInfo(mem);                  // 0x02D493AC
    }
    sInstance = instance;
}
```

Every singleton below was checked the same way: its `createInstance` stores the disposer one word after the instance.

| Manager | Instance (`.data`) | Disposer | Size | `createInstance` |
|---|---|---|---|---|
| PlayerResetPosMgr | `0x10463DC0` | `0x10463DC4` | `0x450` | `0x02C1E338` |
| PlayerInfo | `0x10463F38` | `0x10463F3C` | `0x364` | `0x02D495D8` |
| PauseMenuDataMgr | `0x10469978` | `0x1046997C` | `0x38144` | `0x02EADFDC` |
| uiManager | `0x1046BDD8` | `0x1046BDDC` | `0x40DD0` | `0x0304A620` |
| Attention | `0x1046CE48` | `0x1046CE4C` | `0x810` | `0x031723A0` |
| Camera | `0x1046CF88` | `0x1046CF8C` | `0x1BC` | `0x031919EC` |
| EventMgr | `0x1046D3AC` | `0x1046D3B0` | `0x176D8` | `0x031C8D5C` |
| GameDataMgr | `0x1046D5B0` | `0x1046D5B4` | `0x858` | `0x03200950` |
| BaseProcMgr | `0x1047C244` | `0x1047C248` | `0x1144` | `0x0378E770` |

Other pointers the menu reads come from the code that reads them; their `createInstance` was not checked:

| Pointer | What |
|---|---|
| `*0x1047C2B8` | ActorCreator (the auto-placement spawner passes it) |
| `*(*0x10463F6C + 0x10)` | the heap that actors are created on |
| `*0x1047C3D8` | the physics system (built by `FUN_037FF0C8`) |
| `*0x10463F64` | stage info: `+0x11C` the scene change folder |
| `*0x104698F8` | warp manager: `+0x37E` pending, `+0x380`… the save before a medallion warp |
| `*0x1046D780` | HorseMgr |
| `*0x10467C34` | pause manager (its requests are at `0x105296B4`) |
| `*0x1047E650` | screen (layout) manager |
| `*0x1047BF14` | terrain system; `*(*(*0x1047BF14 + 0x2C0) + 0x4A4C)` its material environment |

### Shared types and helpers

```cpp
struct sead::SafeString      { const char* text; /* +0x0 */  void* vtable; /* +0x4 = 0x10263910 */ };
struct sead::BufferedSafeString : SafeString { s32 capacity; /* +0x8 */  /* buffer follows */ };
// FixedSafeString<64> of a PouchItem name: vtable 0x10263950 while it is built (FUN_030B0FBC), then 0x1021B4F4,
// then 0x1021B524 (the final class).

struct sead::ListImpl        { ListNode* prev; /* +0x0 */  ListNode* next; /* +0x4 */  s32 count; /* +0x8 */ };
struct sead::OffsetList : ListImpl { s32 offset; /* +0xC: node offset inside the element */ };

// Helpers that appear in many snippets
//   0x030BB668 / 0x030BB69C   sead::CriticalSection::lock / unlock
//   0x03C6FE5C                sead::Matrix34f copy (src, dst)
//   0x02000AFC                sead::Matrix34f::makeRT(out, rotation radians, translation): X, then Y, then Z
//   0x0308E578                operator new on a heap (size)
```

---

## 1. Processes and actors (BaseProcMgr, ActorCreator)

**What the menu does with it.**

- `botw/actors.py` walks every process each frame (or C++ `cemu.fast.botw_actors` does). From each one it reads the
  name, matrix, rigid bodies and map hash. The world view draws them; the Actor viewer lists them.
- The Actor viewer moves actors through `Actor::setTransform`.
- The despawn combo calls `deleteLater`.
- The spawner queues `ActorCreator::requestCreateActor`, with an InstParamPack built in scratch memory.

**How it was found.**

- **The process lists:** from BaseProcMgr's own walkers (rounds 4–5).
- **`deleteLater`:** found by scanning the code for atomic ORs (`lwarx` / `stwcx.`; `scripts/probes/code_scan.py`).
- **`requestCreateActor`:** found as the call at `0x02A005D8` inside the auto-placement spawner `0x029FFA58`.
- **Fields found in the running game (Game, round 5).** These were found by comparing values, not by reading code:
  - Link's matrix: the one whose translation equals PlayerInfo's cached position.
  - The map object hash: the field two actors agree on with the decoded placements.
  - The hkpRigidBody signature: `+0x18 == body + 0xF0`.

### Key structs & offsets

```cpp
struct BaseProcMgr {                                   // *0x1047C244, 0x1144 bytes
    /* +0x014 */ u8   state;                          // 2 while a job group runs, 0 after (0x0378EC20)
    /* +0x015 */ u8   current_group;                  // 7 when idle
    /* +0x064 */ u32  group_count;
    /* +0x068 */ JobGroup* groups;                    // 0xC0 bytes each
    /* +0x080 */ sead::CriticalSection proc_lock;     // taken by deleteLater / setStateFlag
    /* +0x111 */ u8   rerun;                          // set during a pass: run the group again (8 passes at most)
    /* +0x113 */ u8   frozen;                         // set to 1 by the pause freeze (§7)
    /* +0x118 */ u16  job_mask;                       // groups that stop updating: pause sets 0x7F (FUN_0378F1B0)
    /* +0x128 */ u32  /* pause kind 6 on */;          // (§7)
};
struct JobGroup { u8 priority[8][0x18]; };           // each priority: two sead::ListImpl of 0xC bytes
struct ProcNode {                                    // a process appears in several groups
    /* +0x00 */ ProcNode* prev;
    /* +0x04 */ ProcNode* next;                      // the last points back at its list head
    /* +0x08 */ BaseProc* proc;
    /* +0x10 */ u8 priority;                         // 0..7
    /* +0x12 */ u8 list_x2;                          // which of the priority's two lists, times 2
};
struct BaseProc {
    /* +0x004 */ sead::FixedSafeString<?> name;      // text pointer +0x4, vtable +0x8, buffer +0x10 (Game)
    /* +0x054 */ u8   state;                         // 3 = being deleted
    /* +0x060 */ u32  flags60;                       // "@SB" sets 0x10 (atomic)
    /* +0x064 */ u32  state_flags;                   // bit 0: delete requested (atomic OR, 0x0378A1B8)
    /* +0x068 */ BaseProc* calc_parent;              // updated after it (GlitchDecomp §5)
    /* +0x0E8 */ void* vtable;                       // +0x5C onDeleteRequested; +0xCC asked in runJobGroup's extra pass
};
struct Actor : BaseProc {                            // offsets from code unless marked
    /* +0x1F8 */ sead::Matrix34f mMtx;               // world matrix; translation at +0x204 / +0x214 / +0x224
    /* +0x22C */ sead::Matrix34f mHomeMtx;           // set together with mMtx by setTransform
    /* +0x274 */ sead::Vector3f  mScale;             // "@S"
    /* +0x284 */ void*  /* "@DD" value */;
    /* +0x28C */ sead::Vector3f  attention_point;    // §10
    /* +0x330 */ /* gsys model */;                   // +0x34C / +0x358 model box min / max (§10)
    /* +0x364 */ u32    flags364;                    // "@PC" sets 0x200
    /* +0x390 */ /* root AI */;   /* +0x39C */ /* AI params */;   /* +0x3A0 */ /* physics */
    /* +0x3B8 */ /* link to a moving body */;        // when set, the home matrix is kept in its space (Inferred)
    /* +0x3D0 */ /* attention holder */;             // §10
    /* +0x408 */ u32    map_object_hash;             // HashId of its placement (Game: 479 actors matched)
};
```

### Decompiled code

**Walking the process lists.** The menu repeats this walk to list every live process once.

```cpp
// 0x03791FCC  first node of a job group
ProcNode* firstOfGroup(JobGroup* group) {
    for (u8* prio = (u8*)group; prio != (u8*)group + 0xC0; prio += 0x18)
        if (ProcNode* node = firstOfPriority(prio))          // 0x03791F8C
            return node;
    return nullptr;
}

// 0x03791F8C  first node of a priority's two lists
ProcNode* firstOfPriority(u8* prio) {
    for (sead::ListImpl* list = (sead::ListImpl*)prio; list != (sead::ListImpl*)(prio + 0x18); ++list) {
        ProcNode* node = list->count > 0 ? list->next : nullptr;
        if (node != nullptr)
            return node;
    }
    return nullptr;
}

// 0x037920D8  next node: the rest of this list (0x0379201C), then the later priorities
ProcNode* nextInGroup(JobGroup* group, ProcNode* node) {
    u32 prio = node->priority;
    ProcNode* next = nextInPriority(prio < 8 ? (u8*)group + prio * 0x18 : (u8*)group, node);   // 0x0379201C
    if (next != nullptr)
        return next;
    for (++prio; prio < 8; ++prio)
        if ((next = firstOfPriority((u8*)group + prio * 0x18)) != nullptr)
            return next;
    return nullptr;
}

// 0x0379201C  next node within one priority: node->next, or the start of its second list
ProcNode* nextInPriority(u8* prio, ProcNode* node) {
    u32 list = node->list_x2 >> 1;
    ProcNode* next = node->next;
    if (next != (ProcNode*)(prio + (list < 2 ? list * 0xC : 0)) && next != nullptr)
        return next;                                          // not back at its own list head
    for (++list; list < 2; ++list) {                          // the priority's other list
        sead::ListImpl* l = (sead::ListImpl*)(prio + list * 0xC);
        if (l->count > 0 && l->next)
            return l->next;
    }
    return nullptr;
}

// 0x0378EC20  run one job group over its processes (priority < 0: all eight priorities)
void BaseProcMgr::runJobGroup(u32 group, s32 priority, bool extra) {
    if (!FUN_0378EBBC(this))
        return;
    this->current_group = (u8)group;
    this->state = 2;
    for (int pass = 0; pass < 8; ++pass) {
        this->rerun = 0;
        JobGroup* g = group < this->group_count ? &this->groups[group] : this->groups;
        for (ProcNode* n = firstOfGroup(g); n != nullptr; n = nextInGroup(g, n))
            FUN_0378B60C(n->proc, group);                     // the process's job for this group
        if (extra) {
            // ... processes from a second array (FUN_0378EB9C): their vtable +0xCC is asked with 3 ...
        }
        if (!this->rerun)
            break;
    }
    this->state = 0;
    this->current_group = 7;
}
```

**Despawn: `deleteLater`.** The despawn combo makes a guest call to this, with the actor the info panel shows.

```cpp
// 0x0378A374  BaseProc::deleteLater(reason)                       (decomp name)
bool BaseProc::deleteLater(u32 reason) {
    if (this->state == 3 || (this->state_flags & 1))
        return false;                                         // already being deleted
    // (compares this->name with "ReactionField"; the result is not used)
    BaseProcMgr* mgr = BaseProcMgr::sInstance;
    bool lock = !FUN_0378F210(mgr);                           // lock only when FUN_0378F210 answers 0 (not held)
    if (lock) {
        mgr->proc_lock.lock();                                // 0x030BB668 (+0x80)
        if (this->state == 3 || (this->state_flags & 1)) {
            mgr->proc_lock.unlock();
            return false;
        }
    }
    if (this->setStateFlag(0))                                // 0x0378A1B8: true if bit 0 was clear
        this->vtable->onDeleteRequested(this, reason);        // vtable (+0xE8) +0x5C
    if (lock)
        mgr->proc_lock.unlock();                              // 0x030BB69C
    return true;
}

// 0x0378A1B8  set one state flag: an atomic OR (lwarx / dcbst / stwcx. loop) under BaseProcMgr's lock
bool BaseProc::setStateFlag(u32 bit) {
    BaseProcMgr* mgr = BaseProcMgr::sInstance;
    mgr->proc_lock.lock();
    FUN_037905FC(mgr, this);
    u32 old = atomic_or(&this->state_flags, 1u << bit);
    mgr->proc_lock.unlock();
    return ((old >> bit) & 1) == 0;
}
```

**Moving an actor.** A plain write to `mMtx` is undone by the game the next frame. This call is not.

```cpp
// 0x03798AE8  Actor::setTransform(const Matrix34f& mtx, const Vector3f* scale)   (decomp name)
void Actor::setTransform(const sead::Matrix34f& mtx, const sead::Vector3f* scale) {
    mMtx = mtx;                                               // 0x03C6FE5C -> +0x1F8
    setHomeMatrix(mtx);                                       // 0x037986E4
    if (scale != nullptr)
        mScale = *scale;                                      // +0x274 / +0x278 / +0x27C
}

// 0x037986E4
void Actor::setHomeMatrix(const sead::Matrix34f& mtx) {
    if (this->m_3B8 == 0) {
        mHomeMtx = mtx;                                       // +0x22C
        return;
    }
    sead::Matrix34f local;
    FUN_034D3D40(&local, *(physics_system + 0xF0), &this->m_3B8, &mtx);   // physics_system = *0x1047C3D8
    mHomeMtx = local;
}
```

**Spawning.** This is the call the auto-placement spawner makes. Disassembly at `0x02A005B4` (raw):

```asm
02a005b4  lis   r9, 0x1046
02a005b8  lis   r3, 0x1048
02a005bc  lwz   r9, 0x3f6c(r9)      ; r9 = *0x10463F6C
02a005c0  lwz   r3, -0x3d48(r3)     ; r3 = *0x1047C2B8  (ActorCreator)
02a005c4  li    r8, 0x0             ; map object = 0
02a005c8  add   r6, r24, r23        ; BaseProcHandle*
02a005cc  lwz   r5, 0x10(r9)        ; heap = *(*0x10463F6C + 0x10)
02a005d0  or    r9, r8, r8          ; task lane = 0
02a005d4  addi  r7, r1, 0x124       ; InstParamPack* on the stack
02a005d8  bl    0x037b5e8c          ; requestCreateActor  (r4 = name text, loaded at 02a005ac)
```

```cpp
// 0x037B5E8C  ActorCreator::requestCreateActor(name, heap, handle, params, map_object, lane)   (decomp name)
bool ActorCreator::requestCreateActor(const char* name, sead::Heap* heap, BaseProcHandle* handle,
                                      InstParamPack* params, void* map_object, u32 lane) {
    ActorInfo info;
    if (!FUN_0310F1A0(ActorInfoData::sInstance, &info, name))   // not in ActorInfo: refused
        return false;
    void* tmpl;
    FUN_035D5E7C(ActorTemplate::sInstance, &tmpl, info);
    return FUN_037B5D64(this, tmpl, name, heap, handle, params, map_object, lane);
}

// 0x037B5D64  the request itself, queued on BaseProcMgr
bool FUN_037B5D64(ActorCreator* self, void* tmpl, const char* name, sead::Heap* heap, BaseProcHandle* handle,
                  InstParamPack* params, void* map_object, u32 lane) {
    if (self->m_2D != 0)
        return false;                                         // creation switched off
    CreateRequest req;
    req.str0 = SafeString(tmpl);   req.heap = heap;           // 0x030B0CB8 copies both SafeStrings
    req.str1 = SafeString(name);
    req.list = self + 0x34;
    if (params != nullptr) { req.owner = params->owner; req.buffer = &params->buffer; }
    req.handle = handle;   req.map_object = map_object;   req.lane = lane;
    req.queue = self + 0x44;
    return FUN_0378F904(BaseProcMgr::sInstance, &req);
}
```

The InstParamPack (Code + Game):

- `+0x0`: the owner process.
- `+0x4`: a buffer `{u16 count, s16 bytes used, u8 data[0xC0]}`.
- Each entry is a key pointer, a type byte and the value inline. The types are:

  | Type | Size |
  |---|---|
  | Int / UInt | 4 |
  | Float | 4 |
  | Bool | 1 |
  | Vec3 | 12 (type 4) |
  | String | NUL-terminated (type 5) |

The actor's init reads the keys by string compare:

```cpp
// 0x037B6594  actor init: consume the InstParamPack keys
bool FUN_037B6594(f32 base_scale /* f1 */, void* self /* r3 */, Actor* actor, InstParamPack::Buffer* pack,
                  void* map_unit, void** out) {
    sead::Matrix34f mtx = actor->mMtx;                        // copied from +0x1F8
    bool moved = false, turned = false, scaled = false;
    for (int i = pack->count; i > 0; --i) {
        Entry e;
        if (!FUN_031F9AF8(pack, &iter, &e))                   // next entry
            return false;
        if      (e.key == "@P")  { mtx.setTranslation(e.vec3); moved = true; }
        else if (e.key == "@R")  { makeRT(&mtx, e.vec3 /* radians */, mtx.translation()); turned = true; }  // 0x02000AFC
        else if (e.key == "@M")  { mtx = e.matrix; turned = true; moved = true; }
        else if (e.key == "@S")  { actor->mScale = e.vec3 * base_scale; scaled = true; }
        else if (e.key == "@D")  { e.object->vtable[+0xC](e.object, actor); }
        else if (e.key == "@DD") { actor->m_284 = e.value; }
        else if (e.key == "@RL") { *out = e.value; }
        else if (e.key == "@TV") { FUN_03798B60(actor, &e.vec3, nullptr); }   // linear velocity
        else if (e.key == "@RV") { FUN_03798B60(actor, nullptr, &e.vec3); }   // angular velocity
        else if (e.key == "@W")  { FUN_037A1A14(actor); }
        else if (e.key == "@MU") { map_unit->vtable /* at its +4 */[+0x14](map_unit, SafeString(e.value)); }
        else if (e.key == "@PC") { actor->flags364 |= 0x200; }
        else if (e.key == "@ND") { FUN_037978E4(actor, 0x38); }
        else if (e.key == "@DC") { /* consumed, nothing done */ }
        else if (e.key == "@SB") { atomic_or(&actor->flags60, 0x10); }
        // any other key is left for the AI program's init (0x037A9394), which reads MapUnitInstParams by name
    }
    if (!scaled)
        actor->mScale = { base_scale, base_scale, base_scale };
    if (moved || turned)
        actor->setTransform(mtx, nullptr);                    // 0x03798AE8
    return true;
}
```

The spawner writes `@P`, `@R` and `@S`. For equipment it writes one Bool entry with key `=AT` before each
MapUnitInstParam, then the param itself as a String entry (`EquipItem1`…`4`, `ArrowName`). That is what
`ActorCreator::addAITreeParam` does in the decompilation. The keys that `0x037B6594` does not consume reach `0x037A9394`.

### Pointer chain

```
*0x1047C244 = BaseProcMgr -> +0x68 groups[+0x64] -> 8 x {2 lists} -> node +0x8 = process
process +0x4 name, +0x54 state, +0xE8 vtable; actor +0x1F8 matrix, +0x274 scale, +0x408 map hash
*0x1047C2B8 = ActorCreator;  heap = *(*0x10463F6C + 0x10)
```

---

## 2. Link: PlayerInfo, the player actor and his AI

**What the menu does with it.**

- **Player page:** hearts, stamina and position are read and locked; Link is moved (Move Link) and turned.
- **Player State panel:** names his AI path.
- **Select Part Move:** hooks the routine that sets his attention point.
- **Soul, character prism and speed caps:** in [GlitchDecomp.md](GlitchDecomp.md) §1–2 and in
  [PlayerSoul.md](Systems/PlayerSoul.md).

**How it was found.**

- **Hearts:** through the getter that `PlayerInfo::setLifeForPlayerActor` calls (round 3).
- **Stamina:** from its reader and writer (round 8).
- **Teleport:** from the respawn sequence's call (round 4).
- **The AI tree:** from Link's AI nodes, checked against the AI program's tables (Locked State work).

### Key structs & offsets

```cpp
struct PlayerInfo {                                  // *0x10463F38, 0x364 bytes
    /* +0x030 */ Player* player;                     // Link's actor (0 while not loaded)
    /* +0x04C */ sead::Vector3f position;            // cached position (game.player_position)
    /* +0x068 */ f32 stamina;                        // read 0x02D49DC0, written 0x02D49D70 by FUN_02D90A74
    /* +0x06C */ f32 /* extra stamina? */;           // Inferred
    /* +0x078 */ /* position history ring */;        // {buffer, capacity +0x7C, head +0x80, count +0x84}, 12-byte points
};

struct Player : Actor {                              // Link, GameROMPlayer; see GlitchDecomp §0 for the physics fields
    /* +0x28C */ sead::Vector3f attention_point;     // copied from camera_point every frame (below)
    /* +0x838 */ /* event starter */;                // EventMgr +0x174A4 points here (§6)
    /* +0x844 */ u32 flags844;                       // 0x20000: the save point may move this frame (§5)
    /* +0x8D4 */ u32 flags8D4;                       // 0x80: teleport requested; 0x200: on the ground
    /* +0x1208 */ sead::Matrix34f teleport_mtx;      // where 0x02D377BC puts the requested matrix
    /* +0x1238 */ sead::Vector3f position;           // the save point's source on foot (§5)
    /* +0x1268 */ sead::Vector3f camera_point;       // worked out by FUN_02D4E254
    /* +0x1298 */ /* the rider's pad */;             // read by MotorcycleRiddenByPlayer (LockedState)
    /* +0x1324 */ f32 stamina_max;
    /* +0x1D14 */ sead::Vector3f last_valid_ground;  // §5
};
```

### Decompiled code

```cpp
// 0x02D49A0C  PlayerInfo::setLifeForPlayerActor(s32 life)         (decomp name)
void PlayerInfo::setLifeForPlayerActor(s32 life) {
    if (this->player != nullptr)
        *this->player->vtable->getLife(this->player) = life;   // vtable (+0xE8) +0x2BC returns &life
}

// 0x02D49DC0
f32 PlayerInfo::getStamina() { return this->stamina; }               // +0x68

// 0x02D49E9C
f32 PlayerInfo::getStaminaMax() {
    if (this->player != nullptr)
        return this->player->stamina_max;                              // Link +0x1324
    return *(f32*)0x101E4818;                                          // .rodata default
}

// 0x02D377BC  Player: request a teleport to a matrix (the respawn sequence's step 3; the menu's Move Link)
void Player::requestTeleport(const sead::Matrix34f& mtx) {
    this->m_11CC.lock();                                   // sead::CriticalSection at +0x11CC
    this->teleport_mtx = mtx;                              // +0x1208
    this->m_898.lock();
    this->flags8D4 |= 0x80;
    this->m_898.unlock();
    this->m_11CC.unlock();
}
```

`PlayerInfo::getLastSafePos` (`0x02D4A1C8`) is not a defined function in this Ghidra project. Its first instructions
(raw):

```asm
02d4a1c8  lwz   r3, 0x30(r3)        ; player = this->player
02d4a1cc  cmpwi r3, 0
02d4a1d0  beq   +0x14
02d4a1d4  lwz   r12, 0xe8(r3)       ; player vtable
02d4a1d8  lwz   r0, 0x84c(r12)      ; slot +0x84C
02d4a1dc  mtctr r0                  ; ... and calls it
```

**The attention routine (Select Part Move's hook).** It is not a defined function either. These are all seven
instructions, `0x02D4EFE4` (raw):

```asm
02d4efe4  lfs   f0,  0x1270(r3)     ; camera_point.z
02d4efe8  lfs   f13, 0x126c(r3)     ; camera_point.y
02d4efec  stfs  f0,  0x294(r3)      ; attention_point.z
02d4eff0  lfs   f0,  0x1268(r3)     ; camera_point.x
02d4eff4  stfs  f13, 0x290(r3)      ; attention_point.y
02d4eff8  stfs  f0,  0x28c(r3)      ; attention_point.x
02d4effc  blr                       ; <- the menu's patch hook: writes the moved point after the copy
```

So Link's attention point is his camera point, every frame. Select Part Move hooks the `blr` at `0x02D4EFFC`, with
r3 = Link, and writes its own point after the copy. The lock-on and the button prompts then measure from the moved
point (§10).

**His AI tree.** `botw/lockedstate.ai_path` walks it from the root to the action running now. The Player State panel
shows the result.

- **Nodes.** An AI node is laid out as:
  - `+0x08` s16: its index in the AI program
  - `+0x0C`: vtable
  - `+0x10` u16: current child
  - `+0x18`: child count
  - `+0x1C`: children
- **Program.** `[player +0x39C] +0x74` holds two tables, each `{count, array}` of 0x68-byte entries (`+0x24` class
  name, `+0x28` state name):
  - AIs at `+0x24C`
  - actions at `+0x254`
- **Telling AIs from actions.** An AI's vtable has `0x037B8DB4` at `+0xD4`; an action's does not. For example,
  HorseRiddenAI's vtable (`0x102AA580`, `.rodata`), read at `+0xD0`:

```
102aa650  00 00 00 00  03 7b 8d b4  00 00 00 00  03 2d a4 68      ; slot +0xD4 = 0x037B8DB4
```

```asm
; 0x037B8DB4  Ai::getCurrentChild (raw; not a defined function in this project)
037b8db4  lhz    r0, 0x10(r3)       ; current child index
037b8db8  cmplwi r0, 0xffff         ; 0xFFFF = none
037b8dbc  bge    +0x24              ; -> return nullptr
037b8dc0  lwz    r10, 0x18(r3)      ; child count, then children[+0x1C][index] ...
```

### Pointer chain

```
*0x10463F38 = PlayerInfo -> +0x30 Link, +0x4C position, +0x68 stamina
Link +0x28C attention point <- +0x1268 camera point (0x02D4EFE4, every frame)
Link +0x390 root AI -> +0x1C children[+0x10] ... ; program = [Link +0x39C] +0x74
```

---

## 3. Inventory (PauseMenuDataMgr)

**What the menu does with it.**

- **Reading:** `game.Pouch` copies the whole item array in one read and walks the list. Before any record may be
  written, it checks the list and the record.
- **The item editor:**
  - edits the durability or quantity, renames items (the weapon / armour changer) and sets the modifier bits;
  - moves items within a category or to another tab;
  - finishes every edit with the game's own `updateAfterAddingItem`, so the sort, the tab bar and the saved
    `PorchItem` flags follow.

**How it was found.** From the constructor and the two list walks (`0x02EAF158`, `0x02EBEFFC`), in round 1. Then
`updateAfterAddingItem` and its three steps.

### Key structs & offsets

```cpp
struct PauseMenuDataMgr {                            // *0x10469978, 0x38144 bytes (constructor 0x02EADAAC)
    /* +0x00010 */ sead::CriticalSection lock;
    /* +0x0004C */ sead::OffsetList items;           // {prev +0x4C, next +0x50, count +0x54 ("mCount0"), offset +0x58 = 0}
    /* +0x0005C */ sead::OffsetList free;            // count at +0x64 ("mCount1")
    /* +0x0006C */ PouchItem buffer[420];            // 0x220 each
    /* +0x37CEC */ PouchItem* list_heads[7];         // first item of each category (updateListHeads 0x02EB3460)
    /* +0x37D08 */ PouchItem* tabs[50];              // first item of each tab (updateInventoryInfo)
    /* +0x37DD0 */ s32        tab_types[50];         // -1 = none
    /* +0x37E98 */ PouchItem* /* watched item */;    // its tab +0x37E9C and place +0x37EA0
    /* +0x37EA4 */ s32        tab_count;
    /* +0x37EA8 */ struct { PouchItem* item; u8 a, b; } grabbed[5];
    /* +0x37EE0 */ s32        counts[5];             // swords by use: one-handed +0x37EE0, two-handed +0x37EE4,
                                                     // spears +0x37EE8; shields +0x37EEC; bows +0x37EF0
    /* +0x38128 */ u8         /* saving off */;      // saveToGameData does nothing while set
    /* +0x3813C */ s32        /* cached index */;    // -1 after every sort
};

struct PouchItem {                                   // 0x220 bytes; defaults from the constructor
    /* +0x000 */ PouchItem* prev;  /* +0x004 */ PouchItem* next;
    /* +0x008 */ s32  type;                          // -1; 0 Sword 1 Bow 2 Arrow 3 Shield 4 Head 5 Upper 6 Lower
                                                     //     7 Material 8 Food 9 Key item
    /* +0x00C */ s32  use;                           // -1; ItemUse (weapons 0-4, armour 5-7, item 8, important 9)
    /* +0x010 */ s32  value;                         // durability x100 / dye / quantity
    /* +0x014 */ u8   equipped;                      // 0
    /* +0x015 */ u8   in_inventory;                  // 1; saveToGameData skips 0
    /* +0x018 */ sead::FixedSafeString<64> name;     // text pointer +0x18 -> +0x24, vtable +0x1C = 0x1021B524,
                                                     // capacity +0x20 = 0x40, buffer +0x24..+0x63
    /* +0x064 */ s32  modifier_value;                // weapons; food: cook data
    /* +0x068 */ s32  /* food */;
    /* +0x06C */ u32  modifier_flags;                // weapons (WeaponModifier bits); food: cook data
    /* +0x070 */ /* food: a pair (8 bytes) */;       // default from 0x1052C528 / 0x1052C52C
    /* +0x078 */ /* food: ingredients */;            // {count +0x78, capacity +0x7C, array +0x80}: 5 names (0x4C each)
    /* +0x21C */ void* vtable;                       // 0x1021B5D4
};
```

### Decompiled code

**The record's defaults** (constructor `0x02EADAAC`, the part that builds the spare PouchItem):

```cpp
item->prev = item->next = nullptr;
item->type = -1;  item->use = -1;  item->value = 0;
item->equipped = 0;  item->in_inventory = 1;
item->vtable /* +0x21C */ = 0x1021B5D4;
// name: SafeString{text = item + 0x24, vtable 0x10263910} -> capacity 0x40 -> FixedSafeString vtable 0x1021B524
item->m_64 = item->m_68 = item->m_6C = 0;
FUN_0420CBD8(item + 0x70, 1, 8, FUN_02EC2044);       // array constructor: the food pair at +0x70
item->m_70 = *(u32*)0x1052C528;  item->m_74 = *(u32*)0x1052C52C;
// item + 0x78: a list with room for 5 ingredient names (FixedSafeString<64>, 0x4C bytes each)
```

**After every edit: `updateAfterAddingItem`.** Its first word is `mflr r0` (`0x7C0802A6`), which the menu's call
names.

```cpp
// 0x02EB3D38  PauseMenuDataMgr::updateAfterAddingItem(bool only_sort)   (decomp name)
void PauseMenuDataMgr::updateAfterAddingItem(bool only_sort) {
    this->lock.lock();                                         // +0x10
    if (this->items.count != 0) {
        this->m_3813C = -1;
        FUN_02EC28D4(this->items.next, &this->items, this->items.count, this->items.offset,
                     compareItems /* 0x02EB2768 */);           // stable merge sort of the list
        if (!only_sort) {
            this->updateInventoryInfo(&this->items);           // 0x02EB2884: the tab bar
            this->updateListHeads();                           // 0x02EB3460: first item of each category
            this->saveToGameData(&this->items);                // 0x02EB3764: the PorchItem flags
        }
    }
    this->lock.unlock();
}

// 0x02EB2768  sort predicate: by category rank, arrows (type 2) by their own order
s32 compareItems(const PouchItem* a, const PouchItem* b) {
    if (a == nullptr || b == nullptr)
        return 0;
    s32 ra = rank(a->type), rb = rank(b->type);                // 0x02EB25B0
    if (ra > rb) return 1;
    if (ra < rb) return -1;
    if (a->type == 2)
        return FUN_02EB2648(a, b);                             // arrows
    return 0;                                                  // equal: the stable sort keeps the order
}

// 0x02EB25B0  rank of a type: a copy of the table at 0x1021B600 (types >= 10 read entry 0)
s32 rank(u32 type) { static const s32 table[10] = {0, 1, 2, 3, 4, 4, 4, 7, 8, 9}; return table[type < 10 ? type : 0]; }
```

So the game sorts swords, bows, arrows, shields, armour (head, upper and lower share a rank), materials, food, key
items. The sort is stable, so items of one category keep their order. That is why the menu can move a record within
its category, and the move survives the game's next sort.

**The tab bar: `updateInventoryInfo`.** The full function is about 600 lines in Ghidra. Its rule:

```cpp
// 0x02EB2884  PauseMenuDataMgr::updateInventoryInfo(list)   (decomp name), trimmed
void PauseMenuDataMgr::updateInventoryInfo(sead::OffsetList* list) {
    for (int i = 0; i < 50; ++i) { tabs[i] = nullptr; tab_types[i] = -1; }
    s32 tab_count = 0, in_tab = 0, last_type = -1;
    for (PouchItem* item : *list) {
        s32 type = item->type;                       // swords split by use: one-handed, two-handed, spears counted
        // ... counts per kind; armour 4-6 count as one category; key items check the "important" names ...
        bool new_tab = type != last_type /* by category */ || in_tab > 0x13;   // a new tab after 20 items
        if (new_tab) {
            // categories with no items but already discovered (FUN_02E19494) get an empty tab first,
            // typed from the category table at 0x1021B5E4
            tabs[tab_count] = item;
            tab_types[tab_count] = table_1021B5E4[categoryOf(this, item->type)];   // FUN_02EB2804
            ++tab_count;
            in_tab = 0;
        }
        ++in_tab;
        last_type = type;
    }
    // ... discovered categories after the last item get empty tabs too ...
    this->tab_count /* +0x37EA4 */ = tab_count;
    // counts: swords of use 0 / 1 / 2 -> +0x37EE0 / +0x37EE4 / +0x37EE8, shields -> +0x37EEC, bows -> +0x37EF0
}
```

**Saving: `saveToGameData`** writes all 420 slots in list order. That is why a moved record is saved in its new
place.

```cpp
// 0x02EB3764  PauseMenuDataMgr::saveToGameData(list)   (decomp name), trimmed
void PauseMenuDataMgr::saveToGameData(sead::OffsetList* list) {
    if (this->m_38128 != 0)
        return;
    PouchItem* item = first(list);
    s32 swords = 0, bows = 0, shields = 0, food = 0;
    for (u32 slot = 0; slot < 0x1A4; ++slot) {                 // 420 PorchItem slots
        while (item && !item->in_inventory) item = next(list, item);
        if (item == nullptr) {                                 // empty slot: "", false, 0
            FUN_02E1A698("", slot, 0);  FUN_02E1A6C8(false, slot, 0);  FUN_02E1A6F8(0, slot, 0);
            continue;
        }
        s32 value = item->value;
        for (auto& g : this->grabbed)                          // + 1 for each grabbed entry of this item whose actor
            if (g.item == item && FUN_0310E844(ActorInfoData::sInstance, item->name, 0x9B44906F))  // has this hash
                ++value;
        FUN_02E1A698(item->name, slot, 0);                     // PorchItem[slot]
        FUN_02E1A6C8(item->equipped, slot, 0);                 // its equip flag
        FUN_02E1A6F8(value, slot, 0);                          // its value
        WeaponModifierInfo mod;
        switch (item->type) {
        case 0: if (swords  < 20) { FUN_0249C730(&mod, item); FUN_0249C8E4(&mod, swords++);  } break;
        case 1: if (bows    < 14) { FUN_0249C730(&mod, item); FUN_0249C984(&mod, bows++);    } break;
        case 3: if (shields < 20) { FUN_0249C730(&mod, item); FUN_0249C934(&mod, shields++); } break;
        case 8: if (food    < 60) { /* cook data +0x64..+0x70, ingredients +0x80[0..4] */ ++food; } break;
        }
        item = next(list, item);
    }
}

// 0x0249C700  WeaponModifierInfo from an item: only types below 4 have one
void WeaponModifierInfo::fromItem(const PouchItem* item) {
    this->flags = item->type < 4 ? item->modifier_flags /* +0x6C */ : 0;
    this->value = item->type < 4 ? item->modifier_value /* +0x64 */ : 0;
}
```

### Data (`.rodata`)

```
1021b5d4  00 00 00 00 00 00 00 00 00 00 00 00 02 ec 27 90   ; PouchItem vtable 0x1021B5D4: header, slot 1 = 0x02EC2790
1021b5e4  00 00 00 00 00 00 00 01 00 00 00 03 00 00 00 04   ; tab type of each category (7):
1021b5f4  00 00 00 07 00 00 00 08 00 00 00 09               ;   Sword, Bow, Shield, Head, Material, Food, Key item
1021b600  00 00 00 00 00 00 00 01 00 00 00 02 00 00 00 03   ; sort rank of each type (10):
1021b610  00 00 00 04 00 00 00 04 00 00 00 04 00 00 00 07   ;   0 1 2 3 4 4 4 7 8 9
1021b620  00 00 00 08 00 00 00 09
```

### Pointer chain

```
*0x10469978 = PauseMenuDataMgr -> +0x4C list {prev, next +0x50, count +0x54, offset +0x58}
node = a PouchItem in +0x6C + 0x220 * slot; node +0x4 next; the last points back at +0x4C
item +0x8 type, +0xC use, +0x10 value, +0x14 equipped, +0x24 name, +0x64 / +0x6C modifier, +0x21C vtable 0x1021B5D4
```

The menu writes a record only when all of these hold:

- the list's link offset is 0;
- the record is aligned in the array and is not seen twice;
- its type is 0–9;
- its vtable is `0x1021B5D4`;
- its name buffer is at `+0x24`, with capacity 64;
- its name is an actor name that fits its type;
- its flags are 0 or 1.

A record that fails any check is shown with the reason and stays read-only.

---

## 4. Game data flags (GameDataMgr, TriggerParam)

**What the menu does with it.**

- **Flags (RAM) page:** names and edits every loaded flag (42,025 bool flags in game).
- **Player page:** reads the flags behind hearts, max hearts, stamina maximum, rupees, mons, Korok seeds and
  `PlayerSavePos`.
- **Sheikah Slate tab:** toggles the `IsGet_` flags.
- **Flag watcher:** lists the changes as they happen.
- **Every write** goes through the game's own setter, into both flag buffers, so the save keeps it.

**How it was found.**

- **The flag table.** Searching the documented TriggerParam (`**(+0x70C)`) found nothing in the running game. Reading
  the getters showed they use `**(+0x710)` (round 8).
- **The two buffers.** A menu write showed in game but was gone after saving and loading. `scripts/probes/gdt_probe.py`
  then showed that the setters write the other buffer (round 12).

### Key structs & offsets

```cpp
struct GameDataMgr {                                 // *0x1046D5B0, 0x858 bytes
    /* +0x6FC */ TriggerParam** mParam;             // ref 1: buffer A, the one the save is written from
    /* +0x700 */ TriggerParam** mParam1;            // ref 1: buffer B
    /* +0x704 */ u8  check_permission;
    /* +0x705 */ u8  propagate;                     // also write B: 0 in game
    /* +0x706 */ u8  /* writes off */;
    /* +0x70C */ TriggerParam** /* A */;            // ref 2
    /* +0x710 */ TriggerParam** /* B */;            // ref 2: **(+0x710) is what every getter reads
    /* +0x714 */ u8  check_permission;
    /* +0x730 */ u32 flags;                         // bit 15: handles carry a version byte; bit 18: no writes;
                                                    // 0x40 set by the respawn sequence (§5)
    /* +0x740 */ u32 handle_version;                // a versioned handle's top byte must equal this
};

struct TriggerParam {
    /* +0x004 + 0xC*k */ struct { u32 count; u32 capacity; FlagBase** flags; } arrays[9];
                         // k: 0 bool, 1 s32, 2 f32, 3 string, 4 string64, 5 string256, 6 vec2, 7 vec3, 8 vec4;
                         // each array sorted by the flags' CRC32 name hash, unsigned
    /* +0x070 */ /* bool arrays: count +0x70, table +0x78 of {count, max, flags} */;
    /* +0x0DC */ struct { u32 capacity; ChangeRecord* data; } changes[3];   // 8-byte records, one list per kind
    /* +0x1C0 */ u32 change_count[3];
    /* +0x244 */ sead::CriticalSection change_lock[3];                 // 0x3C apart
    /* +0x2F8 */ u8  dirty;                                             // setters OR in 0x8 / 0x10
};

struct FlagBase {                                   // one object per flag; its vtable is at +0
    // vtable +0x14 getHash   +0x24 reset type   +0x34 getProperties   +0x8C getValue
    // value offset (B, Game): bool +0x07, s32 / f32 +0x14, string +0x8C, string64 +0xEC, string256 +0x32C,
    //                         vec2 +0x20, vec3 +0x2C, vec4 +0x38
};
```

The menu does not hard-code the hash offsets. `game.flag_layout` reads the first flag's getters (vtable `+0x14`, `+0x8C`)
and follows their loads, because the vector kinds did not keep their hash where the decompilation says.

### Decompiled code

**Finding a flag: binary search on the hash.**

```cpp
// 0x03208CD4  index of the flag with this hash in an array, or -1
s32 findFlag(const FlagArray* array, u32 hash) {
    s32 low = 0, high = array->count - 1;
    while (low < high) {
        s32 middle = (low + high) / 2;
        FlagBase* flag = (u32)middle < array->count ? array->flags[middle] : nullptr;
        u32 h = flag->vtable->getHash(flag);                   // vtable +0x14
        if (h == hash)
            return middle;
        if (hash <= h)
            high = middle;
        else
            low = middle + 1;
    }
    FlagBase* flag = (u32)low < array->count ? array->flags[low] : nullptr;
    return flag->vtable->getHash(flag) == hash ? low : -1;
}
```

**Reading one: by index, and by handle.** Code that reads a flag often keeps a *handle*: a `.data` word set by name at
start-up, `0xFFFFFFFF` in the file. For example, the save point reads `PlayerSavePos` through `0x10467704` and
`PlayerUpdateOnlyBottomComebackPos` through `0x1046771C`.

```cpp
// 0x03234B08  TriggerParam: get an s32 by index (the other kinds have twins)
bool getS32(s32* out, const FlagArray* array, s32 index, bool check_permission) {
    FlagBase* flag = FUN_0320F958(array, index);                // bounds-checked array[index]
    if (flag == nullptr)
        return false;
    if (check_permission && !FUN_0324D1A0(flag->vtable->getProperties(flag)))   // vtable +0x34
        return false;
    *out = flag->vtable->getValue(flag);                        // vtable +0x8C
    return true;
}
// 0x0320F9B4  TriggerParam::getS32(param, out, index, check) = getS32(out, &param->arrays[1] /* +0x10 */, ...)

// 0x02E146A4  GameDataMgr: s32 by handle (from = 0: buffer **(+0x710); else **(+0x700))
s32 getS32ByHandle(u32 handle, s32 from) {
    s32 value = 0;
    GameDataMgr* gdm = GameDataMgr::sInstance;
    if (gdm == nullptr)
        return 0;
    bool versioned = (gdm->flags >> 15) & 1;
    TriggerParam* param = from == 0 ? **(TriggerParam***)(gdm + 0x710) : **(TriggerParam***)(gdm + 0x700);
    u8 check = from == 0 ? gdm->m_714 : gdm->m_704;
    if (versioned || handle == 0xFFFFFFFF) {
        if (handle >> 24 == gdm->handle_version)
            FUN_0320F9B4(param, &value, handle & 0xFFFFFF, check);
    } else {
        FUN_0320F9B4(param, &value, handle, check);
    }
    return value;
}
```

**Writing one: the setter, and the change record.** These are the functions the menu calls (`game.FLAG_SETTERS`):

- `0x0321095C` bool
- `0x03210A70` s32
- `0x032118F0` f32 (the value in f1)
- `0x03216690` bool arrays

Each takes `(TriggerParam*, value, index, check permission, force)`. The menu calls them once for each buffer.

```cpp
// 0x0321095C  TriggerParam: set a bool by index
bool setBool(TriggerParam* param, bool value, u32 index, bool check_permission, bool force) {
    bool changed = false;
    bool ok = FUN_032354BC(&changed, &value, &param->arrays[0], index, check_permission, force);   // the write
    if (changed) {
        FlagBase* flag = index < param->arrays[0].count ? param->arrays[0].flags[index] : nullptr;
        recordFlagChange(param, flag, index, 0xFFFF);           // 0x03210780
        FUN_0323229C(0x1054C718, flag, -1);
        if (FUN_0324D260(flag->vtable->getProperties(flag)))   // vtable +0x34
            param->dirty |= 0x10;                               // +0x2F8
    }
    return ok;
}

// 0x03210780  append {type byte, sub index, index} to one of the three change lists
void recordFlagChange(TriggerParam* param, FlagBase* flag, u32 index, u16 sub_index) {
    u32 list = table_1054AB20[table_1054ABA0[FUN_04005070(param, flag)]];   // which of the 3 lists
    if (param->changes[list < 3 ? list : 0].capacity < 1)
        return;
    param->change_lock[list].lock();                            // +0x244 + 0x3C * list
    ChangeRecord* rec = &param->changes[list].data[param->change_count[list]];
    rec->type  = flag->vtable->m_24(flag);                      // vtable +0x24, a byte at +0x0
    rec->index = index;                                         // +0x4
    rec->sub   = sub_index;                                     // +0x2
    param->change_count[list] += 1;                             // +0x1C0 + 4 * list
    if (flag->vtable->m_24(flag) == 0)                          // asked again
        param->dirty |= 0x8;
    param->change_lock[list].unlock();
}

// 0x0313B9E8  GameDataMgr: set a bool through a handle kept in an object (+0x2C): buffer A, then B if propagating
void setBoolByHandle(Object* owner, bool value) {
    GameDataMgr* gdm = GameDataMgr::sInstance;
    u32 handle = owner->m_2C;
    if ((gdm->flags >> 18) & 1)
        return;                                                 // writes switched off
    bool versioned = ((gdm->flags >> 15) & 1) == 1 || handle == 0xFFFFFFFF;
    if (versioned && handle >> 24 != gdm->handle_version)
        return;
    u32 index = versioned ? handle & 0xFFFFFF : handle;
    if (gdm->m_706 == 0
        && setBool(**gdm->mParam /* +0x6FC: A */, value, index, gdm->m_704, false)
        && gdm->propagate /* +0x705 */ != 0)
        setBool(**gdm->mParam1 /* +0x700: B */, value, index, gdm->m_704, false);
}
```

So the game writes buffer A, and copies to B only when `+0x705` is set. It is 0 in game. The getters read B. A write
made only in B shows in game until the next load. A write made through the setter on both buffers is saved. Both
buffers hold the same flags in the same order (checked: `MaxHartValue` is index 438 in both), so one index serves
both.

### Pointer chain

```
*0x1046D5B0 = GameDataMgr -> **(+0x710) = TriggerParam B (getters) ; **(+0x6FC) = A (setters, save)
TriggerParam +0x4 + 0xC*kind -> {count, capacity, flags[]}, sorted by crc32(name)
flag +0 vtable: +0x14 hash, +0x8C value; value at flag + 0x7 (bool) / + 0x14 (s32, f32) ...
```

---

## 5. Scene, respawn and the save point

**What the menu does with it.**

- **`botw/state.py`** reads the scene's folder and map strings every frame. A stage change resets the world view,
  the caches, Move Link and the free camera.
- **Map page warps** start the game's own respawn sequence with its override point.
- **Ground panel:**
  - draws Link's last valid ground and where a save would put him;
  - colours it green or orange by whether the game may move it this frame.

**How it was found.**

- **The scene folder:** from the scene change request (round 5).
- **The respawn sequence:** from PlayerResetPosMgr's update (round 2).
- **The last valid ground:** by scanning the code for every access to `+0x1D14`..`+0x1D3C` (round 6). Checked with
  `scripts/probes/botw_probe.py`: a save made mid-air wrote `PlayerSavePos` within 0.2 m of it.

### Key structs & offsets

```cpp
// Scene strings
//   *0x10463F64 +0x11C   FixedSafeString: the folder the scene change request stored (MainField, CDungeon ...);
//                        text pointer +0x11C, vtable +0x120, capacity +0x124 (0x02DA7DB4 writes it)
//   0x1054F638 (.bss)    SafeString: current map type (returned by 0x0338C620), e.g. "MainField", "CDungeon"
//   0x1054F664 (.bss)    SafeString: current map name (returned by 0x0338C614), e.g. "E-7", "Dungeon000"
//                        (which is which: 0x02D633B8 passes 0x0338C620's string to the PlayerSavePosMapType
//                        setter, and 0x02EA24E0 compares it with "MainField")
//   0x1051365C / 0x10513668 (.bss)   stage start position / rotation
//   0x1046E0F8 (.data)   the scene change callback (installed by RootTask::calc 0x02C4AC1C)

struct PlayerResetPosMgr {                           // *0x10463DC0, 0x450 bytes
    /* +0x010 */ s32 count;
    /* +0x014 */ struct { f32 x, y, z, yaw_degrees; } points[64];   // where an abyss fall puts Link back
    /* +0x418 */ u8  override;                       // use the point below instead (the game never clears it)
    /* +0x41C */ sead::Vector3f override_pos;
    /* +0x428 */ f32 override_yaw_degrees;
    /* +0x434 */ s32 state;                          // 0 idle; 1 starts the sequence (FUN_02C1E504)
    /* +0x438 */ sead::Vector3f /* point above */;   // set in state 3 (below)
    /* +0x444 */ sead::Vector3f /* point ahead */;
};
```

### Decompiled code

```cpp
// 0x02DA7DB4  store the scene change's folder (FixedSafeString copy into stage info +0x11C)
void FUN_02DA7DB4(StageInfo* self, const sead::SafeString* folder) {
    char* buffer = self->folder_text;                          // +0x11C
    if (buffer == folder->cstr()) return;
    s32 length = strnlen(folder->cstr(), 0x80000);
    if (length >= self->folder_capacity) length = self->folder_capacity - 1;   // +0x124
    memcpy(buffer, folder->cstr(), length);                    // FUN_04004FD0
    buffer[length] = '\0';
}

// 0x0338C620 / 0x0338C614  the current map type / map name
sead::SafeString* getMapType() { return (sead::SafeString*)0x1054F638; }
sead::SafeString* getMapName() { return (sead::SafeString*)0x1054F664; }

// 0x0338C5FC  request a scene change (map, start position, StartType, 0): jumps through the callback
void requestSceneChange(...) {
    if (*(void**)0x1046E0F8 == nullptr) return;
    (*(SceneChangeFn*)0x1046E0F8)(...);                         // tail call
}
```

**The respawn sequence.** The menu's warp sets the override, then `state = 1`. It does this only while the manager is
idle and Link is loaded.

```cpp
// 0x02C1E504  PlayerResetPosMgr update: one step a frame
void PlayerResetPosMgr::update() {
    switch (this->state) {
    case 1:  // stop events
        if (!FUN_03793278(*0x1047C258)) FUN_03793250(*0x1047C258, 2);
        EventMgr::endAll(EventMgr::sInstance);                  // 0x031CA080 (§6)
        EventMgr::sInstance->m_174B7 = 1;                       // no new events until step 9
        this->state = 2;  return;
    case 2:
        GameDataMgr::sInstance->flags /* +0x730 */ |= 0x40;
        this->state = 3;  return;
    case 3: { // place Link
        sead::Vector3f pos = *FUN_02C5130C(), rot = *FUN_02C51300();
        if (!this->override) {
            sead::Vector3f link = *PlayerInfo::getPosition(PlayerInfo::sInstance);   // 0x02D49F40
            f32 best = *(f32*)0x101C0ECC;
            for (s32 i = 0; i < this->count; ++i) {             // the nearest point to Link
                f32 d = distance(link, this->points[i]);        // 0x03C6FD44
                if (d < best) { best = d; pos = points[i].xyz; rot = {0, points[i].yaw_degrees, 0}; }
            }
        } else {
            pos = this->override_pos;                           // +0x41C / +0x420 / +0x424
            rot = {0, this->override_yaw_degrees, 0};           // +0x428
        }
        sead::Matrix34f mtx;
        sead::Matrix34f::makeRT(&mtx, rot * DEG_TO_RAD /* 0x101C0ED0 */, pos);   // 0x02000AFC
        if (Player* link = FUN_02D497C4(PlayerInfo::sInstance)) {
            link->requestTeleport(mtx);                         // 0x02D377BC (§2)
            FUN_037AD814(link);
        }
        if (FUN_02E57D50(*0x10467E08)) {                       // two points for something placed with him
            this->m_438 = { pos.x, pos.y + H, pos.z };          // H = 0x101C0ED4
            this->m_444 = { pos.x + sin(yaw) * D, pos.y + 2 * H, pos.z + cos(yaw) * D };   // D = 0x101C0ED8
        }
        this->state = 4;  return;
    }
    case 4:  this->state = 5;  return;
    case 5:  link->vtable[+0x99C](link);  this->state = 6;  return;
    case 6:  // unload the area around him, pause kind 4 on
        FUN_0378FD54(BaseProcMgr::sInstance, 0);
        FUN_0378FC98(BaseProcMgr::sInstance);
        atomic_or(&PlacementMgr::sInstance->m_55C, 0x10000);
        // ...
        pauseRequest(*0x10467C34, 4, true);                     // 0x02E34E28 (§7)
        this->state = 7;  return;
    case 7:  // wait for PlacementMgr, then reload
        if (PlacementMgr::sInstance == nullptr || !FUN_037C2F58(PlacementMgr::sInstance)) {
            FUN_0341EA70(0, 0x10549FEC, 0, 0x10549DD0, false);  this->state = 8;  return;
        }
        break;
    case 8:  if (FUN_0341FBC4()) { link->vtable[+0x54](link);  this->state = 9;  return; }  break;
    case 9:  // the world back on
        FUN_0378FD54(BaseProcMgr::sInstance, 1);
        atomic_and(&PlacementMgr::sInstance->m_55C, ~0x10000);
        EventMgr::sInstance->m_174B7 = 0;
        // ... physics FUN_037FF8FC, StasisMgr +0x24, camera from Camera::getCurrent() +0x34 ...
        this->state = 10;  return;
    case 10: if (FUN_03417EE0(camera + 0x34, 0)) { pauseRequest(*0x10467C34, 4, false);  this->state = 11; }  return;
    case 11: { // wait for the area: PlacementMgr +0x120 > 10, FUN_03418858, and more than 40 frames
        s32& frames = *(s32*)0x10463DBC;
        ++frames;
        if (PlacementMgr::sInstance->m_120 > 10 && FUN_03418858(0, 0) && frames > 40) {
            frames = 0;  this->state = 12;  FUN_034190C4();
        }
        return;
    }
    case 12: if (PlacementMgr::sInstance->m_120 > 10) { this->state = 0; /* ... */ }  return;
    }
}
```

**Last valid ground, and the save point.** The player update `FUN_02D64980` calls this every frame.

```cpp
// 0x02D635FC  Link's last valid ground (+0x1D14) for this frame
void Player::updateLastValidGround() {
    this->flags844 &= ~0x20000;                                 // "may move this frame": off until shown otherwise
    bool no_update_flag = FUN_02E1A810(0);                      // flag PSavePosNotUpdate
    if (this->m_1170) {                                         // a forced point, used once
        this->m_1170 = 0;
        this->flags844 |= 0x60000;
        this->last_valid_ground = this->m_1174;                 // +0x1174 position, +0x1180 yaw
        this->m_1D2C = this->m_1D30 = toBinaryAngle(this->m_1180 * 0x101E5524);
        this->m_1D20 = this->last_valid_ground;
        saveSavePoint();                                        // 0x02D633B8
        return;
    }
    bool blocked = (this->m_854 & 0x20000000) || (this->m_8E0 >> 8 & 1) || (this->flags844 >> 22 & 1) || no_update_flag;
    if (WorldMgr::sInstance && FUN_03677530(WorldMgr::sInstance)) blocked = true;
    if (this->m_8DC >> 19 & 1) blocked = true;
    if (!(this->flags8D4 >> 9 & 1) && !this->vtable[+0x58C](this)) blocked = true;   // in the air and not riding
    if (this->flags8D4 >> 3 & 1) blocked = true;
    if ((*(u32*)(*0x1046D688 + 0xD0) & 6) == 6 && /* the map grid cell under him is a "no update" cell */)
        goto not_updated;
    if (!blocked) {
        *(u8*)(*0x104698F8 + 0x37E) = 0;                       // the warp manager's pending save is done
        this->flags844 = (this->flags844 & ~0x40000) | 0x20000;
        if (!this->vtable[+0x58C](this)) {                     // on foot: his position
            this->last_valid_ground = this->position /* +0x1238 */;
            if (*(void**)(*0x1047C3D8 + 0xF0))                 // also kept in a moving platform's space (+0x1D34)
                /* +0x1D34 = platform-local position, via FUN_034D3D40 / FUN_03C6FDB4 */;
        } else {
            // riding: a ray down from the horse (FUN_03307868) on frames where both of its foot checks are set
            // (horse +0x9DC / +0x9E0 -> +0x129), or the horse's contact point (+0x160) when its contact flags
            // (horse vtable +0x41C) have 0x100000; then +0x840 |= 1
        }
        this->m_1D2C = FUN_02D5A5D8(this);                      // his yaw, a binary angle
        saveSavePoint();
        return;
    }
not_updated:
    // off the ground: re-place the point from the platform's space (+0x1D34) when it was set on one
    // a pending warp (warp manager +0x37E): PlayerSavePos and the map flags from the warp manager's copy
}

// 0x02D633B8  write PlayerSavePos from last frame's point, then remember this frame's
void Player::saveSavePoint() {
    if (!*(u8*)0x10463E6D && getMapType()->length() < 31 && getMapName()->length() < 31
        && /* *0x10467C80 says saving is possible (FUN_02E40300, FUN_02E402C0) */
        && !*(u8*)0x10463E6C && !*(u8*)0x10463EC4 && !*(u8*)0x10463ECA
        && !FUN_02E1A550(0) /* flag PlayerUpdateOnlyBottomComebackPos */) {
        setVec3ByHandle(this->m_1D20, *0x10467704 /* PlayerSavePos */);              // 0x02E1A4E0
        setF32(binaryAngleToDegrees(this->m_1D30));             // 0x02E1A500: PlayerSavePosAngleYDegree
        setString(*getMapType());                               // 0x02E1A540: PlayerSavePosMapType (handle 0x10467710)
        setString(*getMapName());                               // 0x02E1A520: PlayerSavePosMapName (handle 0x1046770C)
    }
    this->m_1D20 = this->last_valid_ground;                     // one frame late: hence the 0.2 m after a save
    this->m_1D30 = this->m_1D2C;
}
```

`0x10463EC4` is set in Dungeons (CDungeon), with `0x10463EC6` / `0x10463ED0` / `0x10463ED1` its neighbours for
MainFieldDungeon, the Final Trial and AocField (`0x02C4FE94`, [MoonJumpGlitch.md](Glitches/MoonJumpGlitch.md)).

### Pointer chain

```
*0x10463F64 +0x11C folder ; 0x1054F638 / 0x1054F664 map type / name
*0x10463DC0 = PlayerResetPosMgr: +0x418 override, +0x41C pos, +0x428 yaw, +0x434 state
Link +0x1D14 last valid ground (+0x1D2C yaw), +0x1D20 the copy PlayerSavePos is written from
```

---

## 6. Events (EventMgr, flowcharts)

**What the menu does with it.** The Event panel and the Event flows page's Running tab show:

- the flowchart running now, with its entry point and its sub flows;
- each flow's phase (Idle, Loading, Setup, Playing …);
- the flowchart events its runner is on, looked up in `decode/eventflows/<flow>.json`;
- whether a new event could start now. For this the menu makes a guest call to Link's event starter, every 15 frames.

Right stick click ends every event through EventMgr's end-all, the same call the respawn sequence makes.

**How it was found.**

- **The running event and its flows:** from EventMgr's accessors (round 9).
- **The phase:** from the factory that makes each flow's player (round 10).
- **The current node:** found in the running game with `scripts/probes/event_probe.py`. For example,
  `Demo480_0<Matome_Zenhan>` went through events 20, 13 and 26 of its flowchart.

### Key structs & offsets

```cpp
struct EventMgr {                                    // *0x1046D3AC, 0x176D8 bytes
    /* +0x0004C */ sead::CriticalSection lock;
    /* +0x174A4 */ void* event_starter;              // = Link +0x838; its vtable +0xB4: "can start events now"
    /* +0x174B7 */ u8    respawn_block;              // set by the respawn sequence: no new events
    /* +0x174B8 */ u8    /* ended all */;
    /* +0x1752C */ u32   pause_bits;                 // bit 0x2: paused by the pause manager (§7)
    /* +0x17530 */ Event* events[32];
    /* +0x175B0 */ Event* running;                   // 0 = no event
    /* +0x175B8 */ /* flow player factory */;        // FUN_02DC9D54
    /* +0x175D0 */ u32   flags;                      // bit 17 (0x20000): new events refused
    /* +0x176AC */ sead::SafeString /* awaited */;   // when not empty: only a request for this name is taken
};
struct Event {
    /* +0x004 */ u32   flow_count;
    /* +0x00C */ Flow** flows;
    /* +0x034 */ sead::SafeString file;              // "%s.bfevfl" it loaded (FUN_031D8158)
    /* +0x184 */ s8    flow_stack[8];                // indices into flows
    /* +0x18C */ u32   depth;                        // current flow = flows[flow_stack[depth]]
};
struct Flow {
    /* +0x008 */ sead::SafeString name;              // flowchart name
    /* +0x054 */ sead::SafeString entry;             // entry point name
    /* +0x0E0 */ FlowPlayer* player;                 // vtable 0x101ED734 at +4
                                                     //   +0x18 phase (0-7), +0x1C frames in it, +0x5C its name
    /* +0x0E8 */ /* -> +0x8 -> +0x4: the flowchart runner */;   // runner +0x184 list of the nodes being run:
                                                     //   {+0 prev, +4 next, +0x1C u16 flowchart event index} (Game)
    /* +0x234 */ u32   steps;                        // one per update (FUN_031D3980)
};
```

### Decompiled code

```cpp
// 0x031CA674  EventMgr: is an event running
bool EventMgr::isActive() { return this->running /* +0x175B0 */ != nullptr; }

// 0x031CB354  EventMgr: the flow running now
Flow* EventMgr::currentFlow() {
    Event* e = this->running;
    if (e == nullptr) return nullptr;
    s8 index = e->flow_stack[e->depth < 8 ? e->depth : 0];
    return (u32)index < e->flow_count ? e->flows[index] : nullptr;
}

// 0x031D3C64  debug label of the flow being updated: "[evt:<flow><<entry>>]"
//             0x1046D3D0 / 0x1046D3D4 hold it only during its update (so the menu reads EventMgr instead)
const char* currentFlowLabel() {
    if (u8* other = *(u8**)0x1046D3D4)                         // the same two strings, 4 bytes further on
        return sprintf(buffer_1054C0E0, "[evt:%s<%s>]", ((SafeString*)(other + 0xC))->cstr(),
                       ((SafeString*)(other + 0x58))->cstr());   // FUN_030B0E10
    Flow* flow = *(Flow**)0x1046D3D0;
    if (flow == nullptr)
        return (const char*)0x10291DC4;                        // ""
    return sprintf(buffer_1054C16C, "[evt:%s<%s>]", flow->name.cstr() /* +0x08 */, flow->entry.cstr() /* +0x54 */);
}

// 0x031CA080  EventMgr::endAll: finish every event (the respawn sequence's step 1; the menu's right stick click)
void EventMgr::endAll() {
    for (int i = 0; i < 32; ++i)
        if (this->events[i] != nullptr)                        // +0x17530
            FUN_031D80EC(this->events[i], 0);                  // mark its current flow finished
    FUN_031C9E68(this);
    this->m_174B8 = 1;
}

// 0x02DDF744  start an event: (actor or 0, &flowchart, &entry point, bool, bool) -> accepted
bool callEvent(Actor* actor, const sead::SafeString& flow, const sead::SafeString& entry, bool a, bool b) {
    EventMgr* mgr = EventMgr::sInstance;
    if (mgr == nullptr) return false;
    EventRequest req;
    FUN_031CF5FC(&req.names, flow.cstr(), entry.cstr(), "");
    req.actor = actor;  req.flag_a = a;  req.flag_b = b;  /* ... */
    bool ok = FUN_031CA008(mgr, &req);
    FUN_031CF8D0(&req.names, 2);
    return ok;
}
```

**Can a new event start?** The "New events" row of the Event panel reproduces this check.

```cpp
// 0x031C80B4  EventMgr: take a request, trimmed to its refusals
bool EventMgr::request(EventRequest* req, s32* out_priority) {
    EventRequest copy = *req;                                   // FUN_031E0558
    bool forced = false;
    // while the SafeString at +0x176AC is not empty, only a request for that name is taken: it is then
    // forced (the checks below are skipped) and the string is cleared
    if (!forced) {
        if ((this->flags /* +0x175D0 */ >> 17) & 1) return false;   // new events refused
        if (copy.m_128 != 0) return false;
        if (FUN_031C7F74() != 0) return false;
        if (this->respawn_block /* +0x174B7 */) return false;
    }
    this->lock.lock();                                          // +0x4C
    if (!this->m_175B8->vtable[+0x34](this->m_175B8, &copy) && !forced)   // the flow player factory says no
        return unlock(), false;
    if (!checkLinkCanStart(this, &copy) && !forced)            // 0x031C7F7C, below
        return unlock(), false;
    if (copy.priority /* +0x118 */ != 500) {
        if (this->running /* +0x175B0 */ != nullptr && !forced)
            return unlock(), false;                             // an event runs: only priority 500 gets in
        for (EventRequest* q : this->queue /* +0x88 */) {
            if (q->priority == 500) continue;
            if (q->priority <= copy.priority && !forced)
                return unlock(), false;                         // a queued request ranks as high or higher
            // queued requests with a larger number are dropped
        }
    }
    // ... the request is queued (list +0x88, count +0x90, room +0x9C) ...
    if (out_priority) *out_priority = copy.priority;
    return unlock(), true;
}

// 0x031C7F7C  Link's part: events not marked is_startable_air wait while he can't start one
bool checkLinkCanStart(EventMgr* mgr, EventRequest* req) {
    if (req->priority /* +0x118 */ != 500 && req->m_15 == 0) {
        EventInfo info;
        if (FUN_031C786C(EventInfoData::sInstance, &info, &req->flow /* +0x24 */, &req->entry /* +0x70 */)) {
            bool air = false;
            FUN_0396C6C8(&info, &air, "is_startable_air");      // 0x102910EC
            if (!air && mgr->event_starter && !mgr->event_starter->vtable[+0xB4](mgr->event_starter))
                return false;
        }
    }
    return true;
}
```

The event starter is Link `+0x838`. Its vtable `+0xB4` is a thunk (`0x02D58C04`: `r3 -= 0x838`) to `FUN_02D32FDC`.
That function says no while he is in the air, swimming, climbing, being hit, and in other states. The check only reads,
so the Event panel can call it safely; it shows "blocked: Link can't start events now" when the answer is 0.

**The flow's phase.** `0x02DD7E78` runs one phase handler a frame:

| Phase | Handler |
|---|---|
| 1 | `0x02DD0498` |
| 2 | `0x02DD3F6C` |
| 3 | `0x02DD4918` |
| 4 | `0x02DD75D8` |
| 5 | `0x02DD7AF0` |

A handler returns 7 to stay. On the first call, the function builds the phase names once, from one comma-separated
`.rodata` string, into the array at `0x104913D8`: 8 names, split only when the string is `0x67` bytes long. It copies the current phase's name into the player's
FixedSafeString (`+0x5C`), which is where the menu reads it.

```
101eced8  e3 82 a2 e3 82 a4 e3 83 89 e3 83 ab 2c e3 83 aa  ; UTF-8, comma-separated:
101ecee8  e3 82 bd e3 83 bc e3 82 b9 e8 aa ad e3 81 bf e8  ;   アイドル, リソース読み込み, セットアップ, 再生,
...                                                        ;   削除, 復元, 終了, コンテニュー
101ecf38  8b e3 83 a5 e3 83 bc 00                         ;   = Idle, Loading resources, Setup, Playing,
                                                           ;     Removing, Restoring, Ending, Continue
```

### Data (`.rodata`)

```
102910ec  69 73 5f 73 74 61 72 74 61 62 6c 65 5f 61 69 72 00   ; "is_startable_air"
```

### Pointer chain

```
*0x1046D3AC = EventMgr -> +0x175B0 running event (0 = none)
event +0x34 file, +0x0C flows[stack[+0x184 + depth +0x18C]] = current flow
flow +0x08 name, +0x54 entry, +0xE0 player (+0x18 phase, +0x5C name), +0xE8 +0x8 +0x4 runner (+0x184 nodes)
EventMgr +0x174A4 = Link +0x838: vtable +0xB4 "can start events now"
```

---

## 7. The pause screen and the pause manager

**What the menu does with it.**

- **Open live pause screen / Live pause screen (always).** Before the screen opens, the menu sets bit `0x2` of the
  UI flags (`+0x40814`). The screen then never asks for a pause: the world keeps running behind the menu. As a
  fallback, a pause that started anyway is asked to end (`0x105296B8 |= 2`).
- **Hide pause backdrop.** Holds screen 29's draw flag at 0.

**How it was found.**

- **Round 15.** The menu diffed 6 MiB of `.data` / `.bss` and three managers, between the running world and the pause
  screen. Sixteen words differed.
- **Round 17.** The Old Korok's pouch screen (`Demo_OpenPouchAddStockNum`) opens the same screen with every one of those
  words at its running value. So that screen never asks for a pause.
- **Round 18.** The asking was then found in the UI manager.
- **Checked in game:** `scripts/probes/world_motion.py` counted the words of Link's player object that changed every
  30 frames: 2 on a normal pause, 105–136 on the live one.

### Key structs & offsets

```cpp
struct uiManager {                                   // *0x1046BDD8, 0x40DD0 bytes
    /* +0x40804 */ s32 mode;                        // 3 or 4: the pause screen asks for kind 2 instead of 1
    /* +0x40808 */ s32 state;                       // 3: ask for the pause (then 0); 5: ask for it to end (then 6)
    /* +0x40814 */ u32 flags;                       // 0x2 open without a pause; 0x4 the pause screen is up (Game);
                                                    // 0x80000 then 0x100000: close it as soon as it is up (0x03057D74)
};

// Pause requests, 0x105296B4 (.bss), one bit per kind 0-9 (pause manager *0x10467C34)
//   +0x0 kinds to turn on    +0x4 kinds to turn off    +0x8 kinds on now
// Kinds seen in code: 1 the pause screen (2 in UI modes 3 / 4), 4 the respawn sequence (§5), 6 also sets
// BaseProcMgr +0x128, 3 and 5 hold EventMgr +0x1752C bit 0x2, 7 also asks FUN_02DE355C(*0x104640D8, {2, 2}).
// 0x1046F57C: the state FUN_02E3596C keeps: 0 running, 1 paused, 2 paused with kind 5,
//             4 when FUN_02C3E5F8 says so, 5 while its +0x18 / +0x19 is set.

// Screen manager *0x1047E650: +0x14 count (99), +0x18 screens by type.
// A screen: +0xC vtable, +0x74 type, +0x78 name, u16 +0x96 = 0x200 while drawn (Game).
```

### Decompiled code

**The pause screen asks for the pause.** `FUN_0307104C` calls this every frame:

```cpp
// 0x03058688  uiManager: ask the pause manager to start / end the pause screen's pause (trimmed)
void uiManager::updatePauseRequest() {
    s32 kind = (this->mode == 3 || this->mode == 4) ? 2 : 1;
    if (this->state == 3) {
        if (!FUN_02E3576C() && (this->flags & 2) == 0)          // bit 0x2: the menu's "live pause screen"
            pauseRequest(*0x10467C34, &kind, true);              // 0x02E34E28
        this->state = 0;
    } else if (this->state == 5) {
        if (FUN_02E3576C())
            pauseRequest(*0x10467C34, &kind, false);
        this->state = 6;
        FUN_03052D14(this);
    }
    // ... queued screen requests (+0x40C70 / +0x40C74), flag 0x40000 ...
}

// 0x02E34E28  pause request: kind on / off (refused in some states)
bool pauseRequest(PauseMgr* mgr, const s32* kind, bool on) {
    if (FUN_04005090(mgr) == 0) {
        if (mgr->m_1B || (*kind != 6 && FUN_02C34550()) || (on && !FUN_02E34DE0()))
            return false;
    }
    if (*kind == 7)
        FUN_02DE355C(*0x104640D8, {2}, !on, {2});
    return FUN_02E34D34((u32*)0x105296B4, kind, on);            // sets the bit in +0x0 or +0x4
}
```

**The pause manager applies them once a frame.**

```cpp
// 0x02E35A34 -> 0x02E352DC  apply the requests (trimmed)
void applyPauseRequests(u32* req /* 0x105296B4 */) {
    if (req[2] == 0 && req[0] != 0) {                           // nothing paused, something asked: freeze
        FUN_02DE355C(*0x104640D8, {1}, 0, {2});
        FUN_02DE355C(*0x104640D8, {3}, 0, {2});
        freezeWorld();                                          // 0x02E350FC
    }
    // XLink / Effect pause level from which kinds are on (3, 4, 8, 9 / 2, 7 / 1)
    for (u32 kind = 0; kind < 10; ++kind) {
        if (FUN_02E3523C(req, kind)) {                          // asked on
            FUN_0308E3B0(&kind, 1);
            atomic_or(&req[2], 1u << kind);
            if (kind == 6) BaseProcMgr::sInstance->m_128 = 1;
            if ((kind == 5 || kind == 3) && EventMgr::sInstance)
                EventMgr::sInstance->pause_bits &= ~2;          // kinds 3 and 5 let events run during a freeze
        } else if (FUN_02E3528C(req, kind)) {                   // asked off
            FUN_0308E3B0(&kind, 0);
            atomic_and(&req[2], ~(1u << kind));
            if (kind == 7) /* a graphics callback */;
            if (kind == 6) BaseProcMgr::sInstance->m_128 = 0;
            if (kind == 5 && !isOn(req, 3)) EventMgr::sInstance->pause_bits |= 2;
            if (kind == 3 && !isOn(req, 5)) EventMgr::sInstance->pause_bits |= 2;
        }
    }
    if (req[2] == 0 && req[1] != 0) {                           // everything off now: unfreeze
        unfreezeWorld();                                        // 0x02E34F90
        FUN_02DE355C(*0x104640D8, {1}, 1, {2});
        FUN_02DE355C(*0x104640D8, {3}, 1, {2});
    }
    req[0] = req[1] = 0;
}
```

**Freeze and unfreeze.** Both are shown in full:

```cpp
// 0x02E350FC  freeze the world
void freezeWorld() {
    FUN_02DAAE94(*0x10463FE8);
    FUN_037FFEC0(*0x1047C3D8, 1);                    // physics system +0x40 = 1: no physics steps
    FUN_03179EA4(Awareness::sInstance, 1);
    FUN_031755A4(Attention::sInstance, 1);
    *(u8*)(*0x1047B444 + 0x6B4) = 1;
    FUN_0378F1B0(BaseProcMgr::sInstance, 0x7F);      // job_mask (+0x118) |= 0x7F: those job groups stop
    BaseProcMgr::sInstance->frozen /* +0x113 */ = 1;
    if (EventMgr::sInstance) EventMgr::sInstance->pause_bits |= 2;
    FUN_02E2A248(*0x10467BE0, 1);
    if (*0x1047BF14 && (*(u32*)(*0x1047BF14 + 0x944) >> 1 & 1)) FUN_036F4F2C(*0x1047BF14, 1);
    *(u32*)(*(u32*)(Graphics::sInstance + 0x1F0) + 4) |= 1;   // the captured, frozen picture of the world
}

// 0x02E34F90  undo it
void unfreezeWorld() {
    FUN_02E2A248(*0x10467BE0, 0);
    if (EventMgr::sInstance) EventMgr::sInstance->pause_bits &= ~2;
    FUN_0383CEA8(XLink::sInstance, {0});
    FUN_03786F18(Effect::sInstance, 0);  FUN_03786F24(Effect::sInstance, 1);
    *(u8*)(*0x1047B444 + 0x6B4) = 0;
    FUN_031755A4(Attention::sInstance, 0);
    FUN_03179EA4(Awareness::sInstance, 0);
    FUN_037FFEC0(*0x1047C3D8, 0);
    FUN_0378F1C0(BaseProcMgr::sInstance, 0x7F);      // job_mask &= ~0x7F
    FUN_0378F1D0(BaseProcMgr::sInstance);
    if (*0x1047BF14 && (*(u32*)(*0x1047BF14 + 0x944) >> 1 & 1)) FUN_036F4F2C(*0x1047BF14, 0);
    *(u32*)(*(u32*)(Graphics::sInstance + 0x1F0) + 4) &= ~1;
}

// 0x0378F1B0
void FUN_0378F1B0(BaseProcMgr* m, u16 mask) { m->job_mask /* +0x118 */ |= mask; }

// 0x037FFEC0
void FUN_037FFEC0(PhysicsSystem* s, u8 paused) { s->paused /* +0x40 */ = paused; }
```

Clearing only the job mask, as round 16 did, kept the pause screen up with the processes running. But physics,
Awareness, Attention, events and effects stayed frozen. Asking for the pause to end runs `unfreezeWorld`, but the
screen keeps the dark backdrop a started pause draws. Only a pause that is never asked for leaves both the world and
the screen as they are.

**The backdrop is its own screen.** Screen types come from a static name table in `.data`:

```cpp
// 0x036097EC  screen name -> type: index in the 99 names at 0x1047B24C (99 = not found)
s32 screenType(const char* name) {
    for (s32 type = 0; type < 99; ++type)
        if (strcmp(((const char**)0x1047B24C)[type], name) == 0)
            return type;
    return 99;
}
```

```
1047b24c  10 2f 9d 3c 10 2f 9d 4c 10 2f 99 d0 10 2f 9d 58   ; type 0 -> 0x102F9D3C "GamePadBG_00", 1 -> "Title_00" ...
...
1047b2c0  10 2f 9e 2c                                       ; type 29 -> 0x102F9E2C
102f9e2c  50 61 75 73 65 4d 65 6e 75 42 47 5f 30 30 00 00   ; "PauseMenuBG_00"
```

Writing 0 to screen 29's `+0x96` every frame draws the pause screen straight over the world, without blur or
darkening (Game). Writing back `0x200` restores it.

### Pointer chain

```
*0x1046BDD8 = uiManager -> +0x40814 flags (0x2 live, 0x4 up)
0x105296B4 {on, off, now} ; 0x1046F57C state
BaseProcMgr +0x118 job mask ; *0x1047C3D8 +0x40 physics paused ; EventMgr +0x1752C bit 0x2
*0x1047E650 +0x18 [29] = PauseMenuBG_00 -> +0x96 draw flag
```

---

## 8. Camera

**What the menu does with it.**

- The world view projects everything it draws through the game camera.
- The free camera, the focus camera and the Actor viewer's camera put their own eye, target and up in. They do this
  through a patch hook on the camera's `doUpdateMatrix`, so the game's own view follows.
- Things are spawned "in front of Link" along the camera's direction.

**How it was found.**

- **The camera:** from the Camera singleton's accessor (round 1).
- **The hook point.** The menu finds it at run time: the camera's virtual whose code loads `+0x34`, `+0x40` and
  `+0x4C`, through any base register (rounds 4 and 9).
- **Installing the hook.** It makes Cemu drop its compiled code, which is the stutter. So the hook is installed during
  loading screens, or while the World view page is open, and then kept.

### Key structs & offsets

```cpp
struct Camera {                                      // *0x1046CF88, 0x1BC bytes
    /* +0x014 */ /* camera holder */;                // +0xC0: {+0x4 index (-1 = none), +0x8 LookAtCamera* cameras[2]}
};
struct sead::LookAtCamera {                          // vtable 0x1028BFC0
    /* +0x034 */ sead::Vector3f eye;
    /* +0x040 */ sead::Vector3f at;                  // target
    /* +0x04C */ sead::Vector3f up;
};
```

### Decompiled code

```cpp
// 0x03191B70 -> 0x0386D1A0 -> 0x0396B19C  the current camera
LookAtCamera* Camera::getCurrent() { return getSelected(this + 0x14 + 0xC0); }
LookAtCamera* getSelected(u8* holder) {
    u32 index = *(u32*)(holder + 4);
    if (index == 0xFFFFFFFF)
        return nullptr;
    return ((LookAtCamera**)(holder + 8))[index < 2 ? index : 0];
}

// 0x030BF280  sead::LookAtCamera::doUpdateMatrix(Matrix34f* view)   (vtable +0x24, called from FUN_0318FF5C)
void LookAtCamera::doUpdateMatrix(sead::Matrix34f* view) {
    if (eye == at)                                   // compared per component: nothing to do
        return;
    sead::Vector3f z = eye - at;
    if (z.squaredLength() > EPS /* 0x1027B22C */) z *= rsqrt(z.squaredLength());   // Newton step, 0x1027B230 / 34
    sead::Vector3f x = cross(up, z);                 // 0x03C6FC8C
    if (x.squaredLength() > EPS) x *= rsqrt(x.squaredLength());
    sead::Vector3f y = cross(z, x);
    // rows: x, y, z; translation = -dot(row, eye)
    view->m[0] = { x.x, x.y, x.z, -dot(x, eye) };
    view->m[1] = { y.x, y.y, y.z, -dot(y, eye) };
    view->m[2] = { z.x, z.y, z.z, -dot(z, eye) };
}
```

The free camera's hook writes `eye`, `at` and `up` before this runs, so the game builds its view from the menu's
camera. The field of view was not found statically; the world view searches for it near the camera at run time.

### Data (`.rodata`)

```
1028bfc0  00 00 00 00 00 00 00 00  00 00 00 00 03 19 03 a8   ; header; slot 1 (+0xC)  0x031903A8
1028bfd0  00 00 00 00 04 20 cf 58  00 00 00 00 03 18 fd 50   ; slot 2 (+0x14) 0x0420CF58; slot 3 (+0x1C) 0x0318FD50
1028bfe0  00 00 00 00 03 0b f2 80                             ; slot 4 (+0x24) 0x030BF280 doUpdateMatrix
```

### Pointer chain

```
*0x1046CF88 = Camera -> +0x14 +0xC0 {+4 index, +8 cameras[2]} -> LookAtCamera: +0x34 eye, +0x40 at, +0x4C up
```

---

## 9. Physics world, bodies and collision

**What the menu does with it.**

- **World view, map collision.** Reads the loaded map collision straight out of the Havok world: the static compound
  meshes and the terrain and water heightfields. It colours them by part, by shape kind or by material.
- **World view, actor colliders.** Draws every live actor's rigid bodies, named by role and layer.
- **Player page.** Shows the ground under Link: material, sub-material, floor code and wall code.

**How it was found.**

- **Body names:** a live actor's bodies were first found by signature (round 5); their names came later (round 11).
- **Map collision:** world 0's fixed island holds one static compound body per loaded map layer, checked with
  `scripts/probes/world_bodies_probe.py`. Their triangle counts match the decoded files exactly (round 30).
- **Terrain and water:** these are heightfield classes, sampled with their own `collideSpheres` as guest calls
  (round 30).
- **Names:** layer and material names are the game's own comma-separated enum strings in `.rodata`.

### Key structs & offsets

```cpp
struct PhysicsSystem {                               // *0x1047C3D8 (FUN_037FF0C8 builds it)
    /* +0x014 */ u32  world_count;                  // Game
    /* +0x01C */ /* holders */;                     // holder +0 -> hkpWorld; world 0 rigid bodies, world 1 sensors (Game)
    /* +0x040 */ u8   paused;                       // FUN_037FFEC0 (§7)
    /* +0x0F0 */ /* moving-body system */;          // used by Actor::setHomeMatrix and the save point (Code)
};
// hkpWorld: +0x20 fixed island, +0x28 / +0x34 active / inactive islands {pointer, size}; island +0x4C entities (Game)

struct hkpRigidBody {                                // vtable 0x10409FA8
    /* +0x00C */ ksys::phys::RigidBody* user;       // its +0x64 -> SafeString name ("Body", "Tgt", "AttackCommon" ...),
                                                    // +0x50 flags: bit 0 sensor, 0x8 in the world
    /* +0x010 */ hkpShape* shape;
    /* +0x018 */ void* motion;                      // collidable.m_motion == this + 0xF0: the signature the menu uses
    /* +0x02C */ u32   filter_info;                 // collision layer word (below)
    /* +0x078 */ hkStringPtr name;                  // e.g. "E-7-0_EntityGround_0"; low bit set when owned
    /* +0x0F0 */ sead::Vector3f rotation[3];        // columns +0xF0 / +0x100 / +0x110
    /* +0x120 */ sead::Vector3f translation;
    /* +0x1B0 */ sead::Vector3f linear_velocity;    // m/s
    /* +0x1C0 */ sead::Vector3f angular_velocity;   // rad/s
};
```

**Shapes**, by `hkcdShapeType` (the byte at shape `+8`):

| Type | Shape | Fields |
|---|---|---|
| 0 | sphere | radius `+0x10` |
| 1 | cylinder | radius `+0x14`, A `+0x20`, B `+0x30` |
| 3 | box | half extents `+0x20` |
| 4 | capsule | radius `+0x10`, A `+0x20`, B `+0x30` |
| 5 | convex vertices | AABB half extents `+0x20`, centre `+0x30` |
| 8 | list | children `{shape, …}` ×16 at `+0x18`, count `+0x1C` |
| 10 | convex translate | child `+0x18`, translation `+0x20` |
| 11 | convex transform | child `+0x18`, translation `+0x20`, quaternion `+0x30`, scale `+0x40` |
| 12 | heightfield (game class) | terrain object `+0x80`; origin `+0x88` / `+0x90`; scale `+0x44` |
| 16 | static compound | instances `{pointer, count}` at `+0x20`, 0x40 each: translation, quaternion, scale, child `+0x30` |
| 17 | BV compressed mesh | `hkcdStaticMeshTree` at `+0x50`; user data palette `+0x2C` |

Havok packfiles are loaded in place. So shapes in memory have their file layout, with real addresses in the pointers;
the menu's `hkshape.py` reads both.

**Collision layers.** The filter word (`+0x2C`) follows KingSystem's EntityCollisionMask / SensorCollisionMask:

- **Entity:**
  - layer: bits 0–4
  - ground collision mode: bits 5–6
  - water mode: bit 7
  - group handler: bits 16–25
  - its own ground hit type: bits 26–29
  - ragdoll: bit 30
- **Entity with bit 31 set:** bits 8–23 are a mask, one bit per ground hit type the body stops; the layer is in bits
  25–29.
- **Sensor:** layer in bits 0–4, plus 32.

The base of the layer number comes from the layer type:

```cpp
// 0x0332EC50  first layer number of a layer type: entity 0, sensor 32
u32 layerBase(u32 type) { return type == 0 ? 0 : 0x20; }
```

**Materials.** A Havok material word (ksys `MaterialMask`):

| Bits | Field | Names (`.rodata`) |
|---|---|---|
| 0–5 | material | `0x102B29D0` |
| 6–9 | sub-material | `Physics/System/PhysicsSubMaterialTable.bphyssubmat` |
| 10–14 | floor code | `0x102B2B64` |
| 15–19 | wall code | `0x102B2BF4` |
| 23, 28 | flags | — |

Mesh triangles pick their word from the mesh's user data palette (`+0x2C`), through the tree's data runs (`+0x78`).
Other shapes keep it in their user data (`+0xC`).

### Decompiled code

**Terrain height** (ground heightfield, vtable `0x1032214C`; `collideSpheres` is its slot `+0x9C`). The world view
asks it for 2048 points per call.

```cpp
// 0x038187B8  HeightField::collideSpheres(this, {Sphere* spheres, s32 count}, Out* out)
//   sphere = {x, y, z, r} in heightfield space; out = {normal.xyz, distance} per sphere
void TerrainHeightField::collideSpheres(const SphereArray* in, f32 (*out)[4]) {
    for (s32 i = 0; i < in->count; ++i, ++out) {
        const f32* s = in->spheres[i];
        f32 x = s[0] + this->origin_x /* +0x88 */, z = s[2] + this->origin_z /* +0x90 */;
        f32 dx = x - this->hole_x /* +0xAC */, dz = z - this->hole_z /* +0xB0 */;
        if (0.0f < this->hole_r2 /* +0xB4 */ && dx * dx + dz * dz < this->hole_r2) {
            (*out)[0] = 0; (*out)[1] = 1; (*out)[2] = 0;         // inside the hole (Hyrule Castle, 300 m): flat, height 0
            (*out)[3] = (s[1] - 0) * this->scale /* +0x44 */ - s[3];
            continue;
        }
        f32 height; sead::Vector3f normal; f32 xz[2] = {x, z};
        if (FUN_03697610(&height, &normal, xz, this->terrain /* +0x80 */, -1, 0)) {
            (*out)[0..2] = normal;
            (*out)[3] = (s[1] - height) * this->scale - s[3];
        } else {                                            // no terrain loaded here: (0, 1, 0), height 0
            (*out)[0] = 0; (*out)[1] = 1; (*out)[2] = 0;
            (*out)[3] = (s[1] - 0) * this->scale - s[3];
        }
    }
}
```

The water heightfield (vtable `0x10322224`, five bodies) has the same `collideSpheres` at `0x03818B44`. It covers the
same terrain object, and has a height nearly everywhere: on dry land the water surface lies under the ground. So the
menu counts a point as wet where the water is above the terrain.

```cpp
// 0x038161F4  ground heightfield: the material word under a point (the menu's terrain material, one call per point)
u32 terrainMaterial(TerrainHeightField* self, const f32* point) {
    u32 texture = 0, sub = 0;  f32 xz[2] = {point[0], point[2]};
    // FUN_03698DD4: the material under the point (terrain texture -> material through the table at env +0x638)
    if (FUN_03698DD4(&texture, &sub, xz, self->terrain /* +0x80 */, 0))
        return MaterialMask(texture, sub).word;                         // 0x0333BBD8 builds the word
    if (texture != 0xFFFFFFFF)
        return MaterialMask(0, sub).word;
    return MaterialMask(0, 0).word;
}
// 0x0381855C  water heightfield: the same through FUN_0369EAB4 (water type -> Water, Water_Hot, Water_Poison,
//             Lava, Water_Ice, Bog: env +0x30D8)
```

### Data (`.rodata`)

```
10409fa8  00 00 00 00 10 40 9f 88  00 00 00 00 04 07 cf 10   ; hkpRigidBody vtable: type info 0x10409F88, slot 1

102b2640  "EntityObject,EntitySmallObject,EntityGroundObject,EntityPlayer,EntityNPC,EntityRagdoll,EntityWater,
           EntityAirWall,EntityGround,EntityGroundSmooth,EntityGroundRough,..."   ; entity layers 0-31, sensors 32-55
102b2ad4  "Player,Animal,NPC,Camera,AttackHitPlayer,AttackHitEnemy,Arrow,Bomb,Magnet,CameraBody,IK,Grudge,M..."
                                                                                  ; ground hit types
102b29d0  "Undefined,Soil,Stone,Sand,Metal,WireNet,Grass,Wood,Water,Snow,Ice,Lava,Bog,HeavySand,Cloth,Glass,
           Bone,Rope,CharControl,R..."                                            ; materials
102b2b64  "None,Return,FlowStraight,FlowLeft,FlowRight,Slip,NarrowPlace,TopBroadleafTree,TopConiferousTree,
           Fall,Attach,NoImpulseUpperMove,NoPreventFall"                          ; floor codes
102b2bf4  "None,NoClimb,Hang,LadderUp,Ladder,Slip,LadderSide,NoSlip..."           ; wall codes

1032214c  ... (+0x9C) 03 81 87 b8                             ; ground heightfield vtable: collideSpheres 0x038187B8
```

### Pointer chain

```
*0x1047C3D8 = physics system -> +0x1C holders[+0x14] -> hkpWorld -> +0x20 fixed island -> +0x4C entities
hkpRigidBody +0x10 shape, +0x2C filter, +0x78 name, +0x120 translation; +0x0C ksys RigidBody -> +0x64 name
heightfield shape +0x80 terrain; vtable +0x9C collideSpheres
```

---

## 10. Attention: lock-on and button prompts

**What the menu does with it.**

- **Attention Display.** Reads every nearby actor's attention clients and the checks the game runs before it offers
  a prompt (talk, open, pick up …) or a lock-on. It tests them the game's way and draws their areas. The game's own
  answer comes from the attention manager's lists.
- **Select Part Move.** Moves Link's attention point through the hook from §2.

**How it was found.**

- **Link's attention point:** his routine is the seven instructions shown in §2.
- **Clients:** from the actor's `+0x3D0` holder (round 34).
- **Check classes:** told apart by their vtables. The area, angle, line and screen tests were read in Ghidra.
- **Speed:** the reads were batched across all actors, and the shapes moved to C++ (round 36). That cut 15 of the
  24 ms the display took in Kakariko.

### Key structs & offsets

```cpp
struct Attention {                                   // *0x1046CE48, 0x810 bytes
    /* +0x434 + 0x2C*k */ struct { s32 count; s32 room; AttTarget** targets; } lists[k];  // k: 0 Action, 1 Lock ...
    /* +0x6AC */ /* the player object */;           // virtuals +0x9C riding, +0xDC swimming, +0xF4 carrying, +0x224 fire
    /* +0x6BC */ f32  /* riding height */;          // added to area heights while Link rides
    /* +0x80C */ u8   locked_on;
};
// actor +0x3D0 holder: +0x8 client count, +0xC clients (0x48 each)
// client: +0x0 owner, +0x4 -> +0x54 AttClient resource, +0x24 {count, matrices}: one 3x4 (0x30) per check,
//         filled every frame by calcMtx 0x035DFCF8; +0x2C the owner's scale
// AttClient resource: +0x240 AttType, +0x244 action code (0x1800000 None, then Talk, Listen ...),
//                     +0x33C check count, +0x340 checks
// check: vtable at +0x48; AttPos at +0x4C (node name +0x58, offset +0x6C, rotate +0x84, YRotOnly +0x9C);
//        area checks: FromPlayer +0xAC
```

### Decompiled code

```cpp
// 0x031724B4  Attention: the locked-on target
AttTarget* Attention::getLockedOnTarget() {
    if (this->locked_on /* +0x80C */ && this->lists[1].count /* +0x460 */ != 0)
        return this->lists[1].targets[0];                 // **(+0x468): the first of the Lock list
    return nullptr;
}

// 0x035DFDA8  run a client's checks in order: -1 all passed, -2 no matrices, else the first that failed
s32 runChecks(AttClientRes* res, Actor* owner, Actor* player, MtxArray* mtx, ...) {
    s32 n = res->check_count;                             // +0x33C
    if (n > 0 && (mtx->data == nullptr || mtx->count < n))
        return -2;
    for (s32 i = 0; i < n; ++i) {
        AttCheck* check = res->checks[i];                 // +0x340
        const sead::Matrix34f* m = (u32)i < mtx->count ? &mtx->data[i] : mtx->data;   // 0x30 apart
        if (!check->vtable /* +0x48 */->check(check, owner, player, m, ...))           // vtable +0x2C
            return i;
    }
    return -1;
}
```

Each check's class is known by its vtable. The menu's `prompttriggers.VTABLES` lists 19 of them:

- `0x102EE4B0` Line, `0x102EE4F8` Screen
- the areas: `0x102EE5A0` Sphere, `0x102EE600` Fan, `0x102EE660` CylinderFan, `0x102EE6C0` Box
- the state checks, through `0x102EEA80` UnderWater

The slot the runner calls, `+0x2C`, in two of them (`.rodata`):

```
102ee4b0  00 00 00 00 00 00 00 00 00 00 00 00 04 20 cf 58   ; Line
102ee4c0  00 00 00 00 04 20 cf 58 00 00 00 00 03 5d c4 b8
102ee4d0  00 00 00 00 03 5d c4 98 00 00 00 00 03 5d 65 d8   ;   +0x2C = 0x035D65D8 (ray to Link: 0x0339C0E0)
102ee5a0  00 00 00 00 00 00 00 00 00 00 00 00 04 20 cf 58   ; Sphere
102ee5b0  00 00 00 00 04 20 cf 58 00 00 00 00 03 5d c5 08
102ee5c0  00 00 00 00 03 5d 67 d0 00 00 00 00 03 5d 67 f0   ;   +0x2C = 0x035D67F0 (AttCheckArea::check)
102ee458  3f 7d 70 a4                                       ; 0.99: UnderWater's limit (owner +0x478)
```

**Area checks** take the tested point into the shape's frame, then call the shape's own test:

```cpp
// 0x035D67F0  AttCheckArea::check (Sphere, Fan, CylinderFan, Box share it)
bool AttCheckArea::check(Actor* owner, Actor* player, const sead::Matrix34f* client_mtx, const f32* scale,
                         const Override* o, bool is_target, ...) {
    if (o != nullptr && o->m_36 != 0)
        return true;
    sead::Matrix34f frame;  const sead::Vector3f* point;
    if (!this->from_player /* +0xAC */) {                // the shape sits on the owner,
        frame = *client_mtx;                             // at the client matrix calcMtx built
        point = FUN_030E3B74(player);                    // and Link's attention point is tested
    } else if (o == nullptr) {                           // the shape sits on Link (AttPos on his matrix),
        FUN_035E15C0(this + 0x4C, &frame, player);       // AttPos::calc
        point = FUN_037988BC(owner);                     // and the owner's attention point is tested
    } else {
        frame = o->mtx;  point = FUN_037988BC(owner);
    }
    sead::Vector3f local = transpose(frame.rotation) * (*point - frame.translation);
    ModelRef model;  FUN_031F9DC0(&model, owner);        // the owner's model: its box gives the sizes
    bool ok = this->vtable /* +0x48 */->test(this, &model, &local, scale, o, is_target);   // +0x4C: Sphere 0x035D721C,
    FUN_031F9D70(&model, 2);                             //   Fan 0x035D7F1C, CylinderFan 0x035D8D28, Box 0x035D99BC
    return ok;
}

// 0x035D721C  sphere test (scale = the client's copy of the owner's scale, client +0x2C)
bool AttCheckSphere::test(ModelRef* model, const sead::Vector3f* p, const f32* scale, const Override* o,
                          bool is_target) {
    f32 r = FUN_035D6F48(this, model) * *scale;          // radius: from the model box, or the edited one
    f32 fixed = (o && o->m_30 >= 0) ? o->m_30 : FUN_035D6FB8(this);         // Fixed* radius
    f32 margin = is_target ? FUN_035D6FC8(this) : 0;     // Margin* only once it is already the target
    f32 limit = (r + fixed + margin) * FUN_035D6B8C(this);
    limit *= limit;
    if (o != nullptr || Attention::sInstance == nullptr || !FUN_03173B80(Attention::sInstance))
        return dot(*p, *p) <= limit;
    // while Link rides: a capsule, the bottom lowered by Attention +0x6BC (FUN_03173B70)
    f32 bottom = 0, top = FUN_03173B70(Attention::sInstance);
    if (this->from_player /* +0xAC */) { bottom -= top; top = 0; }
    if (p->y < bottom) return distanceSq(*p, {0, bottom, 0}) <= limit;
    if (p->y > top)    return distanceSq(*p, {0, top, 0}) <= limit;
    return p->x * p->x + p->z * p->z <= limit;
}
```

**The state checks** (RideHorse, Swim, Carry, NoCarry, FireContact) ask the attention manager's player object
(`+0x6AC`) through its virtuals `+0x9C`, `+0xDC`, `+0xF4` and `+0x224`. The menu makes the same calls, as guest calls.

### Pointer chain

```
*0x1046CE48 = Attention -> +0x434 + 0x2C*kind {count, room, targets}; +0x80C locked on; +0x6AC player object
actor +0x3D0 -> +0xC clients[+0x8] (0x48) -> +0x4 +0x54 resource -> +0x340 checks[+0x33C]
check +0x48 vtable -> +0x2C check
Link +0x28C attention point = +0x1268 camera point (0x02D4EFE4; hook at its blr 0x02D4EFFC)
```

---

## 11. Menu pages and the systems they use

| Page / feature | Module | Systems (sections) |
|---|---|---|
| Inventory, item editor, Sheikah Slate | `pages.py`, `game.py`, `calls.py` | §3, §4 (`IsGet_` flags), §1 (spawn) |
| Compendium, spawner, despawn | `pages.py`, `calls.py`, `combos.py` | §1 |
| Player page, Player State panel | `pages.py`, `body.py`, `lockedstate.py`, `playerstate.py` | §2, §4, §9 (bodies) |
| Select Part Move, Attention Display | `selectmove.py`, `attention.py`, `prompttriggers.py` | §2, §10, §9 (line of sight) |
| Map page, warps, ground panel | `world.py`, `ground.py`, `hud.py` | §5, §4 (`PlayerSavePos`) |
| Scene page | `scenepage.py`, `state.py` | §5 |
| Flags (RAM), flag watcher | `flagspage.py`, `flagwatch.py`, `game.py` | §4 |
| Event flows page, Event panel | `eventpage.py`, `eventpanel.py` | §6 |
| Live pause screen, hide backdrop | `livepause.py` | §7 |
| World view: objects, triggers, collision, colliders | `worldview.py`, `actors.py`, `livecollision.py`, `physlayers.py`, `groundinfo.py` | §1, §8, §9 |
| Free camera, focus camera, Actor viewer | `worldview.py`, `actorview.py` | §8, §1 |
| Glitch views | `soul.py`, `speedcap.py`, `apparatus.py`, `moonjump.py`, `lockedstate.py`, `horseslide.py`, `surfimpulse.py`, `curse.py` | [GlitchDecomp.md](GlitchDecomp.md) |
| Link's bodies and shape in the world view | `linkphysics.py`, `charprism.py`, `player.py` | §2, §9 |
| Flag groups and quest filters (Flags page, Quick Set) | `quickset.py` | §4 |
| Item editor, spawner, on-screen keyboard, forms | `editor.py`, `form.py` | §3, §1 |
| Hard-coded trigger volumes (no actor behind them) | `hardcoded_triggers.py` | §9 (zeldamods wiki list) |
| Menu frame, input display, button combinations, settings | `theme.py` (on `scripts/ww/menu.py`), `inputs.py`, `combos.py`, `settings.py` | §0 |
| Game data build and pictures | `gamedata.py`, `decode.py`, `formats.py` (Yaz0, SARC, BYML), `textures.py` (GX2 deswizzle, FTEX, FFNT), `hkpack.py` / `hkshape.py` (Havok packfiles), `assets.py` (loading pictures and fonts) | §0 |

---

## 12. Open points

- **Found on the running game, not in code:**
  - the actor's name text at `+0x10`;
  - its map object hash at `+0x408`;
  - the physics system's world list.

  Each was checked with a probe.
- **Not identified:**
  - `PlayerInfo +0x6C`;
  - the object kept at `0x1046D3D4` during a flow's update;
  - what the respawn sequence's two points (`+0x438` / `+0x444`) are for. They are set only when
    `FUN_02E57D50(*0x10467E08)` answers, perhaps the camera.
- **Pause kinds:** only kinds 1, 2 and 4 are tied to a caller here. The others are known only by what
  `FUN_02E352DC` does with them.
- **Actor `+0x3B8`:** that it links the actor to a moving body is inferred from its use beside the physics system's
  `+0xF0`.
- **Camera:** the field of view was not found statically; the world view finds it at run time.
- **Flag hashes:** the vector flag kinds did not keep their hash where the decompilation says. The menu reads each
  kind's getters instead.
