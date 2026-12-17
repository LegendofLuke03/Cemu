# Horse Slide: the ledge guard's push-back plane outlives a ride

Breath of the Wild, Wii U, USA v208 (U-King.rpx). Addresses are guest addresses in that executable or in guest memory.
Guest memory is big-endian. A frame is one 30 fps game frame.

## Summary

At a ledge, with the guard active (holding ZL among other cases), the game arms a **push-back plane** in Link's
character controller. The plane passes through the ledge edge and faces back onto the ground. On every controller
step, if Link's capsule is past the plane, his velocity is set along the plane normal to the distance past it, in
m/s. At a real ledge that distance is a few centimetres: the small nudge back to safety.

Only the end of a controller step that runs clears the plane. While Link rides, the step returns early, so a plane
armed on the frame he gets on is kept for the whole ride. After he gets off, the first step finds him tens of metres
"past" the old ledge and launches him back toward it. That is the slide.

The same stored plane survives a warp if the game pauses for the map while the step is still switched off from the
ride. That happens at the end of the dismount animation, or during the mount animation. Link is then launched on
arrival, at about 104 m/s, the speed limit of his physics body
(104.375 m/s, docs/BotW/Systems/PlayerSoul.md).

## Reproduction

1. Stand at a ledge on a slope and hold ZL, so the ledge guard applies.
2. Jump or shield-jump onto the horse. The shield jump makes the timing easier.
3. Ride away, then get off.

Link slides fast toward the spot where he got on. More exactly, he slides toward the plane through that spot, along
its normal.

Warp variant: do steps 1 and 2, start to dismount, and open the map near the end of the dismount animation, then
warp. Link is launched on arrival.

## Memory layout

### Pointer chain

| Step | Offset | Contents |
|---|---|---|
| Player info | `0x10463F38` | → player info |
| Player | info `+0x30` | Link's player actor (vtable `0x101E5FFC`, GHS 8-byte entries) |
| Physics controller (ctrl) | player `+0x1328` | |
| Character controller (cc) | ctrl `+0x8` | |
| Plane block | cc `+0x1C` | |

### Player

| Offset | Type | Meaning |
|---|---|---|
| `+0x1F8` | 3x4 f32 | Link's matrix, stored by rows (position = elements 3, 7, 11) |
| `+0x1F74` | struct | ride link, returned by vtable slot `+0x414` |
| `+0x1F74 +0x18` | u16 | bit `0x1`: riding (`FUN_02D32E50` tests it) |
| `+0x91C` | SafeString | the item Link holds: None / Sword / Bow / Bomb / ShiekahStone (`FUN_02D60824` reads it) |
| `+0x394` | ptr | animation player: see "Reading Link's action" |

### Physics controller (ctrl)

| Offset | Type | Meaning |
|---|---|---|
| `+0x74` | ptr | ground check object |
| ground check `+0x170` | vec3 | ledge edge point |
| ground check `+0x17C` | vec3 | edge contact normal (the plane normal is this, reversed) |
| ground check `+0x1B8` | u32 | bit `0x2`: edge contact (set in `FUN_0334F790`); bit `0x800`: cliff rays hit (`FUN_0334BA7C`) |
| `+0xB0` | u32 | bit `0x1`: controller enabled; bit `0x400`: ledge guard applies this frame |

### Character controller (cc)

| Offset | Type | Meaning |
|---|---|---|
| `+0x18` | ptr | shape list {count, entries}; entry stride `0x24`, capsule radius at `+0xC` |
| `+0x1C` | ptr | plane block |
| `+0x20` → `+0x10` | u32 | floor code under Link in bits 10–14; 12 = NoPreventFall |
| `+0xE4` | u16 | step flags (see "The step's early return") |
| `+0xE8` | u32 | step flags |
| `+0xFC` | u8 | step count; 0 = no step this frame |
| `+0x1E0` | s32 | index of the active shape |

### Plane block (`[cc +0x1C]`)

| Offset | Type | Meaning |
|---|---|---|
| `+0x28` | u8 | armed |
| `+0x2C` | vec3 | point (the ledge edge) |
| `+0x38` | vec3 | normal, pointing back onto the ground |

## Code path

### Arm

Each frame the player update `FUN_02D61180` asks `FUN_02D60824` whether the ledge guard applies (the ZL guard among
other cases). It sets or clears bit `0x400` of ctrl `+0xB0` to match, then calls `FUN_0335A008`. That function arms
the plane through `FUN_0344F078` when all of these hold:

- ctrl `+0xB0` has bits `0x1` and `0x400`;
- the floor code under Link is not 12 (NoPreventFall);
- the ground check has bit `0x2` or `0x800` in `+0x1B8`, so Link is at an edge.

Point = edge point (`+0x170`); normal = the edge contact normal reversed (`-[+0x17C]`).

### Use

The controller step `FUN_0344CECC`:

- If the plane is armed and `radius − distance > 0`, Link's velocity becomes `normal × (radius − distance)` per
  second. Here `distance` is the signed distance from the plane to Link, and `radius` is the active capsule radius.
  In m/s, the speed equals the metres he is past the plane plus his radius.
- At the end it calls `FUN_0345282C` → `FUN_0345234C(point, normal)`. That adds the plane as a contact only when cc
  `[+0x8] +0xE4` bit `0x800` is set and Link is within a small distance of it, so a far-away plane does nothing there.

### Clear

The armed byte is cleared only at the end of `FUN_0344DF94`, which runs through `FUN_037A6EC4`. It returns early,
leaving the plane armed, when any of these hold:

- cc `+0xE4` bit 3 (`0x8`);
- `FUN_03449CB8` returns false;
- cc `+0xE8` bit 2;
- cc `+0xE4` bit 1;
- cc `+0xFC` == 0;
- cc `+0xE4` bit 0, without bit 5 and without cc `+0xE8` bit 7.

Nothing else clears the plane.

### The step's early return

Values of cc `+0xE4` / `+0xFC` seen in game:

| e4 | fc | When |
|---|---|---|
| `3C00`, `3C20` | 1 | on foot, step runs |
| `3C29` | 0 or 1 | riding: mount, ride, dismount (step skipped) |
| `3C18`, `3C38`, `3C08`, `3C10` | 0 | game paused (menus, quick select, map): Link's position frozen |
| `3C00` | 1 | during a load: the whole physics update paused |

## Why the ride keeps the plane

On the frame Link leaves the ground for the horse, the ground check still reports the edge and the guard still
applies, so the plane is armed. From then on cc `+0xE4` is `3C29` and the step returns before clearing it. The plane
stays armed, unchanged, through mounting, riding, and the dismount animation.

When Link is back on foot, the first step that runs finds him far past the plane. It sets his velocity along the
normal and clears the plane, so it is a single kick. Ground friction then slows him down.

## What the slide does

- **Direction:** along the plane normal, the one that pointed back onto the ground at the original ledge. Link heads
  for the plane through the mount point, not for the point itself, and friction usually stops him short of it.
- **Speed:** the distance past the plane in metres, in m/s, up to a cap near **104.4 m/s** (3.48 m per frame).
- **Safe side:** if Link gets off on the safe side of the plane (distance > radius), nothing happens and the plane is
  used up.

Probe run (`horse_slide_probe.py`):

- **Mount (frame 262):** guard on, plane armed. It stayed armed through the whole ride.
- **Dismount (frame 464):** Link was 57.3 m past the plane. The first step used and cleared it.
- **Launch:** 58.9 m/s along normal (0.51, 0, 0.86). Ground friction stopped him after about 34 m.
- **Control:** a mount without the guard left nothing armed, and nothing happened.

## The warp variant

The plane is kept only while no controller step runs. A warp works only if the plane is still armed when the load
starts. Three cases were tested in game and logged:

| Case | In game | What the log shows |
|---|---|---|
| Stand at a guarded ledge, open the map, warp | no slide | As the pause begins (e4 → `3C18`, fc 0), one more step runs and uses the plane at the ledge: a normal nudge. The load carries nothing. |
| Ledge mount, ride, warp from horseback | no slide | The map pause keeps the plane (`3C29`). Starting the warp switches the step back on while Link is still on the horse (`3C29` → `3C20`, animations HorseWait + Warp). The next step uses the plane before the load. |
| Ledge mount, warp near the end of the dismount | slide | e4 stays `3C29` through DismountHorse and flickers `3C20` / `3C29` for a frame or two as Link lands. If the pause starts in a `3C29` frame, the plane survives the pause, the warp (2298 m) and the load. The first step after arriving uses it: Link left at 104 m/s along the old normal and slid about 190 m. If the pause starts one frame later, the plane is already used. |

A fourth logged case also slid: a warp during the mount animation (RideonWaitHorse), with the plane armed by a ledge
mount. Link arrived mounted and was launched after getting off at the destination.

The player and controller objects were the same before and after every warp, so loads do not reset the plane. What
matters is only whether a step runs between arming and arriving.

### How warps and save loads run (Demo005_0, Demo025_2)

Both go through the same scene change. They differ only in the event started before it and the event started
after it.

**Fast travel.** The map's warp `FUN_0307D6AC` calls `FUN_02DE0328`. That starts the event **Demo005_0** ("Warp
demo") with the destination as `Arg_WarpDestMapName` / `Arg_WarpDestPosName`. The flow:

- squat enabled, music faded;
- if riding: `Demo_ImmediateStopOwnedHorse`, then `Demo_StopInAir`;
- otherwise, by player state: `Demo_StopInAir`, `Demo_PlayerWait`, or `Demo_Unequip`;
- camera move, the warp effect and the `Warp` animation, about 80 to 110 frames;
- if still riding: `Demo_PlayerHorseGetOffInDemo`;
- `Demo_ChangeScene` (StartType 2, `EvflName` / `EntryPointName` **Demo005_1**, the "Warp out" arrival demo).

**Loading a save from the menu.** The load screen's update `FUN_02F1715C` (mode `+0xEC` == 1) waits for a slot
(`FUN_03039FEC`, `FUN_03039EDC` != -1). It then starts **Demo025_2** at Link's matrix through `FUN_02DDF834`, once
(flag `+0x264`), and requests the load with `FUN_02C2B850(slot, 1)`, which goes on to `FUN_02C3DC0C`. Demo025_2
("Title Scene Start Demo") is a single `Demo_DummyAction`. Its only effect is to put the game in an event, so Link
stops taking input while the load starts.

**The scene change.** `FUN_02C2A30C` steps `0x10463E5C` from 0 to 0xC: unload, load the stage pack, quests, fade.
Its last state runs the staged reload `FUN_02C25074` (state `0x10463DE0`):

| State | Action |
|---|---|
| 0 | fade |
| 1 | pause every actor process (`FUN_0378F1C0(BaseProcMgr, 0x7F)`) and set player `[+0x388] +0x54` = 1 (`FUN_02D387A0`) |
| 5 | start the arrival event at Link's matrix (`FUN_02C24F84`): the event `Demo_ChangeScene` left in `0x10512ABC` (Demo005_1 for a warp); otherwise Demo025_2 when the start type is 3, or the default `FUN_02DDF9AC` (Demo008_2 in a shrine, else Demo025_0, "General scene start demo") |
| 6 | when that event ends, set player `[+0x388] +0x54` back to 0 and resume |

The scene start `FUN_02C30268` chooses the same way. Start type 3 queues Demo025_2. Otherwise, on MainField, it
queues Demo025_0 (or a DLC demo), and Demo008_2 in a shrine.

**What this means for the plane:**

- None of these events clears it. While one runs, cc `+0xE4` has bit `0x8` (`3C08`), so the step returns early: the
  warp case on foot logged `3C08` all through `Warp`.
- The process pause in state 1 stops the step too (`3C00`, nothing moves).
- So the only chance to lose the plane is the step that runs as the map or menu opens. That is why only a pause that
  starts in a `3C29` frame (end of the dismount, or during the mount) carries the plane to the destination.
- A save load starts the same way: open the menu, then pick Load. So it should behave like the warp. A dismount-end
  pause followed by loading a save should launch Link at the save's position, toward the old plane. This has not
  been tried.

## Which states keep the plane

`ledge_hold_probe.py` (it writes guest memory) armed a harmless plane of its own each frame, 1000 m below Link and
facing up. It then recorded, by the animations Link was playing, whether the next frame's step cleared it.

- **Kept:**
  - riding: RideonWaitHorse, JumpWaitHorseRide, JumpHorseRide, HorseWait, HorseRun_Gear2/3, DismountHorse;
  - the Master Cycle Zero: MotorcycleMove / Wait / Slide / Turn;
  - loads: Warp, the shrine entrance demo, a save load;
  - paused frames: any action, with Link frozen in place.
- **Not kept:** climbing, ParashawlGlide, shield surfing (SurfingSlide / SurfingAir), wakeboarding, Talk and demos
  (apart from their first frozen frames), squatting, sword and bow actions, rolls, falls.
- **Not tried:** swimming.

"Kept" here only means the step did not run. The real plane must also be armed on a frame whose step is skipped, and
still be armed when Link has moved. Of the kept states, only the ride and the Master Cycle let him move a long way
with the plane armed. Pauses don't move him. Before a load, the map pause uses the plane up, unless that pause starts
while the step is switched off (the warp variant).

## When the guard is on

`FUN_02D60824` decides it each frame:

- **With ZL.** ZL (input action 13) is held, and none of these is set: player `+0x8E0` bit `0x80000`, RuneMgr
  `+0x4C` bit `0x20`, player `+0x840` bit `0x2000`, player `+0x83C` bit `0x2`.
- **Without ZL**, when any of these holds:
  - player `+0x8E0` bit `0x80000`, or RuneMgr `+0x4C` bit `0x20` (vtable `+0x654`);
  - player `+0x840` bit `0x100` with `+0x901` == 0;
  - player `+0x19B0` is 3 or 4 (vtable `+0x704`);
  - a bow animation is playing: BowCharge, BowReload or BowShoot, or their Squat / Wall forms (`FUN_02D8A680`);
  - rune 4's check (`FUN_02D33B84`, RuneMgr) together with `FUN_02D35A20`;
  - the held item state (`+0x91C`) is `Item_Magnetglove`, so Magnesis is out.

The item state table is at `0x10523770` (`FUN_02D41DBC`): None, Sword, Shield, Bow, Bomb, Item_Magnetglove,
ShiekahStone, Unequip.

The guard only arms the plane while the ground check reports an edge (`+0x1B8` bit `0x2` or `0x800`). That needs
Link standing on the ground.

## Why one more step runs when the game pauses

The controller step comes in two halves, on two frames:

1. **In Link's calc on frame N:** `FUN_0344CECC` clears cc `+0xE4` bit `0x8`. If none of the skip conditions below
   holds, it uses the plane (sets the velocity) and sets cc `+0xFC` = 1, a pending step.
2. **At the top of frame N+1:** the actor update `FUN_037A6EC4` calls `FUN_0344DF94` first, *before* its check for
   paused actors (`+0x42D`). When `+0xFC` != 0 and bit `0x8` is clear, it integrates Link's body, then clears `+0xFC`
   and the plane.

`FUN_0344CECC` skips, and sets bit `0x8`, when:

- the physics world is paused (`[0x1047C3D8] +0x40`);
- Link's body (`[cc +4]`) is out of the world (`+0x50` bit `0x8` clear);
- cc `+0xE8` bit `0x4`;
- cc `+0xE4` bit `0x2`;
- cc `+0xE4` bit `0x1` (refreshed from the body by `FUN_0344DF94`) without bit `0x20` or `+0xE8` bit `0x80`;
- body `+0x50` bit `0x20000`.

Opening a menu or the map stops Link's calc from frame N+1. But frame N's step is still pending, and the top of
`FUN_037A6EC4` runs it on the first paused frame. That clears the plane armed on frame N. That is the "one step" (log
frame 147: armed 1 → 0 as e4 went `3C00` → `3C18`, bit `0x10` being the step's own end mark).

At the end of the dismount, frame N's `FUN_0344CECC` was itself skipped (e4 `3C29`, bit `0x8`). So nothing is
pending, the paused frames skip as well, and the plane survives to the load.

## Why a jump loses the protection but a horse mount keeps it

The plane lives only while every `FUN_0344CECC` from the arming frame on is skipped.

- **Normal jump (ZL target jump):** the plane armed on the last ground frame is used by the next normal step, which
  pushes nothing because Link is on the safe side, and cleared. In the air the ground check reports no edge, so
  nothing re-arms it. That is the "lost protection".
- **Jumping onto the horse** (JumpWaitHorseRide / JumpHorseRide, or a shield jump onto it): the mount starts on a
  ground frame at the edge. The guard arms the plane in that frame's calc, and the riding state takes Link's body out
  of the world. From then on `FUN_0344CECC` skips (e4 `3C29`, e8 bit `0x1` on JumpHorseRide), so the plane is never
  used. It isn't that the jump is "protected". The mount switches the step off on the same frame the guard last armed
  the plane.

## Other paths for the glitch

A path needs four things:

1. A frame where Link stands at an edge with the guard on (see "When the guard is on": ZL, the bow, Magnesis).
2. On that same frame, something that skips the step: the body leaves the world (riding), body flag `0x20000`, cc
   `+0xE4` bit `0x2`, cc `+0xE8` bit `0x4`, or the physics world paused.
3. Link moving a long way while the step stays skipped.
4. A first normal step afterwards, on the far side of the plane.

Candidates, from the code, not yet tried in game:

| Path | Why it could work |
|---|---|
| Mount any rideable animal from a guarded ledge: wild horse, giant horse, Lord of the Mountain, bear, deer, Stalhorse | the same riding state as the horse |
| Mount the Master Cycle Zero from a guarded ledge | the earlier probe saw it keep the plane (e4 `3C29`) |
| Guard from the bow or Magnesis instead of ZL, then mount | the guard does not need ZL. Aiming a bow or holding Magnesis at an edge arms the plane. |
| Pause at the end of the dismount, then load a save | the same as the dismount warp; the load does not clear the plane |
| Warp during the mount animation | seen in the log: launched after the dismount at the destination |

The other skip flags (cc `+0xE8` bit `0x4` through `FUN_0344E880`, cc `+0xE4` bit `0x2` through `FUN_0344BFA8`)
are set from AI and physics code outside the player's (`0x020FF07C`, `0x02265D74`, `0x029BBE10`, `0x034C07E4`, …).
No player action that sets them has been found yet.

`scripts/probes/ledge_guard_probe.py` (read-only) logs, per changed frame, every guard cause, ZL, the edge flags, the floor
code, the armed byte, the step words, the body flags and the physics pause. Running it through the paths above shows
which ones arm and keep the plane.

## Reading Link's action

The shield surf start `FUN_02CCC830` checks the current animation through `FUN_0370E458`. The same chain gives every
animation Link is playing:

| Step | Offset | Contents |
|---|---|---|
| Animation player A | player `+0x394` | |
| Slot count / slots | A `+0x94` / `[A +0x98]` | slots of `0x34` bytes (0 body, 1 upper body, 2 equip, 3 face, 4 skin) |
| Layer count / layers | slot `+0x18` / `[slot +0x1C]` | layers of `0x68` bytes |
| Playing | layer `+0xC` | non-zero while it plays |
| Name | `[[layer] +0x4]` | C string, e.g. "DismountHorse" |

## Tools

All are in `scripts/`; the probes write to `<scripting data folder>/botw/`.

| Tool | What it does |
|---|---|
| `horse_slide_probe.py` | Read-only. Logs every change of the plane, riding, step flags and player / controller objects, and every animation change while armed. Also logs every frame for 4 s after a dismount or a teleport (> 20 m in one frame): position, speed, metres past the plane. |
| `ledge_guard_probe.py` | Read-only. Per changed frame: ZL, each guard cause, guard, edge flags, floor code, armed, step words, body flags, physics pause, riding, animations. |
| `ledge_hold_probe.py` | Writes memory (harmlessly). Counts, by animation, whether a plane survives the next frame. |
| Player page: "Horse slide plane" | World view: the armed point, the plane patch around the spot Link is pushed toward, and the push speed. |
| Player page: "Ledge protection" | World view: whenever Link counts as at a ledge, the edge, the plane the guard would arm, and green (protected) or orange (not protected, with the reason). |

## Fix options

- Clear the plane block's armed byte (`[cc +0x1C] +0x28`) when Link mounts, or whenever the step returns early.
- Ignore a plane whose point is more than a few metres from Link.
- Arm the plane only on frames whose step will run.

## Open points

- The source of the ~104.4 m/s cap has not been found in the code.
- The meanings of the individual cc `+0xE4` / `+0xE8` bits are inferred from when they change, not from the code.
- Which game actions set player `+0x8E0` bit `0x80000`, `+0x840` bit `0x100`, `+0x19B0` 3 / 4 and RuneMgr `+0x4C`
  bit `0x20` (all guard causes) has not been mapped.
- Swimming has not been tested.
- The Master Cycle Zero keeps the plane like the horse, but a slide from it has not been tried in game.
