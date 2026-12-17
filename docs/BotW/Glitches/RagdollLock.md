# Ragdoll Lock: a ragdoll nobody switches off

Breath of the Wild, Wii U, USA v208 (U-King.rpx). Addresses are guest addresses in that executable or in guest memory.

Marks: **Code** read from the game's code, **Recorded** in the log of a run, **Seen** reported from playing, **Likely** fits but is not proven, **Unknown** not
explained. The probe is `scripts/probes/apparatus_probe.py`. Four runs have the lock in them. Run 1 has the lock three times (frames 15139 to
16516, 25011 to 25994, 27919 to 35351), run 2 once (14233 to 15601), run 4 twice (1412 to 2821, 4914 to 7016), run 5 once (9958 to 14225). Frame numbers are from run 1 unless it says run 2.

## Summary

Link's ragdoll is a switch in his physics, not a state of his AI. The AI state `PlayerSlippingDown` switches it on, and is
meant to switch it off when it ends. There is one exception: if Link is dead, or is being voided out, it leaves the ragdoll
on, because the death or void-out event that follows will clean up.

In Ragdoll Lock that event is **refused**, because another event counts as running. Link eats, is alive again, and goes on
with normal AI states. Nobody is left whose job it is to switch the ragdoll off.

From then on two things drive him at once: his normal states decide what he does, and the ragdoll decides where his body is.

## Reproduction

**In a shrine**

1. Set up [Apparatus Storage](ApparatusGlitch.md) with less than one heart.
2. Ragdoll into a void plane (BottomTag). No cutscene plays. He has 0 hearts.
3. Pause, eat something, unpause.

**In the overworld**

1. Hold the One-Hit Obliterator.
2. Ragdoll into a BottomTag at the moment a Korok puzzle is completed.
3. Eat while the Korok seed prompt is up.

The result is the same. Both need the same three things:

| Needed | Shrine | Overworld |
|---|---|---|
| An event that is already running | the terminal, `Demo043_0` | the Korok, `Demo017_0` |
| 0 hearts, or a void-out asked for, as the ragdoll ends | the void, with less than a heart | the void, with the One-Hit Obliterator |
| Alive again before that event ends | food | food |

`Demo017_0` may start while Link is in the air (`is_startable_air`), which is why it works in the middle of a fall. **Code**

## Cause, step by step

| Step | What the game does | Where |
|---|---|---|
| Knocked down | `PlayerSlippingDown` switches the ragdoll on: physics controller `+0xB0`, bit 0x2000 | `FUN_0335C990` |
| Touches the void | `PlayerNormal` marks a void-out as asked for (player `+0x8E4`, bit 0x100) and leaves `PlayerSlippingDown` | `FUN_02D164E8` |
| The state ends | it stops the ragdoll only if he is alive and no void-out was asked for. **Here it does not** | `FUN_03349988` |
| Void-out or death event | asked for, and refused: an event is running | `FUN_031C80B4` |
| He eats | life is 1 or more. The waiting states end; none of them touches the ragdoll | `0x02D04760` |
| Back to normal | standing, walking, gliding. **None of these looks at the ragdoll switch** | |

The skipped code:

```
PlayerSlippingDown ends:
    if Link's life >= 1 and no void-out was asked for:
        stop the ragdoll            # FUN_03359A44: RollingBody out of the world, switch off
    else:
        leave it on                 # the event that follows will deal with it
```

**Code**, and the log shows it. **Recorded**:

| Frame | |
|---|---|
| 14859 | he falls off the shield: `PlayerSlippingDown`, ragdoll on |
| 14908 | 0 hearts, `PlayerDeadWait`. The ragdoll stays on. (It was the 0-hearts half of the rule; no void-out was asked for) |
| 15115 | he eats and is alive again |
| 15135 | the pause menu closes, the terminal's event plays and ends at 15157 |
| after | `PlayerFall`, walking, gliding: `ragdoll job: yes` all the time |

### Everything that stops a ragdoll

There are seven (**Code**). In the run it was ended by loading a save (frames 16648, 35483) and by a real game over (25994):

- `PlayerSlippingDown` ending, alive and not voiding out
- the death action, which only the game-over event plays
- the two void states, `PlayerHell` and `PlayerHellNoFade`, which only the void-out event plays
- placing Link by force, for example a warp (`FUN_02D66ABC`)
- starting a new ragdoll, which stops the old one first
- **spinning too fast**: when the slowest bone passes 80 rad/s, or a picked one 120, the physics stops the ragdoll itself and
  sets every speed to 0 (`FUN_03359ABC`). This is the only one that runs every frame and does not care what state he is in

## What Link can do, and why

Each frame the physics controller picks **one** job, the first that applies (`FUN_0335C590`): climbing, shield surfing, sand
seal, ragdoll, normal. His AI is not asked. **Code**

| Seen | Why | |
|---|---|---|
| He can draw weapons and "walk" while limp | the AI runs normally; only the body belongs to the ragdoll. His walking speed goes into a body that is then moved to the ragdoll's place | **Code** |
| Shield surfing works | surfing comes before the ragdoll in the list, so the ragdoll waits while he surfs, and goes on when he stops | **Recorded** |
| He can take out the glider | gliding is an AI state with no job of its own | **Recorded** |
| Shield jump, glide, then the bow: his posture is right again | the pose is animation and comes back with a new one. The switch stays on, so it is only cosmetic | **Likely** |

This is much like the [Horse Moon Jump](MoonJumpGlitch.md): a part of Link that one state turned on stays on, because the
state was left by a path that expected somebody else to clean up.

### The glider that speeds up without end

In a ragdoll the capsule that carries Link (the soul, see [PlayerSoul.md](../Systems/PlayerSoul.md)) is sent to the rolling body every
frame: speed = distance × 30, at most 104.4 m/s (`FUN_0335B3B0`). **Code**

A normal ragdoll ends when the two are more than 3 m apart: that sets an "over" bit (`+0xB0`, bit 0x80), and
`PlayerSlippingDown` reads it and ends. In the lock that state is gone. The bit is set and **nobody reads it**, and the pull
does not look at it either, so it goes on at any distance. **Code**

The ragdoll also puts his character controller in state 3 ("flying") again every frame. In that state the usual falling
limit does not apply. **Code**

Two things happen with the glider open, and they look like one (**Recorded**, run 2):

1. **The soul flies on alone.** It glides away at a normal 3 to 9 m/s, while Link's position and model stay behind at the limp body.
   The pull back grows with the gap: gap × 30. That is the speed a meter shows when you pause: 199, 278, then 562 m/s for gaps of
   6.7, 9.3 and 18.7 m. It is what the pull asks for, not how fast he travels.
2. **Then the position runs away.** In run 2 he opened the glider again at frame 15352 with the soul 21 m away. From then on
   the gap between his position and his soul **doubled every frame**:

| Frame (run 2) | How far his position is from where he was |
|---|---|
| 15352 | 21 m |
| 15360 | 2.9 km |
| 15364 | 46 km (worked out from the doubling) |
| 15375 | 95 000 km |
| 15387, glider closed | the doubling stops |
| 15401, glider open | it goes on |
| about 15430 | too large for a number: broken |

It runs in the direction *away* from the soul, only with the glider open, and it is the same factor of 2 all the way. So this is no
speed and no limit can hold it: something adds the whole gap to the position once per frame. Run 1 ended the same way at frame 31155.

Run 4 did it again: glider open at frame 2479 with a gap of about 25 m, and 11 frames later he was 26.7 km away. That is 25 m doubled ten times.
A glide of a single frame (2614) doubled the distance exactly once, from 14 to 28 million km. **Recorded**

**What does it.** Opening the glider sets two bits in the same physics controller the ragdoll uses (`+0xB0`, bits 0x10000 and
0x40000, `FUN_0335D704`); closing it clears them (`FUN_0335D74C`). While 0x10000 is on, `FUN_03359ABC` does this every frame (**Code**):

```
Link's matrix = Link's matrix + the soul's speed x the length of a frame
```

In a normal glide the soul's speed is how fast he glides, and this only puts him where the soul is about to be. In the lock the
soul's speed is the pull, gap x 30. Times one frame (1/30 s) that is **the gap itself**. So each frame the gap is added to his
position, the gap is twice as big, and so is the next pull. That the pull's speed is the one in the body at that moment is
**Likely**: the log samples it once a frame and has it only while the pause menu is open (719.3 m/s at a gap of 24.0 m, frame 2470).

It grows with any gap, but a small one needs many frames: 1 m takes ten frames to reach 1 km.

From there the game works with broken numbers, which fits the crashes after a long flight. The crash itself is **Likely**.

With the **shield under his feet** the surf job runs instead: no pull, and he stayed within 104.4 m/s, except for one reading
of 1158 m/s as he stepped onto it (frame 30065). One long fall held 61 m/s sideways and 60 m/s down for 850 frames. **Recorded**

### What the camera follows: a point, not a body

No part of Link is where the camera is, because there is nothing there. Link has a separate **camera point** (player
`+0x1268`). `FUN_02D4E254` works it out every frame, and the camera reads only this point. **Code**

```
normal:    camera point = Link's position + a small fixed offset (crouching, swimming, riding ...)

ragdoll:   wanted offset = RollingBody's place - Link's position        # sideways only
           eased offset  = moves a limited step towards the wanted one  # player +0x1B34
           camera point  = Link's position + eased offset
           its height    = RollingBody's height, at once, not eased
```

It asks the ragdoll *switch*, not the state he is in (`FUN_02D32F64`: physics controller `+0xB0`, bits 0x40 and 0x200). Bit 0x40 goes
on with the ragdoll (`FUN_0335D224`) and off in the same routine that stops it (`FUN_03359A44`), the one the glitch skips. So in
the lock the camera does this all the time. **Code** In a normal ragdoll
RollingBody is inside Link and you see no difference. In the lock Link surfs away and RollingBody stays behind, and the point
hangs **between the two**: sideways it trails Link, in height it is RollingBody's.

The log agrees. At frame 29085 the camera looked at (-26.16 -123.50 22.56) and RollingBody was at (-26.17 -123.68 22.67). When he
surfed off at 61 m/s the camera followed sideways at nine tenths of his speed and its height stayed at -123.55. **Recorded**

The eased offset moves by **at most 0.2 m per frame, 6 m/s**. Run 2 has exactly 0.200 at frames 15375 to 15420. So the point hangs
by Link's position plus whatever it has caught up since. When he moves faster than 6 m/s it is dragged along behind him, when he is slower it
settles on RollingBody. 6 of 61 m/s is the missing tenth above. **Recorded**

Without a ragdoll the eased offset goes back to 0 with the same limited step. That is the slow drift back to Link after a load.
**Code**

Run 5 shows it plainly (**Recorded**). At frame 11088 a one-frame glide threw Link 1120 m from RollingBody. The eased offset was
carried along with him, since it is measured from Link. Then the camera point crept towards RollingBody by exactly 12.0 m every
60 frames, 0.2 m a frame: 8.9 m from Link at 11115, 100.5 m at 11595, 496 m at 13575. Its height stayed at RollingBody's
(-123.8) while Link stood at -117.3. When he came back near RollingBody (13905, 27 m) the point was 545 m off and crept back at
the same speed. The attention point was the same as the camera point in every sample.

In short: the camera aims at "Link + an offset". In a ragdoll the game wants that offset to be "where RollingBody is", but lets
it change by only 0.2 m a frame. In a normal ragdoll RollingBody is inside Link, so the offset is about 0. In the lock the ragdoll
switch stays on, so this rule is used all the time, and RollingBody is left behind wherever the lock began. So the camera point
slowly leaves Link and heads for that place, and its height is RollingBody's height at once.

**"Attention body"** is close. Every actor has an *attention position* (`+0x28C`) for the lock-on and the button prompts. It is
also only a point, with no body. Link's own routine for it (`FUN_02D4EFE4`) does nothing but copy the camera point, so the two are
always the same place, and the lock-on is measured from out there too (`FUN_03170428`). **Code**. Run 4 logged both: the same in 462 of 476
samples, all through the lock and while he ran away to 28 million km. The other 14 are in a save load, after he wakes and before
his normal routine runs again: the attention point is at his feet and the camera point 0.95 m higher. **Recorded**. The menu shows it: Player page > "Attention Point".

### Which prompts follow the attention point

Each prompt ("Talk", "Open", "Check" ...) is an *AttClient* file with a list of checks. The area checks have a switch
`FromPlayer` (in Japanese 目標側基準, "measured from the target's side"). **Code**, from the game's 163 client files:

| `FromPlayer` | The area sits on | and the game tests | Prompts that use it |
|---|---|---|---|
| false | the object (its matrix or a bone, plus the check's offset) | whether **Link's attention point** is inside it | shrine elevator (`DungeonEntranceElevator`, Boot), leaving a shrine (`WarpPoint_Remains`, Leave), doors (`Door_Open`, `SheikerInpaDoor_Open`), pulling the Master Sword, catching items stuck in trees and walls, beehives, riding Sidon |
| true | **Link's own matrix** (his position and facing, not his attention point), a fan in front of him | whether the object's attention point is inside it | talking (all 10 Talk clients), picking up, chests, mounting a horse, cooking, sleeping, praying, buying, and most others |

A prompt is never one check. Each file lists several, and **all** must pass (**Code**, from the files):

| Prompt | Checks |
|---|---|
| Shrine elevator | Screen + area on the object (radius 1.1 m) + Line |
| Leaving a shrine | Screen + area on the object (2 m) + Line |
| Door | Angle + area box on the object |
| Talking to an NPC | area on Link (2.5 m fan) + not riding + not swimming + Line of sight |
| Apple in a tree | Screen + area on the object (0.25 m) + not riding |
| Cooking | area on Link (1.5 m + 1 m fixed) + not riding + **carrying** (holding the ingredients) + Line |

How each check measures (**Code**, from the check classes; the addresses are in `scripts/botw/prompttriggers.py`):

| Check | What it compares |
|---|---|
| Area, `FromPlayer` false | Link's attention point (player +0x28C) taken into the area's frame on the object (`AttCheckArea::check` 0x035D67F0) |
| Area, `FromPlayer` true | the object's attention point taken into the area's frame on Link's matrix |
| `Line` | a ray from the object's attention point to **Link's attention point** (0x0339C0E0; a sphere cast when Radius > 0). It passes when nothing is in the way |
| `Angle` | which side of the object Link is on (the two attention points) and the way Link's **body** faces (his matrix): he must face the object within the angle (0x035DB464) |
| `Screen` | the object's attention point inside the camera's view (0x03190100) |
| riding, swimming, carrying, fire | Link's state, asked from the attention manager's player object (*0x1046CE48 +0x6AC) |

The checks run in the file's order and the first that fails ends it (0x035DFDA8). The sizes are those of the object's model
(its bounding box) unless the file sets `ForceEditModelArea`; the `Fixed` values are always added, the `Margin` ones only once
the prompt is already shown, so a prompt stays up a little past where it appears. **Code**

So a prompt can mix points. The talk fan is placed on Link's body but its `Line` check runs to his attention point; a shrine
exit tests both its area and its line against the attention point. In the lock, with the attention point trailing
RollingBody, an NPC can be inside the talk fan and still give no prompt, because the line from it to the attention point
is blocked. The World view shows all of this live, as the next paragraph says.

**Seeing it in the menu.** World view > Attention Display (Button prompts) draws every prompt within 40 m: its areas where the game
puts them, green while the tested point is inside and red when not; its line of sight (tested against the map collision
and the terrain, so actors and doors in the way are not seen); the way Link must face for an `Angle` check; and a label with
each check passed (+), failed (-) or not known (?). The label turns gold with PROMPT while the game's own list has it, so a
mismatch between the drawing and the game shows what is not modelled. Player > Select Part Move can then move the attention point
by itself (or a physics body), to try each prompt from where the lock leaves it.

### SensorForArea spinning

SensorForArea is the body that enters area triggers: four spheres up his height, with its origin at his feet. In the run it
began to turn about its origin, hit triggers while doing so, and stopped much later. **Seen** in run 1, **Recorded** in run 2.

What the code says (**Code**):

- It hangs on no bone, so the routine that places Link's other bodies skips it. Only `FUN_02D62838` moves it. Each frame it asks
  for two things: go to Link's position, and **spin 0**.
- It never asks for a direction. If the body is turned, nothing turns it back.
- The game keeps its own copy of each body's spin. `FUN_034A3BDC` compares a request with **that copy**, not with the body, and drops
  it if they are equal. The copy says 0, so "spin 0" is never passed on.

So once the real body has a spin the copy does not know of, it keeps it: nothing slows a body of this kind, and every order to
stop is thrown away as already done. The spin stays the same, so the axis does too. **Recorded**

**What starts it. Recorded** in run 2 at frame 15364, and the **Code** for it is in the physics engine:

1. Link's position ran away (see above), and the sensor was told to follow: 45 km in one frame, a speed of 1.35 million m/s
   (worked out from the doubling, the log has a sample before and after).
2. Every physics step the engine checks each body's speed and spin (`FUN_040CCB88`). If any part is over **1 000 000**, or is no number
   at all, it calls the body broken and sets **both its speed and its spin to (1, 0, 0)**. One frame earlier the speed was
   still 0.67 million, which is allowed.
3. (1, 0, 0) is harmless as a speed, 1 m/s. As a spin it is 1 turn in 6.3 seconds about the X axis. That is the single axis you saw.
   The log has exactly these numbers: the stranded sensor drifts 1 m/s along X and turns 1.00 rad/s about X, game's copy 0.
4. When Link is back at a sane place the sensor gets a new speed and follows him again. The spin is never asked for, so it stays.

It survives loading a save: at frame 16560 of run 2, well after the load, the sensor was at Link's feet and still turning.
In run 4 it began at frame 2491 and lasted through two loads, leaving the shrine, a game over in the overworld and coming back.
Link is never deleted by a load, and neither is the spin.

The other bodies are safe because they follow a bone: a new spin is worked out for them every frame.

**What ends it: loading a save in Apparatus Storage**, so that Link never falls asleep. Run 4 shows it (**Recorded**):

| Frame (run 4) | Real spin | The game's copy |
|---|---|---|
| 2491 to 11536 | (1 0 0) | (0 0 0) |
| 11245 | a save is loaded during storage; the event takes Link at 11320 | |
| 11537, the load is over, his bodies are let go | (1 0 0) | **(1 0 0)** |
| 11538 | **0** | 0 |

The game *freezes* the bodies of an actor that has to stand still, and lets them go later (`FUN_0348D708`, `FUN_034A4FA0`). **Code**

- On freezing it keeps the body's **real** speed and spin. This is the one place that reads the real one.
- On letting go it asks for them again. That request is (1 0 0), differs from the copy, and is passed on. Now the copy is right.
- One frame later the usual "spin 0" differs from the copy too, so it gets through, and the body stops.

In a normal load Link is put to sleep and placed again, and the game throws the kept values away on the way (`FUN_034C044C`,
`FUN_034A5150` sets them to 0). Letting go then asks for 0, which equals the copy, and is dropped: the spin stays. The code
for both is clear; that the sleep is what throws them away, and the stuck event what prevents it, is **Likely**.

So any other moment that freezes Link and lets him go without a reset should do it too. In run 1 it stopped by itself after
several loads during storage, which fits (**Likely**). Restarting the game certainly ends it, as all bodies are built again.

While it spins, the top of the sensor sweeps a circle of about 1.8 m around his feet. Triggers within that reach can fire although he
is standing beside them.

## How to fix it

From the list of what stops a ragdoll:

1. **Get knocked down again and stand up with at least one heart**, not in the void. The new ragdoll replaces the old one
   and ends the normal way. This needs no load.
2. **Warp.**
3. Spin very fast. This should end it on the spot, with all speed lost.
4. A real game over, or a real void-out, once no event blocks it. The game over is **Recorded** (frame 25994).
5. Load a save. **Recorded**

The trick with the shield jump and the bow repairs the posture only.

The first three were not tested.

## What to record

Run `scripts/probes/apparatus_probe.py` before step 1. Best in this order:

1. The lock itself, up to the first steps after eating.
2. Walk, draw a weapon, shield surf.
3. Glide with the shield under his feet, then take it off.
4. Glide without it, only for a few seconds. Save first: the numbers break within a second or two once the position runs away.
5. One of the fixes.

| Line | What it shows |
|---|---|
| `void-out asked for`, `hearts`, `ragdoll job` around the end of `PlayerSlippingDown` | the skipped stop |
| `new events refused` | the event that blocked the void-out |
| `STAGE RAGDOLL LOCK begins` | the ragdoll is on and no state owns it |
| `MOVE` | soul, position, model, RollingBody, camera, camera point and its eased offset, the area sensor's place and tilt; every 5 frames over 30 m/s |
| `GLIDE` | every 3 frames with the glider open: how fast he sinks and the switches behind it |
| `area sensor` | `still`, or the real spin and the game's copy of it |
| `job` | surfing taking over from the ragdoll, and giving it back |

## Addresses

| What | Where |
|---|---|
| Physics controller | player `+0x1328`; `+0xB0` bit 0x2000 ragdoll on, 0x80 over, 0x400000 spun too fast |
| RollingBody | controller `+0x10` |
| Camera point | player `+0x1268`, eased offset `+0x1B34`, worked out in `FUN_02D4E254`, read by `FUN_02D3C9D4` |
| Attention position | actor `+0x28C` |
| SensorForArea | moved by `FUN_02D62838`, `FUN_0348A4BC`; spin request `FUN_034A3BDC`, the copy at (body `+0x80`) `+0x38`, the real one at (body `+0x5C`) `+0x1C0`; copied over in `FUN_03488D08`; the engine's check `FUN_040CCB88`, limit `0x1047FFF0` |
| Glider on / off | `FUN_0335D704` / `FUN_0335D74C`, controller `+0xB0` bits 0x10000, 0x40000; his matrix is moved in `FUN_03359ABC` |
| Freeze a body / drop what was kept | `FUN_0348D708`, `FUN_034A4FA0` / `FUN_0348D9CC`, `FUN_034A5150`; kept speed and spin at (body `+0x80`) `+0x10`, `+0x1C` |
| Start / stop / every frame / spin check | `FUN_0335C990` / `FUN_03359A44` / `FUN_0335B3B0` / `FUN_03359ABC` |
| Which job runs | `FUN_0335C590` |
| `PlayerSlippingDown` ends | `0x03349988` |
| Void-out asked for | player `+0x8E4`, bit 0x100 |
| Death state | enter `0x02D03878`, frame `0x02D04760`, asks for `Demo006_0` with `FUN_02DDFCBC` |
| Void states | `PlayerHell` frame `0x02C96B14`, `PlayerHellStartWait` frame `0x02C986D4` |

See also [RagdollGlitch.md](RagdollGlitch.md) for how a normal ragdoll works.
