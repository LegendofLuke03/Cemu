# The Player Soul: Link's physics body

Breath of the Wild, Wii U, USA v208 (U-King.rpx). Addresses are guest addresses in that executable or in guest memory.
"Soul" is the players' name for Link's main physics body, the body of his character controller. "Actor" is his own
position (`player +0x1F8`), the one his model, shadow and most checks use.

| Mark | Meaning |
|---|---|
| **Code** | read in Ghidra |
| **Recorded** | measured in a probe log (run 8, 2026-12-10, guards at Kakariko, unless it says otherwise) |
| **Likely** | fits both, but a step is a guess |
| **Unknown** | not found |

Speeds: 1 m per frame = 30 m/s, at 30 frames a second.

## Short answers

- **Shape:** an eight-sided post, 0.7 m wide and 1.8 m tall, with a pointed foot and a nearly flat roof.
- **What keeps them together:** on foot, the actor is copied from the soul every frame, not the other way round. There is
  no distance limit. On a horse, a physics joint also ties the soul to the saddle. In the two-horse glitch the actor stays
  at the saddle and the two drift apart, 746 m at most in run 8.
- **What pulls them together again:** code that gives the soul the speed needed to reach a target in one frame
  (distance x 30), cut to the soul's speed limit. In the glitch, **likely** also a joint to the saddle that getting off
  forgot to remove (part 2).
- **Speed limit:** 104.375 m/s (375.75 km/h, 3.48 m a frame).
- **Why going fast cancels a ragdoll:** the ragdoll ends when it is more than **3 m** from the soul. The soul trails it by
  a frame, so about 90 m/s is enough (86 m/s when falling, recorded). He loses his speed in the next frame.
- **Why a surf pull leaves speed behind:** the pull sets a real speed and nothing takes it back. Stop the pull in the air
  and he keeps flying at that speed.

## 1. The shape

**Code**, from `CharacterPrismShape` and `Player_Link.bphysics`. The game builds 18 points:

```
        top            (0, 1.8, 0)           1 point
     ___/ \___
    |         |        upper ring, y 1.6     8 points, 0.35 m from the middle, every 45 degrees
    |         |
    |         |        eight flat sides
    |         |
    |_       _|        lower ring, y 0.5     8 points
      \     /
       \   /
        \ /            bottom (0, 0, 0)      1 point: he stands on this tip
```

| Form (`+0x1E0`) | Lower ring | Upper ring | Top | Used |
|---|---|---|---|---|
| 0 Standing | 0.5 m | 1.6 m | 1.8 m | the normal one |
| 1 Crouching | 0.5 m | 1.0 m | 1.1 m | crouching, **and the knock-down ragdoll** (below) |
| 2 Climbing | 0.5 m | 1.2 m | 1.3 m | made for climbing |

- All three are 0.7 m wide from corner to corner and weigh 200 (the file's `mass`).
- The pointed foot lets him step over edges: up to 0.5 m his body is a cone.
- Havok keeps the points slightly inside and adds a rounding margin, so its own box reads 0.66 x 1.74 m.
- It has no arms, no shield and no weapon. Being hit uses other bodies: `TgtChemical` (a cylinder, 0.3 m radius, 1.6 m)
  and the target capsules on his bones.
- Two other bodies stand in for it: `RollingBody`, a small capsule (0.2 m radius), in a ragdoll, and `SurfingBody` /
  `SurfingCharacter` (a 0.55 m capsule) on the shield.

### A ragdoll makes it small

**Code.** The game has no separate form for a ragdoll. It uses the Crouching one, so the body drops from 1.8 m to 1.1 m. The
file calls the form `Crouching`, but that is only its name: Link is not put into the crouch action.

| Action | Form |
|---|---|
| `PlayerLargeDamage` (hit hard, before the ragdoll) | Crouching when it starts, Standing when it ends |
| `PlayerSlippingDown` (the ragdoll) | Crouching when it starts, Standing when it ends |
| `PlayerLargeDamageUp` (getting up) | Crouching when it starts, Standing when it ends |
| `PlayerSquatWait`, `PlayerSquatMove`, `PlayerSquatDamage` (real crouching) | the same |
| `PlayerElectric`, `PlayerIce` (shocked, frozen), `PlayerFrontRoll`, `PlayerSuperJumpCharge` | the same |

- The ragdoll of a death (`PlayerDead`) does not change the form: no call for it was found.
- Only the height changes. It stays upright and 0.7 m wide; it does not tip over or curl up with him.
- What really rolls on the ground is `RollingBody`, the small capsule. The soul is kept at it, a little lower.
- The numbers are in `player +0x1700` (Standing) and `+0x1704` (Crouching), looked up by name when he is loaded. Each action
  passes one of them to `FUN_0344A830` when it starts and when it ends.

**In the menu:** Player page, "Soul (physics body vs model)". It draws this exact shape, in the form in use, with its
sizes read live and turned the way the body is turned. An arrow shows where it goes in 0.1 s, red from 90 m/s. The label
and the left column give its speed against the limit. Turn on "player page shapes" (filled) to see it solid. "Link
character controller" draws the same three posts at the *actor*, so with both on you see the gap between them.

## 2. How they stay together

### Normal play

1. An action (walk, jump, glide) asks the controller for a speed.
2. Havok moves the soul and stops it at walls and floors.
3. `FUN_0379DD70` copies the soul's matrix into the actor. His speed (`+0x25C`) comes from the soul too. **Code**

So the soul leads and the actor follows, at most one frame behind. Nothing checks that they match, because
normally they cannot differ.

### On a horse: the joint

While he rides, the saddle leads. `FUN_02D4775C` sets up two things: **Code**

| What | Where | Does |
|---|---|---|
| The saddle bind | `player +0x328` | puts his model on the saddle |
| A Havok joint between the soul and his body `Riding` (20 kg, no gravity) | ride link (`player +0x1F74`) `+0x1E8`; `Riding` at `+0x1EC` | holds the soul at the saddle. It breaks only at a force of 1,000,000, so in practice never |

Getting off (`FUN_02D474F0`) removes both, **but only if the bind is marked "bound"**.

### In the two-horse glitch

The mark says "not bound" (docs/BotW/Glitches/MoonJumpGlitch.md, part 5), so getting off removes neither the bind nor the joint. The
actor stays at the saddle, while his actions go on driving the soul. **Code and recorded**

| What happens | Recorded |
|---|---|
| Distance has no limit | 746 m at frame 25440 |
| Nothing pulls him back while standing or falling | Distance grows or shrinks only by the soul's own speed |
| The model changes sides | After landing or a side step: at the soul. After walking, lock-on or surfing: at the actor |
| Hits and water act at the actor | Parts 5 to 7 of docs/BotW/Glitches/MoonJumpGlitch.md |

### What moves the soul towards something

| Way | Function | What happens |
|---|---|---|
| **Pull** | `FUN_0344B168` (point), `FUN_0344B07C` (matrix), `FUN_033615A0` (surfing) | speed = distance x 30. It should arrive next frame. **Walls still stop it, and the speed is real** |
| **Teleport** | `FUN_0344B8E4`, `FUN_0344B964` | placed at once. No speed is made |

A pull over 5 cm is a speed of 1.5 m/s. Over 3.48 m it reaches the limit, and from there every frame is 3.48 m, however
far away the target is.

The controller (`FUN_0335C590`) does only one job a frame: climbing, surfing, ragdoll, or normal. Who leads depends on it:

| Job | Leads | Follows |
|---|---|---|
| Normal | soul | actor |
| Surfing | board | soul, by a pull |
| Ragdoll | ragdoll (`RollingBody`) | soul, by a pull |

There is one safety net in the normal job: if something stands between the soul and a saved point less than 20 m away, he is
teleported back there with no speed (`FUN_0335BF9C`). Further than 20 m it does nothing. **Code**

### The pull with no ragdoll and no shield

**Recorded.** In the split state, the soul was twice pulled straight at the actor, each time after it touched the ground:

| Frames | Action | What it did |
|---|---|---|
| 46932 to 46945 | `PlayerMove` | touches the ground, next frame 3.48 m straight at the actor and off the ground, lands, again: 7 times, 24 m closer |
| 31814 to 31890 | `PlayerLandDamage` | about 104 m/s towards the actor for long stretches: from 139 m to 10 m |

Both start when the model jumps from the soul back to the actor.

**Likely: the leftover joint.** It is the only thing found that ties the soul to the saddle without an action asking for
it. Pulling a body 150 m to its joint gives the full 104 m/s, straight at the target, which is what the log shows.
**Unknown:** why it acts only now and then. Most of the time the soul moves freely, so the joint must be out of the world or
not working then. The probe now logs this: `saddle joint in the world` and the place of `Riding`.

## 3. Speed limits

| What | Limit | Where |
|---|---|---|
| **Soul** | **104.375 m/s**, 3.48 m a frame | `FUN_03448D34` asks Havok for 100; it stores limits in one byte (`0x75`), which reads back as 104.375. **Code, recorded** (3.45 to 3.49 m a frame) |
| `RollingBody` | 104.375 m/s | the file |
| Ragdoll bones and his other bodies | 202.8 m/s | the file (200) |
| Surf bodies | 17.4 m/s on the ground, 145.5 in the air | `FUN_03361D94`: 60 and 500 km/h. **Code** |
| Falling | 60 m/s, not in a ragdoll | `controller +0xD4`. **Code, recorded** |
| Start of a ragdoll | 60 m/s sideways, 50 up, 100 down, spin 35 rad/s | `FUN_0335C990`. **Code** |

- Every state in one place, with the spin limits: [SpeedCap.md](SpeedCap.md).
- The limit is for the whole speed, not for each direction.
- It cuts every pull. A soul 150 m away does not arrive in one frame; it flies there at 104 m/s in about 1.4 s.
- A teleport is not a speed and has no limit.
- Single steps of 4 to 5.1 m also appear in the log. **Likely** the game's longer time step when it runs below 30 frames
  a second: 104.375 m/s at 20 frames a second is 5.2 m.

## 4. Why going too fast cancels a ragdoll

While he is a ragdoll (`PlayerSlippingDown`), the bones move freely and the soul follows. `FUN_0335B3B0` does this
every frame, then `FUN_0335C590` checks the result. **Code**

1. Pull the soul to the ragdoll (its `RollingBody`, 0.35 m lower): distance x 30, at most 104.375 m/s.
2. Measure from the soul (0.5 m up) to the ragdoll's `RollingBody` (`FUN_0335B9F0`).
3. **More than 3.0 m: the ragdoll is over.** It is also over if a wall or floor is between them.

The check is there so that the soul is not lost behind a wall. But the soul is always one frame late, so a fast ragdoll
fails it in open air:

| Frames a second | Ragdoll speed that makes a 3 m gap |
|---|---|
| 30 | 90 m/s |
| 20 | 60 m/s |

That is for moving sideways. Falling it is 85.5 m/s and rising 94.5 m/s; how this was checked is in
[SpeedCap.md](SpeedCap.md), part 1. Above 104 m/s the soul cannot catch up at all.

**In the split state it fails at once.** The ragdoll starts at the actor, the soul is somewhere else, so the gap is over
3 m from the first frame:

| Distance when the ragdoll started | Ragdolls | How long they lasted |
|---|---|---|
| over 3 m | 136 | **125 of them 2 or 3 frames**, the others 27 to 96 |
| 3 m or less | 53 | mostly 27 to 122 frames |

In those 2 or 3 frames the soul is still pulled. Each one brings it about 6 to 8 m closer at full speed. Example:

| Frame | Distance | |
|---|---|---|
| 41689 | 53.9 m | ragdoll starts |
| 41690 | 52.1 m | pulled, 104 m/s |
| 41691 | 48.6 m | pulled, 104 m/s straight at him; ragdoll cancelled |
| 41698 | 37.8 m | hit again in this frame, so it does not show what speed was left |

### The normal end, and a second cut-off

- **Normal end:** rolling slower than 5 km/h (10 km/h after the first 5 seconds) for 1 second, or 1 second in water.
  **Code**
- **Spinning too fast:** if even the slowest-turning bone turns faster than about 80 rad/s, the game treats the ragdoll as broken
  (`FUN_03359ABC`). It stops every bone **and the soul**, and ends the ragdoll. This one loses the speed. **Code**,
  not seen in a log. Flying fast does not trigger it, only spinning.

## 5. Shield surfing: the pull, and keeping its speed

**Code:**

1. **Start** (`FUN_03362574`): the board is placed at the soul and given the soul's speed. So speed he already has goes
   into the surf.
2. **Every frame** (`FUN_03361D94`, `FUN_033615A0`):
   `soul speed = (board - soul) x 30 + board speed`, cut to 104.375 m/s.
3. **Proper end** (`FUN_033628AC`): the soul is teleported to the board and gets the board's speed. After a crash, none.

The first part of step 2 is meant to close a gap of a few centimetres. A gap of metres gives the full 104 m/s.

**Recorded:**

| Frames | Distance | |
|---|---|---|
| 21232 to 21240 | 12.1 to 0.1 m | in the air on the shield, 45 m/s on average, straight at the actor |
| 15938 to 15945 | 13.3 to 0.1 m | the same, 57 m/s |
| 46948 to 46951 | 151.7 to 144.6 m | jump and surf start: one full step of 3.45 m each, then the pull stops and it stays at 144.8 m |

In the first two the soul ends exactly at the actor. Step 1 puts the board at the soul, not at the actor, so the
surfing code alone does not explain why they go there. **Likely** the leftover joint from part 2 pulls the soul, with
the board, to the saddle. Step 2 alone only keeps the soul on the board.

### Why interrupting it keeps the speed

- A pull changes the soul's speed. It does not place the soul. Havok keeps a body's speed until something changes it.
- Arriving takes the speed away again: the last pull is a short one, so it is slow.
- If surfing stops **before** it arrives, the last pull was a long one, and that speed stays.
- **In the air** nothing removes it. He keeps flying towards the actor, and past it. Example (speed cap
  run): from a surf into the paraglider at 37.9 m/s, still 37.6 m/s 22 frames later.
- **On the ground** it is gone within a frame or two. After each 104 m/s step in 46932 to 46945, the next frame was
  5 to 15 m/s.

**A cancelled ragdoll does not work that way.** An earlier version of this page said it did. The logs show the speed for one more
frame, then about 1 m/s ([SpeedCap.md](SpeedCap.md), part 1). Opening the paraglider during the ragdoll keeps about half.

| To keep the speed | To lose it |
|---|---|
| Be in the air when the pull stops | Touch the ground |
| Stop it more than 3.48 m from the target (full speed) | Let it arrive |
| End it by another action, such as the paraglider | Crash on the board, or be put back by a teleport |

The speed points at the target at the moment of the pull. Further away does not mean faster than 104.375 m/s.

## 6. Open points

- Whether the leftover joint is what pulls the soul to the actor while walking, after a hard landing and while surfing, and
  when it works. One run with the new probe should show it: `saddle joint in the world` should turn on when a pull starts.
- Which step puts the actor back at the saddle. The copy from the soul still runs: the check in front of it
  (`FUN_02D67CF4`, vtable `+0xB3C` = `0x02D79B00`) always says "copy".
- Steps far over the limit in one frame: 10.4 m at 42980, 8.7 m at 45916, 6.7 m at 23446. **Likely** small teleports.
- The new drawing has passed its tests, but has not been checked in the game yet.

## 7. Memory

| Where | What |
|---|---|
| `player +0x3A0` -> `+0x50` | character controller ("cc") |
| `cc +0x4` | its body; `cc +0x230` instead while bit 16 of `cc +0xE8` is set |
| Havok body `+0xF0` / `+0x120` / `+0x1B0` | rotation / position / speed (m/s); `+0x8` = 0 while out of the world |
| `cc +0x18` -> `{count, forms}` | forms of 0x24 bytes; form `+0x4` -> shape: `+0x8` radius, `+0xC` lower ring, `+0x10` upper ring, `+0x14` top |
| `cc +0x1E0` | form in use |
| `cc +0x1E4` | its final speed (m/s) |
| `player +0x1F74` `+0x1E8` / `+0x1EC` / `+0x1F8` | saddle joint (`+0x24` bit 0: in the world) / body `Riding` / marks, bit 0 "bound" |
| `player +0x1328` | physics controller ("ctrl"); `+0x8` the same cc, `+0x6C` surf object, `+0x80` matrix for the actor |
| `ctrl +0xB0` | flags: `0x2000` ragdoll, `0x80` ragdoll over, `0x800000` check the saved point |
| `ctrl +0x168` to `+0x178` | ragdoll end: 5 s, 10 km/h, 5 km/h, 1 s, 1 s in water |
| `ctrl +0x184`, `+0x198` | saved points for the 3 m test and the 20 m safety net |

| Function | What |
|---|---|
| `FUN_0379DD70`, `FUN_02D67CF4` | copy soul to actor; Link's own version |
| `FUN_0344B168` / `FUN_0344B07C` | pull to a point / a matrix |
| `FUN_0344B8E4` / `FUN_0344B964` | teleport to a point / a matrix |
| `FUN_0344A890` / `FUN_0344AE90` | get / set its speed |
| `FUN_0344A898` | state: 0 ground, 1 air, 2 sliding, 3 flying (ragdoll) |
| `FUN_0344A830` | change the form |
| `FUN_0344CECC` | the controller's own step |
| `FUN_02D4775C` / `FUN_02D474F0` | saddle bind and joint: add / remove |
| `FUN_0335C590` | one controller tick |
| `FUN_0335C990`, `FUN_0335B3B0`, `FUN_0335B9F0` | ragdoll start, tick, 3 m test |
| `FUN_03362574`, `FUN_03361D94`, `FUN_033628AC` | surf start, tick, end |

Tool: `scripts/botw/soul.py`, shape in `scripts/botw/charprism.py`. Log: `moon_jump_run8.txt` (kept outside this repository).
