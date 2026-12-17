# Speed caps: how fast Link can move and spin in each state

Breath of the Wild, Wii U, USA v208 (U-King.rpx). Read this with [PlayerSoul.md](PlayerSoul.md), which explains the soul,
the actor and the ragdoll.

| Mark | Meaning |
|---|---|
| **Code** | read in Ghidra |
| **File** | from the game's parameter files |
| **Recorded** | measured in a probe log: the speed cap run (10,732 frames, 2026-12-10) or moon jump run 8 (same day) |
| **Expected** | worked out from the code, not seen in a log yet |

1 m a frame = 30 m/s = 108 km/h, at 30 frames a second.

## Short answers

- **Link snaps out of a ragdoll at 86 m/s when he falls** (310 km/h). Recorded twice. Sideways it is about 90 m/s (3 m a
  frame), straight up about 94.5 m/s.
- **The snap costs him his speed.** One frame later he is at about 1 m/s.
- It is not a speed check. The game checks a **distance of 3.0 m**, and the speed follows from it.
- **No state is faster than 104.4 m/s**, because the soul itself is not. Most states have no lower limit of their own.
- **Falling stops at 60 m/s**, except in a ragdoll, where that limit is switched off.
- **Shield surfing on the ground stops at 17.4 m/s.** In the air the board may go faster than the soul.
- **Spin:** bodies stop at 202.8 rad/s, but a ragdoll is ended when all its bones spin faster than 80 rad/s.

## 1. The ragdoll snap

### The rule

Every frame of a ragdoll: **Code**

1. The soul is sent to `RollingBody` (the capsule that rolls on the ground), 0.35 m lower. It arrives one frame late.
2. The game measures from the soul, 0.5 m up, to `RollingBody`.
3. **More than 3.0 m: the ragdoll is over.**

So the distance is what he moves in one frame, with 0.15 m added or taken away by the two heights:

| Direction | 30 frames a second | 20 frames a second |
|---|---|---|
| sideways | **89.9 m/s** | 59.9 m/s |
| straight down | **85.5 m/s** (recorded: 86) | 57.0 m/s |
| straight up | **94.5 m/s** | 63.0 m/s |

The formula: `speed = (0.15 x up + sqrt(9 - 0.0225 + (0.15 x up)^2)) / frame time`, where `up` is 1 for straight up and -1 for
straight down. The 20 frames column holds if the game makes its time step longer when it runs slower.

### How sure this is

| Check | Result |
|---|---|
| The 3 m rule, in 189 ragdolls | **Recorded.** 126 have their last frame in the log. Every one was over 3 m then, the closest 3.08 m |
| Ragdolls that went on | **Recorded.** Never over 2.72 m, with two exceptions (below) |
| The soul is one frame late and a little lower | **Recorded.** 0.31 m below where the ragdoll was one frame earlier. The code says 0.35 |
| **The speed, falling** | **Recorded, twice** (table below). The formula said 85.7 m/s for that direction |
| The speed, sideways and up | **Expected.** The same formula, but no ragdoll got there |

The two falls that were cancelled by speed alone, with `RollingBody` read directly:

| | Fall 1 | Fall 2 |
|---|---|---|
| Last frame that was still fine | 85.7 m/s, 2.98 m | 85.9 m/s, 2.99 m |
| Next frame | **86.2 m/s, 3.00 m** | **86.4 m/s, 3.01 m** |
| The frame after | ragdoll over, soul 85.7 m/s | ragdoll over, soul 85.8 m/s |
| One more frame | **1.0 m/s** | **1.0 m/s** |
| How long he had been a ragdoll | 203 frames, some of them paused | 145 frames |

A falling ragdoll gains 0.52 m/s every frame, with no limit on the way. From a standstill that is about 165 frames (5.5 s) and
**about 240 m of falling** until he snaps out.

The exceptions in run 8: one frame at 3.40 m (41804), and one whole ragdoll (44478 to 44548) that went on for 70 frames at 5 to 15 m. The log
shows his model, not `RollingBody`, and the rule uses `RollingBody`. If the two had come apart, both would fit. In the speed cap run, which
reads `RollingBody` itself, there was no exception in 1,319 ragdoll frames.

### Why it is rare

A ragdoll starts with the speed he had, but cut down first: **Code** (`FUN_0335C990`)

| At the start | Cut to |
|---|---|
| sideways | 60 m/s |
| up | 50 m/s |
| down | 100 m/s |
| spin from the hit | 35 rad/s |

The push of the hit comes on top of that. **Recorded:** two ragdolls were at 92.8 and 96.5 m/s in their second frame, over the limit,
and **were not cancelled**. The soul starts right at him and needs about five frames to fall a full frame behind. By then he had slowed to
82 m/s, 2.70 m away. So a fast start is not enough; he has to be that fast a few frames later, and a long fall does that.

### What happens to his speed

| It ended by | His speed afterwards |
|---|---|
| the 3 m rule | **lost.** It lasts for one more frame, then about 1 m/s. **Recorded** in both falls, and in 103 of 126 ragdolls of run 8. The other 23 still moved faster than 10 m/s; many of them were hit again within a few frames. Which code stops him was not traced |
| opening the paraglider | **partly kept.** 63.8 m/s became 30.3 one frame later, 55.4 became 24.8 four frames later. **Recorded** |
| spinning too fast | **gone.** The soul and every bone are set to 0 |
| the normal end (slow for 1 s) | he was slow already |

## 2. Speed limits per state

The physics controller does one job a frame. The job decides which bodies matter.

| State | Body that leads | Limit | Extra limit |
|---|---|---|---|
| On foot, jumping, crouching, swimming, gliding | soul | **104.4 m/s** **Code, recorded** | - |
| Falling | soul | 104.4 m/s | **60 m/s downwards** **Code, recorded** (exactly 60.0 for 75 frames) |
| Climbing | soul | 104.4 m/s | `ClimbBody` 202.8 **Code** |
| Ragdoll | `RollingBody` | **104.4 m/s** **File, recorded** | **86 m/s falling, about 90 sideways: it is cancelled.** No falling limit |
| Ragdoll, the bones | 15 bones | 202.8 m/s **Recorded** | - |
| Shield surf, on the ground | the board | **17.4 m/s** (60 km/h) **Code, recorded** | the soul follows it |
| Shield surf, in the air | the board | 145.5 m/s (500 km/h) **Code, recorded** | 104.4 m/s: the soul cannot follow faster **Recorded** |
| Sand seal | its board | 22.6 m/s (80 km/h) **Code** | - |
| Riding a horse | the horse's own controller | 104.4 m/s **Code** | the soul hangs on the saddle |
| Teleport, warp | - | no limit | not a speed |

- **Odd numbers:** Havok stores a limit in one byte, so only some values exist. The game's number is rounded up to the next one:
  100 becomes 104.375, 60 km/h becomes 17.36 m/s, 200 becomes 202.8.
- **The limit is for the whole speed.** 104 m/s sideways leaves nothing for falling.
- **Landing on the shield** switches the board from 145.5 to 17.4 at once, so the speed is cut in that frame. **Recorded:** he fell at 60 m/s,
  touched the ground, was cut to 17.4 and became a ragdoll at 17.6 m/s.
- **The fastest flight in the log** was a surf: the board at its 145.5 m/s limit (with its spin at the limit too), and the soul at
  104.4 m/s for 73 frames, about 250 m. Opening the paraglider out of a surf kept the speed: 37.9 m/s, and 37.6 m/s 22 frames later.
- **A hit** can put the soul at 104.4 m/s for one frame. **Recorded** four times
- **The falling limit** is only for the downward part. He can do 60 down and 85 sideways together.

### The speeds the actions ask for

These are not caps on his body. An action stops speeding him up at this number, but a push can take him past it.
**File** (m a frame; the column is x 30)

| Action | Asks for at most |
|---|---|
| Crouch walk (`PlayerSquatMove`) | 2.1 m/s |
| Swimming / swim dash (`PlayerSwimMove`) | 1.6 / 2.3 m/s |
| Side step (`PlayerSideStep`) | 5.4 m/s |
| Paraglider, fast (`PlayerParashawlGlide`) | 10.5 m/s |
| Sliding, forwards / backwards (`PlayerSlide`) | 3 / 12 m/s |
| Shield surf push (`PlayerShieldRideMove`) | 12 m/s |
| Thrown by a hit (`PlayerDamage`, `PlayerMiddleDamage`) | 30 m/s |
| Thrown by a big hit (`PlayerLargeDamage`) | 15.8 to 30 m/s, by weapon |

The files come from a dump that may be another version of the game, so treat these as a guide.

## 3. Spin limits per state

| State | Body | Limit |
|---|---|---|
| Normal, climbing, falling | soul | 202.8 rad/s **Code, recorded**. It hardly matters: his actions turn him, not his spin |
| Ragdoll, first 2 or 3 frames | soul | at 202.8 rad/s in almost every ragdoll: it is turned to face the way he rolls **Recorded** |
| Ragdoll | `RollingBody` | **44 rad/s** **File, recorded** |
| Ragdoll | each bone | 202.8 rad/s **Recorded** |
| Ragdoll | all bones together | **over 80 rad/s it is ended** **Code** |
| Ragdoll, at the start | the spin from the hit | 35 rad/s **Code** |
| Shield surf | the board | 202.8 rad/s, 387 degrees a frame **Recorded** |

### The second ragdoll cut-off

`FUN_03359ABC` looks at all 15 bones every frame and ends the ragdoll if either is true: **Code**

| Test | Limit |
|---|---|
| the slowest-turning bone | over 80 rad/s |
| one picked bone | over 120 rad/s |

In the log the slowest bone never turned faster than 19 rad/s, so this cut-off is far away in normal play.

The second test looks like a mistake by the developers. It picks a bone by comparing its **speed** in m/s, but then keeps its **spin**.
It was probably meant to end a ragdoll whose slowest bone moves faster than 120 m/s. As it is, **flying fast never triggers this
check; only spinning does.** It also ends the ragdoll if the physics of its joints breaks down.

## 4. The probe

`scripts/probes/speed_cap_probe.py` only reads. Run it and play.

| Where | What it shows |
|---|---|
| On screen | his state, speed and spin against the live limits, and in red what is capped |
| Log, top | a table per state: fastest speed, fastest spin, fastest fall, and how many frames a limit held him |
| `CAPPED` | which limit, and for how many frames |
| `LIMIT` | the game changed a limit (surf: ground or air) |
| `RAGDOLL` | every frame: speed, distance to the soul, the speed that would cancel it. Then why it ended, and his speed for the next 12 frames |
| `FAST` | his speed sideways and up or down, every 5 frames while he is over 60 m/s |

The log is `botw/speed_cap.txt` in the scripting data folder.

Still missing in the log: a ragdoll cancelled while flying sideways (about 90 m/s), and a sand seal.

## 5. Open points

- The snap speed sideways and upwards is worked out, not measured. The same rule was measured falling, so it should hold.
- The sand seal limit (22.6) is from the code and has not been read in the game.
- Whether the time step gets longer below 30 frames a second. In the log it was 25 to 36 ms, nearly always 33, so there was no slow
  stretch to test it.
- Which code takes his speed away after the snap.
- What the two exceptions in run 8 were.
- Three ragdolls were switched off while the action `PlayerSlippingDown` went on, up to 76 frames. The reason was not found.

## 6. Where it is in memory

| Where | What |
|---|---|
| Havok body `+0x19A` / `+0x19B` | its speed / spin limit, one byte each. Table to decode: `0x103FEB30` |
| Havok body `+0x1B0` / `+0x1C0` | its speed (m/s) / spin (rad/s) |
| controller `+0xD4`, `+0x4C` | falling limit (60), and which way is down |
| `player +0x1328` | physics controller ("ctrl") |
| `ctrl +0x10` / `+0x14` | `RollingBody` / first of the 15 bones (0x2B0 apart) |
| `ctrl +0x68` `+0x34` bit 1 | climbing |
| `ctrl +0x6C` `+0x5C` bits 0 / 1 | surfing / the board touches something |
| `ctrl +0x70` `+0x44` bit 0 | sand seal |
| `ctrl +0xB0` | `0x2000` ragdoll, `0x80` over, `0x400000` spun too fast |
| `*(0x1047C3D8) +0x44` | the time step in seconds |

| Function | What |
|---|---|
| `FUN_0335C590` | picks the job of the frame |
| `FUN_0335C990` | ragdoll start, with the cuts |
| `FUN_033492DC` | sends the soul to `RollingBody` - 0.35 m |
| `FUN_0335B9F0` | the 3 m test |
| `FUN_03359ABC` | the spin test |
| `FUN_0344CECC` | the controller's step, with the falling limit |
| `FUN_02D5A5A4` | sets the falling limit to 60 |
| `FUN_0348C418` / `FUN_0348C4A0` | set a body's speed / spin limit |
| `FUN_03361D94` | surf tick: 60 km/h touching, 500 km/h not |
| `FUN_033637F8` | sand seal tick: 80 km/h |

Reader: `scripts/botw/speedcap.py`.
