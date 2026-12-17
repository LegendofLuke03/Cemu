# Glitch Summary

Breath of the Wild, Wii U, USA v208 (U-King.rpx). Addresses are guest addresses in that executable or in guest memory.
Guest memory is big-endian. A frame is one 30 fps game frame (1 m a frame = 30 m/s = 108 km/h).

This document consolidates every glitch and physics system described in the explanation files of the
[Glitches](Glitches/) and [Systems](Systems/) folders into one document, organised by glitch or system rather than by
source file. For each one it gives the cause, the affected object or system, the key functions, addresses, offsets and
values, and how it connects to the others. The last section collects the mechanisms several glitches share. Nothing here
is condensed away on purpose: where a source marks a statement as likely, recorded, untested or unknown, that is kept.

Sources: [ApparatusGlitch.md](Glitches/ApparatusGlitch.md), [HorseSlide.md](Glitches/HorseSlide.md),
[IsPlayedDemoFlags.md](Systems/IsPlayedDemoFlags.md), [LockedState.md](Glitches/LockedState.md),
[MoonJumpGlitch.md](Glitches/MoonJumpGlitch.md), [PlayerSoul.md](Systems/PlayerSoul.md),
[RagdollGlitch.md](Glitches/RagdollGlitch.md), [RagdollLock.md](Glitches/RagdollLock.md),
[RotationBug.md](Glitches/RotationBug.md), [SkewGlitch.md](Glitches/SkewGlitch.md), [SpeedCap.md](Systems/SpeedCap.md),
[boomerang-nan-explanation.md](Glitches/boomerang-nan-explanation.md),
[boomerang-nan-research.md](Glitches/boomerang-nan-research.md) (byte-identical to RotationBug.md, so the same Rotation
Bug document), and [botw-port.md](MenuTool/botw-port.md) (Round 33, Link's whole-body flip, which has no standalone
file). [OPTIMIZATIONS.md](MenuTool/OPTIMIZATIONS.md), [memory-engine.md](../CemuScripting/memory-engine.md),
[scripting-build.md](../CemuScripting/scripting-build.md) and [wwhd-port.md](../WindWakerHD/wwhd-port.md) describe tools
and ports, not glitches, and are not covered; the game systems behind the menu are in
[MenuToolDecomp.md](MenuToolDecomp.md).

## Contents

1. Link's bodies: the soul, the actor and the physics controller
2. Speed and spin caps, and the ragdoll snap
3. Apparatus Storage: an event that never begins
4. Ragdoll Lock: a ragdoll nobody switches off
5. Horse Moon Jump: Link on two horses at once
6. Locked State: Link leaves the saddle without getting off
7. Horse Slide: the ledge guard's push-back plane outlives a ride
8. Shield-surf skew (snap) glitch
9. Link's whole-body flip
10. The broken ragdoll after shield surf, unequip, warp
11. The Rotation Bug (Boomerang, Lizalfos and Hinox Curse)
12. The boomerang NaN leaving box water
13. \`IsPlayed_DemoXXX_X\` flags: a reference system
14. Shared mechanisms and cross-connections
15. Where sources differed


> **Color legend** (renders in Cursor's Markdown preview):
> &nbsp;&nbsp;🧩 <span style="color:#2563eb">glitch section</span> &nbsp;·&nbsp; 🔴 <span style="color:#dc2626">cause / why it happens</span> &nbsp;·&nbsp; 🟠 <span style="color:#c2410c">mechanism / code path</span> &nbsp;·&nbsp; 🟢 <span style="color:#16a34a">fix</span> &nbsp;·&nbsp; 🟣 <span style="color:#9333ea">open points</span> &nbsp;·&nbsp; 🔗 <span style="color:#0891b2">connections</span> &nbsp;·&nbsp; ⚙️ <span style="color:#6b7280">memory / addresses</span>
> &nbsp;&nbsp;Function names stay in `code` spans; values and addresses stay inline in `code`.

## <span style="color:#2563eb">🧩 1. Link's bodies: the soul, the actor and the physics controller</span>

Sources: PlayerSoul.md; SpeedCap.md, LockedState.md, MoonJumpGlitch.md, botw-port.md (Round 33).

**Affected system.** "Soul": Link's main physics body (his character controller's body). "Actor": his own position (\`player +0x1F8\`), used by his model, shadow and most checks. Many glitches below: these two, or the saddle-bound model, come apart.

### The shape

From \`CharacterPrismShape\` and \`Player_Link.bphysics\`: 18 points — top (0, 1.8, 0); upper ring y 1.6 (8 points, 0.35 m from middle, every 45°); eight flat sides; lower ring y 0.5 (8 points); bottom tip (0, 0, 0), which he stands on.

Forms (\`+0x1E0\`), lower ring / upper ring / top:
- 0 Standing: 0.5 / 1.6 / 1.8 m (normal).
- 1 Crouching: 0.5 / 1.0 / 1.1 m (crouching, and the knock-down ragdoll).
- 2 Climbing: 0.5 / 1.2 / 1.3 m.

- All three: 0.7 m wide corner to corner, mass 200.
- Pointed foot: up to 0.5 m the body is a cone, so he steps over edges.
- Havok keeps points slightly inside + rounding margin → its box 0.66 x 1.74 m.
- No arms, shield or weapon. Hits use \`TgtChemical\` (cylinder, 0.3 m radius, 1.6 m) and target capsules on his bones.
- Stand-ins: \`RollingBody\` (capsule, 0.2 m radius) in a ragdoll; \`SurfingBody\` / \`SurfingCharacter\` (0.55 m capsule) on the shield.

**A ragdoll makes it small.** No separate ragdoll form; it uses Crouching → body 1.8 m → 1.1 m. "Crouching" is only the file name; he is not put into the crouch action.

- Crouching at start, Standing at end: \`PlayerLargeDamage\` (hard hit, before ragdoll), \`PlayerSlippingDown\` (the ragdoll), \`PlayerLargeDamageUp\` (getting up); same for real crouching (\`PlayerSquatWait\`, \`PlayerSquatMove\`, \`PlayerSquatDamage\`), \`PlayerElectric\`, \`PlayerIce\`, \`PlayerFrontRoll\`, \`PlayerSuperJumpCharge\`.
- Death ragdoll (\`PlayerDead\`): form unchanged.
- Only height changes; stays upright, 0.7 m wide. \`RollingBody\` really rolls on the ground; soul kept at it, a little lower.
- Form numbers: \`player +0x1700\` (Standing), \`+0x1704\` (Crouching), looked up by name at load; each action passes one to \`FUN_0344A830\` at start and end.

### How soul and actor stay together

**Normal play.** Action asks controller for speed → Havok moves soul, stopped by walls/floors → \`FUN_0379DD70\` copies soul matrix into actor; speed (\`+0x25C\`) also from soul. Soul leads, actor follows ≤ one frame behind. Nothing checks they match.
(\`Actor::updateMtxFromPhysics\` = \`FUN_0379DD70\`, Wii U vtable entry 84 of the player's Actor vtable at \`+0xE8\` = \`FUN_02D67CF4\`, which calls it unless its vtable \`+0xB3C\` check says otherwise. Main rigid body = \`FUN_037966A8\`: \`*(actor +0x3A0) +0x50\`; ksys RigidBody \`+0x4\` → \`+0x70\` → Havok entity, transform \`+0xF0\`..\`+0x128\`, linear / angular velocity \`+0x1B0\` / \`+0x1C0\`. Copies into \`+0x1F8\`, velocities × 1/30 into \`+0x25C\` / \`+0x268\`. Decomp names: mMtx (Switch 0x398), mPhysicsMtx (0x3C8 → Wii U +0x228), mHomeMtx (+0x22C), mVelocity (+0x25C), mAngVelocity (+0x268).)

**On a horse: the joint.** While riding, the saddle leads. \`FUN_02D4775C\` sets up:
- Saddle bind (\`player +0x328\`): puts his model on the saddle.
- Havok joint between soul and his body \`Riding\` (20 kg, no gravity), at ride link (\`player +0x1F74\`) \`+0x1E8\` (\`Riding\` at \`+0x1EC\`): holds soul at saddle; breaks only at force 1,000,000, so in practice never.

Getting off (\`FUN_02D474F0\`) removes both only if the bind is marked "bound".

**In the two-horse glitch (Horse Moon Jump).** Mark says "not bound", so getting off removes neither bind nor joint. Actor stays at the saddle; actions keep driving the soul.
- Distance unlimited (746 m recorded).
- Nothing pulls him back while standing or falling: distance changes only by the soul's own speed.
- Model changes sides: at the soul after landing or a side step; at the actor after walking, lock-on or surfing.
- Hits and water act at the actor.

### What moves the soul towards something

- Pull — \`FUN_0344B168\` (point), \`FUN_0344B07C\` (matrix), \`FUN_033615A0\` (surfing): speed = distance × 30, meant to arrive next frame. Walls still stop it; the speed is real.
- Teleport — \`FUN_0344B8E4\`, \`FUN_0344B964\`: placed at once, no speed made.

Pull > 5 cm = 1.5 m/s; > 3.48 m hits the limit, then 3.48 m every frame however far the target.

Controller (\`FUN_0335C590\`): one job a frame (climbing, surfing, sand seal, ragdoll, normal); who leads depends on it:
- Normal: soul leads, actor follows.
- Surfing: board leads, soul follows by a pull.
- Ragdoll: \`RollingBody\` leads, soul follows by a pull.

Normal-job safety net: something between soul and a saved point < 20 m away → teleport back there, no speed (\`FUN_0335BF9C\`); > 20 m: nothing.

**The pull with no ragdoll and no shield.** In the split state the soul was twice pulled straight at the actor, each time after touching ground (\`PlayerMove\`, 7 hops of 3.48 m; \`PlayerLandDamage\`, ~104 m/s for long stretches). Both start when the model jumps from soul back to actor. Likely cause: the leftover joint, the only thing found tying soul to saddle without an action asking. Pulling a body 150 m to its joint gives full 104 m/s, straight at target. Unknown why only now and then; joint must be out of the world or not working most of the time.

### Speed limits of the soul

- Soul: 104.375 m/s (3.48 m a frame). \`FUN_03448D34\` asks Havok for 100; limits stored in one byte (\`0x75\`), read back as 104.375.
- \`RollingBody\`: 104.375 m/s.
- Ragdoll bones and other bodies: 202.8 m/s (file: 200).
- Surf bodies: 17.4 m/s on ground, 145.5 in air (\`FUN_03361D94\`: 60 / 500 km/h).
- Falling: 60 m/s, not in a ragdoll (\`controller +0xD4\`).
- Ragdoll start (\`FUN_0335C990\`): 60 m/s sideways, 50 up, 100 down, spin 35 rad/s.

- Limit applies to the whole speed, not each direction.
- Cuts every pull: a soul 150 m away flies there at 104 m/s in ~1.4 s.
- Teleport is not a speed, so unlimited.
- Log steps of 4 to 5.1 m: likely longer time step below 30 fps (104.375 m/s at 20 fps = 5.2 m).

### Shield surfing: the pull, and keeping its speed

1. Start (\`FUN_03362574\`): board placed at soul with soul's speed, so existing speed carries into the surf.
2. Every frame (\`FUN_03361D94\`, \`FUN_033615A0\`): \`soul speed = (board − soul) × 30 + board speed\`, cut to 104.375 m/s.
3. Proper end (\`FUN_033628AC\`): soul teleported to board, gets board's speed; after a crash, none.

Step 2's first part is meant for a few-cm gap; a gap of metres gives full 104 m/s.

Observed: the soul pulled from 12–13 m to the actor in the air on the shield. Step 1 puts the board at the soul, not the actor, so likely the leftover joint pulls the soul, with the board, to the saddle.

**Why interrupting a surf keeps the speed.** A pull sets soul speed, not position; Havok keeps a body's speed until changed. Arriving removes it (last pull short). Surf stopped before arrival → last pull long, speed stays. In air nothing removes it: he flies towards and past the actor (surf into paraglider: 37.9 m/s, still 37.6 m/s 22 frames later). On ground gone in a frame or two.

Cancelled ragdoll differs: speed lasts one more frame, then ~1 m/s; paraglider during the ragdoll keeps ~half.

- Keep speed: be in air when the pull stops; stop it > 3.48 m from target (full speed); end it by another action, e.g. paraglider.
- Lose speed: touch ground; let it arrive; crash on the board or be put back by a teleport.

Speed points at the target at the pull; more distance is not faster than 104.375 m/s.

### Open points (PlayerSoul.md)

- Whether/when the leftover joint pulls soul to actor while walking, after a hard landing, while surfing.
- Which step puts the actor back at the saddle. Soul→actor copy still runs: preceding check (\`FUN_02D67CF4\`, vtable \`+0xB3C\` = \`0x02D79B00\`) always says "copy".
- One-frame steps far over the limit (10.4, 8.7, 6.7 m): likely small teleports.

### <span style="color:#6b7280">⚙️ Memory</span>

- \`0x10463F38\`: player info; info \`+0x30\` = Link's player actor.
- \`player +0x3A0\` → \`+0x50\`: character controller ("cc").
- \`cc +0x4\`: its body; \`cc +0x230\` instead while bit 16 of \`cc +0xE8\` is set.
- Havok body \`+0xF0\` / \`+0x120\` / \`+0x1B0\`: rotation / position / speed; \`+0x8\` = 0 while out of the world.
- \`cc +0x18\` → \`{count, forms}\`: forms of 0x24 bytes; form \`+0x4\` → shape: \`+0x8\` radius, \`+0xC\` lower ring, \`+0x10\` upper ring, \`+0x14\` top.
- \`cc +0x1E0\`: form in use. \`cc +0x1E4\`: its final speed.
- \`player +0x1F74\` \`+0x1E8\` / \`+0x1EC\` / \`+0x1F8\`: saddle joint (\`+0x24\` bit 0: in world) / body \`Riding\` / marks, bit 0 "bound".
- \`player +0x1328\`: physics controller ("ctrl"); \`+0x8\` same cc, \`+0x6C\` surf object, \`+0x80\` matrix for actor.
- \`ctrl +0xB0\`: flags \`0x2000\` ragdoll, \`0x80\` ragdoll over, \`0x800000\` check saved point.
- \`ctrl +0x168\` to \`+0x178\`: ragdoll end: 5 s, 10 km/h, 5 km/h, 1 s, 1 s in water.
- \`ctrl +0x184\`, \`+0x198\`: saved points for the 3 m test and 20 m safety net.

Functions: \`FUN_0379DD70\`, \`FUN_02D67CF4\` (copy soul to actor; Link's version); \`FUN_0344B168\` / \`FUN_0344B07C\` (pull to point / matrix); \`FUN_0344B8E4\` / \`FUN_0344B964\` (teleport to point / matrix); \`FUN_0344A890\` / \`FUN_0344AE90\` (get / set speed); \`FUN_0344A898\` (state: 0 ground, 1 air, 2 sliding, 3 flying (ragdoll)); \`FUN_0344A830\` (change form); \`FUN_0344CECC\` (controller's own step); \`FUN_02D4775C\` / \`FUN_02D474F0\` (saddle bind and joint: add / remove); \`FUN_0335C590\` (controller tick); \`FUN_0335C990\`, \`FUN_0335B3B0\`, \`FUN_0335B9F0\` (ragdoll start, tick, 3 m test); \`FUN_03362574\`, \`FUN_03361D94\`, \`FUN_033628AC\` (surf start, tick, end).

## <span style="color:#2563eb">🧩 2. Speed and spin caps, and the ragdoll snap</span>

Source: SpeedCap.md, with PlayerSoul.md.

**Affected system.** Speeds/spins Havok allows Link's bodies, and the game rule ending a ragdoll too far from the soul. Not a glitch itself; sets limits hit by the Horse Slide launch, Ragdoll Lock runaway, skew bounce and broken ragdoll.

### The ragdoll snap

🔴 **<span style="color:#dc2626">Cause.</span>** Not a speed check: every ragdoll frame the game checks a 3.0 m distance; speed follows:
1. Soul sent to \`RollingBody\` (ground-rolling capsule), 0.35 m lower; arrives one frame late.
2. Measures from the soul, 0.5 m up, to \`RollingBody\`.
3. > 3.0 m: ragdoll over.

Distance = his one-frame movement ± 0.15 m from the two heights. At 30 fps: sideways 89.9 m/s, straight down 85.5 m/s (recorded 86), straight up 94.5 m/s. At 20 fps (if the game lengthens its time step when slower): 59.9 / 57.0 / 63.0 m/s.
Formula: \`speed = (0.15 × up + sqrt(9 − 0.0225 + (0.15 × up)^2)) / frame time\`, \`up\` = 1 up, −1 down.

So Link snaps out of a ragdoll at 86 m/s falling (310 km/h), recorded twice; sideways ~90 m/s (3 m a frame); straight up ~94.5 m/s. Recorded falls: last good frame 2.98–2.99 m, next 3.00–3.01 m, then ragdoll over with soul ~85.7 m/s, then 1.0 m/s.

Falling ragdoll gains 0.52 m/s every frame, unlimited: from standstill ~165 frames (5.5 s), ~240 m of falling until snap.

**Why it is rare.** Ragdoll starts with his speed, cut first (\`FUN_0335C990\`): sideways 60 m/s, up 50, down 100, hit spin 35 rad/s. Hit push comes on top; two ragdolls at 92.8 and 96.5 m/s in their second frame were not cancelled: the soul starts at him and needs ~five frames to fall a full frame behind, by which time he had slowed to 82 m/s, 2.70 m away. A long fall does it.

**What happens to his speed afterwards.**
- 3 m rule: lost; lasts one more frame, then ~1 m/s. Stopping code not traced.
- Paraglider opened: partly kept (63.8 → 30.3 m/s one frame later; 55.4 → 24.8 four frames later).
- Spinning too fast: gone; soul and every bone set to 0.
- Normal end (slow for 1 s): already slow.

**In the split state it fails at once** (PlayerSoul.md): ragdoll starts at the actor, soul elsewhere → gap > 3 m from the first frame. Most ragdolls starting > 3 m away last 2 or 3 frames; in them the soul is still pulled, each ~6 to 8 m closer at full speed.

Normal ragdoll end: rolling slower than 5 km/h (10 km/h after the first 5 s) for 1 s, or 1 s in water.

### Speed limits per state

Physics controller does one job a frame; the job decides which bodies matter. Body that leads, limit:
- On foot, jumping, crouching, swimming, gliding: soul, 104.4 m/s.
- Falling: soul, 104.4 m/s; 60 m/s downwards.
- Climbing: soul, 104.4 m/s; \`ClimbBody\` 202.8.
- Ragdoll: \`RollingBody\`, 104.4 m/s; cancelled at 86 m/s falling, ~90 sideways. No falling limit.
- Ragdoll bones (15): 202.8 m/s.
- Shield surf, ground: board, 17.4 m/s (60 km/h); soul follows.
- Shield surf, air: board, 145.5 m/s (500 km/h); soul cannot follow faster than 104.4 m/s.
- Sand seal: its board, 22.6 m/s (80 km/h).
- Riding a horse: horse's own controller, 104.4 m/s; soul hangs on saddle.
- Teleport, warp: no limit (not a speed).

- No state exceeds 104.4 m/s: the soul itself cannot.
- Odd numbers: Havok stores a limit in one byte, so only some values exist; game number rounded up to next: 100 → 104.375, 60 km/h → 17.36 m/s, 200 → 202.8.
- Limit applies to whole speed: 104 m/s sideways leaves nothing for falling.
- Landing on shield switches board 145.5 → 17.4 at once (fell at 60 m/s, cut to 17.4, ragdoll at 17.6 m/s).
- Fastest flight in log: surf, board at 145.5 m/s, soul at 104.4 m/s for 73 frames (~250 m).
- A hit can put the soul at 104.4 m/s for one frame.
- Falling limit is only the downward part: 60 down and 85 sideways together possible.

**Speeds the actions ask for** (not body caps; a push can exceed them), from files:
- Crouch walk (\`PlayerSquatMove\`): 2.1 m/s. Swimming / swim dash (\`PlayerSwimMove\`): 1.6 / 2.3. Side step (\`PlayerSideStep\`): 5.4. Paraglider, fast (\`PlayerParashawlGlide\`): 10.5.
- Sliding, forwards / backwards (\`PlayerSlide\`): 3 / 12. Shield surf push (\`PlayerShieldRideMove\`): 12.
- Thrown by a hit (\`PlayerDamage\`, \`PlayerMiddleDamage\`): 30. By a big hit (\`PlayerLargeDamage\`): 15.8 to 30, by weapon.

### Spin limits per state

- Normal, climbing, falling, soul: 202.8 rad/s; hardly matters, actions turn him, not his spin.
- Ragdoll, first 2 or 3 frames, soul: at 202.8 rad/s in almost every ragdoll (turned to face the way he rolls).
- Ragdoll, \`RollingBody\`: 44 rad/s. Each bone: 202.8 rad/s. All bones together > 80 rad/s: ragdoll ended.
- Ragdoll start, hit spin: 35 rad/s.
- Shield surf, board: 202.8 rad/s (387° a frame).

**The second ragdoll cut-off.** \`FUN_03359ABC\` checks all 15 bones every frame; ends ragdoll if slowest-turning bone > 80 rad/s, or one picked bone > 120 rad/s. Second test looks like a developer mistake: picks a bone by its speed in m/s but keeps its spin; probably meant to end a ragdoll whose slowest bone moves > 120 m/s. As is, only spinning triggers it, never flying fast. Also ends ragdoll if its joint physics breaks down.

### Open points

- Sideways/upward snap speeds worked out, not measured. Sand seal limit (22.6) from code, not read in game.
- Whether time step lengthens below 30 fps. Which code removes speed after the snap.
- Three ragdolls switched off while \`PlayerSlippingDown\` continued, up to 76 frames; reason not found.

### <span style="color:#6b7280">⚙️ Memory</span>

- Havok body \`+0x19A\` / \`+0x19B\`: speed / spin limit, one byte each; decode table \`0x103FEB30\`.
- Havok body \`+0x1B0\` / \`+0x1C0\`: speed (m/s) / spin (rad/s).
- controller \`+0xD4\`, \`+0x4C\`: falling limit (60), which way is down.
- \`player +0x1328\`: physics controller ("ctrl"). \`ctrl +0x10\` / \`+0x14\`: \`RollingBody\` / first of 15 bones (0x2B0 apart).
- \`ctrl +0x68\` \`+0x34\` bit 1: climbing. \`ctrl +0x6C\` \`+0x5C\` bits 0 / 1: surfing / board touches something. \`ctrl +0x70\` \`+0x44\` bit 0: sand seal.
- \`ctrl +0xB0\`: \`0x2000\` ragdoll, \`0x80\` over, \`0x400000\` spun too fast.
- \`*(0x1047C3D8) +0x44\`: time step in seconds.

Functions: \`FUN_0335C590\` (picks frame's job); \`FUN_0335C990\` (ragdoll start, cuts); \`FUN_033492DC\` (sends soul to \`RollingBody\` − 0.35 m); \`FUN_0335B9F0\` (3 m test); \`FUN_03359ABC\` (spin test); \`FUN_0344CECC\` (controller step, falling limit); \`FUN_02D5A5A4\` (sets falling limit to 60); \`FUN_0348C418\` / \`FUN_0348C4A0\` (set speed / spin limit); \`FUN_03361D94\` (surf tick: 60 km/h touching, 500 km/h not); \`FUN_033637F8\` (sand seal tick: 80 km/h).

## <span style="color:#2563eb">🧩 3. Apparatus Storage: an event that never begins</span>

Source: ApparatusGlitch.md. "Event" = event flow: scripted scenes and prompts run through EventMgr.

🔴 **<span style="color:#dc2626">Cause.</span>** A shrine's motion-control terminal starts \`Demo043_0\`; events load, then play. Here it stays "loading":

- The pause menu freezes all events; closing it normally releases them.
- The memory screen changes the same switch. If it has the last word, the menu is closed but events stay frozen.
- The stuck event hasn't taken Link, so after two to six seconds he gives up waiting and can move.
- But it already counts as the running event, and only one may run, so all others are refused.

Most effects follow from the last point. Post-load effects have a second cause: the load releases the stuck event just as Link should sleep, so it takes him first. The event never starts playing in the background.

**Affected system.** EventMgr's "one event at a time" rule; Link's AI waiting state; after a load, Link's sleep/wake reset.

**Reproduction.**

1. Shrine terminal, shield out: press crouch + Camera rune together (terminal usable with camera open).
2. Use the terminal.
3. Pause, hold an item, unpause.
4. Pause, watch a memory.

Link can move; the event stays loading.

### <span style="color:#dc2626">🔴 Why Link can be controlled during an event</span>

The event hasn't got him yet. Recorded: same event all 14 times, Link free in 11 (the other three loaded a save before he gave up waiting).

- Terminal used: \`Demo043_0<EntryGyro_039_1>\` loading; Link in \`PlayerEventStartWait\`, standing ready.
- 70 to 200 frames later: still loading; Link back to \`PlayerWait\` by himself.
- Whole glitch: loading; Link walks, glides, surfs, fights, never counting as "in an event".
- Menu closed again, or a load: event plays; \`Demo_Unequip\`, \`Demo_PlayerControl\`: now it has him.

No EventInfo flag frees Link; they govern the rest of the world:

- \`is_pause_non_demo_member\`: whether actors not in the event stand still. Terminal: off, everything keeps moving.
- \`no_pause_actors\`: names that keep moving despite that flag. Terminal: not used.
- What the event tells Link to do: whether Link obeys the player. Never reached: the event doesn't play.
- EventMgr's "one event at a time" rule: whether other events can start. Applies from the moment it loads.

**\`is_pause_non_demo_member\`.** Each frame every actor asks whether it must stand still (\`FUN_037A3D84\` → \`FUN_031CBCB4\`):

\`\`\`
no event running                              -> move
the event's pause flag is off                 -> move          # flow +0x27C, bit 0x1000000
the actor takes part in the event             -> move
the actor was named in no_pause_actors        -> move
otherwise                                     -> stand still   # actor +0x370, bit 31
\`\`\`

The flag concerns others; it neither gives nor takes Link's control. About 575 of 5608 entry points have it off; every \`Demo043_0\` entry does.

**\`no_pause_actors\`.** Exceptions for events that do stop others (\`FUN_031D2128\` marks named actors at event start). Seven use it, e.g. \`Demo103_0\`, \`Demo717_0\`, \`HyruleCastle<GanonDead>\`, \`MiniGame_Bowling\`, \`RitoSongMystery<DungeonArrival>\`. More are hard-coded: Korok stones during \`Demo017_0\`, dragons, Ganon.

**What the event would do with Link.** An event owns Link by switching his AI to its demo branch (\`PlayerDemoRoot\`) and giving an action. \`Demo043_0\`: \`Demo_Unequip\` stows weapons; \`Demo_PlayerControl\` zeroes his speeds every frame (despite the name, no player control); then the gyro starts and it loops until the puzzle opens or you stop. All after "loading".

**Which events may run side by side.** \`FUN_031E00D4\` gives an event 500, "runs next to others", if type \`Async\`, or its name lacks the \`Demo\` prefix and \`is_pause_non_demo_member\` is off. \`Demo043_0\` has the flag off but a \`Demo\` name, so runs alone: as harmless to the world as a background event, as exclusive as a cutscene.

### <span style="color:#dc2626">🔴 Why the pause menu and a memory break it</span>

One switch freezes every event: EventMgr \`+0x1752C\`, value 2. While on, \`FUN_031C9744\` skips events, so a loading event loads for ever.

- Pause menu opens: on (\`FUN_02E350FC\`).
- Memory screen starts: off, because it wants to play an event itself (\`0x02F11524\`).
- Memory screen ends: on again (\`0x02F115D4\`).
- Pause menu closes: off (\`FUN_02E34F90\`).

Normally the menu closes last. Here the memory screen's "on again" comes last, so the switch stays on with no menu open.

In run 2: event appears loading at 3887; next pause 3894 (Link gives up waiting 3953); memory screen 4020 to 4028 (off 8 frames, likely the memory screen); 4028 on and stays on, Link free; 4147 menu closed once more, event plays one frame later.

Unpausing, not eating, ends Apparatus Storage. Only 7 frames separate the event's first frame and the next pause, so the pause must come at once. "Hold an item": effect unknown.

### Effects before a load

From "an event is running" (EventMgr \`+0x175B0\` ≠ 0), true from loading's first frame. "Link is in an event" (player \`+0xFC\`, or bit 17 of \`[+0x4FC]\`) is false here.

- No trigger, prompt, void-out or cutscene: \`FUN_031C80B4\` refuses every new event while one runs, unless "500" kind. Refused, not queued.
- No burning, freezing, shocking: Link's element handling does nothing while an event runs; \`FUN_02D44414\` (each frame, incl. damage over time) and \`FUN_02D43CC0\` check first. Covers all three: likely.
- Endless stamina: running out never marked while an event is active (\`FUN_02D61180\` → \`FUN_02D90838\`).
- Hearts not endless: a ragdoll took the last quarter heart four times.
- Time and weather stand still: time manager (\`FUN_0365F558\`) and weather manager (\`FUN_03666714\`) skip work while an event runs.
- Cannot save: \`FUN_02E3BFF4\`.
- Void does nothing; he keeps falling: see below.

**The void.** On touching a BottomTag, \`PlayerNormal\` requests void-out \`Demo048_0\` (\`FUN_02DDFD30\`) and marks it requested (player \`+0x8E4\`, bit 0x100). Refused. AI enters \`PlayerHellStartWait\` ("waiting for the void to begin"), re-requesting \`Demo048_0\` every frame until accepted, e.g. after a load, in the new save.

### What a load does, and what it misses

**Link is never deleted.** \`GameROMPlayer\`, Link's actor, is resident. A load (\`FUN_02C268D0\`, step = word at \`0x10463E60\`):

- Step 3: scene marked loading.
- Step 5: resident actors, Link included, asked to sleep.
- Step 0x10: every running event cancelled; new ones allowed again.
- Step 0x12: all other actors deleted.
- New map: \`GameROMPlayer\` woken (\`FUN_02C294DC\` → \`FUN_02E398C8\`).

Reset only on waking from sleep (\`FUN_0378B838\`): AI restarts; riding link cleared, re-tied to the horse if the save says he rode; flags and speeds cleared; then one block reads the new save: hearts, stamina, position, gravity, body settings, effects (\`FUN_02D5A948\`). Falling asleep alone changes none of this. Last block skipped in death state (player \`+0x364\`, bit 0x10).

**Where the glitch gets in.** Link is told to sleep at step 5, but events are cancelled only at 0x10. In between, the load releases the stuck event, which starts playing:

- Steps 5 to 6: normally Link sleeps. Here the event goes loading → playing and takes Link (\`Demo_Unequip\`).
- Until the new map stands: normally asleep 60 to 350 frames. Here awake, never asleep.
- Step 0x10: event cancelled.
- New map: normally he wakes and reads the new save. Here nothing to wake, so nothing is read.

An event wakes the actors it takes, and waking cancels a sleep request (\`FUN_031C0BF4\`). Sleeping even one frame sufficed to load the new save's hearts. In those cases he was still in \`PlayerEventStartWait\` at load; when free, he never slept. So load only once you can move him.

After a load:

- Voids out at once, near (0, 0, 0): AI still in \`PlayerHellStartWait\`; the event is gone, so \`Demo048_0\` is accepted. Why near (0, 0, 0) unknown (not given the save's position, or safe-place list empty).
- 30 hearts in a 3-heart save: max hearts is PlayerInfo \`+0x64\`, read from the save's \`MaxHartValue\` only in the wake-up block. Gone after the next clean load. Horned Statue keeps them (likely): trading writes the save's \`MaxHartValue\` from his hearts.
- Horse save: not mounted, since AI didn't restart, so nothing puts him in the riding state.
- A warp pulls him back to the horse: below.
- Broken glider: below; cause unknown.

**The horse that pulls him back (run 5).** A Kakariko horse save loaded during storage; stuck event takes Link, he never sleeps; he stands at the save's place on foot. Later he warps to Hebra Tower (normal load, he sleeps), wakes there riding (\`PlayerRideHorse\`), and 64 frames later is back in Kakariko, falls off and lands in water in a Kakariko never loaded around him. RollingBody stayed at the tower.

Why: waking from sleep ties Link to a horse if the save says he rode (\`Horse_IsRide\`), and puts him on it wherever it is. Normally the flag clears on dismounting or warping from the saddle (likely). Here he never sat on the horse, so nothing cleared it; the first real wake-up, the warp, read it. Flag still on: likely, not logged.

**The broken glider.** Opens, but Link falls as if closed; cause unknown. Speed down grows 1 m/s per frame, as in free fall (normally settles near 3.3 m/s); gravity, falling limit, physics switches and flag words are the same as a good glide. The brake is added atop the controller's fall and is missing when broken: only gravity acts. \`+0xB0\` bit 0x40000 is not the brake either: the glider sets and clears it after a timer (\`FUN_0335D704\`, \`FUN_0335C164\`) and moves his ragdoll bodies with him.

Every broken glide follows a save loaded during storage where the stuck event took Link and he never slept; the next clean load fixes it. So it is something only waking sets. Failed leads: the 9.0 written at wake-up (\`FUN_0344E874\`) is the same in good and broken glides; glider brake computed in \`FUN_0344CECC\`. A "Glide" profile (\`FUN_0335BD50\` → \`FUN_0335A710\`) is set in every glide. Remaining lead, unexplained: main RigidBody word \`+0xA8\` = \`0000000E\` broken vs \`0000000A\` good (bit 0x4 more).

### Stored weather and stored heat

World manager (\`*0x1047BE88\`) counters:

- \`+0x60C\`: a set weather (\`+0x649\` says which), from a Wizzrobe or scripted place.
- \`+0x614\` to \`+0x628\`: hot, cold or burning air, from hot/cold places (lava likely).

Nearby, the source keeps resetting its counter to 4 frames. \`FUN_03677EF0\` counts down; at 0 the effect ends. But the world manager calls it only while no event runs (\`FUN_03678C38\`). During Apparatus Storage counters never drop: one touch and the effect stays. Nothing new enters, since the weather manager itself stands still. When the event ends, counters should expire within 4 frames.

### How to end it

- Open and close the pause menu: the event plays, takes Link, ends after 20 to 30 frames.
- Void-out or game over can't: their events are refused.
- Loading a save ends the event, but Link may carry his state over.
- A second clean load of any save should fix him (likely); broken glider excepted.

### <span style="color:#6b7280">⚙️ Addresses</span>

- EventMgr \`*0x1046D3AC\`: \`+0x175B0\` running event, \`+0x1752C\` value 2 events frozen, \`+0x174B7\` respawn refuses events, \`+0x175D0\` bit 0x20000 load refuses events.
- Start event: check \`FUN_031C80B4\`, priority \`FUN_031E00D4\`, cancel all \`FUN_031C9F04\`.
- Event flow player: flow \`+0xE0\`; phase \`+0x18\`, waited-for \`+0x5C\`; loading \`FUN_02DD0498\`.
- Elements: \`FUN_02D44414\`, \`FUN_02D43CC0\`; "event running" \`FUN_031CA674\`.
- Pause test: \`FUN_031CBCB4\`, flow flag \`FUN_031D20C0\`, exceptions \`FUN_031D2128\`.
- \`PlayerControl\` action: enter \`0x02C69E1C\`, frame \`0x02C69E98\`.
- Void-out: ask \`FUN_02DDFD30\`, waiting state enter \`0x02C985EC\`, frame \`0x02C986D4\`.
- Load: \`FUN_02C268D0\`, step \`0x10463E60\`, scene \`*0x10463EA0\` \`+0x556\`.
- Sleep/wake: \`FUN_0378B7C4\`, \`FUN_0378B838\`; Link's reset \`0x02D5A3E4\`, \`0x02D5A948\`; process state actor \`+0x54\`.
- World manager \`*0x1047BE88\`: \`FUN_03678C38\` each frame, \`FUN_03677EF0\` counters.

Probe: \`scripts/probes/apparatus_probe.py\`, log \`botw/apparatus.txt\`.

🔗 **<span style="color:#0891b2">Connections.</span>** Sets up Ragdoll Lock (section 4), which needs "event already running". The same "event active" flag (EventMgr \`+0x175B0\`) makes \`PlayerRideHorse\` skip dismounting in Locked State (section 6). Load-during-storage (Link never sleeps) also ends Ragdoll Lock's spinning SensorForArea, and leaves the broken glider.

## <span style="color:#2563eb">🧩 4. Ragdoll Lock: a ragdoll nobody switches off</span>

Source: RagdollLock.md, with ApparatusGlitch.md.

🔴 **<span style="color:#dc2626">Cause.</span>** Link's ragdoll is a physics switch, not an AI state. \`PlayerSlippingDown\` turns it on and should turn it off when it ends. Exception: if Link is dead or being voided out, it leaves the ragdoll on, because the following death/void-out event will clean up. In Ragdoll Lock that event is refused: another event counts as running. Link eats, is alive again, continues in normal AI states. Nobody is left to turn the ragdoll off. Thereafter normal states decide what he does, the ragdoll where his body is.

**Affected system.** Ragdoll switch (physics controller \`+0xB0\`, bit 0x2000), \`RollingBody\`, soul's pull to it, camera point, attention point, SensorForArea.

**Reproduction.**

- Shrine: Apparatus Storage with under one heart; ragdoll into a void plane (BottomTag) — no cutscene, 0 hearts; pause, eat, unpause.
- Overworld: hold One-Hit Obliterator; ragdoll into a BottomTag as a Korok puzzle completes; eat while the Korok seed prompt is up.

Needed: an event already running (shrine: terminal \`Demo043_0\`; overworld: Korok \`Demo017_0\`); 0 hearts or a void-out requested as the ragdoll ends (the void, with less than a heart / with the One-Hit Obliterator); alive again before that event ends (food). \`Demo017_0\` may start while Link is airborne (\`is_startable_air\`), so it works mid-fall.

### <span style="color:#dc2626">🔴 Cause, step by step</span>

- Knocked down: \`PlayerSlippingDown\` turns the ragdoll on (\`+0xB0\` bit 0x2000) (\`FUN_0335C990\`).
- Touches the void: \`PlayerNormal\` marks a void-out requested (player \`+0x8E4\`, bit 0x100) and leaves \`PlayerSlippingDown\` (\`FUN_02D164E8\`).
- State ends: stops the ragdoll only if alive and no void-out requested. Here it does not (\`FUN_03349988\`).
- Void-out or death event: requested, refused: an event is running (\`FUN_031C80B4\`).
- Eats: life ≥ 1. Waiting states end; none touches the ragdoll (\`0x02D04760\`).
- Back to normal: standing, walking, gliding; none looks at the ragdoll switch.

\`\`\`
PlayerSlippingDown ends:
    if Link's life >= 1 and no void-out was asked for:
        stop the ragdoll            # FUN_03359A44: RollingBody out of the world, switch off
    else:
        leave it on                 # the event that follows will deal with it
\`\`\`

Recorded: 14859 falls off shield, \`PlayerSlippingDown\`, ragdoll on; 14908 0 hearts, \`PlayerDeadWait\`, ragdoll stays on (0-hearts half of rule; no void-out requested); 15115 eats, alive; 15135 terminal's event plays, ends 15157; then \`PlayerFall\`, walking, gliding, \`ragdoll job: yes\` throughout.

**Everything that stops a ragdoll** (seven):

- \`PlayerSlippingDown\` ending, alive and not voiding out.
- Death action, only from the game-over event.
- Void states \`PlayerHell\`, \`PlayerHellNoFade\`, only from the void-out event.
- Placing Link by force, e.g. warp (\`FUN_02D66ABC\`).
- Starting a new ragdoll (stops the old one first).
- Spinning too fast (slowest bone over 80 rad/s, or a picked one over 120: \`FUN_03359ABC\` stops ragdoll, zeroes every speed) — only one running every frame regardless of state.

Observed endings: loading a save, and a real game over.

### What Link can do, and why

Each frame the physics controller picks one job, first that applies (\`FUN_0335C590\`): climbing, shield surfing, sand seal, ragdoll, normal. AI not asked.

- Draws weapons and "walks" while limp: AI runs normally; only the body belongs to the ragdoll. Walking speed goes into a body then moved to the ragdoll's place.
- Shield surfing works: surfing precedes ragdoll in the list, so the ragdoll waits while he surfs, resumes when he stops.
- Glider: gliding is an AI state with no job of its own.
- Shield jump, glide, then bow: posture right again. Pose is animation and returns with a new one; switch stays on (likely).

Like Horse Moon Jump: something one state turned on stays on, because the state was left by a path expecting someone else to clean up.

### The glider that speeds up without end

In a ragdoll the soul is sent to the rolling body every frame: speed = distance × 30, max 104.4 m/s (\`FUN_0335B3B0\`). A normal ragdoll ends when over 3 m apart: sets "over" bit (\`+0xB0\`, bit 0x80), which \`PlayerSlippingDown\` reads and ends. In the lock that state is gone: bit set, unread, and the pull ignores it, so it continues at any distance. The ragdoll also re-puts his character controller in state 3 ("flying") every frame, where the usual falling limit doesn't apply.

Glider open:

1. Soul flies on alone, gliding at normal 3 to 9 m/s; Link's position and model stay at the limp body. Pull back = gap × 30. The pause speed meter shows this pull request (e.g. 562 m/s at 18.7 m), not his travel speed.
2. Then position runs away: gap between position and soul doubles every frame, e.g. 21 m → 2.9 km in 8 frames → 95 000 km after 23; stops when the glider closes, resumes when opened; eventually too large for a number.

Direction: away from soul; only glider open; factor 2 throughout: something adds the whole gap to position once per frame. Other runs behaved the same; a single-frame glide doubled the distance exactly once.

**What does it.** Opening glider sets two physics controller bits (\`+0xB0\`, bits 0x10000 and 0x40000, \`FUN_0335D704\`); closing clears them (\`FUN_0335D74C\`). While 0x10000 on, \`FUN_03359ABC\` every frame:

\`\`\`
Link's matrix = Link's matrix + the soul's speed x the length of a frame
\`\`\`

Normal glide: soul's speed = glide speed, so this only puts him where the soul is about to be. Lock: soul's speed = pull, gap × 30; × one frame (1/30 s) = gap. So each frame the gap is added to his position, gap doubles, next pull doubles. Grows with any gap; 1 m → 1 km in ten frames. Then the game uses broken numbers, fitting crashes after long flights (likely).

Shield under feet: surf job instead; no pull; stayed within 104.4 m/s.

### What the camera follows: a point, not a body

Link has a separate camera point (player \`+0x1268\`), computed every frame by \`FUN_02D4E254\`; the camera reads only this.

\`\`\`
normal:    camera point = Link's position + a small fixed offset (crouching, swimming, riding ...)

ragdoll:   wanted offset = RollingBody's place - Link's position        # sideways only
           eased offset  = moves a limited step towards the wanted one  # player +0x1B34
           camera point  = Link's position + eased offset
           its height    = RollingBody's height, at once, not eased
\`\`\`

It checks the ragdoll switch, not the state (\`FUN_02D32F64\`: \`+0xB0\`, bits 0x40 and 0x200). Bit 0x40 turns on with the ragdoll (\`FUN_0335D224\`), off in \`FUN_03359A44\`, the routine the glitch skips. So in the lock the camera always does this. Link surfs away, RollingBody stays; the point hangs between: sideways trails Link, height RollingBody's. Surfing off at 61 m/s, camera followed sideways at nine tenths his speed. Without ragdoll the eased offset returns to 0 with the same limited step: slow drift back to Link after a load.

Measured (run 5): after a one-frame glide threw Link 1120 m from RollingBody, the camera point crept toward RollingBody 0.2 m/frame (12.0 m per 60 frames), height staying at RollingBody's; it crept back at the same speed when he returned.

**Attention point.** Every actor has an attention position (\`+0x28C\`) for lock-on and button prompts. Link's routine (\`FUN_02D4EFE4\`) only copies the camera point, so always the same place; lock-on measured from there too (\`FUN_03170428\`). They differ only briefly during a save load (attention point at his feet, camera point 0.95 m higher).

**Which prompts follow the attention point.** Each prompt: AttClient file with check list; all must pass. Area checks have switch \`FromPlayer\` (目標側基準):

- \`FromPlayer\` false: area on the object (its matrix or a bone + check offset); tests whether Link's attention point is inside. Prompts: shrine elevator (\`DungeonEntranceElevator\`, Boot), leaving a shrine (\`WarpPoint_Remains\`, Leave), doors (\`Door_Open\`, \`SheikerInpaDoor_Open\`), pulling the Master Sword, catching items stuck in trees/walls, beehives, riding Sidon.
- \`FromPlayer\` true: area on Link's own matrix, a fan in front of him; tests whether the object's attention point is inside. Prompts: talking (all 10 Talk clients), picking up, chests, mounting a horse, cooking, sleeping, praying, buying, most others.

Checks:

- Area, \`FromPlayer\` false: Link's attention point (player +0x28C) in the area's frame on the object (\`AttCheckArea::check\` 0x035D67F0).
- Area, \`FromPlayer\` true: object's attention point in the area's frame on Link's matrix.
- \`Line\`: ray from object's attention point to Link's (0x0339C0E0; sphere cast when Radius > 0).
- \`Angle\`: which side of the object Link is on and his facing (0x035DB464).
- \`Screen\`: object's attention point inside camera view (0x03190100).
- riding, swimming, carrying, fire: Link's state, from the attention manager's player object (*0x1046CE48 +0x6AC).

Examples: shrine elevator = Screen + area on object (1.1 m) + Line; talking = area on Link (2.5 m fan) + not riding + not swimming + line of sight.

Checks run in file order; first failure ends it (0x035DFDA8). Sizes = object's bounding box unless \`ForceEditModelArea\` set; \`Fixed\` always added, \`Margin\` only once prompt shown. In the lock an NPC inside the talk fan may give no prompt: line to the attention point blocked.

### SensorForArea spinning

SensorForArea enters area triggers: four spheres up his height, origin at feet. In runs it began turning about its origin, hitting triggers meanwhile, stopping much later.

- Hangs on no bone, so the routine placing Link's other bodies skips it. Only \`FUN_02D62838\` moves it. Each frame it requests: go to Link's position, and spin 0. Never a direction.
- Game keeps its own copy of each body's spin. \`FUN_034A3BDC\` compares a request with the copy, not the body, dropping it if equal. Copy says 0, so "spin 0" is never passed on. Once the real body has a spin unknown to the copy, it keeps it.

**What starts it** (run 2, frame 15364):

1. Link's position ran away; sensor told to follow: 45 km in one frame, 1.35 million m/s.
2. Every physics step the engine checks each body's speed and spin (\`FUN_040CCB88\`). Any part over 1 000 000, or not a number: body called broken, speed and spin both set to (1, 0, 0).
3. (1, 0, 0) as speed is harmless, 1 m/s; as spin, 1 turn in 6.3 s about X.
4. Link returns to a sane place; sensor follows again. Spin never requested, so stays.

Survives loads, leaving the shrine, game over: a load deletes neither Link nor the spin. Other bodies safe: they follow a bone.

**What ends it: loading a save in Apparatus Storage**, so Link never falls asleep (run 4):

The game freezes bodies of an actor that must stand still, releases them later (\`FUN_0348D708\`, \`FUN_034A4FA0\`). Freezing keeps the body's real speed and spin; release re-requests them. At release the real spin was (1 0 0) while the copy was (0 0 0); the request differs from the copy and passes; next frame the usual "spin 0" also differs from the copy and gets through. Normal load: Link put to sleep and placed again, game discards kept values (\`FUN_034C044C\`, \`FUN_034A5150\` sets them to 0); release then requests 0, equals the copy, dropped. Sleep discarding them, and the stuck event preventing it: likely. Restarting the game ends it.

While spinning, the sensor's top sweeps a ~1.8 m circle around his feet, so nearby triggers can fire though he stands beside them.

### <span style="color:#16a34a">🟢 How to fix it</span>

1. Knocked down again, stand up with at least one heart, not in the void (not tested).
2. Warp (not tested).
3. Spin very fast: should end it with all speed lost (not tested).
4. Real game over or void-out, once no event blocks it (game over recorded).
5. Load a save (recorded).

### <span style="color:#6b7280">⚙️ Addresses</span>

- Physics controller: player \`+0x1328\`; \`+0xB0\` bit 0x2000 ragdoll on, 0x80 over, 0x400000 spun too fast.
- RollingBody: controller \`+0x10\`.
- Camera point: player \`+0x1268\`, eased offset \`+0x1B34\`, computed \`FUN_02D4E254\`, read \`FUN_02D3C9D4\`.
- Attention position: actor \`+0x28C\`.
- SensorForArea: moved by \`FUN_02D62838\`, \`FUN_0348A4BC\`; spin request \`FUN_034A3BDC\`, copy (body \`+0x80\`) \`+0x38\`, real (body \`+0x5C\`) \`+0x1C0\`; copied in \`FUN_03488D08\`; engine check \`FUN_040CCB88\`, limit \`0x1047FFF0\`.
- Glider on/off: \`FUN_0335D704\` / \`FUN_0335D74C\`, \`+0xB0\` bits 0x10000, 0x40000; matrix moved in \`FUN_03359ABC\`.
- Freeze / drop kept: \`FUN_0348D708\`, \`FUN_034A4FA0\` / \`FUN_0348D9CC\`, \`FUN_034A5150\`; kept speed, spin (body \`+0x80\`) \`+0x10\`, \`+0x1C\`.
- Start / stop / every frame / spin check: \`FUN_0335C990\` / \`FUN_03359A44\` / \`FUN_0335B3B0\` / \`FUN_03359ABC\`.
- Job choice: \`FUN_0335C590\`.
- \`PlayerSlippingDown\` ends: \`0x03349988\`.
- Void-out requested: player \`+0x8E4\`, bit 0x100.
- Death state: enter \`0x02D03878\`, frame \`0x02D04760\`, requests \`Demo006_0\` via \`FUN_02DDFCBC\`.
- Void states: \`PlayerHell\` frame \`0x02C96B14\`, \`PlayerHellStartWait\` frame \`0x02C986D4\`.

🔗 **<span style="color:#0891b2">Connections.</span>** Built on Apparatus Storage (blocking event). Shares ragdoll's 3 m rule and soul's distance × 30 pull with Player Soul and Speed Cap sections. SensorForArea reset to (1, 0, 0) by \`FUN_040CCB88\` = same emergency stop behind the Rotation Bug's east slide (section 11).

## <span style="color:#2563eb">🧩 5. Horse Moon Jump: Link on two horses at once</span>

Source: MoonJumpGlitch.md, with PlayerSoul.md.

🔴 **<span style="color:#dc2626">Cause.</span>** The Mounted Archery mini game ends by putting Link on his registered horse, first getting him off his current horse only if it thinks he is not on his registered horse. While he tames a wild horse, the registered horse is still the last ridden, so the get-off is skipped and he is put on the registered horse while still on the wild one: two horses. Everything after is a leftover of the wild horse that nothing cleans up: the model stays on the wild horse, TgtChemical and SensorForArea follow his main body, the stuck saddle disables the ground check (mid-air jumps, frozen respawn and save point, the save stuck on the Final Trial), and the registered horse keeps him as rider. Mounting something fixes it.

**Reproduction.** At the Mounted Archery Camp, start the mini game on your registered horse; ride back to the cliff, jump off onto a wild horse; let the timer run out while it bucks.

### 1. The mini game's timer

\`MiniGame_HorsebackArchery\`, entry \`Game_Npc_FaronWoods009_EachFrame\`. Continues each frame while time is left (60 s) and either Link is riding with \`Horse_Is_LastRidden_Owned\` on, or he is jumping or in the air. Getting off and walking ends it at once; jumping off the cliff does not (in the air). On the wild horse he is riding again and the flag is still on.

### 2. Why the game thinks he is on his own horse

\`HorseMgr\` keeps links to the registered horse (\`+0x10\`) and the horse ridden last (\`+0x1C\`). Each frame \`FUN_03310B90\` sets \`Horse_Is_LastRidden_Owned\` to whether they are the same. The horse's AI, \`HorseRiddenAI\`, sets "ridden last":

\`\`\`
enter (FUN_032D9714):
    if Link is the rider and the horse needs taming:  start bucking
    if the horse's nature is not wild:                 last ridden = this horse      # at once
calc (FUN_032D9AB4):
    if the taming has just succeeded:                  last ridden = this horse      # only now
\`\`\`

While a wild horse (nature 2) is tamed, the registered horse is still the last ridden, so the flag stays on. On a nature 0 horse (\`Horse.Nature\`) the flag goes off as soon as Link lands, and the glitch fails.


### 3. The skipped get-off

Entry \`Finish_..._StepStart\`, when the time is up:

\`\`\`
stop Link, whistle, wait 20 frames, dialog, wait 80 frames, fade out
if Horse_Is_LastRidden_Owned is off:
    GameROMPlayer.Demo_PlayerHorseGetOff          # skipped: the flag is on
stop the registered horse, clear fire / ice / shock
move the registered horse to the start            (-247.73, 129.03, 3458.40)
move Link to the same place                       (-247.69, 131.13, 3458.45)
GameROMPlayer.Demo_RideHorse(registered horse)    # always
fade in, show the result
\`\`\`

The script assumes "flag on" means Link is on his registered horse. Once the wild horse is tame the flag is off and he gets off properly, so the timer must end while he is bucked.

### 4. Two horses

\`Demo_RideHorse\` (\`FUN_032D5DA0\` → \`FUN_033053BC\` → \`FUN_03305188\`) ties Link to the new horse without checking whether he is already on one.

- His ride link (player \`+0x1F74\`) names one horse only: overwritten from the wild horse to the registered one.
- Each horse's rider mark (ride data \`+0x100\`) and its own link to its rider: still "Link" on both.
- The saddle his model is bound to: stays on the wild horse (see 5).

Getting off (\`FUN_0330556C\`) deals only with the horse the ride link names then, now the registered one, so nothing releases the wild horse.

**Why he cannot mount the registered horse again.** Getting off does not release the registered horse either:

1. Before clearing her rider mark and her link to Link, the get-off asks whether Link may touch her (\`FUN_0378DE50\` → \`FUN_0378F2D4\`). No: he is still tied to the wild horse. Both steps are skipped; Link's own side is cleared anyway.
2. Link is on foot, but Epona still has "Link" as her rider.
3. Her \`HorseRiddenAI\` turns off her A prompts \`Ride\`, \`Ride2\` and \`JumpRide\` when it starts (\`FUN_0331E314\`), and on again when it ends (\`FUN_0331E264\`), which is when she has no rider (\`FUN_032D9AB4\`). That never happens.
4. A horse with a rider does not accept a new one anyway (\`FUN_0331DFAC\`).

She is stuck until she reloads (e.g. a warp unloads and reloads her with no rider).

### 5. The model stays on the wild horse

On a horse, Link's model is bound to a saddle bone by its own struct, which has its own link to the horse (ride link \`+0x158\`). While actor \`+0x328\` points at that struct, his model (\`FUN_037A6980\`) and all his bone-following bodies follow the saddle.

- Mounting (\`FUN_02D470A8\`): marks the bind as not bound (bit 0 of ride link \`+0x1F8\`), but leaves \`+0x328\` and the old saddle in place.
- Each frame while riding (\`FUN_02D4775C\`): not bound → binds to the new horse; does nothing if the game may not read that horse right now.
- Getting off (\`FUN_02D474F0\`): clears \`+0x328\`, but only if the mark says bound.

**One partner at a time.** An actor being updated may read another only if the two are tied together. Mounting asks for that tie: "update Link after this horse" (\`FUN_0378B094\`). Each actor has room for one such partner.

1. He lands on the wild horse; the tie to it is made.
2. \`Demo_RideHorse\` asks for a tie to Epona; dropped, because Link already has a partner (\`0x0378B8E0\`: partner not 0 → return).
3. Each frame the bind step asks "may Link read Epona now?" (\`FUN_0378F2D4\`). She is not his partner, so no; the step quits before binding.
4. Getting off releases the tie only if the partner is the horse he gets off (\`FUN_0330556C\`). It is the wild horse. The mark says "not bound", so the saddle is not cleaned up either.

So when he leaves Epona the riding bit goes off but the bind stays on the wild horse: the split. The tie goes when the wild horse unloads; the bind in \`+0x328\` does not: it then points to a struct holding no horse, yet stays in use. The bind survives warps, loads, the title screen and a new game. The wild horse losing its rider or dying does not free him either.

The wild horse climbs and lifts him, rising about 2 m a second. His body is pulled to the height of his own position, which is on the horse; only shield surfing and ragdoll let it drop. Why the horse rises is unknown.

### 6. TgtChemical and SensorForArea on their own

From \`Player_Link.physics.yml\`:

- \`Body\` (the hurtbox) and \`AtkPlayerBody\` follow \`Spine_1\`, so they go with the model, on the wild horse.
- \`TgtChemical\` and \`SensorForArea\` follow no bone, so they go with Link's main body.

His model, hurtbox and actor position are on the wild horse. TgtChemical (fire, ice, shock) and SensorForArea (area triggers) follow his main body, the part you steer, which can end up far from the model. Shield surfing moves him because the surf has its own body, \`SurfingCharacter\`; Locked State records the same.

### 7. The moon jump

At \`0x02D19894\` the game decides whether to switch him from standing or walking to falling; it does not while any of these holds:

- ride link \`+0x18\` bit \`0x1\`: riding.
- \`+0x8EC\` bit \`0x1\`: standing on something.
- \`+0x8DC\` bit \`0x80000\`: ragdoll.
- \`+0x8DC\` bits \`0x2\`, \`0x40\`, \`0x80\`, \`0x400\`, \`0x4000000\`; \`+0x8E0\` bits \`0x10000\`, \`0x200000\`, \`0x800000\`: jumping and other states of his.
- \`+0x1E7C\` bits \`0x8\`, \`0x10\`: frozen, shocked.
- \`+0x894\` bit \`0x10000\`, \`+0x844\` bit \`0x100000\`: not identified.

The jump (\`FUN_02D1068C\`) starts from standing or walking and checks the button, the braking animation and two state bits, but not the ground. If one reason stays on, every jump press works in mid-air.

The one that stays on is "standing on something":

1. Link's update (\`FUN_02AF5CD8\`) runs the ground check (\`FUN_02D4A4D0\`) only when \`+0x328\` is 0 (\`0x02AF5F28\` and branches). With the bind stuck, it never runs.
2. The ground check clears the standing bit each frame, sets it again if there is ground, and marks him "on the ground" for the save point.
3. Walking (\`PlayerMove\`, \`FUN_02CB3180\`) sets the standing bit itself when it starts (\`0x02CB3284\`).

So: get the saddle stuck, then take one step. The moon jump does not need the wild horse; it persists after the horse unloads. The standing bit is turned off by the launch of Revali's Gale (\`PlayerSuperJump\`), a map load, or mounting; not by the charge alone (\`PlayerSuperJumpCharge\`).

### 8. The frozen respawn and save point

\`FUN_02D635FC\`, every frame, keeps one point, player \`+0x1D14\`: where Link returns after falling or drowning, and what goes into \`PlayerSavePos\`.

- On the ground, nothing blocking: moves to him and is written to the save.
- Riding an awake horse: moves to the ground under the horse and is written to the save.
- Riding a sleeping or missing horse: stays where it was, and that old place is written to the save again.
- Blocked: stays where it was; nothing is written.

"Blocked" is any of: neither on the ground nor riding, ragdoll, the flag \`PSavePosNotUpdate\`, \`+0x844\` bit \`0x400000\`, \`+0x8E0\` bit \`0x100\`, \`+0x854\` bit \`0x20000000\`, \`+0x8D4\` bit \`0x8\`, or one of two map checks. He is blocked because he is neither riding nor "on the ground", and the ground check does not run. A normal warp sets the point once by force (player \`+0x1170\`, then \`+0x1174\`), skipping every check; this is what happens in the Final Trial's first room.

### 9. The Final Trial that will not go away

A medallion can be anywhere, so the game keeps the old save until Link has really landed:

1. When you choose the medallion (\`FUN_02139DB8\`, the "/WarpIcon" branch), the game copies your last saved place into a manager that stays in memory (\`*0x104698F8\`): position \`+0x380\`, map type \`+0x38C\`, map name \`+0x3D8\`, angle \`+0x424\`. Loading a save in the Final Trial makes that \`MainFieldDungeon\` / \`FinalTrial\`.
2. On arrival (\`FUN_02DD4918\`, event \`Demo005_1\` at \`WarpMarker\`), it sets a "pending" byte, \`+0x37E\`, and moves the medallion's saved place (\`WarpDLC_DestPos\`) to where Link is.
3. Every frame while the save point is blocked and pending is set, \`FUN_02D635FC\` writes that old place, map included, into the save, and sets his respawn point to the medallion.
4. The first frame Link is properly grounded, pending is cleared.

In the glitch step 4 never comes. The stuck place is not special to the Final Trial: a medallion warp out of a shrine restores the shrine instead, and the wrong place ends up in the save file.

- Only the Travel Medallion sets the pending byte.
- A new game does not help: it resets the save flags, not this manager.
- Closing the game fixes it: the manager is made at start-up.
- Mounting fixes it: the save point opens again.
- A new medallion warp replaces the stuck place.
- The pending byte is not part of a save, so every save loaded afterwards is overwritten once the save point code runs. A file already saved wrong is not repaired.

The respawn point can become (0, 0, 0): step 3 takes it from \`WarpDLC_DestPos\`, part of a save and (0, 0, 0) in a save that never placed a medallion. From the Trial of the Sword (map type containing \`AocField\`) the copy is the Master Sword's place in Korok Forest (F-2), because you cannot save there.

### <span style="color:#16a34a">🟢 10. Why mounting fixes it</span>

By then the wild horse is gone, and with it the tie. Mounting makes a new tie, so the saddle binds properly, and the save point opens while he rides. Getting off then finds the mark "bound", clears \`+0x328\`, and the ground check runs again. Any horse works once the first wild horse is gone; while it is still loaded, mounting a different horse should not fix it.

### 11. Other places where it works

The glitch needs an event that runs \`Demo_RideHorse\` while Link rides something other than the horse the event puts him on. Four event flows use that action; one more has a safe version:

- \`MiniGame_HorsebackArchery\`, finish: puts him on the registered horse; gets off only if \`Horse_Is_LastRidden_Owned\` is off. Works.
- \`MiniGame_HorseRace\`, finish (Highland Stable): registered horse; no check at all. Softlock if he lands after the event has started.
- \`OldKorok_Help\`, \`InitTalk_OldKorok\` (every Hestu talk): last ridden horse; checks Link is riding. Does not work.
- \`Find_Impa\`, talk with \`Npc_Kakariko005\` or \`007\`, before that quest step is done: last ridden horse; checks Link is riding. Works, from a bucking wild horse.
- \`HyruleCastle\`, \`BeastGanonBattleReady\` (\`Demo_RideHorseForEvent\`): horse for the fight; ties him only if he is not riding (\`FUN_032D63D0\`). Does not work.

**The horse race (a softlock).** The finish puts him on the registered horse, moves it and Link to the start, and runs \`Demo_RideHorse\` with no get-off and no flag check. If he lands on a wild horse while the finish event is already playing, he is tied to it and neither moves; his AI stays \`PlayerCalmHorseDown\`, \`Demo_RideHorse\` never starts, and the screen stays black. Why: an event pauses every actor not part of it (\`is_pause_non_demo_member\`; check \`FUN_031CBCB4\`, actor flag \`0x3F\`); an actor updated after another is paused with it (\`FUN_0378AA30\`), so Link is paused too; the event's \`Demo_RideHorse\` waits until Link has done it (\`IsWaitFinish\`), which never happens. In the archery game he is on the wild horse before the event starts.

**The Kakariko guards (works).** In \`Find_Impa<Finish_Npc_Kakariko005_Talk>\`, Link jumps off the Master Cycle near the guard, lands on a bucking wild horse, and the guard's talk loads and plays. Its \`Demo_RideHorse\` moves the ride link to the last ridden horse (Epona) while the bind stays on the wild horse: two horses. When the talk ends the riding bit goes off and the bind stays stuck. No button is needed: the talk starts from being near, never with \`PlayerEventStartWait\`. Needs \`Find_Impa_Finish\` off and \`Npc_Kakariko005_First\` off, a registered horse ridden last, and a wild horse still bucking.

**Hestu.** If Link is riding anything, the talk puts him on the last ridden horse. The Master Cycle counts as riding but never becomes "last ridden". Also, events have a setting \`vanish_motorcycle\` (EventInfo, flag \`0x20000\` at event \`+0x278\`); while such an event is current, the cycle's AI (\`MotorcycleRoot\`, \`FUN_02770A14\`, check \`FUN_02770274\`) throws the rider off and removes the cycle before the talk checks \`CheckPlayerRideHorse\`, so \`Demo_RideHorse\` is skipped. Every event that runs \`Demo_RideHorse\` has this setting. With a bucking wild horse, no Hestu talk started.

### <span style="color:#6b7280">⚙️ Memory layout</span>

Key fields:

- \`+0x1F74\`: ride link. \`+0x8\` / \`+0xC\`: the horse he is tied to (process unit and id). \`+0x18\` bit \`0x1\`: riding. \`+0x158\` / \`+0x15C\`: the horse his model is bound to. \`+0x1F8\`: bit \`0x1\` bound, \`0x2\` place again, \`0x4\` off.
- \`+0x328\`: the bind in use; 0 = the model follows his position. While set, the ground check does not run.
- \`+0x68\`: the actor he is updated after (his partner); \`+0x6C\` the one updated after him, \`+0x70\` the request.
- \`+0x1D14\`: respawn point; \`+0x1D20\` the copy that is saved. \`+0x1170\`: one forced point (position \`+0x1174\`, angle \`+0x1180\`).
- Ride data \`+0x100\`: low byte the rider (0 none, 1 Link, 2 enemy, 3 NPC), \`0x400\` being tamed. Ride data \`+0x0\`: \`0x800\` wild nature.
- \`*0x1046D780\` \`+0x10\` / \`+0x1C\`: registered horse / horse ridden last. \`*0x104698F8\` \`+0x37E\`: the old save place is pending.

**Ways the game could have avoided it:** always run \`Demo_PlayerHorseGetOff\` before \`Demo_RideHorse\` when Link is riding; set "ridden last" when Link lands, whatever the nature; in \`FUN_03305188\`, get off the old horse before tying him to a new one; in the get-off, clear \`+0x328\` whenever it is set.

🔗 **<span style="color:#0891b2">Connections.</span>** The stuck saddle bind leaves the soul's saddle joint in place (Player Soul, section 1), likely causing the pulls of the soul back to the actor. Like Ragdoll Lock, a cleanup is skipped because a state was left by a path that expected someone else to clean up. The Master Cycle's riding bit also matters in Locked State.

## <span style="color:#2563eb">🧩 6. Locked State: Link leaves the saddle without getting off</span>

Source: LockedState.md.

🔴 **<span style="color:#dc2626">Cause.</span>** Mounting ties Link to the mount (the ride link) and takes his physics body out of the world. Both are undone in one place, when his riding AI state (`PlayerRideHorse`) ends. That code skips both while an event is active, assuming the event is why Link stops riding and that he will go back to riding afterwards. If Link is frozen in those same frames, the freeze ends the riding state instead, and nothing sends him back.

Link is then on foot for his actions, but still tied to the mount and without a physics body. His character controller never steps, so no action that moves him through it can move him. While present, the mount carries him and can still be driven. He can shield surf away, but only the board leaves: the game's idea of where Link is stays on the mount.

**Reproduction.** Put an ice Chuchu Jelly on the ground next to a sign; mount a horse or the Master Cycle and stop by the sign; draw the bow, shoot the jelly, and read the sign on the same frame. Link freezes standing on the mount. When the ice ends he can sprint, jump, shield surf and glide, but stays on the mount; only shield surfing moves him. If the mount despawns or dies he is still locked. Mounting again, or loading a save, fixes it.

### <span style="color:#dc2626">🔴 Cause, step by step</span>

- **Mount:** attaches the ride link (riding bit on, character state 3) in `FUN_03305188`, and enters `PlayerRideHorse`, which takes the body out of the physics world (`FUN_02D225F4` → `FUN_0344A078` → `FUN_03485F68`).
- **Read the sign:** the event becomes active (EventMgr `+0x175B0` set, tested by `FUN_02DDF554`).
- **Freeze, same frames:** `PlayerNormal` sees Link's frozen bit and switches its child state from riding to `PlayerIce` (`FUN_02D164E8`, at `0x02D176CC`).
- **Riding ends:** `PlayerRideHorse` leave (`FUN_02D29AFC`) sees an active event and Link alive, so it skips getting off.
- **Frozen:** `PlayerIce` unties Link only if he is dead (`FUN_02C9E50C`).
- **Thawed:** `PlayerNormal` goes on to standing, walking and so on; none of it puts the body back.

`PlayerRideHorse` leave:

```
if riding:
    if an event is active, or Link is dead:          # two exceptions: the Lost Woods entry and the sand seal race
        tell the mount (rider link +0x8 |= 2)
        if Link is dead: FUN_0344A064(controller)    # alive: nothing else happens
    else:
        FUN_0330556C(ride link)                      # untie: riding bit off, character state back to 1
        FUN_0344A064(controller)                     # put the body back into the physics world
```

For a normal event the skip is right: `PlayerNormal` ends, the event's state (`PlayerDemoRoot`) runs, and when `PlayerNormal` starts again (`FUN_02D0A9A8`) it finds the riding bit and returns to riding. The states where Link waits for an event or has just been revived each test the riding bit when they end and return to riding. `PlayerIce` has no such check.

**Why it needs a mount.** On foot, Link waits for an event in `PlayerEventStartWait`, a `PlayerNormal` state; while it runs, `PlayerNormal` returns before looking at freezing. While riding, the wait is a state inside `PlayerRideHorse`, and `PlayerNormal` still reacts to the freeze.

### The recorded run (Master Cycle, 9 December 2026)

The sign's event never took Link over, so nothing sent him back to riding. After the ice ended he went on to `PlayerWait`, still tied and carried by the bike. When the bike was gone the riding bit went off but the body stayed out, and only surfing changed his position. Mounting again and a normal get-off put the body back: fixed.

### Surfing away from the mount

While tied, his position (actor `+0x1F8`) stays on the mount every frame, the surf board (his own rigid body while surfing) goes wherever he surfs, and the controls drive both.

The Master Cycle runs `MotorcycleRiddenByPlayer`; its calc (`0x02084F30`) looks up the rider and reads his stick and buttons itself (player `+0x1298`). It needs a rider, not Link's riding state.

**Why his model can turn invisible (likely, not confirmed).** The camera fades Link out when he is too close. `FUN_02C06E80` (updatePlayerAlpha) sets his opacity from how far in front of the camera he is; `FUN_02C06680` measures that depth from Link's position, not his model. Other candidate: the game stops drawing him because his position is off screen. In the first case his opacity drops to 0, in the second it stays at 1.

### <span style="color:#dc2626">🔴 Why Link behaves the way he does</span>

- Actions work: chosen by `PlayerNormal` from the buttons.
- He does not move: the controller step returns early when the body is not in the world (`FUN_03449CB8`, the bit at body `+0x50`).
- Shield surfing moves him: driven by its own rigid body, SurfingCharacter.
- He cannot get on again while the mount is there: the mount check in `PlayerNormal` (`0x02D1FD28`) refuses while the riding bit is set.
- Losing the mount does not free him: the ride link's update (`FUN_03305818`) unties him but does not put the body back. The riding bit is off, so mounting is allowed again.
- Mounting again fixes it: the next get-off runs the leave code without an event and puts the body back.
- Loading fixes it: Link is created again, with his body in the world.

Two forms:

- **Tied:** riding bit on, body out of the world. Way out: lose the mount, then below.
- **Mount gone:** riding bit off, body out of the world. Way out: mount anything, then get off.

**Other ways in the code allows (not tried).** Shock instead of ice: `PlayerElectric` (`FUN_02C89550`) unties Link only when he is dead. A heavy hit or explosion: the same in `PlayerLargeDamage` (`FUN_02CA9AE0`). Any other event that can start while riding, such as talking. `PlayerLaunch` (`FUN_02CAD904`) has the same untie code; its condition was not decoded. The window runs from the event becoming active until Link is handed to it.

### <span style="color:#6b7280">⚙️ Memory layout</span>

- `+0x1F74`: ride link. `+0x8` / `+0xC`: the mount (process unit and id, `0xFFFFFFFF` = none). `+0x18` bit `0x1`: riding (`FUN_02D32E50`).
- `+0x3A0` → `+0x50`: character controller (`FUN_037966A8`); controller `+0x4`: rigid body.
- `+0x1E7C`: bit `0x8` frozen, bit `0x10` shocked. `+0x1F8`: his matrix (position = elements 3, 7, 11).
- `+0x334`, `+0x338`, `+0x33C`: opacity is their product (`FUN_037B1394`).
- Body `+0x50` bit `0x8`: in the physics world (`FUN_03485C18`).

🟢 **<span style="color:#16a34a">Fix options.</span>** In `PlayerRideHorse` leave, skip getting off only when `PlayerNormal` itself is ending; in `PlayerIce`, `PlayerElectric` and `PlayerLargeDamage`, untie Link whether or not he is dead and put the body back; in the ride link's update, put the body back when the mount is gone (second form only).

🔗 **<span style="color:#0891b2">Connections.</span>** Riding takes Link's body out of the world, which also switches off the character controller step that Horse Slide relies on to clear its plane (section 7). The "event active" flag is the same EventMgr `+0x175B0` as in Apparatus Storage. Surfing away works through SurfingCharacter, the skew glitch's board.

## <span style="color:#2563eb">🧩 7. Horse Slide: the ledge guard's push-back plane outlives a ride</span>

Source: HorseSlide.md, with botw-port.md Round 32.

🔴 **<span style="color:#dc2626">Cause.</span>** At a ledge with the guard active (holding ZL, among others), the game arms a push-back plane in Link's character controller, through the ledge edge, facing back onto the ground. Each controller step with Link's capsule past the plane sets his velocity along the plane normal to the distance past it (m/s): a few centimetres at a real ledge, the safety nudge. • Only the end of a controller step that runs clears the plane. While riding the step returns early, so a plane armed on the mount frame lasts the whole ride; the first step after getting off finds Link tens of metres "past" the old ledge and launches him toward it. • It also survives a warp if the map pause starts while the ride keeps the step off (end of the dismount animation, or during the mount animation); on arrival Link is launched at about 104 m/s, his physics body's limit (104.375 m/s).

**Affected object.** Plane block `[cc +0x1C]` of Link's character controller.

**Reproduction.** Ledge on a slope, hold ZL; jump or shield-jump onto the horse; ride away, get off: Link slides along the normal toward the plane through the mount spot. Warp variant: after the first two steps, start dismounting, open the map near the end of the dismount animation, warp.

### <span style="color:#6b7280">⚙️ Memory layout</span>

Pointer chain: player info `0x10463F38` → player (info `+0x30`, vtable `0x101E5FFC`) → ctrl (player `+0x1328`) → cc (ctrl `+0x8`) → plane block (cc `+0x1C`).

- Plane block: `+0x28` armed; `+0x2C` point (ledge edge); `+0x38` normal, back onto the ground.
- ctrl `+0x74` ground check: `+0x170` edge point; `+0x17C` edge contact normal (plane normal = reversed); `+0x1B8` bit `0x2` edge contact (set in `FUN_0334F790`), bit `0x800` cliff rays hit (`FUN_0334BA7C`).
- ctrl `+0xB0`: bit `0x1` controller enabled; bit `0x400` guard applies this frame.
- cc: `+0x18` shape list (capsule radius); `+0x20` → `+0x10` floor code, bits 10–14 (12 = NoPreventFall); `+0xE4` / `+0xE8` step flags; `+0xFC` step count (0 = no step); `+0x1E0` active shape.
- Player: `+0x1F74` ride link, `+0x1F74 +0x18` bit `0x1` riding (`FUN_02D32E50`); `+0x91C` held item (`FUN_02D60824`); `+0x394` animation player; `+0x1F8` matrix.

### <span style="color:#c2410c">🟠 Code path</span>

**Arm.** Each frame `FUN_02D61180` asks `FUN_02D60824` whether the guard applies, sets/clears ctrl `+0xB0` bit `0x400`, then calls `FUN_0335A008`, which arms via `FUN_0344F078` when ctrl `+0xB0` has bits `0x1` and `0x400`, the floor code is not 12 (NoPreventFall), and ground check `+0x1B8` has bit `0x2` or `0x800`. Point = edge point; normal = edge contact normal reversed.

**Use.** Step `FUN_0344CECC`: if armed and `radius − distance > 0`, velocity = `normal × (radius − distance)`/s (`distance` = signed plane-to-Link distance, `radius` = active capsule radius). Then `FUN_0345282C` → `FUN_0345234C` adds the plane as a contact only if cc `[+0x8] +0xE4` bit `0x800` and Link is close to it.

**Clear.** Only the end of `FUN_0344DF94` (via `FUN_037A6EC4`) clears the armed byte. It returns early, keeping the plane, if: cc `+0xE4` bit 3 (`0x8`); `FUN_03449CB8` false; cc `+0xE8` bit 2; cc `+0xE4` bit 1; cc `+0xFC` == 0; or cc `+0xE4` bit 0 without bit 5 and without cc `+0xE8` bit 7. Nothing else clears it.

**The step's early return.** cc `+0xE4` = `3C00`/`3C20`: on foot, step runs. • `3C29`: riding (mount, ride, dismount), skipped. • `3C18`/`3C38`/`3C08`/`3C10`: paused (menus, quick select, map). • `3C00` during a load: physics update paused.

### <span style="color:#dc2626">🔴 Why the ride keeps the plane</span>

On the frame Link leaves the ground for the horse, the ground check still reports the edge and the guard still applies, so the plane is armed. Then cc `+0xE4` = `3C29`; the step returns before clearing; the plane stays through mount, ride and dismount animation. Back on foot, the first step finds him far past, sets velocity along the normal and clears it: one kick, slowed by ground friction.

- Direction: along the plane normal, toward the plane through the mount point, not the point itself.
- Speed: metres past the plane, in m/s; cap near 104.4 m/s (3.48 m/frame).
- Safe side: getting off there (distance > radius) does nothing; plane used up.

### The warp variant

- Guarded ledge, open map, warp: no slide; as the pause begins one more step uses the plane at the ledge.
- Ledge mount, warp from horseback: no slide. The pause keeps the plane (`3C29`), but starting the warp switches the step back on while still mounted (`3C29` → `3C20`), so the next step uses the plane before the load.
- Ledge mount, warp near the end of the dismount: slide. e4 stays `3C29` through DismountHorse, flickering `3C20`/`3C29` as he lands; if the pause starts on a `3C29` frame, the plane survives pause, warp and load, and the first step after arrival launches Link at 104 m/s along the old normal.
- Warp during the mount animation (RideonWaitHorse): slide; Link arrived mounted, launched after getting off.

Player and controller objects are unchanged across warps, so loads do not reset the plane.

**How warps and save loads run (Demo005_0, Demo025_2).** Both use the same scene change. Fast travel: map warp `FUN_0307D6AC` → `FUN_02DE0328` starts `Demo005_0`, leading to `Demo_ChangeScene` (arrival demo `Demo005_1`). Save load: `FUN_02F1715C` waits for a slot (`FUN_03039FEC`, `FUN_03039EDC`), starts `Demo025_2` (`FUN_02DDF834`) and requests the load (`FUN_02C2B850` → `FUN_02C3DC0C`). Scene change `FUN_02C2A30C` ends in the staged reload `FUN_02C25074`: pause every actor process (`FUN_0378F1C0`; flag set by `FUN_02D387A0`); start the arrival event (`FUN_02C24F84`): `Demo005_1` for a warp, else `Demo025_2` or the default `FUN_02DDF9AC`; resume when it ends. Scene start `FUN_02C30268` chooses the same way. None of these events clears the plane: during them cc `+0xE4` has bit `0x8` (`3C08`), so the step returns early, and the process pause also stops it (`3C00`). The only chance to lose the plane is the step that runs as the map or menu opens. A save load should behave like the warp (not tried).

### Which states keep the plane

- Kept: riding, the Master Cycle Zero, loads (warp, shrine entrance, save load), paused frames.
- Not kept: climbing, ParashawlGlide, shield surfing, wakeboarding, Talk and demos (except first frozen frames), squatting, sword and bow actions, rolls, falls.
- Not tried: swimming.

Only the ride and the Master Cycle let him move far with the plane armed.

### When the guard is on

`FUN_02D60824`, each frame:

- With ZL: ZL held, and none of player `+0x8E0` bit `0x80000`, RuneMgr `+0x4C` bit `0x20`, player `+0x840` bit `0x2000`, player `+0x83C` bit `0x2`.
- Without ZL, if any: player `+0x8E0` bit `0x80000` or RuneMgr `+0x4C` bit `0x20`; player `+0x840` bit `0x100` with `+0x901` == 0; player `+0x19B0` 3 or 4; a bow animation (`FUN_02D8A680`); rune 4's check (`FUN_02D33B84`) with `FUN_02D35A20`; held item (`+0x91C`) = `Item_Magnetglove` (item table via `FUN_02D41DBC`).

The guard arms the plane only while the ground check reports an edge.

### <span style="color:#dc2626">🔴 Why one more step runs when the game pauses</span>

Frame N, Link's calc: `FUN_0344CECC` clears cc `+0xE4` bit `0x8`; if no skip condition, it uses the plane and sets cc `+0xFC` = 1. Top of frame N+1: `FUN_037A6EC4` calls `FUN_0344DF94` before its paused-actor check; if `+0xFC` != 0 and bit `0x8` clear, it integrates Link's body, then clears `+0xFC` and the plane.

`FUN_0344CECC` skips, setting bit `0x8`, if: physics world paused; Link's body out of the world (`+0x50` bit `0x8` clear); cc `+0xE8` bit `0x4`; cc `+0xE4` bit `0x2`; cc `+0xE4` bit `0x1` (refreshed from the body by `FUN_0344DF94`) without bit `0x20` or `+0xE8` bit `0x80`; body `+0x50` bit `0x20000`.

A menu stops Link's calc from frame N+1, but frame N's step is pending and runs on the first paused frame, clearing the plane. At the dismount's end, frame N's `FUN_0344CECC` was itself skipped (`3C29`): nothing pending, so the plane survives to the load.

### <span style="color:#dc2626">🔴 Why a jump loses the protection but a horse mount keeps it</span>

The plane lives only while every `FUN_0344CECC` from the arming frame on is skipped. • Normal jump: the plane armed on the last ground frame is used and cleared by the next normal step; airborne, nothing re-arms it. • Horse mount: starts on a ground frame at the edge, the guard arms the plane, and riding takes Link's body out of the world, so `FUN_0344CECC` skips (`3C29`).

### Other paths

Needs: a frame at an edge with the guard on; on the same frame a step skip (body leaves the world, body flag `0x20000`, cc `+0xE4` bit `0x2`, cc `+0xE8` bit `0x4`, physics world paused); Link moving far while skipped; a first normal step afterwards on the far side. Candidates (not tried): mounting any rideable animal from a guarded ledge; the Master Cycle Zero; guard from bow or Magnesis instead of ZL; pause at the dismount's end, then load a save. The other skip flags (cc `+0xE8` bit `0x4` via `FUN_0344E880`, cc `+0xE4` bit `0x2` via `FUN_0344BFA8`) are set from AI and physics code outside the player's.

**Reading Link's action.** Shield surf start `FUN_02CCC830` checks the current animation via `FUN_0370E458`.

🟢 **<span style="color:#16a34a">Fix options.</span>** Clear the armed byte (`[cc +0x1C] +0x28`) on mount or on any early return; ignore a plane whose point is more than a few metres from Link; arm only on frames whose step will run.

🟣 **<span style="color:#9333ea">Open points.</span>** Source of the ~104.4 m/s cap not found; cc `+0xE4` / `+0xE8` bit meanings inferred; actions setting guard causes unmapped; swimming untested; Master Cycle slide not tried.

🔗 **<span style="color:#0891b2">Connections.</span>** The launch is bounded by the soul's 104.375 m/s limit (sections 1 and 2). The step is skipped while Link's body is out of the world, the condition Locked State leaves. Apparatus Storage's broken glider lead also sits in `FUN_0344CECC`.

## <span style="color:#2563eb">🧩 8. Shield-surf skew (snap) glitch</span>

Source: SkewGlitch.md, with botw-port.md Rounds 21 to 27.

🔴 **<span style="color:#dc2626">Cause.</span>** The shield surf runs on its own Havok rigid body, SurfingCharacter. A put-away freezes it without clearing its angular velocity, so an early put-away on a slope freezes in the board's pitch rate; it lasts indefinitely because damping acts only while the body steps. Each later surf start, end or put-away steps the board, integrating the stored spin into a rotation |ω|·dt; the surf pose takes it and Link's matrix copies it the same frame: the snap. The spin remains, so it repeats. Second, smaller carrier: the surf object's stored pose (\`+0x18\`), a tilt the next surf starts from.

**Affected object.** SurfingCharacter rigid body and surf object (controller \`+0x6C\`).

**Reproduction.** Shield surf down a slope; put the shield away early, while the board still pitches to the slope; start another surf, or take out and put away the shield. Link snaps to a tilt about a level axis, rights himself; repeats on every later surf start or put-away.

### The SurfingCharacter rigid body

Pointer chain: player info \`0x10463F38\` → player (info \`+0x30\`) → physics controller (player \`+0x1328\`, \`FUN_03359438\`) → surf object (controller \`+0x6C\`, built by \`FUN_0335DCA4\`) → SurfingCharacter ksys RigidBody (surf object \`+0x8\`) → Havok body (RigidBody \`+0x4\`; motion at \`+0x2FC\`).

- Surf object: \`+0x18\` stored pose (up axis = stored tilt; identity at construction); \`+0x5C\` flags: \`0x1\` on a surf start, end or put-away event, \`0x2\` shield out, \`0x100\` frozen after a put-away; \`+0xBC\` ground normal under the shield, written by \`FUN_0335E468\`, reset to (0, 1, 0) on a start or end or with no contact; \`+0xC8\` board up, follows \`+0xBC\`.
- Havok body: \`+0x3B0\` linear / angular damping 0 / 0.05; \`+0x3B7\` max angular velocity 202.81 rad/s (hkUFloat8, encoded by \`FUN_03F76E4C\`; 200 rad/s default from \`FUN_0407EFCC\`); \`+0x3CC\` linear velocity; \`+0x3DC\` angular velocity, the stored spin; \`+0x5DC\` saved motion, with angular cap byte \`+0x697\`.
- Mass and inertia: 1 kg; inertia 500 about local X and Z, 10 about Y. Contacts barely pitch or roll the board, so its tilt rate comes from the surf code.
- Saved motion: Havok swaps it in on every frozen ↔ active switch; its \`+0x697\` then restores \`+0x3B7\`, so a cap change must go to both.

### Mechanism

1. Surfing: \`FUN_0335E468\` drives the board toward ground normal \`+0xBC\`; on a slope \`+0x3DC\` gets a real pitch or roll rate about a level axis.
2. Put-away: \`+0x5C\` gains \`0x100\`; body frozen (Havok swaps the motion, stops integrating); nothing zeroes \`+0x3DC\` or \`+0x3CC\`. Completed: settled, level board, leftover about 0.1 rad/s. Early: full pitch rate kept, typically 8–11 rad/s.
3. Persistence: angular damping (0.05/s) applies only in an integration step, about 0.17%/step; a frozen body never steps, so the spin is effectively permanent.
4. Next event (\`+0x5C\` bit \`0x1\`): board transform reset from \`+0x18\`; stepped once or twice; each step rotates it θ = |ω|·dt about ω̂ (9 rad/s = 17.2° per step); result written back to \`+0x18\`.
5. Link: his matrix takes the board's rotation that frame; his orientation code then returns him upright.
6. Repeat: spin not consumed; step 4 recurs every event until \`+0x3DC\` is overwritten.

- Degrees per step: |ω| × 1.9099. Ordinary early put-away: 15–21° per step.
- Bullet-time surf on a slope: 300+ °/frame (157+ rad/s), turning the board past 90° in one step and launching Link: the "skew bounce".
- Upper bound: the \`+0x3B7\` cap.

**The pose carrier.** A completed put-away writes \`+0x18\` upright; a cut-short one skips that, so \`+0x18\` keeps the slope's tilt. \`+0xBC\` / \`+0xC8\` reset to (0, 1, 0) regardless. The next surf starts from the kept pose.

🟢 **<span style="color:#16a34a">Fix options.</span>** Zero \`+0x3DC\` and \`+0x3CC\` when \`+0x5C\` gains \`0x100\`, or before the step on the next bit \`0x1\` event; write \`+0x18\` upright on every put-away; lower \`+0x3B7\` and \`+0x697\` (only bounds the skew bounce).

🟣 **<span style="color:#9333ea">Open points.</span>** Function resetting the board from \`+0x18\` and stepping it on a bit \`0x1\` event, and what decides one or two steps; code copying the board's rotation into Link's matrix, and code righting him.

🔗 **<span style="color:#0891b2">Connections.</span>** The early shield put-away is also the middle step of the whole-body flip (section 9) and broken ragdoll (section 10). SurfingCharacter also moves Link in Locked State and the Horse Moon Jump split.

## <span style="color:#2563eb">🧩 9. Link's whole-body flip</span>

Source: botw-port.md, Round 33 (no standalone file).

🔴 **<span style="color:#dc2626">Cause / setup.</span>** A forward shield jump along the stored velocity with a 90 deg/frame stored skew, unequipping mid air, rolls Link's whole body. The game eases him back upright, except from exactly 180 deg, where he stays upside down (the save / last-known position follow his feet in the air). This rotation is not the SurfingCharacter board's.

**Affected object.** Link's main Havok body, whose rotation the actor copies into his matrix (player `+0x1F8`).

**Recordings.**

- The skew turns Link's up about one level axis (his X) by +89.7° in one step (the 90 deg/frame skew). Then his own righting turns him the other way, at first slowly (-9, -13.5 …) and then a steady ~17 deg/frame, past 180 and on through a full turn to exactly upright.
- The righting rate is about 0.145 × (180 − flip) deg/frame, capped near 17 (0.3 rad): it grows away from 180 and is 0 at exactly 180, which is why a perfect 180 stays upside down.
- player `+0x268` / `+0x26C` / `+0x270`: Link's own angular velocity (rad/frame, world axis; e.g. (-0.2985, 0, 0) during the steady turn). Link copies the board's rotation only on the board's own steps; in between, his matrix turns by this spin.
- `+0x268` is a result, not the source: `FUN_0379DD70` copies the main rigid body's velocities × 1/30 into `+0x25C` / `+0x268`. The flip lives in that body.
- Main body: player `+0x3A0` → `+0x50` (ksys RigidBody) → `+0x4` (or `+0x230` with flags `+0xE8` bit 16) → `+0x70` (or `+0x21C`) → hkpRigidBody (vtable `0x10409FA8`). Its angular velocity `+0x1C0` is the `+0x268` source (read by `FUN_034AAAFC`). Motion state: rotation columns `+0xF0` / `+0x100` / `+0x110`; swept centres of mass `+0x130` / `+0x140`; swept rotations `+0x150` / `+0x160`; delta angle `+0x180`.
- "Upside-down Link (180)" rolls his body exactly 180 about the way he faces and puts it back every frame if anything turned it; in game it stays upside down.
- Grounded flag: character controller (physics controller `+0x8`, vtable `0x102C7E3C`, constructor `FUN_03448470`) cc `+0x290` / `+0x291` read 1 on the ground, 0 in the air, and stayed 1 while Link stood flipped upside down; writer of `+0x290` not found.

🔗 **<span style="color:#0891b2">Connections.</span>** Uses section 8's stored skew (90 deg/frame) and an early shield unequip, as the broken ragdoll does. The righting code is part of Link's orientation code, not located in SkewGlitch.md either.

## <span style="color:#2563eb">🧩 10. The broken ragdoll after shield surf, unequip, warp</span>

Source: RagdollGlitch.md; botw-port.md Round 29.

🔴 **<span style="color:#dc2626">Cause.</span>** The shield-surf action stores an impulse and a world-space application point on Link's physics controller, for the ragdoll start of a surf crash. Only the ragdoll start (\`FUN_0335C990\`) consumes and clears them. Unequipping the shield ends the surf without a ragdoll start, so the impulse stays queued. A warp then leaves the stored point kilometres from Link. On the next ragdoll start (e.g. bomb), the impulse is applied at that stale point to the rolling body and all 15 ragdoll bones. The lever arm \`p − c\` is kilometres long, so \`(p − c) × P\` is huge: angular velocities ~10⁴–10⁶ rad/s, all about one shared axis. Havok clamps them to 202.81 rad/s, but one step still separates the bones by metres; the constraints fail and the game ends the ragdoll that frame, leaving the bones out of the world in the stretched pose.

**Affected object.** Pending ragdoll impulse slot \`ctrl +0xB4\` / \`+0xC0\`, rolling body, 15 ragdoll bones.

**Reproduction.** Shield surf; unequip shield (ends surf without ragdoll); warp far away; enter a ragdoll (e.g. bomb blast).

### Normal vs broken ragdoll start

- Normal (bomb): each bone gets request flags \`0x41\` (\`0x40\` = linear velocity queued), the same launch velocity, no angular velocity. ~55 frames; \`0x02\` marks the last frame.
- Broken: flags \`0xC1\` (\`0x80\` = angular velocity also queued). Linear velocity \`v₀ + P·m⁻¹\`, so equal-mass bones match exactly. All bones spin about the same axis, rate ∝ inverse inertia. After the clamp and one step, \`0x02\` is set on the same frame.

### <span style="color:#6b7280">⚙️ Memory layout</span>

- Player actor: \`[0x10463F38] + 0x30\`. Ragdoll object: \`player + 0x330 → +0x4\`; its body list \`+0x118\` holds 15 hkpRigidBody pointers.
- Physics controller ("ctrl"): \`player + 0x1328\`.
- ctrl: \`+0x0C\` ragdoll controller (bone array at \`+0x18\`); \`+0x10\` main ksys RigidBody (rolling body); \`+0x14\` first ragdoll bone (15 contiguous); \`+0xB0\` state flags; \`+0xB4\` pending impulse P; \`+0xC0\` application point p.
- ksys RigidBody: \`+0x54\` request flags (\`0x40\` linear, \`0x80\` angular velocity); \`+0x5C\` hkpRigidBody; cached hkpMotion at \`+0x190\`, with inverse inertia \`+0x250\`, inverse mass \`+0x25C\`, angular velocity \`+0x270\`.
- Bone inverse inertia (drives spin rate): root 0.2276, spine 0.1273, head 1.0831, wrists 3.1035.

### <span style="color:#c2410c">🟠 Code path</span>

**Store.** \`FUN_0335D254(ctrl, impulse, point)\` writes \`ctrl+0xB4 = impulse\`, \`ctrl+0xC0 = point\`. Called from two sites in \`FUN_02CCCFA8\`, a shield-surf player action method, which builds the point from the surf body's transform (\`FUN_03488A30\`) plus offsets. The constructor zeroes the slot.

**Consume and clear.** \`FUN_0335C990\` (ragdoll start) is the only reader of \`ctrl+0xB4\`; reached via \`FUN_0335D224\`, \`FUN_0335D288\`, \`FUN_0335D2E0\`, \`FUN_0335D338\`, \`FUN_0335D3DC\`:

\`\`\`
set linear velocity of ctrl+0x10, clear its angular velocity
noImpulse = (ctrl+0xB4, +0xB8, +0xBC all == 0)
if !noImpulse: applyImpulseAt(ctrl+0x10, P = ctrl+0xB4, p = ctrl+0xC0)
for each bone in (ctrl+0x0C)+0x18:
    setLinearVelocity(bone, launch velocity)
    clear angular velocity
    if !noImpulse: applyImpulseAt(bone, ctrl+0xB4, ctrl+0xC0)
ctrl+0xB4 .. ctrl+0xC8 = 0
\`\`\`

**Impulse application.** \`FUN_0348C8FC(body, P, p)\` (applyImpulseAt) returns early if the world is locked (\`FUN_037FFEC8\`) or the body is disabled; otherwise \`FUN_034A00E0\` writes the cached velocities directly and raises \`0x40\` and \`0x80\`, bypassing the setAngularVelocity setter.

Related, not involved: \`FUN_03485D78\`, \`FUN_0348A7CC\`, \`FUN_03810890\`.

### <span style="color:#dc2626">🔴 Why the spins take this form</span>

\`\`\`
Δvᵢ = P · mᵢ⁻¹
Δωᵢ = Iᵢ⁻¹ ((p − cᵢ) × P)
\`\`\`

- Same P on every bone → Δv differs only by inverse mass.
- \`|p − Link|\` km → \`p − cᵢ ≈ D\` for every bone (bones < 2 m apart) → all spin about D × P.
- Vs root: spine 0.56×, head 4.76×, wrists 13.6×. Paired bones differ only around the 5th digit.
- Cached centres of mass are correct and next to Link; the point is wrong.
- The 202.81 rad/s clamp still leaves a full step of maximum spin.

**Role of each step.** Surf: queues P and p next to Link. Unequip: ends surf without ragdoll start. Warp: makes \`|p − Link|\` kilometres; without it the leftover only adds a small extra kick. Ragdoll: \`FUN_0335C990\` applies stale P at p.

🟢 **<span style="color:#16a34a">Fix options.</span>** Zero \`ctrl+0xB4..+0xC8\` whenever Link is not shield-surfing; zero it when \`|ctrl+0xC0 − Link|\` exceeds a few metres; or cap cached \`+0x270\` after the start (symptom only).

🟣 **<span style="color:#9333ea">Open points.</span>** Which conditions in \`FUN_02CCCFA8\` pick each store site; exact point offsets; that a normal surf crash consumes the impulse via the same ragdoll start (assumed); size of the no-warp kick.

🔗 **<span style="color:#0891b2">Connections.</span>** \`FUN_0335C990\` also switches the ragdoll on in Ragdoll Lock and applies the start cuts in the Speed Cap section. 202.81 rad/s = section 2 spin cap. The ragdoll ends because joint physics breaks down, which \`FUN_03359ABC\` also treats as a reason to end it.

## <span style="color:#2563eb">🧩 11. The Rotation Bug (Boomerang Curse, Lizalfos Curse, Hinox Curse)</span>

Sources: RotationBug.md and boomerang-nan-research.md (byte-identical; one document, two names).

**What you see.**

1. Inside a \`BoxWater\` (box-shaped water volume) with another object underwater, throw a spinning boomerang at the bottom.
2. On touching the box edge it seems to stop and keeps turning oddly but steadily.
3. If it touches a solid object in the water (weapon, chest), both shake. Shaking spreads by contact; Link shakes if he touches a shaking remote bomb.
4. A shaking object touching a normally immobile object (e.g. shrine door) makes it slide due east at steady speed and turn about its own axis. Freely moving objects only seem to shake.
5. Switch-only versions: Lizalfos Curse (push a sleeping Lizalfos off its pillar without waking it); Hinox Curse (a cursed Hinox hits Link, leaving his bones in wild positions). On Wii U only the Boomerang Curse is known to work.

**Affected objects.** Any rigid body in a contact pair: boomerang, chests (\`TBox_Field_Iron\` bodies and lids), remote bombs, Link, keyframed bodies such as the Keh Namut entrance elevator.

### The end state: the physics engine's emergency stop

Every physics step Havok checks each body's speed and spin (\`FUN_040CCB88\`). If any component exceeds 1,000,000 (limit at \`0x1047FFF0\`) or is not a number, the body is treated as broken and both speed and spin are set to (1, 0, 0). Since +X is east, a reset body drifts due east at 1 m/s and turns about the east-west axis at 1 rad/s (full turn every 6.3 s).

Why only some objects keep it (likely): a body nothing else gives speed to keeps (1, 0, 0) permanently (e.g. a door waiting for its event). A freely moving body gets gravity, contacts and water drag next step, so (1, 0, 0) vanishes at once and only the shake shows.

**The shaking: one-frame resets.** A still remote bomb was reset to (1, 0, 0) for single frames, stopped again each next frame. Each reset moves it 3.3 cm east and turns it 2°. Only speed and spin hold the bad value; position, orientation and inertia stay sound.

### Recorded runs (all 2026-12-12)

The key results of the recorded runs:

- The curse is stored in a contact pair's data, not in either object: the friction data and each point's impulse and solver value hold \`FFC00000\` (the game's "not a number").
- It can lie dormant: lifting a cursed chest with Magnesis cleared the point impulses but left the friction data broken. A pair lasts while the two bounding boxes overlap, and \`TeraMesh\`'s box spans the whole area.
- Warping away clears it, because unloading removes the bodies and their pairs.
- Onset: the boomerang's water pair holds −1.845e19 on all 8 contact points. When it first touches a chest lid, the next solved step puts \`nan\` on every second water point, on all solver data and on the lid pair; it then alternates every frame, and in the same step every pair of the touching group gets \`FFC00000\`.
- Ruled out: the game's copies of speed and spin (never NaN; the pending-transform NaNs read by \`FUN_034A31C4\` / \`FUN_034A3250\` or refilled by \`FUN_034A30C8\` were stale data); contact modifiers such as mass changers or viscous surfaces (none present); magnesis mass scaling.
- Writing \`FFC00000\` into a touched chest's pairs made it shake and spread; writing it into Link's own pairs did nothing.

**How it spreads (likely).** Each step the solver starts each pair from the values it kept last step. A pair with NaN kept values gives both bodies a NaN speed during the step; every other pair of that body then takes NaN into its kept values. At step end \`FUN_040CCB88\` resets the body to (1, 0, 0). Havok solves touching loose objects together (an island), so the broken value reaches every pair of the group in one step.

### Where the broken value is made

Water contacts are disabled but stay in the solver. \`contactPointCallbackImpl\` marks contacts with an ignored layer \`CONTACT_IS_DISABLED\`, including water for most bodies; the game still counts the contact (\`onCollisionAdded\`) and buoyancy pushes the body up. Havok still keeps the boomerang's 8 water points and writes their impulses and solver data each step.

**The value is Havok's own "huge" constant.** Havok's constant table (\`0x103FE330\`) holds \`HK_QUADREAL_HIGH\` (\`5F7FFFF0\`, 1.8446726 × 10¹⁹). The observed solver value −1.845e19 is −HIGH. Havok disables a contact by setting the point's target speed to −HIGH, which drives the impulse to 0; the solver keeps that target as the point's solver data. HIGH squared once is safe (HIGH² ≈ 3.40282 × 10³⁸, just under the float maximum), but \`HIGH² + HIGH²\`, or HIGH times anything over ~1.8 × 10¹⁹, overflows to infinity; ∞ − ∞ or 0 × ∞ gives \`FFC00000\`. Once a second loose object is solved with them, the solver mixes the points' values; NaN on every second water point fits points solved two at a time (likely).

(The older notes credit \`FUN_03F8E3D0\` with copying the table; section 12 corrects this.)

**Water as a body.** A BoxWater is a rigid body in contact layer \`EntityWater\` (\`physRigidBodyBoxWater\`); the boomerang is on layer 1 \`EntitySmallObject\`.

**Lizalfos and Hinox curses (untested).** A sleeping Lizalfos is held by its own code; pushing it sets that hold against the physics. A hit from a broken Hinox would give Link's ragdoll bones the absurd push. Switch only, possibly from a later Switch game-code version or different Havok builds, compilers and float hardware (PowerPC vs ARM).

### Probe

Investigation tooling only (\`scripts/probes/rotation_bug_probe.py\`); omitted here.

🔗 **<span style="color:#0891b2">Connections.</span>** The −HIGH on disabled water points is the starting point of the boomerang NaN writeup (section 12), which traces how a HIGH-sized velocity becomes NaN in the post-solver speed clamp. The (1, 0, 0) reset is shared with Ragdoll Lock's spinning SensorForArea.

## <span style="color:#2563eb">🧩 12. The boomerang NaN leaving box water</span>

Sources: boomerang-nan-explanation.md (Wii U v1.5.0); decompilation findings section 11.

🔴 **<span style="color:#dc2626">Cause.</span>** A bug in Havok's speed cap, which after each physics step pulls a too-fast body back to a maximum speed using the scale factor \`1 / sqrt(speed²)\`. If a velocity is already enormous, \`speed²\` overflows to infinity, \`1/sqrt(infinity)\` = 0, and the next instruction computes \`1 − (infinity × 0)\`. Infinity × 0 is undefined, so the hardware produces NaN, written straight into the body's velocity.

On Wii U this is \`0x040CC13C\` (\`ps_nmsub\`) for linear velocity, \`0x040CC1B4\` for angular. Trigger: any velocity component reaching ~1.84×10¹⁹ (Havok's "HIGH" sentinel) or already infinite. One HIGH-sized component is enough (HIGH² = 3.40282e38, at the float maximum).

**Affected object.** The boomerang's rigid body / motion, and any body whose solved velocity reaches ~HIGH. Linear velocity at motion \`+0xD0\`, angular at \`+0xE0\`.

### <span style="color:#c2410c">🟠 The call chain</span>

Each frame the integrate-motions step (\`FUN_040DF494\`, "StIntegrateMotions") runs after the solver and calls the per-body update loop (\`FUN_040CBC80\`, or sibling \`FUN_040CA374\` when flag byte +0x3C is set). That loop writes the solved velocity into the body, then runs the speed cap, where the NaN is born. How the box-water exit carries HIGH into the solver is not yet traced.

- By motion type, \`FUN_040CBC80\` writes the solved velocities into motion \`+0xD0\`/\`+0xE0\`, then for some types \`FUN_040CCB88\` checks stack copies. \`FUN_040CCB88\` writes only through the pointers it gets, so here it fixes the copies, not the stored velocity.
- Every type then reaches the stored-velocity clamp (limits decoded by \`FUN_03FA003C\`), where the NaN is created:

\`\`\`
040cc0fc fcmpu  f22, f24        ; |v|^2 > max^2 ?  -> clamp
040cc120 fcmpu  f22, f22        ; else: NaN?        -> clamp
040cc128 ps_rsqrte f6, f22      ; rsqrte(+inf) = +0
040cc130 ps_mul    f11, f6, f6  ; 0
040cc13c ps_nmsub  f10, f22, f11, f10   ; 1 - inf*0 = NaN   <-- NaN created
040cc140 ps_madd   f8, f10, f0, f6      ; NaN
040cc150 ps_sel    f6, f7, f8, f10      ; |v|^2 >= FLT_MIN -> NaN
040cc158 ps_mul    f0, f25, f6          ; max * NaN = NaN
040cc15c/168 ps_muls0 v * NaN
040cc16c/170 psq_st -> motion+0xD0/+0xD8  ; stored velocity = NaN
040cc164 fcmpu f22, f22 ; 040cc174 beq -> SKIPS the (1,0,0) reset, because +inf == +inf
\`\`\`

\`FUN_040CA374\` has the same clamp and flaw. \`FUN_040CA114\` (in-place \`FUN_040CCB88\` on the stored velocities) would reset such a NaN to (1, 0, 0) on a later pass, if that path runs for the body.

### <span style="color:#dc2626">🔴 Why the post-solver reset doesn't catch it</span>

A sanity check after the cap should reset bad velocities to (1, 0, 0). It tests for NaN by comparing \`speed²\` with itself before the NaN is created, while \`speed²\` is still +infinity. +infinity == +infinity, so the reset is skipped (\`040cc164\`/\`040cc174\`). It catches a velocity already NaN on entry; a merely infinite one slips through and the cap itself turns it into NaN.

### <span style="color:#16a34a">🟢 What a fix would look like</span>

- Check each component against HIGH (or \`isfinite\`) before computing \`speed²\`.
- Test the scaled result after the cap, not \`speed²\` before it.
- Keep HIGH out of the solver: a water contact point disabled on exit keeps its stale ±HIGH solver data, so re-enabling it feeds HIGH back in. \`enableContact\` clears only the flag, leaving the stored impulse and solver value; clearing them on teardown/re-enable removes the input.

### Confidence

- Confirmed: NaN arithmetic, skipped reset, addresses, constants, dispatch, table copy. Likely: this is the boomerang's NaN. Unknown: boomerang motion type, buoyancy function body, solver instruction turning −HIGH into velocity, water-exit → solver path.

### How to confirm in Cemu

Confirmation steps (Cemu breakpoints); omitted.

### Constant table (findings section 11.1, correcting the Rotation Bug notes)

The copy routine at \`0x03F8E588\` copies the constants from .rodata into .bss (\`0x105BB0F0\`…, not heap). \`0x103FE330\` (\`HK_QUADREAL_1000\` = 1,0,0,0) lands at \`0x105BB2C0\`, the "(1,0,0)" reset vector; HIGH lands at \`0x105BB310\`. \`FUN_03F8E3D0\`, credited in the Rotation Bug notes, is actually a hash-map remove.

🔗 **<span style="color:#0891b2">Connections.</span>** Shares the −HIGH water-contact solver data with the Rotation Bug (section 11). The (1, 0, 0) value comes from the same reset vector that ends the Rotation Bug and spins SensorForArea in Ragdoll Lock.

## <span style="color:#2563eb">🧩 13. \`IsPlayed_DemoXXX_X\` flags: a reference system</span>

Source: IsPlayedDemoFlags.md. Not a glitch: catalogues access and checks of the \`IsPlayed_DemoXXX_X\` GameData flags in \`U-King.rpx\`, cross-referenced with the Switch decompilation and \`decode/demo_names.json\`. Included because several glitches above turn on events (\`Demo043_0\`, \`Demo017_0\`, \`Demo005_0\`, \`Demo048_0\`) and their played state.

### Access mechanisms

1. Direct string lookup (\`GameDataMgr\`):
   - \`FUN_0320fa14(buffer, outBool, &flagName, debugFlag)\`: hashes \`flagName\` (\`FUN_0320f45c\`), reads boolean (\`FUN_0320f994\` → \`FUN_03234a64\`).
   - \`FUN_0320fa78(...)\`: same lookup via \`FUN_0320f9a4\` → \`FUN_03234a64\`.
   - \`FUN_02e1cc84(flagNamePtr, bufferSelect)\`: \`bufferSelect == 0\` → \`**(GameDataMgr__sInstance + 0x710)\` (save/reset buffer); else \`**(GameDataMgr__sInstance + 0x700)\` (active buffer).
   - \`FUN_032002d4(..., GameDataMgr__sInstance, value, &flagName)\`: sets a boolean flag by name.
2. Pre-resolved \`gdtCommonFlags\` handles: \`FUN_02de6bf4\` initializes 66 \`FlagHandle\` globals at \`0x1046642c\`–\`0x10466530\`. Getters/setters \`0x02e194e4\`–\`0x02e19604\` wrap \`FUN_02e141cc\` (\`getBool\`) and \`FUN_02e142dc\` (\`setBool\`).
3. Dynamic format strings: \`"IsPlayed_Demo%03d_0"\` (\`0x1022bf84\`) in \`FUN_02f3e100\` (Captured Memories \`Demo126_0\`–\`Demo137_0\`); \`"%s%3d_%1d"\` with \`"IsPlayed_Demo"\` (\`0x10224320\`) in \`FUN_02f0d758\` (Adventure Log / Memory Replay UI).

### Checks by subsystem

- World & Time: \`IsPlayed_Demo103_0\`, \`world::TimeMgr::loadFlags\` — time held at \`DefaultTime\` until it (or \`Demo997_0\`) is true.
- Scope: \`IsPlayed_Demo010_1\`, \`FUN_02a2e118\` — checks \`== 0\` before \`Demo010_0\`; \`FUN_02d164e8\` — checks \`== 0\` with \`FUN_02e193f4(0) == 0\`.
- Slate: \`IsPlayed_Demo042_1\`, \`FUN_03054e4c\` — requires \`== 0\`, \`FUN_02e19414(0) != 0\`, \`FUN_02e193f4(0) == 0\`.
- SaveMgr: \`IsPlayed_Demo109_1\` — \`FUN_02e3bf20\` save eligibility requires \`!= 0\` and \`FUN_02e1c034() == 0\`; \`FUN_02e3c600\` sets it to 1 and aborts if save blocked and flag \`== 0\`; \`FUN_02e3f5a0\`, \`FUN_02e41950\` set it if save blocked / state transition. AutoSave: \`FUN_02e3eddc\` marks \`param_3 + 0x1964\` and \`0x1961\`.
- Master Sword: \`IsPlayed_Demo112_0\`, \`FUN_02d6bc2c\` case \`0x1800022\` — if set, \`Weapon_Sword_070\` absent and \`FUN_02e142cc(0) == 0\`, sets \`*(param_9 + 0x16dc) = 0x1d\`.
- Divine Beasts: \`IsPlayed_Demo116_0\`, \`FUN_0286b598\` — Vah Rudania move.
- PauseMenuDataMgr: \`FUN_02eb4518\` sets \`IsPlayed_Demo122_0\` (\`Clear_RemainsWater\`, no \`Obj_HeroSoul_Zora\`), \`IsPlayed_Demo119_0\` (\`Clear_RemainsWind\`, no \`Obj_HeroSoul_Rito\`), \`IsPlayed_Demo125_0\` (\`Clear_RemainsElectric\`, no \`Obj_HeroSoul_Gerudo\`), \`IsPlayed_Demo126_0\` (\`Clear_RemainsFire\`, no \`Obj_HeroSoul_Goron\`; Wii U sets \`Demo126_0\` instead of \`Demo116_0\`, fixed on Switch).
- Bosses: \`ai::SiteBossRoot::loadParams\` loads \`"IsPlayed_DemoFlagName"\` (called by \`FUN_028b1154\`, \`FUN_028bc3bc\`, \`FUN_028d766c\`). \`FUN_027273b8\` picks \`Demo141_1\`, \`141_2\`, \`141_3\`, \`142_0\` by boss index: \`0/4/8\` → \`141_1\`; \`1/5/9\` → \`141_2\`; \`2/6/10\` → \`141_3\`; \`3/7/11\` → \`142_0\`.
- Ganon: \`IsPlayed_Demo145_0\` (\`FUN_030f58e0\`, \`FUN_030f7450\`, \`FUN_030fa1e8\`) with \`FirstInHyruleCastleBossRoom\` (init \`FUN_030fd78c\`); \`IsPlayed_Demo147_0\` (\`FUN_030fa1e8\`) — if true, checks name against \`"Grudge"\`; \`IsPlayed_Demo146_0\` (\`FUN_02ecad00\`, via \`FUN_02e1cc84\`).
- DLC / scene start: \`IsPlayed_Demo147_0\` (\`FUN_02a43e9c\`, \`FUN_02a4c734\`, \`FUN_02c30268\`) — requires \`== 0\` for \`Demo200_0\`, \`Demo201_0\`, \`Demo600_0\`, \`Demo600_1\`, \`Demo025_0\`.
- Dark Beast Ganon: \`IsPlayed_Demo146_0\`, \`FUN_03312e1c\` — if true, attaches \`HorseReinsName\` and \`HorseSaddleName\`.
- Dragons: \`IsPlayed_Demo480_1\`, \`FUN_0200c690\` — \`param_6[0x5b7] == 3\`; if true \`param_6[0x601] |= 0x80000\`. \`IsPlayed_Demo480_3\`, \`FUN_02575af0\` — distance squared \`< DAT_100e38b8\`; gates \`param_9 + 0x2e\` bit \`0x20\` (Naydra's Scale).
- Divine Beast explanations: \`FUN_02da6048\` picks \`Demo705_0\`, \`706_0\`, \`708_0\`, \`717_0\` by \`piVar2[0x1a]\` 0–3.
- Vah Naboris: \`IsPlayed_Demo709_0\` (\`FUN_023759f8\`) and \`IsPlayed_Demo721_0\` (\`FUN_023748a4\`) — if \`0\`, trigger \`Demo709_0\` / \`Demo721_0\` (\`"Electlic_Attack"\`).

**Amiibo & spawn prohibitions.**

- \`FUN_029e5ebc\`, \`FUN_029e7308\` and \`FUN_0331b230\` check \`IsPlayed_Demo146_0\`, \`IsPlayed_Demo142_0\`, \`IsPlayed_Demo141_0\`..\`141_3\` and \`NakedIsland_ProhibitAmiibo\`.
- \`FUN_029e5ebc\`: returns 0 if any of the 7 is true, else \`*(param_1 + 200) >> 6 & 1\`.
- \`FUN_029e7308\`: returns 1 if \`Demo146_0\` or \`NakedIsland_ProhibitAmiibo\`; 0 if \`Demo142_0\` or \`Demo141_0..3\`.
- \`FUN_0331b230\`: also needs \`IsGet_PlayerStole2 == 1\` and \`IsInHyruleCastleArea == 0\`.

**\`IsPlayed_Demo164_0\` and the FirstTower quest.**

- Not a string literal in \`U-King.rpx\`; set by EventFlow (\`Demo004_0.json\` \`Event324\`), evaluated by \`QuestMgr\` from \`QuestProduct.bquestpack\`.
- \`Steps[0]\` (\`Ready\`): \`NextFlag: FirstTower_Activated\`.
- \`Steps[1]\` (\`Finish\`): \`NextFlag: FirstTower_Finish\`, \`DependencyFlag: IsPlayed_Demo164_0\` (\`FUN_034e4a3c\` / \`FUN_034e9840\`).
- Evaluation (\`FUN_034e5e88\` → \`FUN_034ea474\`): \`Steps[0]\` marks itself done only if \`FirstTower_Activated\` is set.
- If \`FirstTower_Activated\` is set and \`FirstTower_Finish\` is 0, \`FUN_034ea29c\` checks \`IsPlayed_Demo164_0\`; if 1, \`FUN_034e8d5c\` sets \`FirstTower_Finish = 1\`.
- If \`FirstTower_Activated\` is not set, \`Steps[1]\` is skipped, so setting \`IsPlayed_Demo164_0\` alone does nothing.

**Dynamic paths.**

- Captured Memories: index table \`0x1022bf54\`–\`0x1022bf80\` (126–137), indexed by \`FUN_02f3e08c(index)\` (clamped 0..11); checker \`FUN_02f3e100\`; callers \`FUN_02f3e144\`, \`FUN_02f3f000\`, \`FUN_02f3f228\`.
- Adventure Log: prefix stored by \`FUN_02f143d0\`; formatter \`FUN_02f0d758\` (stride \`0x46\`, e.g. \`660_0\` \`ValleyVillage\`); checker \`FUN_02f0d8f4\` (\`param_10 < 0x17\`); callers \`FUN_02f0d9d4\`, \`FUN_02f0dc68\`, \`FUN_02f0e350\`, \`FUN_02f0eb5c\`, \`FUN_02f0f2a8\`, \`FUN_02f0f43c\`, \`FUN_02f0f6c8\`.

### The 66 \`gdtCommonFlags\` (\`0x102012a8\`–\`0x102017bc\`)

Index: flag — string, handle, wrapper:

- 0: \`IsPlayed_Demo010_0\` — \`0x102012a8\`, \`0x1046642c\`
- 1: \`IsPlayed_Demo010_1\` — \`0x102012bc\`, \`0x10466430\`, \`FUN_02e194e4\` (get)
- 2: \`IsPlayed_Demo042_0\` — \`0x102012d0\`, \`0x10466434\`
- 3: \`IsPlayed_Demo042_1\` — \`0x102012e4\`, \`0x10466438\`, \`FUN_02e194f4\` (get)
- 4: \`IsPlayed_Demo102_0\` — \`0x102012f8\`, \`0x1046643c\`
- 5: \`IsPlayed_Demo109_1\` — \`0x1020130c\`, \`0x10466440\`, \`FUN_02e19504\` (get), \`FUN_02e19514\` (set)
- 6: \`IsPlayed_Demo112_0\` — \`0x10201320\`, \`0x10466444\`, \`FUN_02e19524\` (get)
- 7: \`IsPlayed_Demo116_0\` — \`0x10201334\`, \`0x10466448\`, \`FUN_02e19534\` (get)
- 8: \`IsPlayed_Demo119_0\` — \`0x10201348\`, \`0x1046644c\`, \`FUN_02e19544\` (set)
- 9: \`IsPlayed_Demo122_0\` — \`0x1020135c\`, \`0x10466450\`, \`FUN_02e19554\` (set)
- 10: \`IsPlayed_Demo125_0\` — \`0x10201370\`, \`0x10466454\`, \`FUN_02e19564\` (set)
- 11: \`IsPlayed_Demo126_0\` — \`0x10201384\`, \`0x10466458\`, \`FUN_02e19574\` (set)
- 12–25: \`IsPlayed_Demo127_0\` .. \`IsPlayed_Demo141_0\` — \`0x10201398\`–\`0x1020149c\`, \`0x1046645c\`–\`0x10466490\`
- 26: \`IsPlayed_Demo141_1\` — \`0x102014b0\`, \`0x10466494\`, \`FUN_02e19584\` (get)
- 27: \`IsPlayed_Demo141_2\` — \`0x102014c4\`, \`0x10466498\`, \`FUN_02e19594\` (get)
- 28: \`IsPlayed_Demo141_3\` — \`0x102014d8\`, \`0x1046649c\`, \`FUN_02e195a4\` (get)
- 29: \`IsPlayed_Demo142_0\` — \`0x102014ec\`, \`0x104664a0\`, \`FUN_02e195b4\` (get)
- 30–36: \`IsPlayed_Demo143_0\` .. \`IsPlayed_Demo146_0\` — \`0x10201500\`–\`0x10201578\`, \`0x104664a4\`–\`0x104664bc\`
- 37: \`IsPlayed_Demo147_0\` — \`0x1020158c\`, \`0x104664c0\`, \`FUN_02e195c4\` (get)
- 38–60: \`IsPlayed_Demo148_0\` .. \`IsPlayed_Demo704_0\` — \`0x102015a0\`–\`0x10201758\`, \`0x104664c4\`–\`0x1046651c\`
- 61: \`IsPlayed_Demo705_0\` — \`0x1020176c\`, \`0x10466520\`, \`FUN_02e195d4\` (get)
- 62: \`IsPlayed_Demo706_0\` — \`0x10201780\`, \`0x10466524\`, \`FUN_02e195e4\` (get)
- 63: \`IsPlayed_Demo708_0\` — \`0x10201794\`, \`0x10466528\`, \`FUN_02e195f4\` (get)
- 64: \`IsPlayed_Demo717_0\` — \`0x102017a8\`, \`0x1046652c\`, \`FUN_02e19604\` (get)
- 65: \`IsPlayed_Demo718_0\` — \`0x102017bc\`, \`0x10466530\`

## <span style="color:#2563eb">🧩 14. Shared mechanisms and cross-connections</span>

### Events that count as running but never take Link

- Apparatus Storage: \`Demo043_0\` stuck loading = running event (EventMgr \`+0x175B0\`) → \`FUN_031C80B4\` refuses all other events.
- Ragdoll Lock: refused void-out/death event = \`PlayerSlippingDown\`'s expected cleanup → ragdoll switch stays on.
- Locked State: \`PlayerRideHorse\` leave (\`FUN_02D29AFC\`) skips untying/restoring body during an event; freeze (\`PlayerIce\`) then ends riding.
- Horse Moon Jump race variant softlocks: race event pauses non-members (\`is_pause_non_demo_member\`, \`FUN_031CBCB4\`).

### Cleanups skipped when a state is left by an unexpected path

- Ragdoll Lock: \`PlayerSlippingDown\` leaves ragdoll on for a death/void-out that never comes.
- Horse Moon Jump: dismount (\`FUN_02D474F0\`) clears saddle bind \`+0x328\` only if marked bound; reads "not bound" → bind, ground check, joint stay.
- Locked State: \`PlayerIce\` unties only if Link dead.
- Horse Slide: plane cleared only when a step runs; riding skips it.
- Skew glitch: put-away freezes SurfingCharacter without clearing \`+0x3DC\`.
- Broken ragdoll: queued impulse cleared only by ragdoll start \`FUN_0335C990\`.

### Riding and the physics body

- Riding removes Link's body from world (\`FUN_02D225F4\` → \`FUN_0344A078\` → \`FUN_03485F68\`), skipping the controller step (\`FUN_0344CECC\`). Locked State: body stays out; Horse Slide plane survives, skipped step never clears it.
- Shield surfing moves Link via SurfingCharacter (Locked State, Moon Jump split, skew glitch).

### The soul's pulls and limits

- Soul pull = distance × 30, max 104.375 m/s (\`FUN_03448D34\`). Ragdoll Lock runaway: that pull + glider \`FUN_03359ABC\` adding the gap to position each frame → doubling.
- Ragdoll 3 m rule (\`FUN_0335B9F0\`) → snap at ~86 m/s falling. Moon Jump split: ragdolls end in 2–3 frames; Ragdoll Lock: "over" bit unread.
- Horse Slide launch, warp variant top out ~104.4 m/s.

### The early shield put-away

Early shield put-away ending surf → skew glitch (frozen board spin), whole-body flip (90 deg/frame stored skew), broken ragdoll (queued impulse stays; warp stales its point).

### Havok's (1, 0, 0) emergency stop

- \`FUN_040CCB88\`: speed/spin → (1, 0, 0) if any component exceeds 1,000,000 or is NaN.
- Ragdoll Lock: SensorForArea, following a runaway position (1.35 million m/s), is reset but keeps 1 rad/s spin: game's spin copy = 0 (\`FUN_034A3BDC\`).
- Rotation Bug: same reset → east slide (1 m/s east, 1 rad/s) and one-frame shaking.
- Boomerang NaN: in \`FUN_040CBC80\` \`FUN_040CCB88\` checks stack copies; clamp \`0x040CC13C\` makes the NaN, its reset skipped (+inf == +inf).

### HIGH, −HIGH and NaN in water contacts

Rotation Bug: −HIGH on boomerang's disabled water points (8) → \`FFC00000\` when a second loose object joins the island. Boomerang NaN: HIGH-sized velocity overflows \`speed²\` in speed cap. Both involve Havok's HIGH sentinel near water.

### Loads and Link never sleeping

Link (\`GameROMPlayer\`) resident, reset only on waking from sleep (\`FUN_0378B838\`). Load during Apparatus Storage: stuck event takes him → never sleeps; hearts, position, riding state carry over (horse pull-back next wake-up), broken glider; SensorForArea's kept spin gets through, so "spin 0" stops it.

### SensorForArea and bodies that follow no bone

SensorForArea, TgtChemical follow no bone: move with Link's main body in the Moon Jump split; SensorForArea keeps (1, 0, 0) spin in Ragdoll Lock.

## <span style="color:#2563eb">🧩 15. Where sources differed</span>

- **\`boomerang-nan-research.md\` vs \`RotationBug.md\`:** identical; used once.
- **Soul speed limit:** 104.375 m/s (PlayerSoul.md) vs 104.4 m/s (SpeedCap.md, RagdollLock.md, HorseSlide.md; HorseSlide.md also 104.375 m/s). Same limit.
- **Surf ground limit:** 17.4 m/s (SpeedCap.md, PlayerSoul.md) vs 17.36 m/s (SkewGlitch.md, hkUFloat8 \`0x5A\`).
- **Spin cap:** 202.8 rad/s (SpeedCap.md, PlayerSoul.md) vs 202.81 rad/s (SkewGlitch.md, RagdollGlitch.md, byte \`0x7F\`).
- **Where the (1, 0, 0) reset is applied:** RotationBug.md, RagdollLock.md: \`FUN_040CCB88\` resets the body's speed and spin. Boomerang NaN findings: in \`FUN_040CBC80\` it checks stack copies, not the stored velocity; the stored-velocity clamp makes the NaN.
- **Constant table copy:** RotationBug.md: \`FUN_03F8E3D0\` copies to heap (HIGH at copy + 0x220). Later: \`0x03F8E588\` copies into .bss (\`0x105BB0F0\`…, HIGH \`0x105BB310\`); \`FUN_03F8E3D0\` is a hash-map remove.
- **\`ctrl +0xB0\` flags:** \`0x800000\` "check the saved point" (PlayerSoul.md) vs \`0x400000\` "spun too fast" (SpeedCap.md, RagdollLock.md). Different bits.
