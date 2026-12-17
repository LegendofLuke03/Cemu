# Glitch Decomp

Decompiled-code companion to [GlitchSummary.md](GlitchSummary.md). For every section of that summary it gives the root
cause in a few lines, the structs and offsets involved, and the relevant logic rewritten as clean, BotW-decomp-style C++.
The full prose, recorded runs, tables and reproduction setups stay in `GlitchSummary.md` and the per-glitch files it lists.

Sources: `GlitchSummary.md` (sections 1–15) and the companion docs in [Systems/](Systems/) (`PlayerSoul.md`,
`SpeedCap.md`, `IsPlayedDemoFlags.md`), [Glitches/](Glitches/) (`ApparatusGlitch.md`, `RagdollLock.md`,
`MoonJumpGlitch.md`, `LockedState.md`, `HorseSlide.md`, `SkewGlitch.md`, `RagdollGlitch.md`, `RotationBug.md` /
`boomerang-nan-research.md`, `boomerang-nan-explanation.md`) and [MenuTool/](MenuTool/) (`botw-port.md`, Round 33).
The game systems the menu itself is built on have their own companion, [MenuToolDecomp.md](MenuToolDecomp.md). Style
follows the public BotW decompilation (`zeldaret/botw`): `/* +0x... */` field comments, `sead::Vector3f`, `hkpRigidBody`,
and early returns.

## Conventions

- **Addresses** are Wii U USA v208 (`U-King.rpx`, game 1.5.0) guest addresses, as in the source docs. Guest memory is big-endian.
- **Function names.** Almost every function here is unnamed in the symbols, so it keeps its Ghidra name (`FUN_0335C990`).
  Where a source doc gives a real name it is added in a comment, e.g. `Actor::updateMtxFromPhysics` = `FUN_0379DD70`.
  Otherwise a short description is given as a comment (`// ragdoll start`).
- **Field names.** Offsets (`/* +0xB4 */`) are from the source docs. Named fields are used only where a doc names them
  (e.g. `mMtx`, `mVelocity` from the decomp). Otherwise fields get a short descriptive name taken from the docs' wording.
  Descriptive struct names such as `PlayerPhysicsController` are the docs' own nicknames ("physics controller", "ctrl");
  they are **not** official decomp class names.
- **Wii U vs Switch offsets.** The `zeldaret/botw` headers are Switch. Actor offsets differ between the two (e.g. `mMtx` is
  Switch `0x398`, Wii U `+0x1F8`). Every offset in this document is the **Wii U** one from the source docs.
- **Reconstruction.** The snippets are faithful rewrites of the pseudocode and prose in the source docs, not verbatim
  decompiler output. `// ...` marks logic the docs do not describe or that does not matter here. Conditions are only as
  precise as the docs give them; where a doc marks something *likely*, *assumed*, *unknown* or *not traced*, the snippet
  keeps that mark in a comment.
- **Bases.** `ctrl` = Link's physics controller (`player +0x1328`). `cc` = his character controller
  (`*(player +0x3A0) +0x50`, also `ctrl +0x8`). `player` = Link's player actor (`*(0x10463F38) +0x30`).

## Contents

1. [Link's bodies: the soul, the actor and the physics controller](#1-links-bodies-the-soul-the-actor-and-the-physics-controller)
2. [Speed and spin caps, and the ragdoll snap](#2-speed-and-spin-caps-and-the-ragdoll-snap)
3. [Apparatus Storage: an event that never begins](#3-apparatus-storage-an-event-that-never-begins)
4. [Ragdoll Lock: a ragdoll nobody switches off](#4-ragdoll-lock-a-ragdoll-nobody-switches-off)
5. [Horse Moon Jump: Link on two horses at once](#5-horse-moon-jump-link-on-two-horses-at-once)
6. [Locked State: Link leaves the saddle without getting off](#6-locked-state-link-leaves-the-saddle-without-getting-off)
7. [Horse Slide: the ledge guard's push-back plane outlives a ride](#7-horse-slide-the-ledge-guards-push-back-plane-outlives-a-ride)
8. [Shield-surf skew (snap) glitch](#8-shield-surf-skew-snap-glitch)
9. [Link's whole-body flip](#9-links-whole-body-flip)
10. [The broken ragdoll after shield surf, unequip, warp](#10-the-broken-ragdoll-after-shield-surf-unequip-warp)
11. [The Rotation Bug (Boomerang Curse, Lizalfos Curse, Hinox Curse)](#11-the-rotation-bug-boomerang-curse-lizalfos-curse-hinox-curse)
12. [The boomerang NaN leaving box water](#12-the-boomerang-nan-leaving-box-water)
13. [`IsPlayed_DemoXXX_X` flags: a reference system](#13-isplayed_demoxxx_x-flags-a-reference-system)
14. [Shared mechanisms and cross-connections](#14-shared-mechanisms-and-cross-connections)
15. [Where sources differed](#15-where-sources-differed)

---

## 0. Shared layouts

These layouts are reused by several sections. Each field is listed once, with the section that documents it.

### Player actor (Link, `GameROMPlayer`)

`player = *(*(0x10463F38) + 0x30)`

```cpp
struct Player {                                   // Link's player actor; offsets are Wii U
    /* +0x054 */ u8              process_state;   // docs: process state (§3)
    /* +0x068 */ Actor*          update_after;    // the actor he is updated after (his partner) (§5)
    /* +0x06C */ Actor*          updated_before;  // the one updated after him (§5)
    /* +0x070 */ /* request */                    // (§5)
    /* +0x0FC */ /* "Link is in an event" */      // (§3; also bit 17 of the word at [+0x4FC])
    /* +0x1F8 */ sead::Matrix34f mMtx;             // decomp mMtx (Switch 0x398); position = elements 3, 7, 11
    /* +0x25C */ sead::Vector3f  mVelocity;        // per frame; copied from the main body x 1/30
    /* +0x268 */ sead::Vector3f  mAngVelocity;     // rad/frame; copied from the main body x 1/30 (§9)
    /* +0x28C */ sead::Vector3f  attention_pos;    // attention position: lock-on and button prompts (§4)
    /* +0x328 */ void*           saddle_bind;      // bind in use; 0 = model follows his position (§1, §5)
    /* +0x330 */ /* ragdoll object */              // +0x4 -> ragdoll object, body list at its +0x118 (§10)
    /* +0x364 */ u32             /* flags */;      // bit 0x10: death state (§3)
    /* +0x3A0 */ /* -> +0x50 */                    // character controller (cc)
    /* +0x8E4 */ u32             /* flags */;      // bit 0x100: void-out requested (§3, §4)
    /* +0x1268 */ sead::Vector3f camera_point;     // the point the camera follows (§4)
    /* +0x1328 */ PlayerPhysicsController ctrl;    // physics controller ("ctrl"), as the docs address it
    /* +0x1B34 */ /* eased camera offset */        // (§4)
    /* +0x1D14 */ sead::Vector3f respawn_point;    // respawn point; +0x1D20 the copy that is saved (§5)
    /* +0x1F74 */ RideLink       ride_link;        // (§1, §5, §6)
};
```

### Physics controller ("ctrl", `player +0x1328`)

```cpp
struct PlayerPhysicsController {                  // descriptive name, not an official symbol
    /* +0x008 */ CharacterController* cc;         // same cc as *(player +0x3A0) +0x50
    /* +0x00C */ RagdollController*   ragdoll;    // +0x14 bone count, +0x18 array of ksys RigidBody* (§10)
    /* +0x010 */ ksys::phys::RigidBody* rolling_body;  // player's main ksys RigidBody (RollingBody)
    /* +0x014 */ ksys::phys::RigidBody* first_bone;    // 15 contiguous bones, 0x2B0 apart
    /* +0x068 */ /* climb object */               // +0x34 bit 1: climbing (§2)
    /* +0x06C */ SurfObject*     surf;            // surf object (§8)
    /* +0x070 */ /* sand seal object */           // +0x44 bit 0: sand seal (§2)
    /* +0x074 */ GroundCheck*    ground_check;    // (§7)
    /* +0x080 */ sead::Matrix34f actor_matrix;    // matrix for the actor (§1, §9)
    /* +0x0B0 */ u32             flags;
    /* +0x0B4 */ sead::Vector3f  pending_impulse; // P: pending ragdoll impulse (§10)
    /* +0x0C0 */ sead::Vector3f  impulse_point;   // p: world-space point it acts at (§10)
    /* +0x168 */ /* ragdoll end params */         // .. +0x178: 5 s, 10 km/h, 5 km/h, 1 s, 1 s in water (§1)
    /* +0x184 */ sead::Vector3f  saved_point_3m;  // saved point for the 3 m test (§1)
    /* +0x198 */ sead::Vector3f  saved_point_20m; // saved point for the 20 m safety net (§1)
};

// ctrl +0xB0 bits used in this document
enum CtrlFlags : u32 {
    Ctrl_Enabled       = 0x00000001,  // controller enabled (§7)
    Ctrl_CameraRagdoll = 0x00000040,  // turns on with the ragdoll; camera tests 0x40 and 0x200 (§4)
    Ctrl_RagdollOver   = 0x00000080,  // ragdoll over (3 m rule); read by PlayerSlippingDown (§4)
    Ctrl_LedgeGuard    = 0x00000400,  // ledge guard applies this frame (§7)
    Ctrl_Ragdoll       = 0x00002000,  // ragdoll on (§2, §4)
    Ctrl_CameraRagdoll2 = 0x00000200, // camera ragdoll test (0x40 and 0x200) (§4)
    Ctrl_GliderA       = 0x00010000,  // set while the glider is open (§4)
    Ctrl_GliderB       = 0x00040000,  // set while the glider is open; not the glider brake (§3, §4)
    Ctrl_SpunTooFast   = 0x00400000,  // spun too fast (§2, §4)
    Ctrl_CheckSavedPt  = 0x00800000,  // check the saved point (§1)
};
```

> Note: the camera's ragdoll test is "`+0xB0`, bits 0x40 and 0x200" (GlitchSummary §4). Whether 0x200 is an independent
> bit is not stated; it is listed here only as the doc gives it.

### ksys RigidBody and its Havok body

```cpp
struct ksys::phys::RigidBody {                    // 0x2B0 bytes (RagdollGlitch.md)
    /* +0x004 */ /* -> +0x70 */                   // -> Havok body (entity); also +0x230 / +0x21C variant (§9)
    /* +0x050 */ u32 state_flags;                 // bit 0x8: in the physics world (§6); applyImpulseAt bails on 0x400, 0x40, 0x01
    /* +0x054 */ u32 request_flags;               // 0x40 linear velocity queued, 0x80 angular velocity queued (§10)
    /* +0x05C */ hkpRigidBody* entity;            // (§10)
    /* +0x080 */ /* -> motion accessor */         // embedded at +0xA8 (§10)
    /* +0x190 */ /* cached hkpMotion */           // (§10)
};

// Cached hkpMotion (relative to the cached motion, RagdollGlitch.md)
//   +0x1A0 rotation   +0x1D0 translation   +0x1F0 centre of mass
//   +0x250 inverse inertia (xyz)   +0x25C inverse mass
//   +0x260 linear velocity         +0x270 angular velocity

// hkpRigidBody / motion state (Link's main body, §9; PlayerSoul.md memory)
//   +0x008 world (nonzero = in the world)
//   +0x0F0 / +0x100 / +0x110 rotation columns     +0x120 position
//   +0x130 / +0x140 swept centres of mass         +0x150 / +0x160 swept rotations
//   +0x180 delta angle
//   +0x19A / +0x19B speed / spin limit (hkUFloat8, decode table 0x103FEB30)   (§2)
//   +0x1B0 linear velocity (m/s)                  +0x1C0 angular velocity (rad/s)
```

> Two Havok layouts appear in the docs: Link's main body with transform `+0xF0..+0x128` and velocities `+0x1B0` / `+0x1C0`
> (PlayerSoul.md, botw-port Round 33), and the SurfingCharacter body whose motion is based at `+0x2FC`, so its velocities
> are at `+0x3CC` / `+0x3DC` (SkewGlitch.md). The boomerang NaN writeup gives linear / angular velocity at motion
> `+0xD0` / `+0xE0`. They are offsets from different bases; each section uses its own doc's base.

### Ride link (`player +0x1F74`)

```cpp
struct RideLink {
    /* +0x008 */ /* process unit */  // the mount / horse he is tied to; 0xFFFFFFFF = none (§6)
    /* +0x00C */ u32  id;
    /* +0x018 */ u16  flags;         // bit 0x1: riding (FUN_02D32E50)
    /* +0x158 */ /* process unit */  // the horse his model is bound to (§5)
    /* +0x15C */ u32  bound_id;
    /* +0x1E8 */ /* saddle joint */  // Havok joint soul <-> Riding; +0x24 bit 0: in the world (§1)
    /* +0x1EC */ /* body Riding */   // 20 kg, no gravity (§1)
    /* +0x1F8 */ u8   bind_marks;    // bit 0x1 bound, 0x2 place again, 0x4 off (§5); §1: "marks, bit 0 bound"
};
```

---

## 1. Link's bodies: the soul, the actor and the physics controller

Sources: PlayerSoul.md; SpeedCap.md, LockedState.md, MoonJumpGlitch.md, botw-port.md (Round 33).

**Root cause (system).** "Soul" = Link's main physics body (his character controller's body). "Actor" = his own position
(`player +0x1F8`), used by his model, shadow and most checks. Every frame the actor is *copied from* the soul; nothing checks
that they match. Pulls move the soul by setting its speed to distance × 30 (cut to 104.375 m/s), so a pull stopped early
leaves real speed behind. On a horse a joint ties the soul to the saddle; in the two-horse split that joint can survive.

### Key structs & offsets

```cpp
// Character controller (cc): forms of the prism shape
// cc +0x18  -> {count, forms}: forms of 0x24 bytes
//   form +0x4 -> shape: +0x8 radius, +0xC lower ring, +0x10 upper ring, +0x14 top
// cc +0x1E0  form in use: 0 Standing (0.5 / 1.6 / 1.8 m), 1 Crouching (0.5 / 1.0 / 1.1 m), 2 Climbing (0.5 / 1.2 / 1.3 m)
// cc +0x1E4  its final speed
// cc +0x4    its body; cc +0x230 instead while bit 16 of cc +0xE8 is set
// Havok body +0x8 = 0 while out of the world
```

The ragdoll has no form of its own: it uses Crouching, so the body drops from 1.8 m to 1.1 m. `PlayerLargeDamage`,
`PlayerSlippingDown` and `PlayerLargeDamageUp` set Crouching at start and Standing at end through `FUN_0344A830`
(form numbers at `player +0x1700` Standing, `+0x1704` Crouching). `PlayerDead` leaves the form unchanged.

### Decompiled code

**Soul leads, actor follows (normal play).**

```cpp
// 0x0379DD70  Actor::updateMtxFromPhysics  (name from the decomp, per PlayerSoul.md)
// 0x02D67CF4  Link's Actor vtable entry 84 (vtable at +0xE8): calls it unless its vtable +0xB3C check says otherwise
void Actor::updateMtxFromPhysics() {
    // main rigid body = FUN_037966A8: *(actor +0x3A0) +0x50
    // ksys RigidBody +0x4 -> +0x70 -> Havok entity; transform +0xF0..+0x128, velocities +0x1B0 / +0x1C0
    mMtx         = soulTransform();                 // -> +0x1F8
    mVelocity    = soulLinearVelocity()  / 30.0f;   // -> +0x25C
    mAngVelocity = soulAngularVelocity() / 30.0f;   // -> +0x268
    // Nothing checks that actor and soul match.
}
```

In the split state this copy still runs: the preceding check (`FUN_02D67CF4`, vtable `+0xB3C` = `0x02D79B00`) always says
"copy". Which step puts the actor back at the saddle is an open point.

**Pulls and teleports.**

```cpp
// 0x0344B168 (to a point), 0x0344B07C (to a matrix), 0x033615A0 (surfing): pull
void pullTo(const sead::Vector3f& target) {
    soul.setLinearVelocity((target - soul.position) * 30.0f);   // meant to arrive next frame
    // cut to the soul's limit, 104.375 m/s; walls still stop it, and the speed is real
}

// 0x0344B8E4 / 0x0344B964: teleport to a point / matrix: placed at once, no speed made, no limit
```

**One job a frame.**

```cpp
// 0x0335C590  physics controller tick: picks one job a frame
void PlayerPhysicsController::tick() {
    // first that applies (RagdollLock.md): climbing, shield surfing, sand seal, ragdoll, normal
    if (isClimbing())                   { /* ... */ }
    else if (isSurfing())               { /* board leads, soul follows by a pull */ }
    else if (isSandSeal())              { /* ... */ }
    else if (flags & Ctrl_Ragdoll)      { /* RollingBody leads, soul follows by a pull */ }
    else {
        // normal: soul leads, actor follows
        // safety net FUN_0335BF9C: something between soul and a saved point < 20 m away
        //   -> teleport back there, no speed; > 20 m: nothing
    }
}
```

**Saddle bind and joint.**

```cpp
// 0x02D4775C  each frame while riding: saddle bind + joint
void bindToSaddle() {
    player->saddle_bind = /* saddle bind struct */;       // player +0x328: puts his model on the saddle
    createJoint(rideLink()->saddle_joint /* +0x1E8 */, soul, rideLink()->riding_body /* +0x1EC */);
    // breaks only at force 1,000,000, so in practice never
}

// 0x02D474F0  getting off
void unbindFromSaddle() {
    if (rideLink()->bind_marks & 0x1) {          // only if marked "bound"
        removeJoint(/* ... */);
        player->saddle_bind = nullptr;           // clears +0x328
    }
    // <-- BUG (Horse Moon Jump, §5): mark says "not bound", so neither bind nor joint is removed
}
```

**Shield surfing: the pull.**

```cpp
// 0x03362574  surf start: board placed at soul with soul's speed (existing speed carries into the surf)
// 0x03361D94, 0x033615A0  surf tick, every frame:
//     soul speed = (board - soul) x 30 + board speed, cut to 104.375 m/s
// 0x033628AC  proper end: soul teleported to board, gets board's speed; after a crash, none
```

Why an interrupted surf keeps speed: a pull sets the soul's *speed*, not its position, and Havok keeps a body's speed until
something changes it. Arriving removes it (the last pull is short). If the surf stops before arrival, the last pull was long
and the speed stays; in the air nothing removes it, on the ground it is gone in a frame or two. A cancelled ragdoll differs:
the speed lasts one more frame, then ~1 m/s.

In the split state the soul was twice pulled straight at the actor after touching ground. *Likely* cause: the leftover joint,
the only thing found tying the soul to the saddle without an action asking. *Unknown* why it acts only now and then.

### Pointer chain

```
0x10463F38 -> player info; info +0x30 = Link
player +0x3A0 -> +0x50 = cc          player +0x1328 = ctrl (ctrl +0x8 = same cc)
player +0x1F74 +0x1E8 / +0x1EC / +0x1F8 = saddle joint / Riding / marks
```

---

## 2. Speed and spin caps, and the ragdoll snap

Source: SpeedCap.md, with PlayerSoul.md.

**Root cause.** Not a glitch itself: it sets the limits hit by the Horse Slide launch, the Ragdoll Lock runaway, the skew
bounce and the broken ragdoll. The ragdoll "snap" is not a speed check: every ragdoll frame the game checks a 3.0 m
distance between the soul and `RollingBody`, and a fast ragdoll leaves the soul (one frame late) more than 3 m behind.

### Decompiled code

**Ragdoll start cuts.**

```cpp
// 0x0335C990  ragdoll start
void startRagdoll(/* ... */) {
    // speed he had is kept, but cut first:
    //   sideways 60 m/s, up 50 m/s, down 100 m/s, spin from the hit 35 rad/s
    // the push of the hit comes on top
    // ... also consumes the pending surf impulse, see section 10
}
```

**The 3 m test.**

```cpp
// 0x0335B3B0  ragdoll tick: sends the soul to RollingBody (FUN_033492DC: RollingBody - 0.35 m); arrives one frame late
// 0x0335B9F0  3 m test
bool ragdollTooFar() {
    float d = distance(soul.position /* 0.5 m up */, rollingBody.position);
    return d > 3.0f;            // ragdoll over; also over if a wall or floor is between them
}
// speed = (0.15 x up + sqrt(9 - 0.0225 + (0.15 x up)^2)) / frame time, up = 1 up, -1 down
// 30 fps: sideways 89.9 m/s, straight down 85.5 m/s (recorded 86), straight up 94.5 m/s
```

Afterwards: after the 3 m rule the speed lasts one more frame, then ~1 m/s (stopping code not traced); opening the
paraglider keeps part of it; spinning too fast zeroes the soul and every bone.

**Spin cut-off.**

```cpp
// 0x03359ABC  every ragdoll frame, checks all 15 bones
void checkRagdollSpin() {
    // ends the ragdoll if:
    //   slowest-turning bone > 80 rad/s, or
    //   one picked bone     > 120 rad/s
    // <-- likely developer mistake: the second test picks a bone by its speed in m/s but keeps its spin,
    //     so only spinning triggers it, never flying fast
    // also ends the ragdoll if its joint physics breaks down
}
```

### Limits (from the docs)

| Body / state | Speed limit | Spin limit |
|---|---|---|
| Soul (on foot, falling, climbing) | 104.375 m/s (asks for 100, byte `0x75`); falling 60 m/s down | 202.8 rad/s |
| `RollingBody` | 104.375 m/s | 44 rad/s |
| Ragdoll bones | 202.8 m/s | 202.8 rad/s |
| Surf board | 17.4 m/s ground (60 km/h), 145.5 m/s air (500 km/h) | 202.8 rad/s |
| Sand seal board | 22.6 m/s (80 km/h) | – |

Havok stores limits in one byte, so the game's number is rounded up to the next stored value. Limits are on the whole
speed, not per direction. Open: sideways/upward snap speeds are worked out, not measured; the sand seal limit is from code;
whether the time step lengthens below 30 fps; which code removes speed after the snap.

---
## 3. Apparatus Storage: an event that never begins

Source: ApparatusGlitch.md. "Event" = event flow: scripted scenes and prompts run through EventMgr.

**Root cause.** A shrine's motion-control terminal starts `Demo043_0`, which loads and then plays. The pause menu freezes
all events and normally closing it releases them; the memory screen changes the same switch, and if it has the last word,
events stay frozen with no menu open. The stuck event never takes Link, so after two to six seconds he gives up waiting and
can move, but it already counts as *the* running event, so every other event is refused. After a load there is a second
cause: the load releases the stuck event just as Link should sleep, so it takes him first and he never sleeps.

### Key structs & offsets

```cpp
// EventMgr  *0x1046D3AC
//   +0x175B0  running event (nonzero = an event is running)
//   +0x1752C  flags word; bit 0x2 = events frozen (not "value 2": only bit 0x2 is set/cleared)
//   +0x174B7  respawn refuses events
//   +0x175D0  bit 0x20000: load refuses events
// Event flow: +0xE0 flow; phase +0x18, waited-for +0x5C; pause flag flow +0x27C bit 0x1000000
// Actor: +0x370 bit 31 (stand still); process state +0x54
// Player: +0xFC (or bit 17 of [+0x4FC]) "Link is in an event"; +0x8E4 bit 0x100 void-out requested
// Load step: word at 0x10463E60;  scene *0x10463EA0 +0x556
// PlayerInfo +0x64: max hearts
// World manager *0x1047BE88: +0x60C set weather (+0x649 which); +0x614..+0x628 hot/cold/burning air counters
```

### Decompiled code

**Does an actor stand still for an event?**

```cpp
// FUN_037A3D84 -> FUN_031CBCB4  each frame, every actor
bool mustStandStill(Actor* actor) {
    if (!eventRunning())                       return false;  // move
    if (!(flow->flags_27c & 0x1000000))         return false;  // the event's pause flag is off -> move
    if (takesPartInEvent(actor))               return false;  // move
    if (namedInNoPauseActors(actor))           return false;  // move   (FUN_031D2128)
    // also returns false on other early exits, e.g. when the running flow is "RollResult_Npc_Bowling_StepStart"
    return true;                                              // stand still: actor +0x370, bit 31
}
// Every Demo043_0 entry has is_pause_non_demo_member off: everything keeps moving.
// The flag neither gives nor takes Link's control.
```

**Which events may run side by side.**

```cpp
// 0x031E00D4  event setup: not a getter; it WRITES the priority into event +0x118
void setupEvent(Event* e /* stored at this +0x118 */) {
    // ... mode == "Async" (0x102934B4):
    e->priority_118 = 500;                                                // "runs next to others"
    // ... non-Async mode: if mode is "SDemo_D-6" (0x102934CC), leave as is;
    if (e->priority_118 != 500 && !hasDemoPrefix(e->name) && !e->is_pause_non_demo_member)   // "Demo" 0x102934C4
        e->priority_118 = 500;
}
// FUN_031C80B4 reads event +0x118 and treats != 500 as a normal (refusable) event.
// Demo043_0: flag off but a Demo name -> runs alone:
// as harmless to the world as a background event, as exclusive as a cutscene.
```

**The freeze switch.**

```cpp
// EventMgr +0x1752C & 0x2  ->  events frozen: FUN_031C9744 skips events, so a loading event loads for ever
//   pause menu opens      -> on    (FUN_02E350FC)
//   memory screen starts  -> off   (0x02F11524)   wants to play an event itself
//   memory screen ends    -> on    (0x02F115D4)   <-- BUG: comes last in the glitch, stays on with no menu open
//   pause menu closes     -> off   (FUN_02E34F90)
```

**Effects before a load** (all from EventMgr `+0x175B0 != 0`; "Link is in an event" is false here):

```cpp
// 0x031C80B4  may this event start?
bool canStartEvent(Event* e) {
    if (runningEvent() != nullptr && eventPriority(e) != 500)
        return false;          // refused, not queued: no trigger, prompt, void-out or cutscene
    // ...
}
// FUN_02D44414 (each frame, incl. damage over time) and FUN_02D43CC0: return early while an event runs
//   -> no burning, freezing, shocking (that it covers all three: likely)
// FUN_02D61180 -> FUN_02D90838: running out of stamina never marked while an event is active
//   hearts are NOT endless: a ragdoll took the last quarter heart four times
// FUN_0365F558 (time) and FUN_03666714 (weather): skip work while an event runs
// FUN_02E3BFF4: cannot save
```

**The void.**

```cpp
// PlayerNormal touches a BottomTag
void onBottomTag() {
    requestEvent("Demo048_0");                  // FUN_02DDFD30: refused while another event runs
    player->flags_8e4 |= 0x100;                 // marked requested
    enterState("PlayerHellStartWait");          // re-requests Demo048_0 every frame (frame 0x02C986D4)
}
```

**A load, and where it misses Link.**

```cpp
// 0x02C268D0  load; step = *(u32*)0x10463E60
//   step 3     scene marked loading
//   step 5     resident actors, Link included, asked to sleep
//   step 0x10  every running event cancelled; new ones allowed again
//   step 0x12  all other actors deleted
//   new map    GameROMPlayer woken (FUN_02C294DC -> FUN_02E398C8)

// 0x0378B838  wake from sleep: the only place Link is reset
void onWake() {
    restartAI();
    clearRidingLink();            // re-tied to the horse if the save says he rode
    clearFlagsAndSpeeds();
    if (!(player->flags_364 & 0x10))   // skipped in the death state
        readSave();               // 0x02D5A948: hearts, stamina, position, gravity, body settings, effects
}
```

Between step 5 (sleep asked) and step 0x10 (events cancelled) the load releases the stuck event, which goes
loading → playing and takes Link (`Demo_Unequip`). An event wakes the actors it takes, and waking cancels a sleep request
(`FUN_031C0BF4`). Link stays awake, so on the new map there is nothing to wake and nothing is read: he voids out at once
near (0, 0, 0) (*unknown* why there), keeps his old max hearts, and a horse save leaves him on foot. Sleeping even one
frame sufficed to load the new save's hearts.

**Stored weather and heat.**

```cpp
// 0x03678C38  world manager, each frame
void WorldManager::calc() {
    if (!eventRunning())
        countDownEffects();     // FUN_03677EF0: counters +0x60C, +0x614..+0x628; at 0 the effect ends
    // <-- during Apparatus Storage counters never drop; a source nearby resets its counter to 4 frames
}
```

### Call path

```
terminal -> Demo043_0<EntryGyro_039_1> loading -> pause -> memory screen ends -> events frozen
-> Link leaves PlayerEventStartWait -> Demo043_0 still "running" (EventMgr +0x175B0)
-> all other events refused (FUN_031C80B4)
```

---

## 4. Ragdoll Lock: a ragdoll nobody switches off

Source: RagdollLock.md, with ApparatusGlitch.md.

**Root cause.** Link's ragdoll is a physics switch (`ctrl +0xB0`, bit 0x2000), not an AI state. `PlayerSlippingDown` turns it
on and should turn it off when it ends, except when Link is dead or being voided out: then it leaves the ragdoll on, because
the following death/void-out event will clean up. Here that event is refused, because another event counts as running. Link
eats, is alive again, and continues in normal states, and nobody is left to turn the ragdoll off.

### Decompiled code

**The skipped cleanup.**

```cpp
// 0x03349988  PlayerSlippingDown ends
void PlayerSlippingDown::leave() {
    bool voidOutRequested = player->flags_8e4 & 0x100;
    if (player->life >= 1 && !voidOutRequested) {
        stopRagdoll();          // FUN_03359A44: RollingBody out of the world, switch off (ctrl +0xB0 &= 0xFFBF8F3F, clears 0x004070C0)
    } else {
        // <-- BUG: leave it on; the event that follows is supposed to deal with it,
        //     but it is refused (FUN_031C80B4: an event is already running)
    }
}
// Void-out request: PlayerNormal marks player +0x8E4 bit 0x100 and leaves PlayerSlippingDown (FUN_02D164E8)
// Eating: life >= 1, waiting states end; none touches the ragdoll (0x02D04760)
// Normal states (standing, walking, gliding) never look at the ragdoll switch
```

Everything that stops a ragdoll (seven): `PlayerSlippingDown` ending alive and not voiding out; the death action (only from
the game-over event); `PlayerHell` / `PlayerHellNoFade` (only from the void-out event); placing Link by force, e.g. a warp
(`FUN_02D66ABC`); starting a new ragdoll (stops the old one first); spinning too fast (`FUN_03359ABC`, the only one that
runs every frame regardless of state).

Each frame the physics controller picks one job, first that applies (`FUN_0335C590`): climbing, shield surfing, sand seal,
ragdoll, normal. The AI is not asked, so Link can draw weapons and "walk" while limp, and shield surfing (which comes
before ragdoll) works while the ragdoll waits.

**The glider that speeds up without end.**

```cpp
// 0x0335B3B0  ragdoll tick: soul sent to the rolling body, speed = distance x 30, max 104.4 m/s
// A normal ragdoll > 3 m apart sets ctrl +0xB0 bit 0x80 ("over"); PlayerSlippingDown reads it and ends.
// <-- in the lock that state is gone: the bit is set, unread, and the pull ignores it

// FUN_0335D704 opens the glider:
//   arg != 0: ctrl +0xB0 |= 0x150000;                       arg == 0: ctrl +0xB0 = (ctrl +0xB0 & ~0x100000) | 0x50000
// FUN_0335D74C closes it: ctrl +0xB0 &= ~0x150000  (clears 0x150000)
// FUN_03359A44 stops the ragdoll: ctrl +0xB0 &= 0xFFBF8F3F  (clears 0x004070C0)
// 0x03359ABC  every frame
void ragdollFrame() {
    // ... spin check ...
    if (ctrl->flags & Ctrl_GliderA) {            // 0x10000, glider open
        player->mMtx.translation += soul.linearVelocity * frameLength;   // "Link's matrix + soul speed x frame"
        // normal glide: soul speed = glide speed -> puts him where the soul is about to be
        // <-- BUG (lock): soul speed = pull = gap x 30; x 1/30 s = the gap itself
        //     -> gap doubles every frame (21 m -> 2.9 km in 8 frames)
    }
}
```

That the pull's speed is the one in the body at that moment is *likely*. With the shield under his feet the surf job runs
instead: no pull, stayed within 104.4 m/s.

**The camera point.**

```cpp
// 0x02D4E254  computes Link's camera point (player +0x1268) every frame; the camera reads only this
void updateCameraPoint() {
    if (!isRagdollForCamera()) {                 // FUN_02D32F64: ctrl +0xB0 bits 0x40 and 0x200
        player->camera_point = playerPos() + smallFixedOffset();   // crouching, swimming, riding ...
        return;
    }
    sead::Vector3f wanted = rollingBody.position - playerPos();    // sideways only
    easeToward(player->eased_offset /* +0x1B34 */, wanted);        // limited step
    player->camera_point = playerPos() + player->eased_offset;
    player->camera_point.y = rollingBody.position.y;              // height at once, not eased
}
// Bit 0x40 turns on with the ragdoll (FUN_0335D224), off in FUN_03359A44, the routine the glitch skips.
// <-- so in the lock the camera always does the ragdoll case

// 0x02D4EFE4  Link's attention position (actor +0x28C): only copies the camera point
```

Prompts whose area check has `FromPlayer` false test whether Link's attention point is inside an area on the object
(`AttCheckArea::check` `0x035D67F0`); with `FromPlayer` true the area is a fan on Link. Other checks: `Line`
(`0x0339C0E0`), `Angle` (`0x035DB464`), `Screen` (`0x03190100`); first failure ends it (`0x035DFDA8`).

**SensorForArea spinning.**

```cpp
// 0x02D62838  the only routine that moves SensorForArea (it hangs on no bone)
void moveSensorForArea() {
    requestPosition(sensor, playerPos());
    requestAngularVelocity(sensor, sead::Vector3f::zero);   // "spin 0", never a direction
}

// 0x034A3BDC  spin request
void requestAngularVelocity(Body* body, const sead::Vector3f& w) {
    if (w == body->copy_angular_velocity)   // compares with the game's copy (body +0x80, +0x38), not the body
        return;                             // <-- BUG: copy says 0, so "spin 0" is never passed on
    // pass request on ...
}

// 0x040CCB88  Havok, every physics step: speed/spin sanity check
void checkBodyVelocities(hkpMotion* m) {
    if (anyComponentOver(m->linearVelocity, 1'000'000.0f) ||   // limit 0x1047FFF0
        anyComponentOver(m->angularVelocity, 1'000'000.0f) || isNaN(...)) {
        m->linearVelocity  = {1, 0, 0};     // <-- emergency stop
        m->angularVelocity = {1, 0, 0};     // 1 rad/s about X
    }
}
```

What starts it: Link's position ran away and the sensor was told to follow (45 km in one frame, 1.35 million m/s), so the
engine reset it to (1, 0, 0). The spin is never requested, so it stays.

What ends it: loading a save in Apparatus Storage. Freezing an actor's bodies (`FUN_0348D708`) keeps the body's real speed
and spin; release (`FUN_034A4FA0`) re-requests them, so the real (1, 0, 0) passes and next frame "spin 0" also differs from
the copy and gets through. A normal load puts Link to sleep and places him again, discarding kept values (`FUN_034C044C`,
`FUN_034A5150` sets them to 0). Note: `FUN_034A5150` is not a function in the Wii U 1.5 Ghidra pull; the address is not a function entry and is not inside any defined function. That the sleep discards them, and the stuck event prevents it, is *likely*.

### Call path

```
PlayerSlippingDown (ragdoll on, FUN_0335C990) -> BottomTag -> void-out requested, leave (FUN_02D164E8)
-> PlayerSlippingDown::leave (0x03349988): life 0 or void-out -> ragdoll left on
-> void-out / death event refused (FUN_031C80B4) -> eat -> normal states, ragdoll still on
```

---

## 5. Horse Moon Jump: Link on two horses at once

Source: MoonJumpGlitch.md, with PlayerSoul.md.

**Root cause.** The Mounted Archery mini game ends by putting Link on his registered horse, and only gets him off his
current horse if it thinks he is not on his registered horse. While he tames a wild horse, the registered horse is still
the last ridden, so the get-off is skipped and he is put on the registered horse while still on the wild one. Everything
after is a leftover of the wild horse that nothing cleans up: the model stays on the wild horse, and the stuck saddle
disables the ground check (mid-air jumps, frozen respawn and save point, the save stuck on the Final Trial).

### Key structs & offsets

```cpp
// Ride link (player +0x1F74): see section 0
// player +0x328  bind in use; 0 = model follows his position. While set, the ground check does not run
// player +0x68   the actor he is updated after (partner); +0x6C the one updated after him, +0x70 the request
// player +0x1D14 respawn point; +0x1D20 the copy that is saved
// player +0x1170 one forced point (position +0x1174, angle +0x1180)
// Ride data +0x100: low byte rider (0 none, 1 Link, 2 enemy, 3 NPC), 0x400 being tamed
// Ride data +0x0:   0x800 wild nature
// HorseMgr *0x1046D780: +0x10 registered horse, +0x1C horse ridden last
// Warp manager *0x104698F8: +0x37E old save place pending; +0x380 position, +0x38C map type, +0x3D8 map name, +0x424 angle
```

### Decompiled code (and event scripts)

**"Last ridden" is set late for a wild horse.**

```cpp
// HorseRiddenAI
void HorseRiddenAI::enter() {                     // 0x032D9714
    if (riderIsLink() && needsTaming()) startBucking();
    if (nature() != Wild)                        // ride data +0x0 bit 0x800
        horseMgr->last_ridden = this;            // at once
}
void HorseRiddenAI::calc() {                     // 0x032D9AB4
    if (tamingJustSucceeded())
        horseMgr->last_ridden = this;            // <-- only now for a wild horse
}

// 0x03310B90  every frame
void updateLastRiddenOwnedFlag() {
    setFlag("Horse_Is_LastRidden_Owned", horseMgr->registered /* +0x10 */ == horseMgr->last_ridden /* +0x1C */);
}
// Audit caveat: a static xref search did not confirm Horse_Is_LastRidden_Owned at 0x03310B90. The only reference
// found to its string (0x101F55B0) / handle (0x10465258) is the handle init inside FUN_02DE6BF4 (at 0x02DF1C08).
// While a wild horse (nature 2) is tamed the flag stays on. Nature 0: off as soon as Link lands, glitch fails.
```

**The skipped get-off** (`MiniGame_HorsebackArchery`, entry `Finish_..._StepStart`):

```text
stop Link, whistle, wait 20 frames, dialog, wait 80 frames, fade out
if Horse_Is_LastRidden_Owned is off:
    GameROMPlayer.Demo_PlayerHorseGetOff          # <-- skipped: the flag is on while taming
stop the registered horse, clear fire / ice / shock
move the registered horse to the start            (-247.73, 129.03, 3458.40)
move Link to the same place                       (-247.69, 131.13, 3458.45)
GameROMPlayer.Demo_RideHorse(registered horse)    # always
fade in, show the result
```

**Two horses.**

```cpp
// Demo_RideHorse: FUN_032D5DA0 -> FUN_033053BC -> FUN_03305188
void tieToHorse(RideLink* link, Horse* horse) {
    link->horse = horse;          // <-- BUG: overwrites the wild horse; never checks he is already on one
    // each horse's rider mark (ride data +0x100) and its own link to its rider stay "Link" on both
}

// 0x0330556C  getting off: deals only with the horse the ride link names now (the registered one)
```

Why he cannot mount the registered horse again: before clearing her rider mark and link, the get-off asks whether Link may
touch her (`FUN_0378DE50` → `FUN_0378F2D4`); no, he is still tied to the wild horse, so both steps are skipped. Her
`HorseRiddenAI` turns her A prompts `Ride`, `Ride2`, `JumpRide` off when it starts (`FUN_0331E314`) and on when it ends
(`FUN_0331E264`), which needs no rider (`FUN_032D9AB4`). A horse with a rider does not accept a new one (`FUN_0331DFAC`).

**The model stays on the wild horse.**

```cpp
// 0x02D470A8  mounting
void onMount() {
    rideLink()->bind_marks &= ~0x1;      // marked "not bound"
    // leaves player +0x328 and the old saddle in place
}

// 0x02D4775C  each frame while riding
void updateSaddleBind() {
    if (rideLink()->bind_marks & 0x1) return;          // already bound
    if (!mayReadHorseNow()) return;                    // FUN_0378F2D4 <-- here: Epona is not his partner, so quit
    bindToNewHorse();
}

// 0x02D474F0  getting off
void onGetOff() {
    if (rideLink()->bind_marks & 0x1)                  // <-- BUG: mark says "not bound"
        player->saddle_bind = nullptr;                 // so +0x328 is not cleared
}

// 0x0378B094  "update Link after this horse"; one partner per actor
// 0x0378B8E0  if partner (player +0x68) != 0: return;   <-- request for Epona dropped
```

One partner at a time: landing on the wild horse ties Link to it; `Demo_RideHorse` asks for a tie to Epona and is dropped;
the bind step then cannot read Epona; getting off releases the tie only if the partner is the horse he gets off
(`FUN_0330556C`), and it is the wild horse. The tie goes when the wild horse unloads; `+0x328` stays set.

`Body` and `AtkPlayerBody` follow `Spine_1` (with the model, on the wild horse); `TgtChemical` and `SensorForArea` follow no
bone (with Link's main body). Shield surfing moves him because the surf has its own body, `SurfingCharacter`.

**The moon jump.**

```cpp
// 0x02D19894  should Link switch from standing/walking to falling?
bool keepStanding() {
    return (rideLink()->flags & 0x1)          // riding
        || (player->flags_8ec & 0x1)          // <-- standing on something: the one that stays on
        || (player->flags_8dc & 0x00080000)   // ragdoll
        || (player->flags_8dc & (0x2 | 0x40 | 0x80 | 0x400 | 0x4000000))
        || (player->flags_8e0 & (0x10000 | 0x200000 | 0x800000))
        || (player->flags_1e7c & (0x8 | 0x10)) // frozen, shocked
        || (player->flags_894 & 0x10000) || (player->flags_844 & 0x100000);   // not identified
}

// 0x02D1068C  jump: from standing or walking; checks button, braking animation, two state bits, but NOT the ground

// 0x02AF5CD8  Link's update
void Link::update() {
    if (player->saddle_bind == nullptr)       // 0x02AF5F28 and branches
        groundCheck();                        // FUN_02D4A4D0: clears the standing bit, sets it if ground
    // <-- with the bind stuck this never runs
}
// PlayerMove (FUN_02CB3180) sets the standing bit itself when it starts (0x02CB3284)
// -> get the saddle stuck, then take one step: every jump press works in mid-air
```

**Respawn / save point and the Final Trial.**

```cpp
// 0x02D635FC  every frame, keeps player +0x1D14
void updateRespawnPoint() {
    if (blocked())                    return;             // stays where it was, nothing written
    if (ridingAwakeHorse())           moveUnderHorse();
    else if (ridingSleepingOrMissing()) { rewriteSaveWithOldPlace(); return; }
    else if (onGround())              moveToLink();
    // pending old place (medallion):
    if (blocked() && warpMgr->pending /* +0x37E */) {
        writeOldPlaceIntoSave();      // map included
        respawnPoint = medallionPlace();   // WarpDLC_DestPos
    }
    if (properlyGrounded()) warpMgr->pending = 0;   // <-- never comes in the glitch
}
// blocked: neither on ground nor riding, ragdoll, PSavePosNotUpdate, +0x844 bit 0x400000, +0x8E0 bit 0x100,
//          +0x854 bit 0x20000000, +0x8D4 bit 0x8, or one of two map checks
```

Medallion chosen (`FUN_02139DB8`, "/WarpIcon" branch): last saved place copied into `*0x104698F8`. On arrival
(`FUN_02DD4918`, `Demo005_1` at `WarpMarker`) the pending byte `+0x37E` is set. Only the Travel Medallion sets it; a new game
does not reset the manager; closing the game does. `WarpDLC_DestPos` is (0, 0, 0) in a save that never placed a medallion.

Other events with `Demo_RideHorse`: `MiniGame_HorseRace` finish (no get-off, no check; softlock if he lands after the event
started), `OldKorok_Help` (Hestu; cycle removed by `vanish_motorcycle`), `Find_Impa` guard talk (works from a bucking wild
horse), `HyruleCastle` `BeastGanonBattleReady` (`Demo_RideHorseForEvent` ties him only if not riding, `FUN_032D63D0`).

---

## 6. Locked State: Link leaves the saddle without getting off

Source: LockedState.md.

**Root cause.** Mounting ties Link to the mount (the ride link) and takes his physics body out of the world. Both are
undone in one place, when `PlayerRideHorse` ends, and that code skips both while an event is active, assuming he will go
back to riding afterwards. If Link is frozen in those same frames, the freeze ends the riding state instead, and nothing
sends him back. He is on foot for his actions, but still tied to the mount and without a physics body.

### Decompiled code

```cpp
// 0x02D29AFC  PlayerRideHorse leave
void PlayerRideHorse::leave() {
    if (!isRiding()) return;
    if (isEventActive() /* FUN_02DDF554: EventMgr +0x175B0 */ || playerIsDead()) {
        // two exceptions: the Lost Woods entry and the sand seal race
        tellMount();                                  // rider link +0x8 |= 2
        if (playerIsDead()) putBodyBack(controller);  // FUN_0344A064
        // <-- BUG: alive -> nothing else happens: still tied, body still out of the world
    } else {
        untie(rideLink());                            // FUN_0330556C: riding bit off, character state back to 1
        putBodyBack(controller);                      // FUN_0344A064: body back into the physics world
    }
}

// 0x02C9E50C  PlayerIce: unties Link only if he is dead
```

Sequence: mount attaches the ride link (`FUN_03305188`) and `PlayerRideHorse` removes the body from the world
(`FUN_02D225F4` → `FUN_0344A078` → `FUN_03485F68`); the sign's event becomes active; the freeze makes `PlayerNormal` switch
from riding to `PlayerIce` (`FUN_02D164E8`, at `0x02D176CC`); the leave skips getting off; after the thaw normal states
never put the body back. For a normal event the skip is right: when `PlayerNormal` starts again (`FUN_02D0A9A8`) it finds
the riding bit and returns to riding. `PlayerIce` has no such check. It needs a mount because on foot the wait for an event
is `PlayerEventStartWait`, during which `PlayerNormal` returns before looking at freezing.

**Why he behaves as he does.**

```cpp
// FUN_03449CB8  controller step allowed?
bool canStep() {
    return body->state_flags /* +0x50 */ & 0x8;   // in the physics world (FUN_03485C18)
    // <-- body out of the world: step returns early, walking/jumping/gliding cannot move him
}
// Shield surfing moves him: driven by its own rigid body, SurfingCharacter
// 0x02D1FD28  mount check in PlayerNormal: refuses while the riding bit is set
// FUN_03305818  ride link update: mount gone -> unties him, but does not put the body back
```

While tied, his position (actor `+0x1F8`) stays on the mount; the surf board goes wherever he surfs. The Master Cycle's
riding action `MotorcycleRiddenByPlayer` (calc `0x02084F30`) reads his stick and buttons itself (player `+0x1298`).
Invisible model (*likely, not confirmed*): `FUN_02C06E80` (updatePlayerAlpha) sets opacity from depth measured by
`FUN_02C06680` from Link's position, not his model; opacity is the product of `+0x334`, `+0x338`, `+0x33C` (`FUN_037B1394`).
Other ways in (not tried): shock (`PlayerElectric`, `FUN_02C89550`), heavy hit (`PlayerLargeDamage`, `FUN_02CA9AE0`),
`PlayerLaunch` (`FUN_02CAD904`, condition not decoded).

---
## 7. Horse Slide: the ledge guard's push-back plane outlives a ride

Source: HorseSlide.md, with botw-port.md Round 32.

**Root cause.** At a ledge with the guard active (holding ZL, among others), the game arms a push-back plane in Link's
character controller, through the ledge edge, facing back onto the ground. Each controller step with Link's capsule past the
plane sets his velocity along the normal to the distance past it. Only the end of a controller step that runs clears the
plane; while riding the step returns early, so a plane armed on the mount frame lasts the whole ride, and the first step
after getting off finds him tens of metres "past" the old ledge. It also survives a warp if the map pause starts while the
ride keeps the step off.

### Key structs & offsets

```cpp
struct PlaneBlock {                 // [cc +0x1C]
    /* +0x28 */ u8             armed;
    /* +0x2C */ sead::Vector3f point;    // ledge edge
    /* +0x38 */ sead::Vector3f normal;   // back onto the ground
};

// Ground check (ctrl +0x74): +0x170 edge point; +0x17C edge contact normal (plane normal = reversed);
//   +0x1B8 bit 0x2 edge contact (set in FUN_0334F790), bit 0x800 cliff rays hit (FUN_0334BA7C)
// ctrl +0xB0: bit 0x1 controller enabled; bit 0x400 guard applies this frame
// cc: +0x18 shape list (capsule radius); +0x20 -> +0x10 floor code bits 10-14 (12 = NoPreventFall);
//     +0xE4 / +0xE8 step flags; +0xFC step count (0 = no step); +0x1E0 active shape
```

### Pointer chain

```
0x10463F38 -> player info -> player (info +0x30, vtable 0x101E5FFC) -> ctrl (player +0x1328)
           -> cc (ctrl +0x8) -> plane block (cc +0x1C)
```

### Decompiled code

**Arm.**

```cpp
// 0x02D61180  player update, each frame
void playerUpdate() {
    ctrl->flags = ledgeGuardApplies()                  // FUN_02D60824
        ? ctrl->flags | Ctrl_LedgeGuard
        : ctrl->flags & ~Ctrl_LedgeGuard;              // bit 0x400
    updateLedgePlane();                                // FUN_0335A008
    // ...
}

// 0x0335A008  arms through FUN_0344F078
void updateLedgePlane() {
    if ((ctrl->flags & (Ctrl_Enabled | Ctrl_LedgeGuard)) != (Ctrl_Enabled | Ctrl_LedgeGuard)) return;
    if (floorCode() == 12) return;                                     // NoPreventFall
    if (!(groundCheck->flags_1b8 & (0x2 | 0x800))) return;             // not at an edge
    PlaneBlock* p = planeBlock();                                      // [cc +0x1C]
    p->point  = groundCheck->edge_point;                               // +0x170
    p->normal = -groundCheck->edge_contact_normal;                     // -[ +0x17C ]
    p->armed  = 1;
}
```

Guard on (`FUN_02D60824`), each frame: with ZL, ZL held and none of player `+0x8E0` bit `0x80000`, RuneMgr `+0x4C` bit
`0x20`, player `+0x840` bit `0x2000`, player `+0x83C` bit `0x2`; without ZL, any of player `+0x8E0` bit `0x80000` or RuneMgr
`+0x4C` bit `0x20`; player `+0x840` bit `0x100` with `+0x901 == 0`; player `+0x19B0` 3 or 4; a bow animation
(`FUN_02D8A680`); rune 4's check (`FUN_02D33B84`) with `FUN_02D35A20`; held item (`+0x91C`) = `Item_Magnetglove`.

**Use.**

```cpp
// 0x0344CECC  controller step
void controllerStep() {
    cc->flags_e4 &= ~0x8;
    if (shouldSkipStep()) { cc->flags_e4 |= 0x8; return; }   // <-- riding: skipped, plane kept
    cc->step_count /* +0xFC */ = 1;
    PlaneBlock* p = planeBlock();
    if (p->armed) {
        float past = radius() - signedDistance(p, link);    // radius = active capsule radius
        if (past > 0)
            link.velocity = p->normal * past;               // per second: metres past + radius
    }
    // end: FUN_0345282C -> FUN_0345234C adds the plane as a contact only if cc [+0x8] +0xE4 bit 0x800
    //      and Link is close to it
}
```

`FUN_0344CECC` skips, setting bit `0x8`, if: physics world paused; Link's body out of the world (`+0x50` bit `0x8` clear);
cc `+0xE8` bit `0x4`; cc `+0xE4` bit `0x2`; cc `+0xE4` bit `0x1` without bit `0x20` or `+0xE8` bit `0x80`; body `+0x50` bit
`0x20000`.

**Clear.**

```cpp
// 0x0344DF94  (via FUN_037A6EC4, top of the next frame)
void finishControllerStep() {
    if (cc->flags_e4 & 0x8)        return;     // step was skipped
    if (!canStep())                return;     // FUN_03449CB8
    if (cc->flags_e8 & 0x4)        return;     // bit 2 (0x0344E038)
    if (cc->flags_e4 & 0x2)        return;     // bit 1
    if (cc->step_count == 0)       return;     // +0xFC
    if ((cc->flags_e4 & 0x1) && !(cc->flags_e4 & 0x20) && !(cc->flags_e8 & 0x80)) return;   // bit 0
    // integrate Link's body ...
    cc->step_count = 0;
    planeBlock()->armed = 0;                   // <-- the ONLY place the plane is cleared
}
```

cc `+0xE4` values seen: `3C00`/`3C20` on foot (step runs); `3C29` riding (mount, ride, dismount; skipped);
`3C18`/`3C38`/`3C08`/`3C10` paused; `3C00` during a load (physics update paused). Meanings of individual bits are inferred.

**Why the ride keeps it.** On the frame Link leaves the ground for the horse the guard still applies, so the plane is armed;
then cc `+0xE4` = `3C29` and the step returns before clearing. Back on foot, the first step finds him far past, sets the
velocity and clears it: one kick along the normal, toward the plane through the mount point, capped near 104.4 m/s (source
of the cap not found).

**Why one more step runs when the game pauses.** Frame N, Link's calc: `FUN_0344CECC` uses the plane and sets `+0xFC` = 1.
Top of frame N+1: `FUN_037A6EC4` calls `FUN_0344DF94` before its paused-actor check, so a pending step still finishes and
clears the plane. At the dismount's end frame N's `FUN_0344CECC` was itself skipped (`3C29`): nothing pending, so the plane
survives pause, warp and load. Player and controller objects are unchanged across warps.

**Why a jump loses the protection but a mount keeps it.** A normal jump's next normal step uses and clears the plane; a
mount takes Link's body out of the world, so the step skips (`3C29`).

---

## 8. Shield-surf skew (snap) glitch

Source: SkewGlitch.md, with botw-port.md Rounds 21 to 27.

**Root cause.** The shield surf runs on its own Havok rigid body, SurfingCharacter. A put-away freezes it without clearing
its angular velocity, so an early put-away on a slope freezes in the board's pitch rate, which lasts indefinitely because
damping acts only while the body steps. Each later surf start, end or put-away steps the board, integrating the stored spin
into a rotation |ω|·dt; the surf pose takes it and Link's matrix copies it the same frame: the snap. Second, smaller
carrier: the surf object's stored pose (`+0x18`).

### Key structs & offsets

```cpp
struct SurfObject {                        // ctrl +0x6C, 0x148 bytes, vtable 0x102B516C, built by FUN_0335DCA4
    /* +0x008 */ ksys::phys::RigidBody* surfing_character;
    /* +0x018 */ sead::Matrix34f stored_pose;   // stored by rows; up axis (column 2) = stored tilt; identity at construction
    /* +0x058 */ s32 state;                     // -2 / 1 around a start or end
    /* +0x05C */ u32 flags;                     // 0x1 surf start/end/put-away event; 0x2 shield out; 0x100 frozen after put-away
    /* +0x070 */ sead::Matrix34f body_transform; // the rigid body's own transform (upright)
    /* +0x0BC */ sead::Vector3f ground_normal;  // under the shield, written by FUN_0335E468
    /* +0x0C8 */ sead::Vector3f board_up;       // follows +0xBC
};

// SurfingCharacter Havok body (hkpMotion based at +0x2FC)
//   +0x3B0 hkHalf x2  linear / angular damping 0 / 0.05
//   +0x3B6 hkUFloat8  max linear velocity 0x5A = 17.36 m/s
//   +0x3B7 hkUFloat8  max angular velocity 0x7F = 202.81 rad/s
//   +0x3CC vec3       linear velocity
//   +0x3DC vec3       angular velocity: the stored spin
//   +0x5DC            saved motion, angular cap byte +0x697
// Mass 1 kg; inertia 500 about local X and Z, 10 about Y
```

### Pointer chain

```
0x10463F38 -> player info -> player (info +0x30) -> physics controller (player +0x1328, FUN_03359438)
  -> surf object (controller +0x6C) -> SurfingCharacter ksys RigidBody (surf object +0x8)
  -> Havok body (RigidBody +0x4; hkpRigidBody at +0x21C; motion at +0x2FC)
```

### Decompiled code

```cpp
// 0x0335E468  surf update: drives the board toward ground normal +0xBC
//   on a slope, +0x3DC gets a real pitch or roll rate about a level axis

// Shield put-away
void onShieldPutAway() {
    surf->flags |= 0x100;
    freeze(surf->surfing_character);     // Havok swaps the motion in, stops integrating
    // <-- BUG: nothing zeroes +0x3DC or +0x3CC
    // completed put-away: settled, level board, leftover ~0.1 rad/s; writes +0x18 upright
    // early put-away:     full pitch rate kept, typically 8-11 rad/s; +0x18 keeps the slope's tilt
    // +0xBC / +0xC8 reset to (0, 1, 0) regardless
}

// Next surf start, end or put-away (surf +0x5C bit 0x1)   -- function not traced (open point)
void onSurfEvent() {
    board.transform = surf->stored_pose;          // reset from +0x18
    stepBoard(/* once or twice */);               // each step rotates it by theta = |w| * dt about w-hat
    surf->stored_pose = board.rotation;           // written back to +0x18
    // Link's matrix takes the board's rotation that frame, then his orientation code rights him
    // <-- spin not consumed: repeats on every event until +0x3DC is overwritten
}
```

Persistence: angular damping 0.05/s applies only in an integration step (~0.17% per step); a frozen body never steps.
Degrees per step: |ω| × 1.9099; ordinary early put-away 15–21°. Bullet-time surf on a slope: 300+ °/frame (157+ rad/s),
past 90° in one step, launching Link: the "skew bounce". Upper bound: the `+0x3B7` cap. Havok swaps the saved motion in on
every frozen ↔ active switch, and its `+0x697` restores `+0x3B7`.

Open: the function resetting the board from `+0x18` and stepping it on a bit `0x1` event, and what decides one or two
steps; the code copying the board's rotation into Link's matrix, and the code righting him.

---

## 9. Link's whole-body flip

Source: botw-port.md, Round 33 (no standalone file).

**Root cause.** A forward shield jump along the stored velocity with a 90 deg/frame stored skew, unequipping mid air, rolls
Link's whole body. The game eases him back upright, except from exactly 180°, where he stays upside down. This rotation is
not the SurfingCharacter board's: it lives in Link's main Havok body, whose rotation the actor copies into his matrix
(player `+0x1F8`).

### Key structs & offsets

```cpp
// Link's main body:
// player +0x3A0 -> +0x50 (ksys RigidBody) -> +0x4 (or +0x230 with flags +0xE8 bit 16) -> +0x70 (or +0x21C)
//   -> hkpRigidBody (vtable 0x10409FA8)
// motion state: rotation columns +0xF0 / +0x100 / +0x110; swept centres of mass +0x130 / +0x140;
//   swept rotations +0x150 / +0x160; delta angle +0x180; angular velocity +0x1C0 (read by FUN_034AAAFC)
// player +0x268 / +0x26C / +0x270: Link's own angular velocity (rad/frame, world axis)
// cc (physics controller +0x8, vtable 0x102C7E3C): +0x290 / +0x291 grounded bytes (1 ground, 0 air)
```

### Decompiled code

```cpp
// 0x0379DD70  Actor::updateMtxFromPhysics (see section 1)
// copies the main body into +0x1F8, and its velocities x 1/30 into +0x25C / +0x268.
// So +0x268 is a result, not the source: the flip lives in the main body.

// Recorded (upside_ring run 1): up turned about his X by +89.7 deg in one step (the 90 deg/frame skew);
// then the righting turns him the other way: -9, -13.5, ... steady ~17 deg/frame, past 180,
// through a full turn to exactly upright.
// Righting rate ~ 0.145 x (180 - flip) deg/frame, capped near 17 (0.3 rad):
//   grows away from 180 and is 0 at exactly 180  <-- why a perfect 180 stays upside down
// Link copies the board's rotation only on the board's own steps; in between, his matrix turns by this spin.
```

```cpp
// CANDIDATE for Link's righting (static match in U-King.rpx, NOT confirmed as his per-frame righting routine).
// Callers: FUN_02939144 (0x02939E00, 0x02939EAC) with dir = cc+0x34 (default (0,0,1) from 0x10549DF4, set by
// FUN_0344A29C), then FUN_0344CECC; also 0x02938400.
void RigidBody::orientToDir(const Vec3& dir) {                 // FUN_0344B2BC
    Mtx34 cur;
    getTransform(mBody /*+0x4*/, &cur);                        // 0x0344B304 -> FUN_03488A30
    Vec3 side = cross(WORLD_UP /*0x10549DE8: (0,1,0)*/, dir);  // 0x0344B330 -> FUN_03C6FC8C
    side.y = 0.0f;                                             // 0x0344B360
    if (side.x * side.x + side.z * side.z > 0.0f)              // 0x0344B364 (skips only if dir is vertical)
        side = normalize(side);
    Vec3 up2 = cross(dir, side);                               // 0x0344B3A0 (overwrites bodyUp read at 0x0344B308..32C)
    if (lengthSq(up2) > 0.0f)                                  // 0x0344B3C0 (skips only if dir is vertical)
        up2 = normalize(up2);
    Mtx34 target = basis(side, up2, dir);                      // 0x0344B3F8..0x0344B454

    Vec3 lin, ang;
    auto* body = (mFlags /*+0xE8*/ & (1 << 16)) ? mBody2 /*+0x230*/ : mBody /*+0x4*/; // 0x0344B448
    computeVelocitiesTo(body, target, &lin, &ang);             // 0x0344B46C/490 -> FUN_0348B00C
    setAngularVelocity(ang);                                   // 0x0344B478/49C -> FUN_0344AFC8 -> FUN_03489868
}
// FUN_0348B00C converts the relative rotation matrix to a quaternion using the largest-component method;
// its zero-axis guard (0x0348B210) skips only at 0 deg (no rotation), not at 180 deg.
```

`FUN_0344B2BC` is the main static candidate for upright orientation in `U-King.rpx`, but it is not yet confirmed as
Link's per-frame righting routine: it has no upside-down early return, its zero guards only check whether `dir` is
vertical, and `FUN_0348B00C` still yields a valid axis at 180°. Because the recorded righting rate drops to 0 at
exactly 180°, either a separate routine applies Link's righting spin (e.g. from `cross(bodyUp, worldUp)`) or an
upstream caller alters `dir` / scales the result before calling `FUN_0344B2BC` (a live write-breakpoint on Havok
angular velocity `+0x1C0` while flipped will pinpoint the exact caller). The grounded bytes `+0x290` / `+0x291`
stayed 1 while Link stood flipped upside down; their writer was not found.

---

## 10. The broken ragdoll after shield surf, unequip, warp

Source: RagdollGlitch.md; botw-port.md Round 29.

**Root cause.** The shield-surf action stores an impulse and a world-space application point on Link's physics controller,
for the ragdoll start of a surf crash. Only the ragdoll start (`FUN_0335C990`) consumes and clears them. Unequipping the
shield ends the surf without a ragdoll start, so the impulse stays; a warp then leaves the stored point far from Link. On
the next ragdoll start the impulse is applied at that stale point to the rolling body and all 15 bones. The lever arm
`p − c` is huge, so `(p − c) × P` is huge: every bone spins about one shared axis. Havok clamps to 202.81 rad/s, but one
step still separates the bones by metres; the constraints fail and the ragdoll ends that frame.

### Key structs & offsets

```cpp
// ctrl (player +0x1328)
//   +0x0C ragdoll controller (bone array at +0x18)     +0x10 rolling body     +0x14 first ragdoll bone
//   +0xB0 state flags
//   +0xB4 pending impulse P (vec3)                     +0xC0 application point p (vec3)
// Ragdoll object: player +0x330 -> +0x4; body list +0x118: 15 hkpRigidBody pointers at +0x30..+0x68
// ksys RigidBody +0x54 request flags: 0x40 linear, 0x80 angular velocity
//
// Bone inverse inertia (drives spin rate): root 0.2276, spine 0.1273, head 1.0831, wrists 3.1035
```

| Bone | Inverse inertia | Inverse mass | Mass (kg) |
|---|---|---|---|
| Skl_Root | 0.2276 | 0.0357 | 28 |
| Spine_1 | 0.1273 | 0.0333 | 30 |
| Leg_1_L/R | 0.3175 | 0.0667 | 15 |
| Leg_2_L/R | 0.4762 | 0.0833 | 12 |
| Head | 1.0831 | 0.0833 | 12 |
| Arm_1_L/R | 0.8333 | 0.1 | 10 |
| Ankle_L/R | 0.7754 | 0.1 | 10 |
| Arm_2_L/R | 0.9019 | 0.125 | 8 |
| Wrist_L/R | 3.1035 | 0.2 | 5 |

### Decompiled code

**Store.**

```cpp
// 0x0335D254  store pending ragdoll impulse
void storeRagdollImpulse(PlayerPhysicsController* ctrl, const sead::Vector3f& impulse,
                         const sead::Vector3f& point) {
    ctrl->pending_impulse = impulse;    // +0xB4
    ctrl->impulse_point   = point;      // +0xC0
}
// Callers: both in FUN_02CCCFA8 (shield-surf player action method), at 0x02CCDE40 and 0x02CCE0CC,
// reached through the player's vtable slot +0x83C. The point is built from the surf body's transform
// (FUN_03488A30) plus offsets. The constructor zeroes the slot (0x03358C40).
// Open: which conditions pick each store site, and the exact point offsets.
```

**Consume and clear.**

```cpp
// 0x0335C990  ragdoll start: the ONLY reader of ctrl +0xB4
// reached via FUN_0335D224, FUN_0335D288, FUN_0335D2E0, FUN_0335D338, FUN_0335D3DC
void startRagdoll(const sead::Vector3f& launchVelocity /*, ... */) {
    setLinearVelocity(ctrl->rolling_body, launchVelocity);   // ctrl +0x10
    clearAngularVelocity(ctrl->rolling_body);

    const sead::Vector3f& P = ctrl->pending_impulse;
    const sead::Vector3f& p = ctrl->impulse_point;
    bool noImpulse = (P.x == 0.0f && P.y == 0.0f && P.z == 0.0f);
    if (!noImpulse)
        applyImpulseAt(ctrl->rolling_body, P, p);            // <-- stale P at the old point p

    for (ksys::phys::RigidBody* bone : ctrl->ragdoll->bones /* (ctrl +0x0C) +0x18 */) {
        setLinearVelocity(bone, launchVelocity);
        clearAngularVelocity(bone);
        if (!noImpulse)
            applyImpulseAt(bone, P, p);                      // <-- same stale impulse, all 15 bones
    }
    ctrl->pending_impulse = sead::Vector3f::zero;            // ctrl +0xB4 .. +0xC8 = 0
    ctrl->impulse_point   = sead::Vector3f::zero;
}
// No other code clears the slot. A surf ended by unequipping the shield never reaches a ragdoll start,
// so the impulse stays until the next ragdoll start, however much later.
```

**Impulse application.**

```cpp
// 0x0348C8FC  RigidBody::applyImpulseAt
void applyImpulseAt(ksys::phys::RigidBody* body, const sead::Vector3f& P, const sead::Vector3f& p) {
    if (isWorldLocked()) return;                                   // FUN_037FFEC8
    if (body->state_flags & (0x400 | 0x40 | 0x01)) return;
        // 0x01 = IsSensor (Switch name); 0x40, 0x400 skip the impulse (see layout section 0)
    // Wii U 1.5 has no invalid-vector (NaN/inf) check on impulse/point here; the Switch decomp adds one
    motionApplyPointImpulse(body, P, p);                           // FUN_034A00E0
}

// 0x034A00E0  motion applyPointImpulse
//   1. flushes pending 0x40 / 0x80 velocities into the cached motion
//   2. calls motion vtable +0xCC (Havok applyPointImpulse on the cached motion)
//   3. raises request flags 0x40 and 0x80
//   early exits: motion must be dynamic with a cached motion; returns if the impulse is within a small
//   epsilon of zero on every component (matches Switch RigidBodyMotionEntity::applyPointImpulse)
// writes the cached velocities directly, bypassing the setAngularVelocity setter (vtable +0x74)
```

**Why the spins take this form.**

```
Δvᵢ = P · mᵢ⁻¹
Δωᵢ = Iᵢ⁻¹ ((p − cᵢ) × P)
```

Same P on every bone, so Δv differs only by inverse mass. With `|p − Link|` large, `p − cᵢ ≈ D` for every bone (bones
< 2 m apart), so all spin about D × P. Vs root: spine 0.56×, head 4.76×, wrists 13.6×. Cached centres of mass are correct
and next to Link; the point is wrong. The 202.81 rad/s clamp still leaves a full step of maximum spin.

Normal vs broken: normal bones get request flags `0x41` (same launch velocity, no angular velocity), ~55 frames, `0x02`
marks the last frame; broken bones get `0xC1` (`0x80` = angular velocity queued too), and `0x02` is set on the same frame.

Open: conditions picking each store site; exact point offsets; that a normal surf crash consumes the impulse via the same
ragdoll start (*assumed*); size of the no-warp kick.

### Call path

```
shield-surf action FUN_02CCCFA8 -> FUN_0335D254 (store P, p)
unequip shield -> surf ends, no ragdoll start -> slot kept
warp -> |p - Link| large
ragdoll (e.g. bomb) -> FUN_0335C990 -> FUN_0348C8FC -> FUN_034A00E0 on rolling body + 15 bones -> clear slot
```

---


## 11. The Rotation Bug (Boomerang Curse, Lizalfos Curse, Hinox Curse)

Sources: RotationBug.md and boomerang-nan-research.md (byte-identical; one document, two names).

**Root cause.** Water contacts are disabled but stay in the solver. Havok disables a contact by setting the point's target
speed to −HIGH, and the solver keeps that target as the point's solver data, so the boomerang's 8 disabled water points
hold −HIGH (−1.845e19). While the boomerang is alone with the fixed water nothing breaks; when a second loose object is
solved with them, the solver mixes the points' values, HIGH-sized products overflow, and `FFC00000` (NaN) lands in the
kept values of every pair in the touching group. Bodies with broken velocities then hit Havok's emergency stop.

### Decompiled code

**The end state: the emergency stop.**

```cpp
// 0x040CCB88  Havok, every physics step (1,848 bytes: also does additional clamping beyond the reset shown here)
void checkBodyVelocities(/* body */) {
    if (anyComponentOver(body.linearVelocity, 1000000.0f) || anyComponentOver(body.angularVelocity, 1000000.0f)
        || isNotANumber(body.linearVelocity) || isNotANumber(body.angularVelocity)) {   // limit 0x1047FFF0
        body.linearVelocity  = {1, 0, 0};   // +X is east: drifts due east at 1 m/s
        body.angularVelocity = {1, 0, 0};   // turns about the east-west axis at 1 rad/s (full turn every 6.3 s)
    }
}
// Likely: a body nothing else gives speed to keeps (1, 0, 0) (a door waiting for its event);
// a freely moving body gets gravity, contacts and water drag next step, so only the shake shows.
```

**Disabled water contacts.**

```cpp
// contactPointCallbackImpl (Switch decomp physEntityContactListener.cpp; Wii U addresses not found yet)
void contactPointCallbackImpl(/* contact */) {
    if (layerIsIgnored(contact)) {
        contact.flags |= CONTACT_IS_DISABLED;   // includes water for most bodies
        // Havok disables it by setting the point's target speed to -HIGH;
        // the solver keeps that target as the point's solver data  -> -1.845e19 on all 8 water points
    }
    // the game still counts the contact (onCollisionAdded); buoyancy pushes the body up
}
```

**Overflow.**

```
HIGH            = 1.8446726e19   (HK_QUADREAL_HIGH, 5F7FFFF0)
HIGH^2          = 3.40282e38     (just under the float maximum: safe once)
HIGH^2 + HIGH^2 = overflow       -> +inf
inf - inf, 0 * inf               -> FFC00000 (NaN)
```

Recorded onset (run 11): frames 67–95 the water pair holds −1.845e19 on all 8 points; frame 96, first step solved with the
chest lid: `nan` on water points 0, 2, 4, 6, on all solver data and on the lid pair, then alternating every frame. NaN on
every second water point fits points solved two at a time (*likely*).

**How it spreads (*likely*).** Each step the solver starts each pair from the values it kept last step. A pair with NaN kept
values gives both bodies a NaN speed during the step; every other pair of that body then takes NaN into its kept values.
At step end `FUN_040CCB88` resets the body to (1, 0, 0). Havok solves touching loose objects together (an island), so the
value reaches every pair of the group in one step. The curse is stored in the pair's data (friction data, each point's
impulse and solver value), not in either object; a pair lasts while the two bounding boxes overlap; warping away unloads the
bodies and clears it.

Ruled out: the game's copies of speed and spin; contact modifiers such as mass changers or viscous surfaces (none present);
magnesis mass scaling.

Lizalfos and Hinox curses (Switch only, untested on Wii U): a sleeping Lizalfos is held by its own code; a hit from a broken
Hinox would give Link's ragdoll bones the absurd push.

> Constant note (settled against U-King.rpx): §11 of GlitchSummary says the constant table at `0x103FE330` holds
> `HK_QUADREAL_HIGH`, which is wrong. `0x103FE330` = `3F800000 00000000 00000000 00000000` (`HK_QUADREAL_1000` = 1,0,0,0);
> `HK_QUADREAL_HIGH` (`5F7FFFF0` x4) is at `0x103FE380`, as RotationBug.md says. See section 12 for the table copy.

---

## 12. The boomerang NaN leaving box water

Sources: boomerang-nan-explanation.md (Wii U v1.5.0); decompilation findings section 11.

**Root cause.** A bug in Havok's speed cap, which after each physics step pulls a too-fast body back to a maximum speed
using `1 / sqrt(speed²)`. If a velocity is already enormous, `speed²` overflows to infinity, `1/sqrt(inf)` = 0, and the
next instruction computes `1 − (inf × 0)`, which is NaN, written straight into the body's velocity. The sanity check after
the cap tests `speed²` before the NaN exists, when it is still +inf, and +inf == +inf, so the reset is skipped.

### Decompiled code

```cpp
// FUN_040CBC80  per-body update loop (sibling FUN_040CA374 when flag byte +0x3C is set),
// called by FUN_040DF494 (StIntegrateMotions) after the solver.
// Linear velocity at motion +0xD0, angular at +0xE0.
void updateBody(/* ... */) {
    // write the solved velocity into the body (motion +0xD0 / +0xE0)
    // FUN_040CCB88 checks stack copies here (writes only through its pointers), so a reset does not reach the body;
    // the clamp's own reset loads (1, 0, 0) from r22 +0x1D0 = 0x105BB2C0 (FUN_040CA374 runs it in place, see below)

    float speedSq = dot(v, v);
    if (speedSq > maxSq || speedSq != speedSq) {          // 040cc0fc / 040cc120
        float r = rsqrtEstimate(speedSq);                // 040cc128 ps_rsqrte: rsqrte(+inf) = +0
        float s = 1.0f - speedSq * (r * r);              // 040cc13c ps_nmsub: 1 - inf*0 = NaN   <-- NaN created
        // 040cc140 .. 040cc158: scale = max * refined r  -> NaN
        v = v * scale;                                   // 040cc15c / 168
        store(motion_lin_vel /* +0xD0, +0xD8 */, v);      // 040cc16c / 170: stored velocity = NaN
    }
    if (speedSq != speedSq)                              // 040cc164 fcmpu; 040cc174 beq
        resetToEast();                                   // (1, 0, 0) reset
    // <-- BUG: speedSq is +inf here, and +inf == +inf, so the reset is skipped
}
// Angular velocity: same flaw at 0x040CC1B4. FUN_040CA374 has the same clamp and flaw.
// FUN_040CA374 and FUN_040CA114 call FUN_040CCB88 in place on the stored velocities (+0xD0 / +0xE0).
// FUN_040CA114 (in-place FUN_040CCB88 on stored velocities) would reset such a NaN to (1, 0, 0)
// on a later pass, if that path runs for the body.
```

Trigger: any velocity component reaching ~1.84×10¹⁹ (Havok's HIGH) or already infinite; one HIGH-sized component is enough.
How the box-water exit carries HIGH into the solver is not yet traced. Suggested root cause in the doc: a water contact
point disabled on exit keeps stale ±HIGH solver data, and `enableContact` clears only the flag.

### Call chain

```
FUN_040DF494 (StIntegrateMotions, after the solver)
  -> FUN_040CBC80  (or FUN_040CA374 if flag byte +0x3C)
       -> write solved velocity -> stored-velocity clamp (limits decoded by FUN_03FA003C) -> NaN at 0x040CC13C
```

Confidence: confirmed: NaN arithmetic, skipped reset, addresses, constants, dispatch, table copy. Likely: this is the
boomerang's NaN. Unknown: boomerang motion type, buoyancy function body, solver instruction turning −HIGH into velocity,
water-exit → solver path.

**Constant table.** The copy routine at `0x03F8E588` copies the constants from .rodata (`0x103FE160`) into .bss (`0x105BB0F0`…).
`0x103FE330` (`HK_QUADREAL_1000` = 1,0,0,0) lands at `0x105BB2C0`, the "(1,0,0)" reset vector; HIGH lands at `0x105BB310`.
`FUN_03F8E3D0`, credited in the Rotation Bug notes, is a hash-map remove.

---

## 13. `IsPlayed_DemoXXX_X` flags: a reference system

Source: IsPlayedDemoFlags.md. Not a glitch: catalogues access and checks of the `IsPlayed_DemoXXX_X` GameData flags,
cross-referenced with the Switch decompilation and `decode/demo_names.json`. Included because several glitches above turn
on events (`Demo043_0`, `Demo017_0`, `Demo005_0`, `Demo048_0`) and their played state.

### Access mechanisms

```cpp
// 1. Direct string lookup (GameDataMgr)
// FUN_0320fa14(buffer, outBool, &flagName, debugFlag): hashes flagName (FUN_0320f45c), reads boolean
//                                                     (FUN_0320f994 -> FUN_03234a64)
// FUN_0320fa78(...): same lookup via FUN_0320f9a4 -> FUN_03234a64
bool getFlagByName(const char* flagName, int bufferSelect) {      // FUN_02e1cc84
    // bufferSelect == 0 -> **(GameDataMgr__sInstance + 0x710)  (save/reset buffer)
    // else              -> **(GameDataMgr__sInstance + 0x700)  (active buffer)
}
// FUN_032002d4(..., GameDataMgr__sInstance, value, &flagName): sets a boolean flag by name

// 2. Pre-resolved gdtCommonFlags handles
// FUN_02de6bf4 (185,812 bytes) initializes the ENTIRE gdtCommonFlags handle table, not just the 66 IsPlayed handles.
// The 66 IsPlayed_Demo FlagHandles run 0x10466430 - 0x10466534; 0x1046642c is IsOtherFairyRevivalForGreatFairy4
// getters/setters 0x02e194e4 - 0x02e19604 wrap FUN_02e141cc (getBool) and FUN_02e142dc (setBool)

// 3. Dynamic format strings
// "IsPlayed_Demo%03d_0" (0x1022bf84) in FUN_02f3e100  (Captured Memories Demo126_0 - Demo137_0)
// "%s%3d_%1d" with "IsPlayed_Demo" (0x10224320) in FUN_02f0d758  (Adventure Log / Memory Replay UI)
```

### Checks by subsystem

| Subsystem | Flag | Function | Check |
|---|---|---|---|
| World & Time | `IsPlayed_Demo103_0` | `world::TimeMgr::loadFlags` | time held at `DefaultTime` until it (or `Demo997_0`) is true |
| Scope | `IsPlayed_Demo010_1` | `FUN_02a2e118` | `== 0` before `Demo010_0`; `FUN_02d164e8` checks `== 0` with `FUN_02e193f4(0) == 0` |
| Slate | `IsPlayed_Demo042_1` | `FUN_03054e4c` | requires `== 0`, `FUN_02e19414(0) != 0`, `FUN_02e193f4(0) == 0` |
| SaveMgr | `IsPlayed_Demo109_1` | `FUN_02e3bf20` | save eligibility requires `!= 0` and `FUN_02e1c034() == 0`; `FUN_02e3c600` sets it to 1; `FUN_02e3f5a0`, `FUN_02e41950` set it if save blocked / state transition |
| Master Sword | `IsPlayed_Demo112_0` | `FUN_02d6bc2c` case `0x1800022` | if set, `Weapon_Sword_070` absent and `FUN_02e142cc(0) == 0`: sets `*(param_9 + 0x16dc) = 0x1d` |
| Divine Beasts | `IsPlayed_Demo116_0` | `FUN_0286b598` | Vah Rudania move |
| PauseMenuDataMgr | `Demo122_0`, `119_0`, `125_0`, `126_0` | `FUN_02eb4518` | set on `Clear_RemainsWater` / `Wind` / `Electric` / `Fire` without the matching `Obj_HeroSoul_*`; Wii U sets `Demo126_0` instead of `Demo116_0`, fixed on Switch |
| Bosses | `IsPlayed_DemoFlagName` | `ai::SiteBossRoot::loadParams` | `FUN_027273b8`: 0/4/8 → `141_1`; 1/5/9 → `141_2`; 2/6/10 → `141_3`; 3/7/11 → `142_0` |
| Ganon | `Demo145_0`, `147_0`, `146_0` | `FUN_030f58e0`, `FUN_030f7450`, `FUN_030fa1e8`, `FUN_02ecad00` | `147_0` true → checks name against `"Grudge"` |
| DLC / scene start | `IsPlayed_Demo147_0` | `FUN_02a43e9c`, `FUN_02a4c734`, `FUN_02c30268` | requires `== 0` for `Demo200_0`, `Demo201_0`, `Demo600_0`, `Demo600_1`, `Demo025_0` |
| Dark Beast Ganon | `IsPlayed_Demo146_0` | `FUN_03312e1c` | if true, attaches `HorseReinsName` and `HorseSaddleName` |
| Dragons | `Demo480_1`, `Demo480_3` | `FUN_0200c690`, `FUN_02575af0` | gates Naydra's Scale (`param_9 + 0x2e` bit `0x20`) |
| Divine Beast explanations | `Demo705_0`, `706_0`, `708_0`, `717_0` | `FUN_02da6048` | by `piVar2[0x1a]` 0–3 |
| Vah Naboris | `Demo709_0`, `Demo721_0` | `FUN_023759f8`, `FUN_023748a4` | if `0`, trigger `Demo709_0` / `Demo721_0` |
| Amiibo | `Demo146_0`, `Demo142_0`, `Demo141_0..3`, `NakedIsland_ProhibitAmiibo` | `FUN_029e5ebc`, `FUN_029e7308`, `FUN_0331b230` | see source doc |

**`IsPlayed_Demo164_0` and the FirstTower quest.** Not a string literal in `U-King.rpx`; set by EventFlow (`Demo004_0.json`
`Event324`), evaluated by `QuestMgr`. `Steps[0]` (`Ready`) → `NextFlag: FirstTower_Activated`; `Steps[1]` (`Finish`) →
`NextFlag: FirstTower_Finish`, `DependencyFlag: IsPlayed_Demo164_0`.

```cpp
// FUN_034e5e88 -> FUN_034ea474
if (FirstTower_Activated && !FirstTower_Finish) {      // if FirstTower_Activated is not set, Steps[1] is skipped
    if (IsPlayed_Demo164_0)                           // FUN_034ea29c
        FirstTower_Finish = 1;                        // FUN_034e8d5c
}
```

**Dynamic paths.** Captured Memories: index table `0x1022bf54`–`0x1022bf80` (126–137), `FUN_02f3e08c(index)` (clamped
0..11), checker `FUN_02f3e100`. Adventure Log: prefix stored by `FUN_02f143d0`, formatter `FUN_02f0d758` (stride `0x46`),
checker `FUN_02f0d8f4`.

### The 66 `gdtCommonFlags` (`0x102012a8`–`0x102017bc`)

The full table is in GlitchSummary §13 and IsPlayedDemoFlags.md §4. Handles run `0x10466430`–`0x10466534`, 4 bytes each (`0x1046642c` is `IsOtherFairyRevivalForGreatFairy4`);
wrappers exist for indices 1, 3, 5 (get/set), 6–11, 26–29, 37 and 61–64.

---

## 14. Shared mechanisms and cross-connections

**Events that count as running but never take Link.**

```cpp
// Apparatus Storage: Demo043_0 stuck loading = running event (EventMgr +0x175B0) -> FUN_031C80B4 refuses others
// Ragdoll Lock:      refused void-out/death event = PlayerSlippingDown's expected cleanup -> ragdoll stays on
// Locked State:      PlayerRideHorse::leave (FUN_02D29AFC) skips untying during an event; PlayerIce then ends riding
// Horse Moon Jump:   race variant softlock: race event pauses non-members (is_pause_non_demo_member, FUN_031CBCB4)
```

**Cleanups skipped when a state is left by an unexpected path.**

```cpp
// Ragdoll Lock       PlayerSlippingDown leaves ragdoll on for a death/void-out that never comes
// Horse Moon Jump    dismount (FUN_02D474F0) clears saddle bind +0x328 only if marked bound
// Locked State       PlayerIce unties only if Link is dead
// Horse Slide        plane cleared only when a step runs; riding skips it
// Skew glitch        put-away freezes SurfingCharacter without clearing +0x3DC
// Broken ragdoll     stored impulse cleared only by ragdoll start FUN_0335C990
```

**Riding and the physics body.** Riding removes Link's body from the world (`FUN_02D225F4` → `FUN_0344A078` →
`FUN_03485F68`), skipping the controller step (`FUN_0344CECC`). Locked State: body stays out; Horse Slide: the plane
survives. Shield surfing moves Link via SurfingCharacter.

**The soul's pulls and limits.** Pull = distance × 30, max 104.375 m/s (`FUN_03448D34`). Ragdoll Lock runaway: that pull
plus the glider code in `FUN_03359ABC` adding the gap to the position each frame → doubling. Ragdoll 3 m rule
(`FUN_0335B9F0`) → snap at ~86 m/s falling.

**The early shield put-away.** Ends the surf → skew glitch (frozen board spin), whole-body flip (90 deg/frame stored skew),
broken ragdoll (stored impulse stays; warp stales its point).

**Havok's (1, 0, 0) emergency stop.** `FUN_040CCB88` sets speed/spin to (1, 0, 0) if any component exceeds 1,000,000 or is
NaN: Ragdoll Lock's SensorForArea spin, the Rotation Bug's east slide. Boomerang NaN: in `FUN_040CBC80` it checks stack
copies; in `FUN_040CA374` / `FUN_040CA114` it runs in place on `+0xD0` / `+0xE0`; the clamp at `0x040CC13C` makes the NaN
and its own reset (from `0x105BB2C0`) is skipped.

**HIGH, −HIGH and NaN in water contacts.** Rotation Bug: −HIGH on the boomerang's disabled water points → `FFC00000` when a
second loose object joins the island. Boomerang NaN: HIGH-sized velocity overflows `speed²` in the speed cap.

**Loads and Link never sleeping.** Link is resident and reset only on waking from sleep (`FUN_0378B838`). A load during
Apparatus Storage: the stuck event takes him → never sleeps; hearts, position and riding state carry over; broken glider;
SensorForArea's kept spin gets through, so "spin 0" stops it.

**SensorForArea and bodies that follow no bone.** SensorForArea and TgtChemical follow no bone: they move with Link's main
body in the Moon Jump split; SensorForArea keeps the (1, 0, 0) spin in Ragdoll Lock.

---

## 15. Where sources differed

| Topic | Difference |
|---|---|
| `boomerang-nan-research.md` vs `RotationBug.md` | identical; used once |
| Soul speed limit | 104.375 m/s (PlayerSoul.md) vs 104.4 m/s (SpeedCap.md, RagdollLock.md, HorseSlide.md). Same limit |
| Surf ground limit | 17.4 m/s vs 17.36 m/s (SkewGlitch.md, hkUFloat8 `0x5A`) |
| Spin cap | 202.8 rad/s vs 202.81 rad/s (SkewGlitch.md, RagdollGlitch.md, byte `0x7F`) |
| Where the (1, 0, 0) reset is applied | RotationBug.md, RagdollLock.md: `FUN_040CCB88` resets the body's speed and spin. Boomerang NaN findings: in `FUN_040CBC80` it checks stack copies; the stored-velocity clamp makes the NaN. **Settled (1.5 code):** both are right. In `FUN_040CBC80` `FUN_040CCB88` runs on stack copies and the clamp's own reset loads `0x105BB2C0`; in `FUN_040CA374` / `FUN_040CA114` `FUN_040CCB88` runs in place on `+0xD0` / `+0xE0` |
| Constant table copy | RotationBug.md: `FUN_03F8E3D0` copies to heap. Later: `0x03F8E588` copies into .bss (`0x105BB0F0`…, HIGH `0x105BB310`); `FUN_03F8E3D0` is a hash-map remove. **Settled (1.5 code):** `0x03F8E588` copies `0x103FE160` -> `0x105BB0F0`; `FUN_03F8E3D0` is an open-addressing hash-map remove |
| `ctrl +0xB0` flags | `0x800000` "check the saved point" (PlayerSoul.md) vs `0x400000` "spun too fast" (SpeedCap.md, RagdollLock.md). Different bits |
| `0x103FE330` | §11 says it holds `HK_QUADREAL_HIGH`; §12 says `0x103FE330` is `HK_QUADREAL_1000` = 1,0,0,0 (RotationBug.md puts HIGH at `0x103FE380`). **Settled:** `0x103FE330` = `HK_QUADREAL_1000` (1,0,0,0), `0x103FE380` = `HK_QUADREAL_HIGH`; §12 is correct |
