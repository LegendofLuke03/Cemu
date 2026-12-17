# The Rotation Bug (Boomerang Curse, Lizalfos Curse, Hinox Curse)

Breath of the Wild, Wii U, USA v208 (U-King.rpx). Addresses are guest addresses in that executable or in guest memory.
A frame is one 30 fps game frame.

How sure each part is:

| Mark | Meaning |
|---|---|
| **Seen** | what you see in game |
| **Code** | read from the game's code (Ghidra) or the Switch decomp |
| **Recorded** | in a probe log, from this glitch or another one |
| **Likely** | fits everything seen and the code read so far, but not recorded yet |
| **Untested** | an idea to check with the probe |

Run 6 found where the curse is kept: [Run 6](#run-6-2026-12-12-where-the-curse-is-kept). Run 9 recorded how it
starts: [Run 9](#run-9-2026-12-12-how-it-starts). Run 11 caught the value that breaks:
[Run 11](#run-11-2026-12-12-the-value-that-breaks). Curse Link starts it by hand:
[Curse Link](#curse-link-2026-12-12-the-curse-made-by-hand). Run 1 (2026-12-12)
recorded the shaking and the east slide. Runs 2 and 3 the same day recorded the Keh Namut
entrance elevator being cursed (by Link with a bomb, and by a pushed bomb) and sliding off: see
[Run 1](#run-1-2026-12-12), [Run 2](#run-2-2026-12-12) and [Run 3](#run-3-2026-12-12). Neither recorded
the start (the boomerang at the water's edge): run 2 began with the objects already cursed.

## What you see

1. **Setup (Seen).** Inside a `BoxWater` (a box-shaped water volume), with some other object underwater, throw a spinning
   boomerang at the bottom of the water.
2. **The boomerang locks up (Seen).** When it touches the edge of the box it seems to stop in place and keeps turning in an
   odd, steady way.
3. **It spreads (Seen).** If it touches something solid that is also in the water, such as a weapon or a chest, that
   object starts to shake, and so does the boomerang. A shaking object passes the shaking on to what it touches. Link
   shakes too if he touches a shaking remote bomb.
4. **The end state (Seen).** A shaking object that touches an object which normally does not move, such as a shrine door,
   makes that object slide due east at a steady speed and turn about its own axis in a fixed way. Objects that move
   freely anyway only seem to shake.
5. **Other versions (Seen on Switch only).**
   - *Lizalfos Curse*: needs no water. Push a sleeping Lizalfos off the vertical pillar it was placed on without waking
     it.
   - *Hinox Curse*: when a cursed Hinox hits Link, his bones end up in wild positions.

   Both behave like the Boomerang Curse once started. On the Wii U only the Boomerang Curse is known to work.

## Short version

The last step is already understood; the start is not.

- **The end: the physics engine's emergency stop (Code, Recorded in another glitch).** Every physics step, Havok checks
  each body's speed and spin (`FUN_040CCB88`). If any part of either is over 1,000,000, or is not a number at all, the
  body is treated as broken and **both its speed and its spin are set to (1, 0, 0)**. The limit is the float at
  `0x1047FFF0`. [RagdollLock.md](RagdollLock.md) recorded this exact reset on Link's SensorForArea body: it then drifted
  1 m/s along X and turned 1.00 rad/s about X.
  - In BotW's world, +X is **east**. So a reset body drifts due east at 1 m/s and turns about the east-west axis
    through its own centre at 1 rad/s, a full turn every 6.3 s. That is the shrine door.
  - **Why only some objects keep it (Likely).** A body that nothing else gives a speed to keeps (1, 0, 0) for good:
    a door waiting for its event, or a body the game only places when something happens. The SensorForArea in
    RagdollLock.md is a recorded example. A body that moves freely gets gravity, contacts and water drag on the very
    next step, so the (1, 0, 0) is gone at once and you only see the shake.
- **The shaking: one-frame resets, over and over (Recorded in run 1).** A remote bomb lying still was reset to
  (1, 0, 0) for single frames, 13 times, each time stopped again the next frame. Each reset moves it 3.3 cm east and
  turns it 2° about the east-west axis before it is stopped: that is the shake. The bad value is **not a number** in the
  speed and spin only; position, orientation and inertia stayed sound in every body logged.
- **What keeps making those values (Likely, revised after run 1).** No body logged was itself broken, so the first idea
  below (a body with a broken orientation or inertia) is not what run 1 shows. Something keeps computing "not a number"
  for bodies that touch, fresh each time. The idea as first written:
  - Havok works out contacts from both bodies' position, orientation, inverse inertia and mass. If one of those is not
    a number, or absurd (an orientation that is no longer a rotation, an inverse inertia of 0 or of millions), the
    contact gives the other body an absurd or non-number push.
  - The check above resets that body to (1, 0, 0). The next step the contact is still there, so it gets pushed again
    and reset again: every step brings a new push and a new reset, and that is the shake.
  - Each body that gets a non-number push can be broken in the same way, so the problem travels through contacts:
    boomerang to chest, bomb to Link, chest to door.
- **The start: the boomerang at the water's edge (Untested).** What breaks the boomerang first is the open question.
  The code read so far says this about water:
  - **Water is a body (Code).** A BoxWater is a rigid body in the contact layer `EntityWater`
    (`physRigidBodyBoxWater`, `physDefines.h` in the Switch decomp). Each contact with it is counted on both bodies
    (`onCollisionAdded` / `onCollisionRemoved` in `physEntityContactListener`). That nothing bumps into the water's
    box as into a wall is **Likely**: the listener switches some contacts off and treats water contacts on that path.
  - **Floating has two settings per body (Code).** Each body has a `water_buoyancy_scale` and a
    `water_flow_effective_rate` (`physRigidBodyMotionEntity`), which set how strongly it floats and how much the
    current moves it.
  - **A thrown boomerang is steered by the game (Likely, code not read yet).** Its throw code would give its body a
    speed and a spin every frame, rather than letting physics fly it freely.
  - **What may break it (Untested).** The floating push depends on how much of the body is underwater. At the box's
    edge (its bottom face) that share can be very small or worked out from nearly parallel planes. A push divided by
    a share near zero becomes huge or not a number. Add the speed and spin the throw code sets each frame, and the
    boomerang can get a speed over the limit or a non-number value, which brings the (1, 0, 0) reset. The "frozen but
    turning oddly" boomerang fits that: 1 m/s looks like standing still next to a throw, and 1 rad/s about the
    east-west axis is a steady turn that has nothing to do with how it was thrown.
  - **Why the second object must be underwater (Untested).** Not explained yet. Two ideas the probe can tell apart:
    - Only bodies counted as in the water get the floating code, and the broken values travel through that code
      rather than through the contact itself.
    - Both bodies have to be in the same group of touching bodies that Havok steps together (a simulation island).
- **The Lizalfos Curse (Untested).** A Lizalfos asleep on a pillar is held in place by its own code. Pushing it while it
  sleeps sets that hold against the physics. If the two fight, its speed can reach the limit the same way, with no
  water needed. From there the result is the same.
- **The Hinox Curse and Link's bones (Untested).** Link's ragdoll bones are rigid bodies too (RagdollLock.md). A hit
  from a broken Hinox would give them the absurd push. A bone that gets the (1, 0, 0) reset, or a non-number position,
  puts his skeleton out of place.
- **Why the Lizalfos and Hinox versions are Switch only (Untested).** It is not the processor as such. Two possible
  reasons:
  - The Switch's last version changed game code that the Wii U v208 never got.
  - The two builds use different Havok builds, compilers and float hardware (PowerPC on the Wii U, ARM on the
    Switch). A borderline case, such as a value very close to zero, can come out as "not a number" on one and as a
    harmless small number on the other.

  Both need the Switch build to check, which is out of reach here.

## What the probe records

`scripts/probes/rotation_bug_probe.py` changes nothing in the game. It writes `botw/rotation_bug.txt` in the scripting data
folder.

**Every frame** it reads the physics state of every rigid body in the physics world within 40 m of Link, up to 400
bodies (world 0's fixed island and all its active and inactive islands). Each is labelled
`<actor> / <Havok name> / <RigidBody name>`, the actor coming from the live actor list or as `near <actor>`:

| Field | `hkpRigidBody` offset |
|---|---|
| in the world | `+0x08` |
| motion type | `+0xE8` (1-3 dynamic, 4 keyframed, 5 fixed) |
| position | `+0x120` |
| orientation (quaternion) | `+0x160` |
| inverse inertia and 1/mass | `+0x1A0` |
| speed | `+0x1B0` |
| spin | `+0x1C0` |

Position, speed and spin are the offsets the menu already writes. The other offsets follow Havok's layout and still
have to be confirmed from the numbers: a quaternion of length 1, a sensible 1/mass.

**When a body's state changes kind** it writes one line:

| Line | Means |
|---|---|
| `RESET` | speed and spin are exactly (1, 0, 0): the engine's emergency stop. The line ends with the speed and spin of the frame before, which show what blew up. |
| `NAN` | a value of the body is not a number |
| `FAST` | over 100 m/s or 50 rad/s |
| `QUAT` | the orientation is no longer a rotation (length not 1) |
| `SHAKE` | it went back and forth over the last 10 frames (over 30 cm in all, under a third of that net) |
| `HIDDEN` | "not a number" somewhere else: the rest of the Havok body (`+0x88` to `+0x240`: material, motion, deactivation) or the game's motion object (hkpRigidBody `+0x0C` -> ksys RigidBody `+0x80`, first `0xA0` bytes). The line names the offsets. |
| `CONTACT` | "not a number" in the body's contacts, below. The line names the partner and where. |
| `ok` | back to normal |

**Other lines:**

| Line | When |
|---|---|
| `TRACK` | every 10 frames while a body is in one of the states above |
| `WATER near` / `WATER gone` | a water actor (name with "Water", such as BoxWater) comes within 40 m or leaves, with its bodies |
| `MARK` and `TABLE` | press **D-pad Down**: every body within 15 m, normal or not |
| `SUMMARY` | every 300 frames |

`RESET`, `NAN` and `CONTACT` lines and every `TABLE` line end with `touching:`: each body it is in contact with, the
number of contact points and the closest distance, and any "not a number" in that contact.

**How the contacts are read** (bodies within 20 m of Link, every frame). Havok keeps, in each body, a list of the
bodies it touches: `collisionEntries` of hkpLinkedCollidable, at body `+0x60` (pointer, count) on Wii U. That offset
comes from Havok's class layouts (botw-re-notes, Switch, 64-bit) worked out for 32 bits; the known name at `+0x78`
lands where they say. Each entry is {agent entry, partner}: the partner is the other body `+0x10`. The probe only
accepts entries whose partner is a body of the world, so a wrong offset shows as no contacts, not as false lines.
For each pair it scans:

- the agent entry, `0xA0` bytes (`agent+0x40`);
- every block the agent entry points to, `0x100` bytes each, which includes the contact manager (`agent+0x4>+0x54`
  means: the block that agent `+0x4` points to, at `+0x54`);
- the contact atom found from there (hkpSimpleContactConstraintAtom: number of points at `+0x4`, points from
  `+0x30`, 32 bytes each: position, then separating normal with the distance as its fourth value). It is taken as
  an atom only if its counts fit and its normals have length 1.

Pointers to bodies are not followed, so a body's own "not a number" is not counted as its contact's.

`HIDDEN` and `CONTACT` count only the "not a number" a calculation makes (bits `7FC00000` or `FFC00000`). Other
bit patterns that read as "not a number" are integers such as -1 and -2: run 4 found them in every block. `NAN`
lines give the raw bits of speed and spin, to check the game's are of that kind. D-pad Down also writes `DUMP`
lines: the raw bytes of the contact data of the bodies within 5 m, to map the contact manager exactly.

## Recording a run

1. Start `rotation_bug_probe.py` before the setup and leave it on.
2. Press D-pad Down once before the throw, for a picture of the normal state.
3. Throw the boomerang. Press D-pad Down again:
   - when it freezes,
   - when the chest or weapon starts to shake,
   - when the door starts to slide.
4. Stop the script and send `rotation_bug.txt`.

| Question | Where the log answers it |
|---|---|
| Does the frozen boomerang have speed and spin (1, 0, 0)? | a `RESET` line for the boomerang (`Weapon_Sword_...`) |
| What blew up first? | the `frame before:` part of the first `RESET`, and any `NAN` / `QUAT` / `FAST` line before it |
| Is the boomerang's orientation or inertia broken? | `QUAT`, `NAN`, `inverse inertia`, `1/mass` on its lines |
| How does it spread? | the order and frames of the `SHAKE` / `RESET` lines of the chest, the weapon, the bomb, Link |
| Is the door's slide the reset? | the door's `RESET` line, then `TRACK` lines with position x growing 1 m per 30 frames |
| Does the water touch it? | the `WATER near` lines and the positions |

What is open after a run is written back into this file, as in the other glitch notes.

## Run 1 (2026-12-12)

Log: `~/Stuff/Gaming/CEMU/decode/rotation_bug_run1.txt`, 6,709 frames. The glitch was set up in the water at about
(-1420, 240, 1886). Link was then moved up to Keh Namut Shrine with Move Link (frames 3338 to 3441: those speeds are the
tool, not the glitch), where the cursed objects were used on the entrance elevator.

What it shows (**Recorded**):

| Frames | Body | What happened |
|---|---|---|
| 2373 to 2916 | RemoteBomb2, lying still | 13 single frames of speed and spin (1, 0, 0), back to 0 the next frame. The frame before was always 0: the blow-up starts and is caught inside one physics step. Its x went from -1422 to -1421: it creeps east. |
| 2643 | RemoteBombCube2, touching it | speed and spin **not a number**, position, orientation and inertia sound; 0 the next frame, a reset at 2645 |
| 3160 to 3206 | Weapon_Quiver_001, floating (0.3 m/s up) | speed and spin not a number on 9 frames, every other frame, normal in between |
| 4971 to 5380 | an unnamed keyframed body of Enemy_Bokoblin_Dark | reset at 4971 and **kept** it: x from -1414 to -1400 in 409 frames (1.0 m/s east), y and z unchanged, a full turn in about 188 frames (1 rad/s about the east-west axis). The door / elevator behaviour, on another body. |
| whole run | every body | no orientation of wrong length, no position or inertia that is not a number |

Notes:

- The "not a number" is **seen between frames** on the bomb cube and the quiver, while the engine's check runs inside
  the physics step and would have replaced it. So it is written after the step, by the game's own code (**Likely**).
  Candidates: the game queues pushes between touching bodies itself (`addImpulseEntry` in
  `physEntityContactListener`, applied by the RigidBody request manager), and it adds water forces to floating bodies.
  The next step's check then turns it into (1, 0, 0).
- Link's `Tgt` body shows spins of 50 to 90 rad/s all through the run, from frame 429, long before the glitch. It is a
  keyframed body following his animation; a quick turn gives that spin. Normal.
- The line `DgnObj_EntranceElevator_A_01 ... body 0x70ED0940 63 at (0 0 0)` is not a rigid body: the old probe's actor
  search took a wrong pointer. The elevator's real body was not logged.

### The entrance elevator

Recorded in run 2, below.

## Run 2 (2026-12-12)

Log: `~/Stuff/Gaming/CEMU/decode/rotation_bug_run2.txt`, 4,576 frames, with the probe that reads every body of the
physics world (158 there; 15 to 27 within 40 m). The objects were already cursed when it started. Frames 706 to 880
are Move Link up to Keh Namut Shrine. The `near ...` names come from the nearest actor and are often wrong (Link's
ragdoll bones show up as "near Item_Conductor"); the body's own names and its mass tell what it is: the chest is
`Body` with 1/mass 0.001 and its lid `Cover` with 1/mass 0.002.

**The elevator (Recorded).** Its platform is the keyframed body `Collsion_DgnObj_EntranceElevator_A_02` of
`DgnObj_EntranceElevatorSP`, standing at (-1436, 337.6, 1991) with no speed.

| Frames | What happened |
|---|---|
| 1715 | Link's body (`Contact_0`, character) and the cursed bomb cube are reset to (1, 0, 0), both standing on the elevator. The elevator's own speed and spin become **not a number**. |
| 1716 to 1803 | while they touch it: not a number, reset to (1, 0, 0) the next frame, not a number again, and so on |
| 1803 on | the touching stops; it **keeps** (1, 0, 0) |
| 1716 to 3420 | x from -1436 to -1382: 54 m east in 1,704 frames, 1 m/s. y stays 337.4 to 337.6, z 1991. |
| 1870 to 2270 | it turns 191 degrees every 100 frames about exactly (1, 0, 0), the east-west axis: 1.00 rad/s |

Why it keeps going: the game moves the elevator only during a ride, by giving it a speed. Between rides nothing sets
its speed, so the (1, 0, 0) from the engine's check stays. A keyframed body has unlimited mass for the physics, so it
carries whatever stands on it and passes through walls and ground. Riding it again should give it a normal speed.
**Likely**, not seen yet.

**A keyframed body got "not a number" (Recorded) and Havok's contact solving never changes the speed of a keyframed
body (Havok).** So the bad value is not a push from the contact itself: the game's own code writes it, for both bodies
of a touching pair. The pairs in run 2 show it together on the same frame: Link and the bomb cube at 1715, the chest's
body and its lid, the lid and a second chest from 1765. Candidates the probe now checks (**Untested**):

- **The game's copies.** The game keeps its own copy of each body's speed and spin and sends changes from them to
  Havok (RagdollLock.md: the copy at ksys RigidBody `+0x80` -> `+0x38`). A copy that took "not a number" once would
  send it back again and again. That would also explain why a cursed object stays cursed after its real speed was
  reset, and why it spreads: a body touched at the wrong moment gets a "not a number" copy too.
- **The magnesis mass factor and the water settings** of the game's motion object, used for touching pairs.

**The chest (Recorded).** At rest the cursed chest shows nothing: no reset, no "not a number" from frame 64 to 704.
The first reset is at 705, on the same frame as Link's body: when he touches it. A resting body is asleep and not
stepped, so whatever it carries only shows once something wakes it.

## Run 3 (2026-12-12)

Log: `~/Stuff/Gaming/CEMU/decode/rotation_bug_run3.txt`, 2,538 frames, with the `HIDDEN` scan. Objects were already
cursed at the start. The user pushed a shaking remote bomb onto the Keh Namut entrance elevator. In the log the bomb
is the dynamic sphere with 1/mass 0.01818 (labelled "DgnObj_WarpPoint_A_01", the nearest actor).

**A cursed bomb on the elevator sets it moving (Recorded).**

| Frames | What happened |
|---|---|
| 812 to 898 | Link and the bomb, touching, are reset to (1, 0, 0) together, every other frame at times. Each time the frame before shows speed 0: the bad value is made and caught inside one physics step. |
| 986 to 1001 | the elevator's speed and spin are "not a number" (986, 994, 996, 1000), reset the next frame |
| 1001 to 2140 | it keeps (1, 0, 0): 38 m east at 1 m/s, the same slide as run 2 |

**Where the curse is not kept (Recorded).** Nothing in the shaking bomb's Havok motion block or in the game's motion
object is ever "not a number", nor in Link's body. So the game's copies of speed and spin are ruled out.

The only `HIDDEN` values are in the game's pending-transform matrix (motion object `+0x58` to `+0x87`):

| Body | Offset |
|---|---|
| the chest lid | `+0x74` |
| the held weapon `Weapon_Sword_009` | `+0x68` |
| a tree branch (fixed) | `+0x64` |
| the elevator | `+0x74`, already when first seen at 636, 350 frames before the bomb touched it |

The game reads that matrix only while a pending-transform flag is set (ksys RigidBody `+0x54` bit `0x20`;
`FUN_034A31C4`, `FUN_034A3250`). Otherwise it fills the matrix afresh before using it (`FUN_034A30C8`). The bomb
doesn't have it, so it is old data and not the curse. **Likely.**

**So the curse is outside the body's motion (Likely).** A cursed object at rest shows nothing (runs 2 and 3), and its
bad value appears only during a step in which it touches something. What it carries is probably collision data:
- its contact points with the water or the other body, kept from step to step;
- or a part of the body the probe does not read (`+0x00` to `+0xF0`, past `+0x1D0`).

## Run 4 (2026-12-12)

Log: `~/Stuff/Gaming/CEMU/decode/rotation_bug_run4.txt`, 1,656 frames, the first with the contact scan. The bomb is
named this time (`RemoteBomb2`, dynamic sphere).

**The contact list works (Recorded).** 601 lines list what a body touches, and every partner is a real body of the
world: the bomb and Link touch each other and the ground, the elevator touches the bomb and Link. So body `+0x60`
is the contact list.

**The `CONTACT` and `HIDDEN` hits of run 4 are not the curse.** Every body, cursed or not, had "not a number" at
`hk+0xE4` and in the same places of its contact blocks. Those are integers (-1, -2, ...) whose bits read as "not a
number". The probe now counts only the value a calculation makes. The contact atoms it found were wrong too (256
points, 151 m away); it now asks for points within 10 m of the body.

**The same pattern as before (Recorded).**

| Frames | What happened |
|---|---|
| 604 to 662 | Link and the bomb, touching each other, reset together |
| 1148 to 1156 | the elevator, touched by the bomb and Link, gets "not a number". So does Link's own body, which touches it. |

## Run 5 (2026-12-12)

Log: `~/Stuff/Gaming/CEMU/decode/rotation_bug_run5.txt`, 1,920 frames.

**The game's "not a number" is `FFC00000` (Recorded).** All three `NAN` lines give `ffc00000` for every part of speed
and spin, the default value of a failed calculation. So the probe's check finds the game's own.

**Same chain again (Recorded).**

| Frames | What happened |
|---|---|
| 927 to 1099 | Link and the bomb, touching, reset together, with speed 0 the frame before |
| Elevator `NAN` lines | the elevator, touching only the bomb and Link, gets speed and spin `ffc00000` |
| Up to 1920 | it then slides east as before: x -1436 to -1422 by frame 1920 |

**Not in the contact entries or managers (Recorded).** At the elevator's "not a number" frames and at every reset,
nothing was flagged in the pair's agent entry or in any block it points to. At the D-pad Down at 1378 the bomb sat on
the elevator and their contact data was clean too.

**Some flags are not linked to the curse:**
- `agent+0x9C>+0x68` and `agent+0x1C>+0x68` on chests resting on the ground. Those offsets are past the end of the
  entry, in the next one, and ordinary chests show them too.
- `agent+0x8>+0xD0` on one chest body.
- the held shield during Move Link.

**Contact data layout (Recorded, from the `DUMP` lines).**

| Where | What |
|---|---|
| agent entry | 0x80 bytes, several in a row: header (`02 03 .. 80`), +0x8 the contact manager, +0x10 / +0x14 the two collidables (body + 0x10) |
| agent entry +0x50 to +0x6F | a cached separating plane: a unit normal and a distance |
| contact manager | vtable `0x1040A1A8` |
| manager +0x14 | the contact data (vtable `0x1040A338`) |
| manager +0x44 | the constraint (vtable `0x10407F98`); its two bodies at manager +0x58 / +0x5C |
| manager +0x3C | the contact atom, with its size at +0x40 (0xB0 for the bomb and the elevator) |

Run 5's probe followed only one pointer from the entry, so it never scanned the atom. The probe now reads the atom
through the manager, scans it whole (`atom+0x..`) and dumps it on D-pad Down.

## Run 6 (2026-12-12): where the curse is kept

Log: `~/Stuff/Gaming/CEMU/decode/rotation_bug_run6.txt`, 1,139 frames, the first with the contact atom read.

**The curse is kept in a pair's contact data, not in either object (Recorded).** Havok's solver keeps, for every
pair of touching bodies, values it carries from one step to the next: the pair's friction data (atom `+0x20` to
`+0x2F`, four floats) and per contact point the impulse it applied and its own solver value (the property block
of each point, `+0` and `+4`). In run 6 these hold `FFC00000`:

| Pair | When |
|---|---|
| cursed chest bodies and lids / the ground `D-6-3_EntityGround_0` | at every D-pad Down from 183 |
| a chest body / another body (`0x71AB38C0`) | 183, 289 |
| the bomb / the ground | from 657 (first seen) to the end |
| Link / the ground | 679 and 962, after Link pushed the bomb |
| the bomb / the elevator | from 915 |

The same pairs with ordinary objects are clean: Link, the bow and the shield against the terrain, the chests against
other ground pieces, Link and the bomb against each other at most marks.

**How it spreads (Recorded, frame by frame).**

| Frame | What happened |
|---|---|
| 657 on | the bomb's pair with the ground has broken friction data |
| 914 | the bomb is reset to (1, 0, 0). The elevator, touching it, gets speed and spin `ffc00000` the same frame. |
| 915 | the bomb / elevator pair now has broken friction data. The elevator is reset to (1, 0, 0). |
| 916 to 919 | the elevator goes back and forth between "not a number" and the reset, then keeps the reset and slides off |

**What this means (Likely).** In every step the solver starts each pair from what it kept last step. A pair whose
kept values are "not a number" gives both of its bodies a "not a number" speed during the step. While a body has that
speed, every other pair it is in takes "not a number" into its own kept values. At the end of the step the engine's
check (`FUN_040CCB88`) resets the body to (1, 0, 0). That explains what we see:
- The reset comes with speed 0 the frame before: the broken value is made and caught inside one step.
- **Shaking:** the reset to 1 m/s east and 1 rad/s, then contacts pushing back, step after step.
- **It spreads by touch:** touching a cursed object gives the new pair broken kept values. The cursed object's own
  pairs, such as with the ground, give the other body a broken speed each step. Link became cursed with the ground
  after pushing the bomb.
- **A cursed object at rest looks clean:** a sleeping body's pairs are not solved.
- **The elevator:** its pair with the bomb went bad, and the keyframed elevator keeps the reset value (see Run 2).

**What cures it.** Lifting the object with Magnesis does not (run 7). Warping away, which unloads it, does (run 8).

## Run 7 (2026-12-12): Magnesis does not clear it

Log: `~/Stuff/Gaming/CEMU/decode/rotation_bug_run7.txt`, 1,097 frames. A cursed iron chest
(`TBox_Field_Iron`, body `0x71E225A0`) was lifted with Magnesis and set down again.

| When | The chest's pair with `TeraMesh` (the terrain mesh it stands on) |
|---|---|
| Before (D-pad Down at 350) | 11 contact points. Friction data `FFC00000` (all four), and broken impulses and solver data on points 0 to 3. |
| Frames 460 to 520 | lifted 16 m, from y 324 to 340, and carried 10 m |
| After (D-pad Down at 707) | 14 contact points. Friction data still broken; the points' impulses are clean. |

The lid's pair with `TeraMesh` was the same: broken friction data before and after.

**What this means:**
- **The point impulses are cleared (Recorded).** Contact points are removed when the bodies move apart and new ones
  start clean, so lifting the chest cleared them.
- **The friction data stays (Recorded).** It belongs to the pair, not to the points.
- **The pair survives the lift (Likely).** A pair lasts as long as the two bounding boxes overlap, and `TeraMesh`'s
  box spans the whole area. The bomb / elevator pair in run 6 was the same: 0 points left, friction data still
  broken.
- **A curse can lie dormant (Recorded).** The chest was not reset and did not shake at any point in run 7, before or
  after the lift. A pair with only broken friction data did nothing visible here, while the runs with resets had
  broken impulses too.

**What should clear the pair (Likely, untested):** anything that removes it.
- Going far enough that the chest or the terrain block unloads, then coming back. In run 3 the elevator came back
  fresh.
- Loading a save.


## Run 8 (2026-12-12): leaving the area, not finished

Log: `~/Stuff/Gaming/CEMU/decode/rotation_bug_run8.txt`, 876 frames. The aim was to test whether leaving the area clears
the curse.

| When | What the log shows |
|---|---|
| D-pad Down at 102 | the chest body and lid touch `TeraMesh` with broken friction data and broken point impulses. Link's capsule has broken point impulses on its own `TeraMesh` pair. |
| D-pad Down at 183 | only the friction data is still broken, as in run 7 |
| End of the log | Link is about 76 m from the chest, at (-1344, 341, 1931). He never came back while the probe ran. |

**Warping away clears it (seen in game by the user, not in a log).** A warp unloads the chest, and when it loads again
it is no longer cursed. That fits: unloading removes the chest's bodies and every pair they were in, and the new
bodies start with clean pairs. Walking off and lifting the chest (run 7) do not, because the pair with the terrain
mesh outlives both.

Link's ragdoll bones show flags on their pairs with each other (425 to 502), but only in the blocks the probe follows
loosely, not in contact data it has mapped. Not counted.

## Run 9 (2026-12-12): how it starts

Log: `~/Stuff/Gaming/CEMU/decode/rotation_bug_run9.txt`, 436 frames, at the water by the chests, nothing cursed at the
start except one leftover chest. D-pad Down at 251 (the boomerang freezes) and 312 (after it touches something).

The bodies, by their names, mass and contact layer (collidable `+0x1C`, low 5 bits; the `near` labels are wrong here):

| Body | What it is |
|---|---|
| `0x70E55030` | the boomerang: layer 1 `EntitySmallObject`, 1/mass 0.006827, as `Weapon_Sword_009` in run 3 |
| `0x718659A0` | the water: layer 6 `EntityWater`, Havok name `Body`, no game name |
| `TBox_Field_Iron` bodies and lids | the chests in the water. Each body is pushed up at 0.349 m/s, the water's lift. |

**What happened (Recorded).**

| Frame | What the log shows |
|---|---|
| 1 to 275 | one chest (body `0x714C1DE0` and its lid) already has broken pairs, left from before. Everything else is clean. |
| 251, the freeze | the boomerang is 7.4 m inside the water body, with 8 contact points on it, and touches no loose object. All its pairs are clean. |
| 276 | the boomerang touches a chest lid (`0x71527660`) for the first time: 1 contact point. **In this same frame** these get broken values (`FFC00000`): the boomerang's pair with the water (impulses and solver data on its points), the boomerang's new pair with the lid, every chest body and lid in the water against the ground (friction data, impulses), and Link's pair with the ground. |
| 312 | the boomerang / lid pair: friction data starts with `FFC00000`, and the point's impulse is `FFC00000` |

**What this means (Likely).**
- **The trigger** is the frozen boomerang, deep inside the water body, touching a loose object. Alone in the water
  it stayed clean for 25 frames.
- **The spread** is one physics step. Havok solves a group of loose objects that touch each other (an island)
  together, so a broken value made anywhere in the group reaches every pair of the group in that step. That is why
  all the chests, and Link, broke on frame 276 together. Later spreading (runs 2 to 6) is the same thing one touch at
  a time.
- **Where the broken value is made** is not settled. The most likely place is the boomerang's water contact:
  - 8 points, 7.4 m deep, far beyond what a contact is meant to handle;
  - the water's own contact handling (the game puts a viscous-surface modifier on water contacts:
    `physEntityContactListener`, `removeViscousSurfaceModifierAndCollision`);
  - once a second loose object joins, the solver works the water contact against it, and a 0 / 0 or infinity minus
    infinity there would give exactly `FFC00000`.

  Proving it needs a look at that code in Ghidra.

### Where the broken value can be made: the game's code

From the Switch decomp (`KingSystem/Physics/System/physEntityContactListener.cpp`). The logic is the same on Wii U;
the addresses there are not found yet.

**Water contacts are switched off, but stay in the solver (Recorded).**
- `contactPointCallbackImpl` marks every contact with a layer the body ignores as `CONTACT_IS_DISABLED`. That
  includes water for most bodies.
- The game handles water itself: `onCollisionAdded` counts the contact, and the buoyancy code pushes the body up
  (the chests' 0.349 m/s).
- Run 9 shows that Havok still keeps the boomerang's 8 water points and writes their impulses and solver data each
  step. They went bad at frame 276.

**The game divides by a mass and a factor for two loose bodies that touch (Code).** `collisionAddedCallback` calls
`setMagneMassScalingForContactIfNeeded`. When both bodies are dynamic, one has contact flag 1, and one has motion
flag 0x80, `setMagneMassScalingForContact` computes:

```
ratio = (lighter mass × heavier's magnesis factor) / (heavier mass × lighter's magnesis factor)
hkpResponseModifier::setInvMassScalingForContact(manager, lighter body, island, ratio)   // a mass changer modifier
```

- The masses come from the game's motion object, not from Havok.
- The factors only need to be 0 or more (`needsMagneMassScaling`), so a factor of 0 is allowed.
- A factor of 0 on the lighter body makes the ratio infinite. A mass of 0 as well makes it 0 / 0 = `FFC00000`.
- The solver then scales an inverse mass by that ratio. Infinity times 0 inside the solver is again `FFC00000`, in
  every pair of the group, in one step.

That would match run 9: nothing went wrong while the boomerang was alone in the water, and everything went wrong the
frame it first touched another loose object. **Ruled out by run 10, below.**

**The probe now reads each pair's modifiers.** It follows the contact constraint (manager `+0x44`, its modifier list
at `+0x54`), names each modifier (mass changer, viscous surface, ...) in the `touching:` list, and flags any
"not a number" or infinite value in it. D-pad Down dumps them. To prove it, record the same start again: on the frame
the boomerang first touches a loose object, the boomerang / object pair should show `modifiers: mass changer` with
an infinite or not-a-number factor.

## Run 10 (2026-12-12): not the game's mass scaling

Log: `~/Stuff/Gaming/CEMU/decode/rotation_bug_run10.txt`, 292 frames, with each pair's modifiers read. The same start
as run 9.

| Frame | What the log shows |
|---|---|
| 47 | the boomerang (`0x7171D730`, `Weapon_Sword_009`) is still keyframed, in flight |
| 80, the freeze | it is loose, 7 m inside the water with 8 points, moving 0.89 m/s. All its pairs are clean. |
| 125 | it touches a chest body (`0x71713160`, 1 point, 0.095 m apart). **That frame** these break: its water pair (impulse and solver data on its points), the pair with the chest, every chest and lid's pair with the ground, and Link's pair with the ground. |

**No pair had any modifier at any time (Recorded).** No mass changer, no viscous surface, not even on frame 125. So
the game's mass-scaling division is not the source: the broken value is made inside Havok's own solving of that
group. The one thing both starts share is a loose small object with 8 disabled contact points about 7 m deep in the
water, solved together with another loose object for the first time.

**The probe now writes WATCH lines.** Every frame, for each loose small object (contact layer 1, the boomerang once
it falls loose), it logs each pair with the water or with contact points: the points, the deepest, and the solver's
kept values (impulse and solver data per point, friction data per pair). The frames before the break should show
whether the water pair's values grow huge (overflowing to infinity first) or go straight to `FFC00000`.

## Run 11 (2026-12-12): the value that breaks

Log: `~/Stuff/Gaming/CEMU/decode/rotation_bug_run11.txt`, 233 frames, with WATCH lines. The same start: the boomerang
(`0x710827C0`) lands loose in the water, then touches a chest lid. The WATCH lines give its water pair every frame
(8 contact points about 7.3 m deep):

| Frame | Water pair: impulse per point | Water pair: solver data per point | Lid pair |
|---|---|---|---|
| 65 | none (0 points) | none | none |
| 66 | 0 (8 new points) | 0 | none |
| 67 to 95 | 0 | **−1.845e19 on all 8**, unchanged for 29 frames | 95: first touch, 1 point, impulse 0, solver data 0 |
| 96 | `nan` on points 0, 2, 4, 6; 0 on the rest | `nan` on all 8 | impulse `nan`, solver data `nan` |
| 97 | 0 | −1.845e19 again | 0, 0 |
| 98, 100, ... | `nan` as on 96 | `nan` | impulse `nan` |

**What it shows (Recorded):**
- The water contacts are switched off for the boomerang, but the solver still gives each of them an internal value:
  **−1.845e19**, which is −2⁶⁴ (bits `DF800000`) to the four digits logged. That is far outside anything a real
  contact would hold.
- While the boomerang is the only loose object in its group, the value sits there and nothing breaks: frames 67 to
  95, and 25 to 45 frames in runs 9 and 10.
- On the first step the lid is solved with it (frame 96), the water pair's values, the lid pair's values and the
  boomerang's own speed become "not a number" together. From then on it alternates every frame while they touch:
  the solver rebuilds −2⁶⁴ on one step and turns it into "not a number" on the next.

**Why −2⁶⁴ breaks (Likely).** Squaring it gives 2¹²⁸, which is just past the largest float (about 3.4 × 10³⁸), so it
becomes infinity. Infinity minus infinity, or 0 times infinity, is `FFC00000`. Any step that multiplies the value by
itself or by something as large overflows. This happens as soon as the solver has to balance the water contact
against a second loose object rather than against the fixed water alone. The broken values then spread through the
group's pairs as in run 6, and stay in their kept friction data.

**The value is Havok's own "huge" constant (Code).** U-King.rpx has Havok's table of vector constants at
`0x103FE330`. In it, `0x103FE370` is `HK_QUADREAL_MAX` (`7F7FFFEE`, 3.4 × 10³⁸) and `0x103FE380` is
`HK_QUADREAL_HIGH` (`5F7FFFF0`, 1.8446726 × 10¹⁹). Havok picks `HIGH` so that its square, about 3.40282 × 10³⁸, is
just under the largest float. The solver value seen is −`HIGH`.
- That fits how Havok switches a contact off: it sets the point's target speed to −`HIGH`, so the impulse it
  computes is always pushed down to 0. That is the 0 impulse on the water points. The solver keeps that target as the
  point's solver data.
- `HIGH` is safe to square once, but not more: `HIGH² + HIGH²`, or `HIGH` times anything over about 1.8 × 10¹⁹,
  overflows to infinity. Infinity minus infinity, or 0 times infinity, is `FFC00000`.
- When only the fixed water and the boomerang are involved, nothing combines two such values. Once a second loose
  object is solved with them (run 11 frame 96), the solver mixes the points' values. The pattern fits that: "not a
  number" on every second water point (0, 2, 4, 6), on all their solver data, and on the lid pair, in the same step.
  Points solved two at a time would give exactly that. **Likely.**

**Where it is not settled:** the solver reads its constants from a copy of that table made when the game starts.
`FUN_03F8E3D0` copies it to the heap, with `HIGH` at copy + 0x220. So the exact instruction cannot be found by
searching for the address. Cemu's debugger can stop on it:
1. The WATCH lines now give each pair's contact block and the address of point 0's solver data:
   `(atom 0x..., point 0 solver data at 0x...)`.
2. In Cemu's debugger, open the Breakpoints window, right-click, choose **Create memory breakpoint (write)**, and
   enter that address from the boomerang's water pair, after it has landed in the water.
3. It stops on the instruction that writes −`HIGH` each step. Once the boomerang touches the chest, the same
   breakpoint stops on the write of `FFC00000`. The function around it is Havok's contact solver.

Still open as well: whether ordinary objects lying in water get the same value. Only small objects are watched.

## Curse Link (2026-12-12): the curse made by hand

The Player page's **Curse Link** switch makes Link a carrier (`scripts/botw/curse.py`). It writes the curse once
into **all** the contacts of each movable thing he touches, the ground pair included: friction data and each contact
point's impulse and solver data set to `FFC00000`. Logs: `~/Stuff/Gaming/CEMU/decode/curse_link_1.txt` to `_5.txt`.

| Try | Result |
|---|---|
| The curse in Link's own pairs (ground, a ragdoll's bones; logs 1 and 4) | Nothing. The friction data stayed broken, but every step rewrote the point values to normal numbers. Havok does not solve his character body's contacts the way the curse needs. |
| Link's speed forced over the 1e6 limit inside each step (a patch hook on the speed check `FUN_040CCB88`, r4 = body + 0x1B0; logs 2 and 3) | The engine reset him to 1 m/s east and 1 rad/s every step once his body was awake: the elevator's drift, not the curse. Dropped. |
| The curse written once into a touched chest's own pairs (log 5) | **It shakes (Seen).** From the next step on, its pairs with `TeraMesh` (8 points) and two other bodies hold "not a number" pushes every step with nothing written again: it keeps itself going and reaches what the chest touches. |

**What it proves (Recorded):** the broken values in a pair's solver memory are the curse itself, not just a sign of
it. Writing them once into a movable object's pairs is enough: from then on the solver makes them again every step,
the object shakes, and it spreads by touch.

### Next run

Runs 2 and 3 showed the curse is not in the body's motion or in the game's copies of it. The probe now reads the
contacts (`CONTACT`, `touching:`) and the rest of the Havok body. What to record:

1. **The cursed object at rest.** Before touching a shaking or cursed object, stand next to it and press D-pad Down.
   Its `TABLE` line shows what it touches (the water, the floor, the chest) and whether one of those contacts holds
   "not a number" while it looks calm.
2. **The push.** Push it into something (the elevator again) and press D-pad Down as it touches. The `RESET` lines
   name the partner and the contact.

Still missing from all runs:

1. **The start.** Begin with nothing cursed: restart the game or load a save from before. Start the probe, then do
   the boomerang at the water's edge. Press D-pad Down when it freezes. The first `HIDDEN`, `NAN` or `RESET` line of
   the boomerang (a keyframed `Body` while thrown) is the start, and its offsets say where the curse is kept.
2. **The cursed chest at rest.** Press D-pad Down next to a cursed chest before touching it. Its `TABLE` line
   shows whether it carries a `HIDDEN` value while it looks calm.
