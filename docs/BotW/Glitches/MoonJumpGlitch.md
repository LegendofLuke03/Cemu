# Horse Moon Jump: Link on two horses at once

Breath of the Wild, Wii U, USA v208 (U-King.rpx). Addresses are guest addresses in that executable or in guest memory.
Guest memory is big-endian. A frame is one 30 fps game frame.

**What this rests on:** the game's code read in Ghidra, the mini game's event script, and eight recorded runs with the
probe: the whole glitch with the Final Trial (2026-12-09), a medallion warp out of a shrine (2026-12-10), one where
the wild horse died before any warp (2026-12-10), and five for part 11 (2026-12-10: horse race twice, Hestu,
Kakariko guards twice). The "What the ... run showed" sections have the measurements. Frame
numbers elsewhere are from the first run unless it says "run 2" or "run 3". Where a later part says
**likely**, that section has the last word.

| Mark | Meaning |
|---|---|
| **Code** | read from the code or the event script |
| **Likely** | fits the code and what you see, but a step in between is a guess |
| **Unknown** | not found |

`scripts/probes/moon_jump_probe.py` logs every value named here.

## What the recorded run showed

Frames are the probe's own count.

| Part | Frame | Measured | Result |
|---|---|---|---|
| 2 | 1722 | Landed on `GameRomHorse08` (gentle). The flag went off 2 frames later, and he was taken off it properly at 1938 | **Confirmed:** a gentle horse does not work |
| 2 | 4239 | Landed on `GameRomHorse09` (wild). The flag stayed on for all 1091 frames of bucking | **Confirmed** |
| 4 | 5330 | `Demo_RideHorse` moved the ride link to Epona. Both horses were marked as ridden by Link until they unloaded (9974) | **Confirmed** |
| 5 | 5330 | Same frame: bind byte `01` -> `00`, bind still in use and still on the wild horse. It never moved to Epona, though she was awake | **Confirmed**, cause in part 5 |
| 5 | 5790 | He left Epona. Riding bit off, bind left as it was | **Confirmed:** this is the split |
| 6 | 5791 on | Main body, TgtChemical and SensorForArea moved together, up to 300 m from the model | **Confirmed**, with one correction below |
| 7 | 7645 on | 24 mid-air jumps. Riding bit **off** every time, "standing on something" **on** every time, nothing under him | **Settled:** the standing bit, not the riding bit |
| 8 | 5330 to 10195 | Respawn point did not move. The warp set it once, to the arrival place | **Confirmed** |
| 9 | 15060 | Medallion chosen in the Final Trial: that place was copied | **Confirmed** |
| 9 | 15301, 15315 | Pending set on arrival, then the saved map went back to `FinalTrial` | **Confirmed** |
| 9 | 16350, 17865 | New game: saved map `MainField D-6`, then overwritten with `FinalTrial` again | **Confirmed** |
| 10 | 19658 to 19681 | Mounted Epona: bind moved to her, byte `01`, pending cleared | **Confirmed** |
| 10 | 19805 | Got off: bind no longer in use, normal again | **Confirmed** |

**Corrections and answers from the run:**

- **His position goes with the model.** The actor's own position stays on the wild horse too. What you steer is his main
  *body*, and TgtChemical and SensorForArea follow that body.
- **Why the save point is blocked:** he is neither riding nor "on the ground". The ground check that would say so does not
  run (part 7).
- **The standing bit comes from walking, not from the ground.** It goes on at the exact frame `PlayerMove` starts, every
  time (7359, 10413, 11048, 13492, 15473, 18249, 19327), whatever is under him. Part 7 has the code.
- **It survives warps, loads and a new game** because the bind does. After the wild horse unloaded, the bind held
  *nothing* but was still in use (actor `+0x328` set, byte `00`), through every map load, the title screen and the new
  game.
- **The wild horse climbs, and lifts him.** Horse and model rose from 128 m to 358 m between frames 6400 and 9705, about
  2 m a second. It kept rising while his body was 100 m below, so the horse leads. His body is pulled to the height of
  his own position, which is on the horse. Only shield surfing and ragdoll let it drop. Why the horse rises is **unknown**.
- **The save point "open" in the Final Trial** (frames 13498 to 14391) was the forced point of part 8, not the normal path.
  Both `+0x844` bits were set with the riding bit off, and only the forced path does that. It does not clear the pending
  byte of part 9.

## What the second run showed

The same glitch, then a warp to a shrine (`CDungeon` / `Dungeon038`), the Travel Medallion from inside it, and four loads.

| Part | Frame | Measured | Result |
|---|---|---|---|
| 5 | 2755 | `Demo_RideHorse` moved the ride link to Epona. `updated after` stayed on the wild horse until it unloaded (4673) | **Confirmed:** the tie was the one link in the chain known only from code |
| 7 | 12303, 12312 | Mid-air jumps after four more loads, with no horse loaded in the bind | **Confirmed** |
| 9 | 6012 | Medallion chosen: copied `CDungeon Dungeon038` (-51.00, 47.50, 40.00). That is the entrance, not where he stood (10 m lower) | **Confirmed:** the copy is the last *saved* place |
| 9 | 6292 to 6300 | Arrived at the medallion in E-8. Pending set, then the saved place went from E-8 back to the shrine | **Confirmed:** it is not special to the Final Trial |
| 9 | 7292, 7305 | Loaded a Final Trial save: overwritten with the shrine | **Confirmed:** it replaces a Final Trial save too |
| 9 | 9388, 9390 | New game: `MainField D-6` overwritten with the shrine | **Confirmed** |
| 9 | 9942 to 10206 | Loaded a save made in that new game: it put him in the shrine | **Confirmed:** the wrong place is in the save file |
| 9 | 10655 to 10740 | Loaded a save made after the medallion warp: shrine | **Confirmed** |
| 9 | 11250, 11443 | Loaded a save from before the warp: it loaded in E-8 as it should, then was overwritten with the shrine | **Confirmed** |
| 8, 9 | 7292, 9388, 10278 | Respawn point became (0, 0, 0) | **New**, see part 9 |
| 10 | 12400, 12401 | Mounted Epona: new tie to her, bind byte `01`, pending cleared. The saved map was E-8 again at 12405 | **Confirmed** |
| 10 | 12633 to 12640 | Got off: bind no longer in use, save point open on foot | **Confirmed** |

## What the third run showed

The same glitch without a warp: the wild horse died, Epona could not be mounted, and another wild horse ended it.

| Part | Frame | Measured | Result |
|---|---|---|---|
| 4 | 1889 | He jumped off Epona. The riding bit went off, but she **stayed "ridden by Link"** until the log ends (6476) | **New:** this is why she cannot be mounted, see part 4 |
| 5 | 3969 | The wild horse lost its rider mark in a fall from 257 m. Link stayed tied and bound to it | **Confirmed:** its death does not free him |
| 5 | 4788, 4794 | Its body unloaded: tie gone, the bind holds nothing but is still in use | **Confirmed** |
| 7 | 4900, 4906 | Mid-air jumps after that | **Confirmed:** the moon jump does not need the wild horse |
| 10 | 5103, 5104 | Mounted a second wild horse: new tie, bind moved to it, byte `01`, save point open | **Confirmed:** any horse does it, once the first one is gone |
| 10 | 5888 to 6031 | Got off: bind no longer in use, save point open on foot | **Confirmed** |
| 4 | to 6476 | Link is normal again and stands 3 m from Epona. She is still "ridden by Link" | **Confirmed:** her mark is a separate leftover, and curing Link does not clear it |

## Summary

The mini game ends by putting Link on his registered horse. Before that it takes him off the horse he is on, but only
if the game thinks he is **not** on his registered horse.

While he tames a wild horse, the game still has the registered horse down as the one he rode last. It skips getting
off, and puts him on the registered horse while he is still on the wild one. He now belongs to two horses.

Everything after that is a leftover of the wild horse that nothing cleans up:

| What you see | Why | |
|---|---|---|
| The mini game only breaks if it ends while the horse bucks | The "last ridden" flag changes when the taming succeeds, not when he lands on the horse | Code |
| Link's model stays on the wild horse | The game still updates him together with the wild horse, so it is not allowed to read the new one and never moves him to her saddle | Confirmed |
| TgtChemical and SensorForArea come loose | They follow no bone, so they go with his main body and not with the model | Confirmed |
| He can jump in mid-air | The stuck saddle turns his ground check off. Walking marks him as "standing", and nothing takes that back, so he never falls | Confirmed |
| His respawn and save point freeze | The game only moves them while he counts as properly grounded or on an awake horse | Confirmed |
| MJWW (MoonJump Wrong Warp): every save goes back to the place saved before the warp | After a Travel Medallion warp the game rewrites the *old* save place every frame until he is grounded once | Confirmed |
| He cannot mount the registered horse again until it reloads | Getting off may not touch her either, so she still believes Link rides her and offers no prompt | Confirmed |
| Mounting something fixes it | It binds and ties him again, so the next get-off cleans up everything | Confirmed |

## Reproduction

1. Start the mini game at the Mounted Archery Camp on your registered horse.
2. Turn around, ride to the cliff, and jump off onto a wild horse.
3. Let the timer run out while the horse still bucks.

## 1. The mini game's timer

**Code** (`MiniGame_HorsebackArchery`, entry `Game_Npc_FaronWoods009_EachFrame`). Every frame, the game goes on while
there is time left (60 s) and one of these holds:

- Link is riding, **and** the flag `Horse_Is_LastRidden_Owned` is on.
- Link is jumping or in the air.

Getting off and walking ends it at once. Jumping off the cliff does not, because he is in the air. On the wild horse he
is riding again and the flag is still on (part 2). So the mini game sees nothing wrong, and only the timer can end it.

## 2. Why the game thinks he is on his own horse

**Code.** `HorseMgr` keeps two links: the registered horse (`+0x10`) and the horse ridden last (`+0x1C`). Every frame
`FUN_03310B90` sets `Horse_Is_LastRidden_Owned` to whether the two are the same.

"Ridden last" is set by the horse's own AI, `HorseRiddenAI`:

```
enter (FUN_032D9714):
    if Link is the rider and the horse needs taming:  start bucking
    if the horse's nature is not wild:                 last ridden = this horse      # at once
calc (FUN_032D9AB4):
    if the taming has just succeeded:                  last ridden = this horse      # only now
```

So during the taming of a wild horse, the registered horse is still the last one ridden, and the flag stays on.

**A prediction you can test:** the nature comes from the horse's parameters (`Horse.Nature`). On a horse with nature 0
the flag goes off as soon as Link lands on it. The mini game then ends early with a normal get-off, and the glitch
should **fail**.

| Nature | Actors |
|---|---|
| 2, should work | `GameRomHorse`, `00L`, `03`, `05`, `06`, `07`, `09`, `10`, `12` to `15`, `17` to `20`, `Nushi`, `Zelda` |
| 0, should fail | `00S`, `01`, `02`, `04`, `08`, `11`, `16`, `21`, `22`, `23`, `Bone`, `Bone_AllDay`, `Epona` |

The probe writes the actor name and "wild" or "gentle" for each horse.

## 3. The skipped get-off

**Code** (entry `Finish_..._StepStart`). When the time is up:

```
stop Link, whistle, wait 20 frames, dialog, wait 80 frames, fade out
if Horse_Is_LastRidden_Owned is off:
    GameROMPlayer.Demo_PlayerHorseGetOff          # skipped: the flag is on
stop the registered horse, clear fire / ice / shock
move the registered horse to the start            (-247.73, 129.03, 3458.40)
move Link to the same place                       (-247.69, 131.13, 3458.45)
GameROMPlayer.Demo_RideHorse(registered horse)    # always
fade in, show the result
```

The script assumes that "flag on" means Link is on his registered horse. Riding it again would then change nothing.

This is also why the game has to end *while he is bucked*. Once the horse is tame the flag is off and he gets off
properly.

## 4. Two horses

**Code.** `Demo_RideHorse` (`FUN_032D5DA0` → `FUN_033053BC` → `FUN_03305188`) ties Link to the new horse. It never asks
whether he is already on one.

| What ties him | Wild horse | Registered horse |
|---|---|---|
| His ride link (player `+0x1F74`): one horse only | overwritten | here now |
| The horse's rider mark (`+0x100` of its ride data) | **still "Link"** | "Link" |
| The horse's own link to its rider | **still Link** | Link |
| The saddle his model is bound to | see part 5 | see part 5 |

Getting off (`FUN_0330556C`) only deals with the horse that the ride link names *at that moment*. From here on that is the
registered one, so nothing releases the wild horse. It goes on bucking and steering with Link as its rider.

### Why he cannot mount the registered horse again

**Code, and it matches run 3.** Getting off does not release the registered horse either:

1. Before it clears her rider mark and her link to Link, the get-off asks whether Link may touch her
   (`FUN_0378DE50` → `FUN_0378F2D4`). That is the same question as in part 5, and the answer is no again, because he is
   still tied to the wild horse. Both steps are skipped without an error. Link's own side is cleared all the same.
2. So Link is on foot, but Epona still has "Link" as her rider.
3. Her AI for being ridden (`HorseRiddenAI`) turns off her A prompts `Ride`, `Ride2` and `JumpRide` when it starts
   (`FUN_0331E314`) and turns them on again when it ends (`FUN_0331E264`). It ends when she has no rider
   (`FUN_032D9AB4`), which never happens.
4. Even without the prompt check she would refuse: a horse that has a rider does not accept a new one (`FUN_0331DFAC`).

She is stuck like this until she **reloads**. A warp does it: in run 2 she unloaded at 4673, came back with no rider, and
could be mounted at 12400. Mounting another horse cures Link, but not her.

## 5. The model stays on the wild horse

**Code, and it matches the run.** On a horse, Link's model is not drawn at his position. It is bound to a
bone of the saddle by its own struct, with its own link to the horse (ride link `+0x158`). While actor `+0x328` points
at that struct, his model follows the saddle (`FUN_037A6980`), and so do all his bodies that follow a bone.

Three steps touch the bind:

| Step | What it does |
|---|---|
| Mounting (`FUN_02D470A8`) | marks the bind as *not bound* (bit 0 of ride link `+0x1F8`), but **leaves `+0x328` and the old saddle in place** |
| Each frame while riding (`FUN_02D4775C`) | *not bound* → binds to the new horse. Does nothing if the game may not read that horse right now |
| Getting off (`FUN_02D474F0`) | clears `+0x328`, but **only if the mark says bound** |

Normally the second step follows one frame later. Here it never happens, because of how the game orders its work.

**One partner at a time.** The game updates many actors at once on several cores. An actor may only read another one
while it is being updated if the two are tied together, so that one waits for the other. Mounting a horse asks for that
tie: "update Link after this horse" (`FUN_0378B094`). Each actor has room for **one** such partner.

1. He lands on the wild horse. The tie to the wild horse is made.
2. `Demo_RideHorse` asks for a tie to Epona. The game drops the request without an error, because Link already has a
   partner and so it does nothing (`0x0378B8E0`: partner not 0 → return).
3. Every frame, the second step asks "may Link read Epona now?" (`FUN_0378F2D4`). She is not his partner and is updated
   at the same time as him, so the answer is no, and the step quits before it binds.
4. Getting off releases the tie only if the partner is the horse he gets off (`FUN_0330556C`). It is the wild horse, not
   Epona, so that stays too. The mark says "not bound", so the saddle is not cleaned up either.

Run 2 logged the tie as `updated after`: it stayed on the wild horse from frame 2755, when the ride link went to Epona,
until the wild horse unloaded at 4673.

The tie goes away when the wild horse unloads. The bind in `+0x328` does not: it then points to a struct that holds no
horse, and stays in use.

## 6. TgtChemical and SensorForArea on their own

**Code, and it matches the run.** `Player_Link.physics.yml` gives each body the bone it follows:

| Body | Bone | So it goes with |
|---|---|---|
| `Body` (the hurtbox), `AtkPlayerBody` | `Spine_1` | the model, on the wild horse |
| `TgtChemical`, `SensorForArea` | none | Link's main body |
| `Head`, `InDoorSensor` | none in the file | Link's main body, as far as the file says (not measured) |

That splits him in two. His model, hurtbox and actor position are on the wild horse. TgtChemical (fire, ice, shock) and
SensorForArea (area triggers) are wherever his main body is, and that is the part you steer. The Soul view on the
Player page shows this split live.

**Shield surfing** moves him because the surf has its own body, `SurfingCharacter`, which needs neither the horse nor
his walking controller. LockedState.md records the same effect.

## 7. The moon jump

**Code, and it matches the run.**

**He never starts to fall.** At `0x02D19894` the game decides whether to switch him from standing or walking to
falling. It does not while any of these holds:

| Player word | Reason |
|---|---|
| ride link `+0x18` bit `0x1` | **riding** |
| `+0x8EC` bit `0x1` | standing on something |
| `+0x8DC` bit `0x80000` | ragdoll |
| `+0x8DC` bits `0x2`, `0x40`, `0x80`, `0x400`, `0x4000000` | jumping, and other states of his |
| `+0x8E0` bits `0x10000`, `0x200000`, `0x800000` | other states of his |
| `+0x1E7C` bits `0x8`, `0x10` | frozen, shocked |
| `+0x894` bit `0x10000`, `+0x844` bit `0x100000` | not identified |

**The jump does not look for ground.** `FUN_02D1068C` starts a normal jump from standing or walking. It checks the
button, the braking animation and two state bits, but not the ground. It relies on him not being in those states while
in the air.

So if one of the reasons above stays on for good, he is "standing" in mid-air and every press of the jump button works.

**The one that stays on is "standing on something"**, and the stuck saddle is the cause:

1. Link's update (`FUN_02AF5CD8`) runs the ground check (`FUN_02D4A4D0`) **only when `+0x328` is 0**, at `0x02AF5F28` and
   the branches like it. That makes sense for a Link who sits on a saddle. With the bind stuck, the check never runs.
2. The ground check is what clears the standing bit each frame, sets it again if there is ground, and marks him as "on
   the ground" for the save point.
3. Walking (`PlayerMove`, `FUN_02CB3180`) sets the standing bit itself when it starts, at `0x02CB3284`. The game trusts
   the ground check to correct that on the next frame. Nobody does now.

So the recipe is: get the saddle stuck, then **take one step**. The riding bit was off at all 24 mid-air jumps.

What turns the standing bit off again: the launch of Revali's Gale (`PlayerSuperJump`, frames 8360 and 10813), a map load,
or mounting. The charge alone (`PlayerSuperJumpCharge`) does not: in both runs it starts right after each jump and leaves
the bit on. After the first two he falls normally, until his next step.

## 8. The frozen respawn and save point

**Code** (`FUN_02D635FC`, every frame). The game keeps one point, player `+0x1D14`. It is both where Link comes back
after falling or drowning and what goes into `PlayerSavePos`.

| Link is | What happens to the point |
|---|---|
| on the ground, nothing blocking | moves to him, and is written to the save |
| riding an awake horse | moves to the ground under the horse, and is written to the save |
| **riding a sleeping or missing horse** | **stays where it was, and that old place is written to the save again** |
| **blocked** | **stays where it was, nothing is written** |

"Blocked" is any of: neither on the ground nor riding, ragdoll, the flag `PSavePosNotUpdate`, `+0x844` bit `0x400000`,
`+0x8E0` bit `0x100`, `+0x854` bit `0x20000000`, `+0x8D4` bit `0x8`, or one of two map checks.

A normal warp sets the point once by force (player `+0x1170`, then `+0x1174`), which skips every check. So after a warp
the point is at the arrival place, and then never moves again. That is why it sticks to *where you warped to*. Some rooms
do the same: the first room of the Final Trial held the point at (0.00, -0.43, 64.50) while he was in it.

## 9. MJWW (MoonJump Wrong Warp)

MJWW is the name used for this: after a Travel Medallion warp in the moon-jump state, every save goes back, for good, to
wherever you last saved before the warp. In run 1 that was the Final Trial, in run 2 a shrine.

**Code for the mechanism.** A medallion can be anywhere, so the game does not trust the arrival place right away. It
keeps the old save until Link has really landed:

1. **When you choose the medallion** (`FUN_02139DB8`, the "/WarpIcon" branch), the game copies the place you last saved
   at into a manager that stays in memory (`*0x104698F8`): position `+0x380`, map type `+0x38C`, map name `+0x3D8`,
   angle `+0x424`. Loading a save in the Final Trial makes that `MainFieldDungeon` / `FinalTrial`.
2. **When you arrive** (`FUN_02DD4918`, on the first frame event `Demo005_1` at `WarpMarker` plays), it sets the
   medallion's saved place (`WarpDLC_DestPos`) to where Link is, and a "pending" byte, `+0x37E`, to 1.
3. **Every frame while the save point is blocked and pending is set**, `FUN_02D635FC` writes that old place, *map
   included*, into the save. It also reads his respawn point back from the medallion's saved place.
4. **The first frame the save point is not blocked**, pending is cleared (before anything else) and normal saving goes on.

Normally step 4 comes a moment after landing. In the glitch it never comes, so every save says the old place (the Final Trial in run 1).

This answers the odd parts of what you saw:

- **Only the Travel Medallion:** nothing else sets the pending byte.
- **A new game does not help:** a new game resets the save flags, but not this manager. The pending byte is still set,
  so the Final Trial is written over the new flags on the next frame.
- **Closing the game fixes it:** the manager exists once and is made at start-up.
- **Mounting fixes it:** the save point opens again, which clears the byte.
- **Any map works, not only the Final Trial:** the copy is of wherever you last saved. Run 2 did it with a shrine. A
  save in the open field should get stuck the same way, just less visibly.
- **A new medallion warp replaces the stuck place.** The copy is made again each time a medallion is chosen. In run 2 the
  shrine took the place that the Final Trial had in run 1.

**It spreads to every save you load.** The pending byte is not part of a save, so it stays on through loads. Each save is
loaded correctly, and then its place is overwritten as soon as the save point code runs. If the game saves after that,
the wrong place is in that file too. Your other saves are safe as long as you do not save over them. Mounting or closing
the game stops it, but does not repair a file that was already saved wrong: that one loads at the old place, and is
right again after the next normal save.

**The respawn point can become (0, 0, 0).** Step 3 takes it from the medallion's saved place (`WarpDLC_DestPos`), which
*is* part of a save. In a save that never placed a medallion it is (0, 0, 0), and run 2 showed exactly that in the Final
Trial, in the new game and in the shrine. Falling into a pit or drowning there sends him to the centre of the map at
height 0. **Confirmed** by testing in the game, without a probe log. In the save that had a medallion, the point was the medallion's place, even inside the
shrine.

One exception: from the Trial of the Sword (a map type containing `AocField`) the copy is the Master Sword's place in
Korok Forest (map F-2), because you cannot save in there. A glitched medallion warp out of the Trial therefore leaves
every save at the Master Sword. **Confirmed** by testing in the game, without a probe log.

**Why it stays blocked:** he is not riding, and the check that would mark him as on the ground does not run (part 7).

## 10. Why mounting fixes it

**Code, and it matches the run.** By then the wild horse is gone, and with it the tie from part 5. Mounting can make a new
tie, so the saddle binds properly (frame 19680). The save point opens while he rides, which ends part 9. Getting off then
finds the mark "bound", clears `+0x328`, and the ground check runs again (frame 19805).

It does not have to be a warp that removes the wild horse. In run 3 it died, its body unloaded (4788), and the next horse
he mounted fixed him (5104). That horse cannot be the registered one unless she has reloaded too (part 4).

**A prediction:** while the wild horse is still loaded, dead or alive, mounting a *different* horse should **not** fix it.
The tie to the wild horse is still there, so the new request is dropped again. That horse should then also keep "Link" as
its rider when he gets off, and refuse him like Epona does.

## 11. Other places where it works

**Confirmed for the guards at Impa's house in Kakariko (run 7).** The horse race freezes on a black screen (run 4), and
Hestu does nothing (runs 6 and 7). The glitch needs an event that runs `Demo_RideHorse` while Link rides something *other*
than the horse the event puts him on. Of all the event flows in the game, four use that action, and one more has a safe
version. None of the other three takes him off first.

| Event | Puts him on | Check before it | Could it work |
|---|---|---|---|
| `MiniGame_HorsebackArchery`, finish | registered horse | get-off only if `Horse_Is_LastRidden_Owned` is off | yes, this document |
| `MiniGame_HorseRace`, finish (Highland Stable) | registered horse | **none at all** | **softlock** if he lands after the event has started, see below |
| `OldKorok_Help`, `InitTalk_OldKorok`: every talk with Hestu | last ridden horse | Link is riding | no: the Master Cycle is removed (run 6), and no talk starts on a bucking horse (run 7) |
| `Find_Impa`, talk with `Npc_Kakariko005` or `007`, the first time and before that quest step is done | last ridden horse | Link is riding | **yes, from a bucking wild horse (run 7)**, see below |
| `HyruleCastle`, `BeastGanonBattleReady` (`Demo_RideHorseForEvent`) | horse for the fight | **only ties him if he is not riding** (`FUN_032D63D0`) | no |

### The horse race

`Game_Npc_FaronWoods010_EachFrame` ends the race on the first frame he is not riding (`MiniGame_HorseRace_FallOff`). So he
cannot change horses and go on racing. But the finish event then does this:

```
wait 20 frames, "you fell off" dialog, wait 80 frames, fade out
stop the registered horse, move it and Link to (508.0, 152.7, 3449.0)
GameROMPlayer.Demo_RideHorse(registered horse)      # no get-off, no flag check
```

- **The window is about 100 frames, 3.3 seconds,** plus the time the event takes to load. If he jumps off his own horse and
  lands on another one in that time, he should end up on two.
- **The kind of horse should not matter,** because no flag is checked. Gentle ones should work too.
- Landing on a horse mounts it without a button (`JumpRide` has no action button).
- A herd of 3 wild horses is placed *inside* the track: `WildHorseCreateTag02`, within 85 m of (368, 156, 3455).

**What happened (run 4, 2026-12-10): a softlock.** The herd is there, and he can still land on a horse while the event
runs, because the race finish does not stop him first (the archery finish does: `Common<AirStartUP_Player>`).

| Frame | Measured |
|---|---|
| 1833 | First try: jumped off Epona, landed on the ground. The event put him back on her at 1994, as it should |
| 2685 | Second try: jumped off Epona |
| 2709 | Landed on a wild `GameRomHorse`. The finish event was already playing |
| 2710 | Tied to the wild horse (`updated after`). **From here on neither he nor the horse moves at all**, though it was bucking. His saddle bind never follows, which normally takes one frame |
| 2839 to 2850 | The event still moves both horses and him to the start |
| to 5670 | His AI stays `PlayerCalmHorseDown`. `Demo_RideHorse` never starts, and the screen stays black |

**Why, from code:**

1. An event pauses every actor who is not part of it (`is_pause_non_demo_member`, on unless the event turns it off; check
   `FUN_031CBCB4`, actor flag `0x3F`). The wild horse is not part of the race event.
2. An actor who is updated after another one is paused together with it (`FUN_0378AA30` asks his partner, and the
   partner's answer counts). Landing on the paused horse made it Link's partner, so **Link is paused too**.
3. The event had already faded to black. Its next step, `Demo_RideHorse`, waits until Link has done it (`IsWaitFinish`).
   He is paused, so he never does, and the event never reaches its fade in.

In the archery game he is on the wild horse *before* the event starts, and there the horse keeps moving. The exact rule
that spares it is **not found**: the pause check does spare a horse that Link rides, but only in one of its two branches.

**What may still work (likely, not managed yet):** land on the wild horse *before* the finish event starts playing. That would
be the archery case, and run 7 shows the same order working with the guards. Run 5 (2026-12-10, no wild horse involved) has the exact time: he left the saddle at frame 1718, the event
loaded at 1721 and played at 1736. That is **18 frames, 0.6 s**, so the two horses have to stand side by side. The probe now logs `event` and `paused by the event`, which show the exact frame and who is paused.

A softlock can only be left by closing or reloading the game.

### The Kakariko guards: it works

**Run 7 (2026-12-10), `Find_Impa<Finish_Npc_Kakariko005_Talk>`:**

| Frame | Measured |
|---|---|
| 15185 to 15410 | On the Master Cycle, then jumps off it at (1814.7, 985.3). His last horse, Epona, is asleep **500 m away** |
| 15432 | Lands on a wild `GameRomHorse` at (1811.5, 985.1). It starts to buck |
| 15433 | One frame later the guard's talk starts **loading**. The bind and the update tie move to the wild horse in the same frame |
| 15468 | The talk starts **playing**, 35 frames after the tie. Nobody is paused |
| 15471 | `Demo_RideHorse`: the ride link goes to Epona, the bind stays on the wild horse. `TWO HORSES` |
| 15473 | Epona is moved from 500 m away to the gate (anchor `HorseGate`) |
| 15776 | The talk ends. Riding bit off, bind still in use: `BIND STUCK`, with nothing under him at 224.7 m |
| 16080 to 17325 | Loads another place. Both horses are unloaded, the bind is still stuck |

**Why it works here and not with Hestu:**

- **No button is needed: the talk starts just from being near,** not through the attention system (confirmed in testing).
  Every guard talk in the run started by itself at the same spot, about (1811.3, 984.6): on foot, on
  the cycle and on the wild horse, and never with `PlayerEventStartWait`, the state Link goes through when he presses Talk.
  With Hestu he sat on a bucking wild horse within 4 m for 20 seconds (4303 to 4900) and no talk started.
- **The tie is made before the talk plays.** The talk needs time to load (35 frames here). In the horse race he landed after
  the event had started playing, and he was paused with the horse. Archery and the guards have the same order: tie first, then
  play.
- **The last horse does not have to be near.** The event finds it asleep 500 m away and moves it to the gate.

**Run 8 (2026-12-10) repeats it:** the talk loads at 20529 and plays at 20542, `TWO HORSES` at 20545, `BIND STUCK` from 20843
to 47545. He then spent 15 minutes with his physics body apart from his position, 746 m at most. What that run shows about
the physics body is in docs/BotW/Systems/PlayerSoul.md.

**What it needs (code and run 7):** the quest step "find Impa" not done (`Find_Impa_Finish` off) and the first talk with the
guard not finished (`Npc_Kakariko005_First` off). Four talks before it in the same run did not use it up. A registered horse
must have been ridden last, and the horse he lands on must be wild and still bucking.

**Steps:** bring a wild horse to the guard at the foot of the stairs, land on it at about (1811, 985), and let the talk start.

### Hestu

If Link is riding *anything*, the talk puts him on the **last ridden horse**. The guards' talk does the same. Normally that is the one he sits on, and
nothing changes. It differs in two cases:

- **On the Master Cycle.** It counts as riding (same riding bit) but never becomes "last ridden". **Tried, does not work:**
  the event takes him off it first, see below.
- **While taming a wild horse,** as in part 2. **Tried, does not work with Hestu** (run 7): the talk does not start while it
  bucks. It does with the guards, who need no button.

The event is `OldKorok_Help<InitTalk_OldKorok>`, the opening of each of Hestu's talks. The probe shows the talk it is part of:

| Where | Talk event |
|---|---|
| first meeting, (2069, 188, 1422), H-6 | `OldKorok_Help<Ready_Npc_OldKorok_Help_Talk>`, then `Maracus_...` and `Finish_...` as that quest goes on, `Npc_OldKorok_Help<Talk>` after it |
| Riverside Stable, (388, 122, 1038), F-6 | `Npc_OldKorok_Rvs<Talk>` |
| Wetland Stable, (871, 132, 203), F-5 | `Npc_OldKorok_WetLand<Talk>` |
| Woodland Stable, about (1058, 129, -1106), G-3 | `Npc_OldKorok_Forest<Talk>` (likely, from the anchor name `OldKorok_ForestStable`) |
| Korok Forest, F-2 | `Npc_OldKorok<Talk>`; not always the first step |

Which place he is at depends on progress. If the
last horse is dead or not there at all, the event falls back to what he rides now, and nothing happens.

**What happened with the Master Cycle (run 6, 2026-12-10):**

| Frame | Measured |
|---|---|
| 446 to 473 | Jumped from Epona onto the cycle. `ride link: GameROMMotorcycle`, riding bit on |
| 536 | Pressed Talk. The prompt does work from the cycle |
| 537 | `OldKorok_Help<Ready_Npc_OldKorok_Help_Talk>` starts **loading**. In the same frame the riding bit goes off and the ride link is empty |
| 551 | The cycle is being deleted |
| 552 | The event starts **playing**. Link stands and talks, so `CheckPlayerRideHorse` says no and `Demo_RideHorse` is skipped |

**Why, from code:** events have a setting `vanish_motorcycle` (`EventInfo`, flag `0x20000` at event `+0x278`). While such an
event is current, the cycle's AI (`MotorcycleRoot`, `FUN_02770A14`, check `FUN_02770274`) throws the rider off and removes the
cycle, before the event's first step. 645 of the 5784 events have it, **including every one that runs `Demo_RideHorse`**: all
of Hestu's talks, both Kakariko guards, and the finish of the race and the archery game. So the cycle cannot be used for this
glitch in any of them. A horse is left alone: run 5 shows Link still on Epona while the race host's talk loads.

## Memory layout

### Link's actor

| Offset | Type | Meaning |
|---|---|---|
| `+0x1F74` | struct | ride link |
| ride link `+0x8` / `+0xC` | ptr, u32 | the horse he is tied to: process unit and id. Unit `+0x3C` id, `+0x40` actor |
| ride link `+0x18` | u16 | bit `0x1`: riding |
| ride link `+0x158` / `+0x15C` | ptr, u32 | the horse his model is bound to |
| ride link `+0x1F8` | u8 | bit `0x1` bound, `0x2` place again, `0x4` off |
| `+0x328` | ptr | the bind in use, 0 = the model follows his position. While set, the ground check does not run |
| `+0x68` | ptr | the actor he is updated after (his partner, part 5); `+0x6C` the one updated after him, `+0x70` the request |
| `+0x548` → `+0xC` | ptr | what he stands on: 0x3C each (`+0xC` normal, `+0x18` actor link), `+0x1E0` how many |
| `+0x844` | u32 | `0x20000`: save point open this frame, `0x40000` with it: riding, or a forced point |
| `+0x1D14` | 3 f32 | respawn point; `+0x1D20` the copy that is saved |
| `+0x1170` | u8 | one forced point: position `+0x1174`, angle `+0x1180` |

### Horse, HorseMgr and the warp manager

| Address | Type | Meaning |
|---|---|---|
| horse vtable `+0x41C` | function | returns the horse's ride data |
| ride data `+0x0` | u32 | `0x400` not familiar with Link yet, `0x800` wild nature |
| ride data `+0x100` | u32 | low byte the rider (0 none, 1 Link, 2 enemy, 3 NPC), `0x400` being tamed |
| horse `+0x54` | u8 | 1 awake, 2 asleep, 3 being deleted |
| `*0x1046D780` `+0x10` / `+0x1C` | link | registered horse / horse ridden last |
| `*0x104698F8` `+0x37E` | u8 | the old save place is pending |
| `*0x104698F8` `+0x380`, `+0x38C`, `+0x3D8`, `+0x424` | | its position, map type, map name, angle |
| `0x1054F638` / `0x1054F664` | string | type / name of the map loaded now |

### Save flags

| Flag | Meaning |
|---|---|
| `Horse_Is_LastRidden_Owned` | the one the mini game trusts |
| `Horse_IsRide` | Link is riding; read again on every map load |
| `PlayerSavePos`, `PlayerSavePosMapType`, `PlayerSavePosMapName` | where a save made now loads |
| `PSavePosNotUpdate` | blocks the save point |
| `PlayerUpdateOnlyBottomComebackPos` | the point moves, but is not written to the save |

## The probe

`scripts/probes/moon_jump_probe.py` is read-only. It logs to `botw/moon_jump.txt` in the scripting data folder. Start it before
the mini game and leave it on.

| Part | Lines to look at | What the text above expects |
|---|---|---|
| 2 | `STAGE begins: TAMING, get-off step will be SKIPPED` | on a wild horse. On a gentle one: `will be done` |
| 4 | `registered horse` after he gets off | still `ridden by Link`: she cannot be mounted |
| 4 | `STAGE begins: TWO HORSES` | in the black screen at the end, and it does not end |
| 5 | `model bound to`, `bind` | the wild horse stays in `model bound to`; byte bit 0 goes off |
| 6 | the position list | `model` and `position` at the wild horse, `TgtChemical` and `SensorForArea` at `body` |
| 5 | `updated after` | stays on the wild horse after `Demo_RideHorse` |
| 7 | `MIDAIR JUMP: ... cannot fall because ...` | `standing on something`, with `riding bit: off` |
| 8 | `save point`, `respawn point` | `BLOCKED: not on the ground ...`, or `open, forced point` after a warp, and a point that stops moving |
| 9 | `save before the warp: PENDING MainFieldDungeon FinalTrial`, `saved map` | set on arrival, never cleared |
| 10 | `STAGE ends: ...` | all of them, when you mount and get off |

Worth trying, from part 11:

1. The horse race again, with the wild horse right next to yours, so that he lands within 0.6 s of leaving the saddle.

`open, forced point` for a single frame when he leaves a horse is only last frame's value, not a forced point.

`scripts/botw/moonjump.py` is the reader behind it.

## Ways the game could have avoided it

- In the event, always run `Demo_PlayerHorseGetOff` before `Demo_RideHorse` when Link is riding.
- In `HorseRiddenAI`, set "ridden last" when Link lands on the horse, whatever its nature.
- In `FUN_03305188`, get off the old horse before tying him to a new one.
- In the get-off, clear `+0x328` whenever it is set, not only when the mark says "bound". He would still belong to two
  horses for a while, but the moon jump and the stuck save could not happen.

Any one of them is enough. The first two stop it at the source, the third would also cover other events that mount him.

## Open points

- Why the wild horse climbs. In run 2 it walked about 55 m away and rose from 128 to 141 m, so it may only have been terrain
  that time. In run 3 it rose from 128 to 257 m, then was pulled 48 m to the spot under Link's body within about a second
  of him opening the paraglider (3912) and fell.
- What forces the point in the Final Trial's first room.
- Part 10's prediction is read from code only. Part 11 is tried for all four events; guard `007` is not.
- Why the archery event does not pause the wild horse, while the race event does.
- The meaning of the bits marked "not identified".
