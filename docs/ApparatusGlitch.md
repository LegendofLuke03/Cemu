# Apparatus Storage: an event that never begins

Breath of the Wild, Wii U, USA v208 (U-King.rpx). Addresses are guest addresses in that executable or in guest memory.
A frame is one 30 fps game frame. "Event" means an event flow: the scripted scenes and prompts the game runs through EventMgr.

How sure each statement is:

| Mark | Meaning |
|---|---|
| **Code** | read from the game's code or its event files |
| **Recorded** | in the log of a run made with `scripts/probes/apparatus_probe.py` |
| **Seen** | reported from playing, not recorded by a probe |
| **Likely** | the code fits what was seen, but the decisive step is not proven |
| **Unknown** | not explained yet |

Run 8 is the newest (two good glides, then storage with a load and a broken glide, all dumped). Run 7: the same as run 6, with memory dumps of both glides. Run 6: a good glide, then storage with a load, then a broken glide into a void-out. Run 5: a horse save loaded during storage, then a warp; the broken glider with `GLIDE` lines. Run 4: the glitch with two locks, and a load during storage. Before that: run 1 with 64,000 frames, the terminal trick 14 times and 3 times [Ragdoll Lock](RagdollLock.md), and run 2
with 17,000 frames and the trick 7 times. Frame numbers are from run 1 unless it says run 2. They showed that the first version of this page was wrong on the main point. The terminal's event does not play on in the background. It
**never starts playing**.

## Summary

The motion-control terminal of a shrine starts an event, `Demo043_0`. An event is loaded first and then played. In the
glitch it stays in "loading":

- The pause menu makes all events stand still. Normally closing the menu lets them go again.
- The memory screen changes the same switch. If it has the last word, the menu is closed and **events still stand still**.
- The terminal's event is therefore stuck in loading. It has not taken Link yet, so after two to six seconds he gives up
  waiting and you can move him.
- But it already counts as *the running event*, and only one event may run. So every other event is refused.

Most effects follow from that last point. The effects after a load have a second cause: the load lets the stuck event go
at the very moment Link should fall asleep, and the event takes him first.

## Reproduction

1. In a shrine, stand at the terminal with the shield out. Press crouch and the Camera rune together. This lets you use the
   terminal while the camera is open.
2. Use the terminal.
3. Pause, hold an item, unpause.
4. Pause, watch a memory.

Link can now move. The event is still loading, and stays there.

## Why Link can be controlled during an event

Because the event has not got him yet. **Recorded**, the event the same all 14 times, and Link free in 11 of them (the other
three loaded a save before he had given up waiting):

| | The event | Link |
|---|---|---|
| Terminal used | `Demo043_0<EntryGyro_039_1>`, loading | `PlayerEventStartWait`: stands ready for the event |
| 70 to 200 frames later | loading | `PlayerWait`: back to normal, by himself |
| The whole glitch | loading | walks, glides, surfs, fights. He never counts as "in an event" |
| The menu is closed again, or a load | **playing** | `Demo_Unequip`, `Demo_PlayerControl`: now it has him |

So none of the flags of [EventInfo](https://zeldamods.org/wiki/EventInfo.product.sbyml) frees Link. They still decide what the
rest of the world does:

| What | Controls | For the terminal |
|---|---|---|
| `is_pause_non_demo_member` | whether actors who are **not** in the event stand still | off: everything keeps moving |
| `no_pause_actors` | names that keep moving although the flag above is on | not used |
| What the event tells Link to do | whether **Link** obeys the player | never reached: the event does not play |
| EventMgr's "one event at a time" rule | whether other events can start | applies from the moment it loads |

### is_pause_non_demo_member

Every frame each actor asks whether it has to stand still (`FUN_037A3D84` → `FUN_031CBCB4`). **Code**:

```
no event running                              -> move
the event's pause flag is off                 -> move          # flow +0x27C, bit 0x1000000
the actor takes part in the event             -> move
the actor was named in no_pause_actors        -> move
otherwise                                     -> stand still   # actor +0x370, bit 31
```

So the flag is about everybody else. It does not give Link control, and it does not take it away. About 575 of 5608 entry
points have it off; every entry of `Demo043_0` does.

### no_pause_actors

The exceptions for an event that does stop the others (`FUN_031D2128` marks the named actors when the event starts). Seven
events use it, for example `Demo103_0`, `Demo717_0`, `HyruleCastle<GanonDead>`, `MiniGame_Bowling` and
`RitoSongMystery<DungeonArrival>`. Link is not the point of it, and the terminal does not use it. A few more exceptions are
written into the code itself: the Korok stones during `Demo017_0`, the dragons, Ganon. **Code**

### What the event would do with Link

An event owns Link by switching his AI to its demo branch (`PlayerDemoRoot`) and giving him an action. `Demo043_0` does, in
order (**Code**): `Demo_Unequip` puts his weapons away; `Demo_PlayerControl` sets his speeds to 0 every frame (despite the
name, it gives the player no control over him); then the gyro goes on, and the event loops until the puzzle is open or you stop.

All of this comes after "loading". In the glitch none of it happens until the event is let go.

### Which events may run side by side

`FUN_031E00D4` gives an event the number 500, "runs next to others", if one of these holds (**Code**):

- its type is `Async`, or
- its name does **not** begin with `Demo`, and its `is_pause_non_demo_member` is off.

`Demo043_0` has the flag off, but its name begins with `Demo`. It therefore runs alone. This is what makes it so useful for a
glitch: it is as harmless to the world as a background event, and as exclusive as a cutscene.

### Why the pause menu and a memory break it

One switch makes every event stand still: EventMgr `+0x1752C`, value 2. While it is on, `FUN_031C9744` skips the events, so a
loading event goes on loading for ever. Who changes it (**Code**):

| When | What it does | Where |
|---|---|---|
| The pause menu opens | on | `FUN_02E350FC` |
| The memory screen starts | off, because it wants to play an event itself | `0x02F11524` |
| The memory screen ends | **on again** | `0x02F115D4` |
| The pause menu closes | off | `FUN_02E34F90` |

Normally the menu closes last. In the glitch the memory screen's "on again" comes last, so the switch stays on with no menu open.
Run 2 shows it, the same way each time (**Recorded**; this is frames 3852 to 4148):

| Frame | The switch | |
|---|---|---|
| 3853 to 3886 | on | paused as he steps up to the terminal |
| 3887 | off | the event appears, loading |
| 3894 to 3955 | on | the next pause. Link gives up waiting at 3953 |
| 3959 to 4020 | on | the last pause |
| 4020 to 4028 | off for 8 frames | |
| **4028** | **on, and it stays on** | from here Link walks, jumps and swings his sword |
| 4147 | off | the menu is closed once more; one frame later the event plays |

That the 8 frames are the memory screen is **Likely** from the code. The event never loads far enough in these short gaps to start.

So it is not eating that ends Apparatus Storage. It is **unpausing**. If you want to keep it, do not open the menu.

The event has only 7 frames between its first frame and the next pause (3887 to 3894). That is why the pause has to come at
once. What "hold an item" adds is **Unknown**.

## Effects before a load

They come from "an event is running" (EventMgr `+0x175B0` is not 0). That is true from the first frame of loading.
"Link is in an event" (player `+0xFC`, or bit 17 of the word at `[+0x4FC]`) is **not** true in the glitch. **Recorded**

| Effect | Why | |
|---|---|---|
| No trigger, prompt, void-out or cutscene works | `FUN_031C80B4` refuses every new event while one runs, unless it is one of the "500" kind. They are refused, not put in a queue | **Code** |
| He can not be burned, frozen or shocked | the part of Link that handles elements does nothing while an event runs: `FUN_02D44414` (its work each frame, damage over time included) and `FUN_02D43CC0` both ask that first. That this covers all three is **Likely** | **Code**, and **Seen** |
| Endless stamina | running out is never marked while an event is active (`FUN_02D61180` → `FUN_02D90838`) | **Code** |
| Hearts are **not** endless | a ragdoll took the last quarter heart four times (frames 14908, 22991, 24775, 27746). Normal hits were not tried in the log | **Recorded** |
| Time and weather stand still, with whatever they were at that moment | the time manager (`FUN_0365F558`) and weather manager (`FUN_03666714`) skip their work while an event runs. The clock did not move in any of the recorded shrine parts | **Code**, fits the log |
| You cannot save | `FUN_02E3BFF4` | **Code** |
| Falling into the void does nothing: he keeps falling | see below | **Code** |

### The void

When Link touches a BottomTag, `PlayerNormal` asks for the void-out event `Demo048_0` (`FUN_02DDFD30`) and marks it as asked
for (player `+0x8E4`, bit 0x100). The event is refused. His AI goes to the state `PlayerHellStartWait` ("waiting for the void
to begin"), which asks for `Demo048_0` again **every frame** until it is accepted.

So the void-out is not gone. It is waiting for the terminal's event to end. **Recorded**: he was in `PlayerHellStartWait` at frame
12265, still in it after the load at 12436, and at 12515 `Demo048_0` was accepted: he voided out in the new save.

## What a load does, and what it misses

### Link is never deleted

Link's actor, `GameROMPlayer`, is on the list of resident actors. A load goes like this (`FUN_02C268D0`, its step is the word
at `0x10463E60`). **Code**:

| Step | What happens |
|---|---|
| 3 | the scene is marked as loading |
| 5 | resident actors, Link among them, are asked to go to **sleep** |
| 0x10 | every running event is cancelled; new ones are allowed again |
| 0x12 | all other actors are deleted |
| new map | `GameROMPlayer` is **woken** (`FUN_02C294DC` → `FUN_02E398C8`) |

He has to be reset by hand, and that happens only when he wakes from sleep (`FUN_0378B838`):

- his AI starts over,
- his riding link is cleared, and he is tied to the horse again if the save says he was riding,
- his flags and speeds are cleared,
- then one block reads the new save: **hearts, stamina, position, gravity, body settings, effects** (`FUN_02D5A948`).

Falling asleep by itself changes none of this. And the last block is skipped if he is in the death state (player `+0x364`,
bit 0x10). **Code**

### Where the glitch gets in

Link is asked to sleep in step 5, but events are cancelled only in step 0x10. In between, the load lets the stuck event go, and
it starts to play. **Recorded**, in the same frame each time:

| | Normal load | Load in Apparatus Storage |
|---|---|---|
| Step 5 to 6 | Link falls asleep | the event changes from loading to **playing** and takes Link (`Demo_Unequip`) |
| Until the new map stands | asleep, 60 to 350 frames | awake, never asleep (loads at frames 1626, 3202, 10467, 12265) |
| Step 0x10 | nothing to cancel | the event is cancelled |
| New map | he wakes and reads the new save | there is nothing to wake, so **nothing is read** |

An event wakes the actors it takes, and waking cancels a request to sleep (`FUN_031C0BF4`, **Code**).

It can also go wrong for the glitch. Three times he was asleep for a single frame (5710, 6576, 8992). That is enough: he woke
up as usual, and at frame 8993 he had 0.25 of 3 hearts, as the new save says. In all three he was
still standing in `PlayerEventStartWait` when the save was loaded; in the four good ones he was free. So **wait until you can move
him before you load.**

| Effect after a load | Explanation | |
|---|---|---|
| He voids out at once, near (0, 0, 0) | his AI is still in `PlayerHellStartWait`. The event is gone, so this time `Demo048_0` is accepted | **Recorded** |
| …and why near (0, 0, 0) | he was not given the new save's position, or the list of safe places is empty. Not traced which | **Unknown** |
| 30 hearts in a 3-heart save | the most hearts he has now is PlayerInfo `+0x64`. It is read from the save's `MaxHartValue` only in the wake-up block. Frames 10615 and 12414: 30 hearts, the save says 3 | **Recorded** |
| …and they are gone after the next load | the save still says 3. The next clean load reads it | **Code** |
| …but the Horned Statue keeps them | trading there writes the save's `MaxHartValue` from the hearts he has | **Likely** |
| A save made on a horse: he is not mounted | his AI did not start over, so nothing puts him in the riding state. Run 5: horse save loaded at frame 4914, he stands at its place on foot (`riding: no`, 5210) | **Recorded** |
| …and a warp pulls him back to the horse | see below | **Recorded**; why, **Likely** |
| Broken glider, after the glitch | see below | **Unknown** |

### The horse that pulls him back

Run 5 (**Recorded**):

| Frame | What happened |
|---|---|
| 4914 | a save made on a horse in Kakariko is loaded during storage. The stuck event takes Link, he never sleeps |
| 5100 to 5715 | his position is the save's (1822.9 218.4 979.4), but he stands there on foot: `riding: no` |
| 5508 | he warps to the Hebra Tower. This load is a normal one: he falls asleep at 5736 |
| 5936 | he wakes at the tower (-2165.2 529.2 -2029.5) **riding**: state `PlayerRideHorse` |
| 6000 | 64 frames later his position is back in Kakariko, the map name changes from C-2 to G-5 |
| 6235 to 6251 | he falls off and lands in water at 213 m, in a Kakariko that was never loaded around him |

RollingBody stayed at the tower: at frame 6420 it was 4.3 km from him, at (-2165.2 530.5 -2029.5).

Why: waking from sleep ties Link to a horse if the save says he was riding (`Horse_IsRide`, **Code**), and he is then put on
that horse, wherever it is. The horse is where the save left it, in Kakariko. Normally the flag goes off when he gets off or
warps from the saddle (**Likely**). Here he never sat on the horse, so nothing cleared it, and the first real wake-up after the glitch, the
warp, read it. That the flag was still on is **Likely**: run 5 did not log it. The probe now writes `save says riding`
(`Horse_IsRide`) and `horse in the save` (`Horse_Pos`).

So the load in storage does not tie him to the horse itself (an earlier version of this page said so); the next wake-up does.

### The broken glider

The glider opens but Link falls as if it were closed. **Recorded** in run 5. The cause is **Unknown**.

Run 5 has two broken glides from a jump, right after the second storage (it ended at 7408 without a load), and one good glide
after a void-out load (Revali's Gale, 15784):

| | Broken: frames 7743, 8001 | Good: frame 15784 |
|---|---|---|
| Opening the glider | does not slow the fall | the rise from the Gale goes on, then he settles |
| Speed down | 0.6, 3.5, 6.4 ... 24.6 m/s: grows 1 m/s every frame, as in a free fall | 3.0, 3.2, then steady near 3.3 m/s |
| Gravity, falling limit | x1.00, 60 m/s | the same |
| Physics switches (`+0xB0`) | `00050001`, then `00010001` | the same, in the same order |
| Character controller `+0x64`, `+0xE4`, `+0xE8`, `+0xF0` | `+0xF0` grows by 1 m/s a frame | the same: `+0xF0` grows here too, so it is not the speed he moves at |
| Link's flag words `+0x83C` to `+0x8E4` | `+0x8DC 00008002`, `+0x8E0 00000200`, `+0x8E4 02020000` | the same |

So every switch the probe logs is the same in a broken and a good glide. Bit 0x40000 of `+0xB0` is not the brake either: the
glider sets it and clears it after a timer (`FUN_0335D704`, `FUN_0335C164`), and it moves his ragdoll bodies along with him.
**Code**

Run 6 is the clean comparison (**Recorded**), from a plain jump both times:

| Frame after opening | Good (frame 76, before the glitch) | Broken (frame 1801, after storage and a load) |
|---|---|---|
| 2 | 2.3 m/s down | 5.4 m/s down |
| 8 | 5.3 | 11.2 |
| 20 | **3.3**, and 3.3 from then on | 22.8 |
| 38 | 3.3 | 40.2, then the void-out at 1840 |

In the broken glide his speed down is always the controller's `+0xF0` plus 1 m/s: nothing but gravity acts. In the good one the
speed leaves `+0xF0` within 8 frames of opening and settles at 3.3 m/s while `+0xF0` keeps growing. So the brake is added on top of
the controller's fall, and in the broken glide it is missing.

**When it breaks.** Every broken glide on record follows a save loaded during storage, where the stuck event took Link and he
never slept (run 4: load at 11245; run 5: load at 7334; run 6: load at 1253). The next clean load fixes it (run 5, 14221). So it is
something only **waking up** sets. **Recorded** for the pattern.

**A lead that did not hold.** Waking up (`FUN_02D5A948`) writes **9.0** into the block at controller `+0x28`, at `+0x14`
(`FUN_0344E874`, its only caller), and 29 m/s² / 9.0 is about 3.2 m/s. But run 7 logged it: **9.0 in the good and in the broken
glide**. Not the cause. **Recorded**

**What the run 7 dumps show** (9 frames after opening, good glide at 343, broken at 2350; **Recorded**):

- The character controller's result velocity (`+0x1E4`) is its gravity sum (`+0xF0`) **exactly** in the broken glide (y −9.14
  and −9.14). In the good one it is −5.17 against −9.05: something inside the controller's step adds about 3.9 m/s upward. That
  is the brake, and it is computed in the controller's step (`FUN_0344CECC`), not after it.
- Everything else that differs is position, direction or stick input, or is left over from the earlier good glide. The physics
  controller's profile pointer (`+0x164`) is "Glide" and `+0xF4` to `+0x100` are set only in the broken glide, but every glide
  sets them about 20 frames in (`FUN_0335BD50` → `FUN_0335A710`, profile 4 "Glide" of the ragdoll table at `0x1046DB74`), and
  nothing clears them. **Code**. So they come from the good glide before, not from the glitch.

**Run 8: two good glides and a broken one** (frames 244, 836 and 2349, dumps at 3 and 30 frames after opening; **Recorded**).
Comparing only what is the same in both good glides and different in the broken one leaves almost nothing:

| Where | Good, both | Broken |
|---|---|---|
| Link's main RigidBody (controller `+4`), word `+0xA8` | `0000000A` | `0000000E` (bit 0x4 more) |
| its `hkpRigidBody` `+0x1D0` to `+0x1F4` | the same place | another place |

The second row is Havok's deactivation bookkeeping (a reference place it keeps to decide when a body may sleep); it does not
change how he falls. Everything else is the same in all three: the whole character controller up to `+0x300`, its state, its
`+0x28` block, the physics controller, Link's flag words `+0x800` to `+0x900`, his glide fields and his animation controller.

So the one lead is that word. What it is was not found: it lies past the fields the decompiled `RigidBody` names, in the class
that Link's main body is built from, and no code that sets its bit 0x4 turned up. **Unknown**. The probe now writes it as
`main body +A8` whenever it changes, so the next run shows the moment it turns from `A` to `E`: during the storage, at the load,
or when the event takes Link.

## Stored weather and stored heat

Two counters matter. The world manager (`*0x1047BE88`) keeps them next to each other (**Code**):

| Counter | What it holds | Written by |
|---|---|---|
| `+0x60C` | a weather somebody has set (`+0x649` says which) | a Wizzrobe, a scripted place |
| `+0x614` to `+0x628` | hot or cold air, burning air | hot and cold places; lava is **Likely** one of them |

The source sets its counter to **4 frames, again and again**, for as long as you are near. `FUN_03677EF0` counts it
down, and at 0 the effect is gone. Leave the place and it ends 4 frames later.

But the world manager calls `FUN_03677EF0` only **while no event is running** (`FUN_03678C38`). During Apparatus Storage the
counters never go down. Touch a source once and its effect stays, however far you go. That would be the Wizzrobe's
weather everywhere, and Death Mountain's hot air on the Great Plateau.

This also says why it is hard to show. The weather manager itself stands still too, so **nothing new can come in**: you keep
what was there when the storage began. The effect has to be running at that moment. In the recorded run no storage lasted
beyond a load, and no counter ran in the shrine. "Extreme area" came and went normally in the overworld (frames 59127 to 63703),
with no event running.

Two notes:

- It is the same reason the normal weather stands still, so the weather you had when you used the terminal also stays.
- When the event ends, the counters should run out within 4 frames. If an effect is still there after a load, something else
  holds it. The probe lists the counters that are running, so this shows up as `world timers running`. **Unknown**

## Ragdoll Lock

Apparatus Storage with less than a heart, and a ragdoll into the void, leaves Link's ragdoll switched on for good. It has its
own page: [RagdollLock.md](RagdollLock.md).

## How to end it

- **Open and close the pause menu.** The event plays, takes Link, and ends after 20 to 30 frames. **Recorded**
- A void-out or a game over can not end it: their events are refused.
- Loading a save ends the event, but Link may carry his state over. **Recorded**
- A second, clean load of any save should put him right, since nothing is running the second time. **Likely**; the broken
  glider is the exception.

## What to record

Run the read-only probe `scripts/probes/apparatus_probe.py` from inside the shrine. It writes `botw/apparatus.txt` in the scripting
data folder.

| Run | What it settles | Lines to look for |
|---|---|---|
| Touch fire, ice and electricity in storage | that they do nothing, as the code says | `state`, `hearts` |
| Load a save made on a horse in storage, then warp | that `Horse_IsRide` is still on before the warp | `save says riding`, `horse in the save`, `riding` |
| Two good glides from a plain jump, then storage with a load and a broken one. At least a second each | when `main body +A8` changes from `0000000A` to `0000000E` | `main body +A8`, `GLIDE` |
| Storage while a hot place or a Wizzrobe's weather is already active | the stopped counters | `world timers running`, `weather somebody set` |

Shown already: that events stand still with the menu closed, hearts and the void carried over a load, and how the storage ends.

For comparison, load the same save once **without** the glitch while the probe runs.

## Addresses

| What | Where |
|---|---|
| EventMgr | `*0x1046D3AC`; `+0x175B0` running event, `+0x1752C` value 2 events stand still, `+0x174B7` respawn refuses events, `+0x175D0` bit 0x20000 a load refuses events |
| Start an event | check `FUN_031C80B4`, priority `FUN_031E00D4`, cancel all `FUN_031C9F04` |
| Event flow player | flow `+0xE0`; phase `+0x18`, what it waits for `+0x5C`; loading `FUN_02DD0498` |
| Elements on Link | each frame `FUN_02D44414`, reaction `FUN_02D43CC0`; "is an event running" `FUN_031CA674` |
| Pause test | `FUN_031CBCB4`, flag of the flow `FUN_031D20C0`, exceptions `FUN_031D2128` |
| `PlayerControl` action | enter `0x02C69E1C`, frame `0x02C69E98` |
| Void-out | ask `FUN_02DDFD30`, waiting state enter `0x02C985EC`, frame `0x02C986D4` |
| Load | `FUN_02C268D0`, step `0x10463E60`, scene `*0x10463EA0` `+0x556` |
| Sleep and wake | `FUN_0378B7C4`, `FUN_0378B838`; Link's reset `0x02D5A3E4`, `0x02D5A948`; process state actor `+0x54` |
| World manager | `*0x1047BE88`; `FUN_03678C38` each frame, `FUN_03677EF0` the counters |
