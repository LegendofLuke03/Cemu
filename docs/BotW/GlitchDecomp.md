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
- **Field names.** Offsets (`/* +0xB4 */`) are from the source docs, checked against the code where a snippet has an address. Named fields are used only where a doc names them
  (e.g. `mMtx`, `mVelocity` from the decomp). Otherwise fields get a short descriptive name taken from the docs' wording.
  Descriptive struct names such as `PlayerPhysicsController` are the docs' own nicknames ("physics controller", "ctrl");
  they are **not** official decomp class names.
- **Wii U vs Switch offsets.** The `zeldaret/botw` headers are Switch. Actor offsets differ between the two (e.g. `mMtx` is
  Switch `0x398`, Wii U `+0x1F8`). Every offset in this document is the **Wii U** one from the source docs.
- **Reconstruction.** Every section was re-checked against Ghidra (`U-King.rpx`): each snippet that starts with a
  `// 0xADDR name` line is a cleaned rewrite of that function's decompiler output (paired-single code read as plain float
  math, fake float arguments dropped, fields renamed), not verbatim output. Parts not checked say so: "(source doc; not
  re-checked here)", "from logs", or "not traced". `// ...` marks logic left out because it does not matter here. Where a
  doc marks something *likely*, *assumed* or *unknown*, the snippet keeps that mark in a comment.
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
10. [Ragdoll Glitch](#10-ragdoll-glitch)
11. [The Rotation Bug (Boomerang Curse, Lizalfos Curse, Hinox Curse)](#11-the-rotation-bug-boomerang-curse-lizalfos-curse-hinox-curse)
12. [The boomerang NaN leaving box water](#12-the-boomerang-nan-leaving-box-water)
13. [`IsPlayed_DemoXXX_X` flags: a reference system](#13-isplayed_demoxxx_x-flags-a-reference-system)
14. [Shared mechanisms and cross-connections](#14-shared-mechanisms-and-cross-connections)
15. [Where sources differed](#15-where-sources-differed)

---

## 0. Shared layouts

These layouts are reused by several sections. Each field is listed once, with the section that documents it. Fields
marked **Code** were checked in Ghidra (the function is named beside them); the rest come from the source docs and
their probe runs.

### Player actor (Link, `GameROMPlayer`)

`player = *(*(0x10463F38) + 0x30)`

```cpp
struct Player {                                   // Link's player actor; offsets are Wii U
    /* +0x054 */ u8              process_state;   // 3 = being deleted (Code: 0x0378A374) (§3)
    /* +0x060 */ u32             /* flags */;     // bit 0x40 set / cleared with a calc-parent request (Code: 0x0378B094)
    /* +0x064 */ u32             state_flags;     // atomic; bit 8 set by a calc-parent request (Code: 0x0378B094)
    /* +0x068 */ Actor*          update_after;    // the actor he is updated after (his partner) (§5)
    /* +0x06C */ Actor*          updated_before;  // the one updated after him (§5)
    /* +0x070 */ Actor*          pending_parent;  // calc-parent request (Code: 0x0378B094 stores it) (§5)
    /* +0x0F4 */ /* fallback body */              // used by updateMtxFromPhysics when there is no main body (Code)
    /* +0x0FC */ /* "Link is in an event" */      // (§3; also bit 17 of the word at [+0x4FC])
    /* +0x1F8 */ sead::Matrix34f mMtx;            // decomp mMtx (Switch 0x398); position = elements 3, 7, 11
    /* +0x228 */ sead::Matrix34f* /* mtx source */;  // copied into mMtx when there is no body at all (Code)
    /* +0x25C */ sead::Vector3f  mVelocity;       // m/frame: main body's velocity x 1/30 (Code: 0x0379DD70)
    /* +0x268 */ sead::Vector3f  mAngVelocity;    // rad/frame: main body's spin x 1/30 (Code: 0x0379DD70) (§9)
    /* +0x28C */ sead::Vector3f  attention_pos;   // copied from camera_point every frame (Code: 0x02D4EFE4) (§4)
    /* +0x328 */ void*           saddle_bind;     // bind in use; 0 = model follows his position (§1, §5);
                                                  // cleared by 0x0379884C unless actor flag 5 is set (Code)
    /* +0x330 */ /* ragdoll object */              // +0x4 -> ragdoll object, body list at its +0x118 (§10)
    /* +0x364 */ u32             /* flags */;      // bit 0x10: death state (§3)
    /* +0x3A0 */ /* -> +0x50 */                    // main rigid body = cc (Code: 0x037966A8, null-checked)
    /* +0x8E4 */ u32             /* flags */;      // bit 0x100: void-out requested (§3, §4)
    /* +0x1268 */ sead::Vector3f camera_point;     // the point the camera follows (§4)
    /* +0x1328 */ PlayerPhysicsController* ctrl;   // physics controller ("ctrl"), as the docs address it
    /* +0x1B34 */ /* eased camera offset */        // (§4)
    /* +0x1D14 */ sead::Vector3f respawn_point;    // last valid ground; +0x1D20 the copy PlayerSavePos is written
                                                   // from, one frame late (Code: 0x02D635FC, 0x02D633B8) (§5)
    /* +0x1F74 */ RideLink       ride_link;        // (§1, §5, §6); code reaches it through vtable +0x414
};
```

**Soul to actor, every frame** (the copy §1 describes):

```cpp
// 0x0379DD70  Actor::updateMtxFromPhysics   (decomp name)
void Actor::updateMtxFromPhysics() {
    ksys::phys::RigidBody* body = getMainBody(this);       // 0x037966A8: *(this +0x3A0) +0x50, or 0
    if (body != nullptr) {
        if (FUN_03449CB8(body)) {                          // speeds only when this answers true
            FUN_034AAAD0(FUN_0344E73C(body), &this->mVelocity);      // +0x25C
            this->mVelocity    *= *(f32*)0x1031A7B0;                  // 0x3D088889 = 1/30
            FUN_034AAAFC(FUN_0344E73C(body), &this->mAngVelocity);   // +0x268
            this->mAngVelocity *= *(f32*)0x1031A7B0;
        }
        FUN_0344E6A0(body, &this->mMtx);                   // the matrix is copied either way
        return;
    }
    if (auto* other = this->m_F4) {                        // second choice: the body at +0xF4
        if (FUN_03485C18(other)) {                         // RigidBody +0x50 bit 0x8: in the world
            FUN_034AAAD0(other + 0x70, &this->mVelocity);     this->mVelocity    *= 1/30;
            FUN_034AAAFC(other + 0x70, &this->mAngVelocity);  this->mAngVelocity *= 1/30;
        }
        FUN_03488A30(other, &this->mMtx);
        return;
    }
    if (this->m_228 != nullptr && FUN_03797790(this, 2)) {
        this->mMtx = *this->m_228;                         // 0x03C6FE5C
        FUN_03799CD4(this, 2);
    }
}
```

### Physics controller ("ctrl", `*(player +0x1328)`)

The constructor below allocates `0x214` bytes, so ctrl is a separate object. The player holds a pointer to it at `+0x1328`.

```cpp
struct PlayerPhysicsController {                  // descriptive name, not an official symbol; 0x214 bytes
    /* +0x004 */ ActorPhysics*         owner;     // the physics object passed in (Code: 0x03359438)
    /* +0x008 */ CharacterController*  cc;        // = *(owner +0x50), same as *(player +0x3A0) +0x50 (Code)
    /* +0x00C */ RagdollController*    ragdoll;   // = *(owner +0x58) (Code); +0x14 bone count, +0x18 bodies (§10)
    /* +0x010 */ ksys::phys::RigidBody* rolling_body;  // the body named "RollingBody" (Code)
    /* +0x014 */ ksys::phys::RigidBody* first_bone;    // the ragdoll's "Ragdoll_Skl_Root" body (Code);
                                                       // 15 bones, 0x2B0 apart (RagdollGlitch.md)
    /* +0x018 */ ksys::phys::RigidBody* riding;   // the body named "Riding" (Code)
    /* +0x020 */ /* joint cc <-> Riding */;       // made by 0x034D9488 from Riding and cc (Code)
    /* +0x060 */ s32 root_bone, /* +0x064 */ spine_bone;   // "Ragdoll_Skl_Root" / "Ragdoll_Spine_1" (Code)
    /* +0x068 */ /* climb object */               // 0x03351500 (Code); +0x34 bit 1: climbing (§2)
    /* +0x06C */ SurfObject*     surf;            // 0x0335E1A4 (Code) (§8)
    /* +0x070 */ /* sand seal object */           // 0x03362FCC (Code); +0x44 bit 0: sand seal (§2)
    /* +0x074 */ GroundCheck*    ground_check;    // 0x0334B1FC(cc) (Code) (§7)
    /* +0x080 */ sead::Matrix34f actor_matrix;    // matrix for the actor (§1, §9)
    /* +0x0B0 */ u32             flags;
    /* +0x0B4 */ sead::Vector3f  pending_impulse; // P: pending ragdoll impulse (Code: 0x0335D254 stores it) (§10)
    /* +0x0C0 */ sead::Vector3f  impulse_point;   // p: world-space point it acts at (Code: 0x0335D254) (§10)
    /* +0x168 */ /* ragdoll end params */         // .. +0x178: 5 s, 10 km/h, 5 km/h, 1 s, 1 s in water (§1)
    /* +0x184 */ sead::Vector3f  saved_point_3m;  // saved point for the 3 m test (§1)
    /* +0x198 */ sead::Vector3f  saved_point_20m; // saved point for the 20 m safety net (§1)
};

// ctrl +0xB0 bits used in this document (from the source docs; not re-checked here)
enum CtrlFlags : u32 {
    Ctrl_Enabled        = 0x00000001,  // controller enabled (§7)
    Ctrl_CameraRagdoll  = 0x00000040,  // turns on with the ragdoll; camera tests 0x40 and 0x200 (§4)
    Ctrl_RagdollOver    = 0x00000080,  // ragdoll over (3 m rule); read by PlayerSlippingDown (§4)
    Ctrl_CameraRagdoll2 = 0x00000200,  // camera ragdoll test (0x40 and 0x200) (§4)
    Ctrl_LedgeGuard     = 0x00000400,  // ledge guard applies this frame (§7)
    Ctrl_Ragdoll        = 0x00002000,  // ragdoll on (§2, §4)
    Ctrl_GliderA        = 0x00010000,  // set while the glider is open (§4)
    Ctrl_GliderB        = 0x00040000,  // set while the glider is open; not the glider brake (§3, §4)
    Ctrl_SpunTooFast    = 0x00400000,  // spun too fast (§2, §4)
    Ctrl_CheckSavedPt   = 0x00800000,  // check the saved point (§1)
};
```

> Note: the camera's ragdoll test is "`+0xB0`, bits 0x40 and 0x200" (RagdollLock.md). Whether 0x200 is an independent
> bit is not stated; it is listed here only as the doc gives it.

```cpp
// 0x03359438  create the player physics controller (trimmed)
PlayerPhysicsController* FUN_03359438(ActorPhysics* owner, u32 arg, sead::Heap* heap) {
    auto* c = new (heap, 4) u8[0x214];  FUN_03358A64(c);          // FUN_0308E5A0, then the constructor
    c->owner = owner;   c->m_7C = arg;
    auto* res = FUN_034BCBBC(owner, "Player");
    c->m_68 = FUN_03351500(owner, heap);                           // climb
    c->surf = FUN_0335E1A4(owner, heap);                           // surf
    c->m_70 = FUN_03362FCC(owner, heap);                           // sand seal
    c->ground_check = FUN_0334B1FC(owner->m_50, heap);
    c->cc = owner->m_50;
    RigidBody* riding = FUN_034A9A10(res, "Riding");
    c->m_20 = FUN_034D9488(heap, riding, c->cc, 0);
    // ... contact callbacks at +0x1A4 / +0x1B4 / +0x1C4; cc +0xE8 |= 0x80, then |= 0x40000 ...
    c->ragdoll = owner->m_58;
    c->rolling_body = FUN_034A9A10(res, "RollingBody");
    c->riding = riding;
    if (c->rolling_body) {
        c->first_bone = FUN_03812978(c->ragdoll, "Ragdoll_Skl_Root");
        c->m_1C = FUN_0345C924(/* RollingBody joint */, heap);
        c->root_bone  = FUN_03812870(c->ragdoll, "Ragdoll_Skl_Root");
        c->spine_bone = FUN_03812870(c->ragdoll, "Ragdoll_Spine_1");
    }
    FUN_03359420(c, /* five .rodata floats */);
    return c;
}
```

### ksys RigidBody and its Havok body

```cpp
struct ksys::phys::RigidBody {                    // 0x2B0 bytes (RagdollGlitch.md)
    /* +0x004 */ /* -> +0x70 */                   // -> Havok body (entity); also +0x230 / +0x21C variant (§9)
    /* +0x050 */ u32 state_flags;                 // bit 0x8: in the physics world (Code: 0x03485C18) (§6);
                                                  // applyImpulseAt bails on 0x400, 0x40, 0x01
    /* +0x054 */ u32 request_flags;               // 0x40 linear velocity queued, 0x80 angular velocity queued (§10)
    /* +0x05C */ hkpRigidBody* entity;            // (§10)
    /* +0x070 */ /* motion accessor */            // velocities read through it (Code: 0x0379DD70)
    /* +0x080 */ /* -> motion accessor */         // embedded at +0xA8 (§10)
    /* +0x190 */ /* cached hkpMotion */           // (§10)
};

// Cached hkpMotion (relative to the cached motion, RagdollGlitch.md)
//   +0x1A0 rotation   +0x1D0 translation   +0x1F0 centre of mass
//   +0x250 inverse inertia (xyz)   +0x25C inverse mass
//   +0x260 linear velocity         +0x270 angular velocity

// hkpRigidBody (Link's main body, §9; PlayerSoul.md memory). Its hkpMotion starts at +0xE0:
//   +0x008 world (nonzero = in the world)
//   +0x0E8 motion type byte (motion +0x8; 5 = fixed, skipped by the speed check) (Code)
//   +0x0F0 / +0x100 / +0x110 rotation columns     +0x120 position   (motion state = motion +0x10) (Code)
//   +0x130 / +0x140 swept centres of mass         +0x150 / +0x160 swept rotations
//   +0x180 delta angle
//   +0x19A / +0x19B speed / spin limit (hkUFloat8, decode table 0x103FEB30)   (§2)
//   +0x1B0 linear velocity (m/s) = motion +0xD0   +0x1C0 angular velocity (rad/s) = motion +0xE0   (Code)
```

The speed check is called with exactly those offsets, from the motion array of the step `0x040CA114`. Raw:

```asm
040ca150  lbz    r11, 0x8(r25)      ; motion type
040ca154  xori   r0, r11, 0x5       ; 5 = fixed: skip
...
040ca16c  addi   r6, r25, 0x10      ; motion state   (body +0xF0)
040ca170  addi   r5, r25, 0xe0      ; angular velocity (body +0x1C0)
040ca174  addi   r4, r25, 0xd0      ; linear velocity  (body +0x1B0)
040ca17c  bl     0x040ccb88         ; speed check
```

> Two Havok layouts appear in the docs: Link's main body with transform `+0xF0..+0x128` and velocities `+0x1B0` / `+0x1C0`
> (PlayerSoul.md, botw-port Round 33), and the SurfingCharacter body whose motion is based at `+0x2FC`, so its velocities
> are at `+0x3CC` / `+0x3DC` (SkewGlitch.md). The boomerang NaN writeup gives linear / angular velocity at motion
> `+0xD0` / `+0xE0`. These are the same fields from different bases: motion `+0xD0` = body `+0x1B0` when the motion
> starts at body `+0xE0` (above), and body `+0x3CC` when it starts at `+0x2FC`.

### Ride link (`player +0x1F74`)

```cpp
struct RideLink {                    // code gets it with player vtable +0x414 (0x02D32E50)
    /* +0x000 */ Player* player;     // (Code: 0x02D474F0)
    /* +0x008 */ /* process unit */  // the mount / horse he is tied to; 0xFFFFFFFF = none (§6)
    /* +0x00C */ u32  id;
    /* +0x018 */ u16  flags;         // bit 0x1: riding (Code: 0x02D32E50)
    /* +0x158 */ /* process unit */  // the horse his model is bound to (§5)
    /* +0x15C */ u32  bound_id;
    /* +0x1C8 */ u16  /* ? */;  /* +0x1CA */ u16 /* ? */;   // both set to 0xFFFF when unbound (Code)
    /* +0x1E8 */ /* saddle joint */  // Havok joint soul <-> Riding; +0x24 bit 0: in the world (§1)
    /* +0x1EC */ /* body Riding */   // 20 kg, no gravity (§1)
    /* +0x1F8 */ u8   bind_marks;    // bit 0x1 bound, 0x2 place again, 0x4 off (§5); unbind clears 0x1 and 0x4 (Code)
};
```

```cpp
// 0x02D32E50  Player: riding?
bool Player::isRiding() {
    RideLink* link = this->vtable->getRideLink(this);       // vtable (+0xE8) +0x414
    return link != nullptr && (link->flags & 1) != 0;
}

// 0x02D474F0  RideLink: unbind (getting off), trimmed
void RideLink::unbind() {
    FUN_02AFB46C(this);
    if (GameDataMgr::sInstance)
        FUN_03203C60(GameDataMgr::sInstance, false, "Horse_IsRide");   // the flag set to false
    bool bound = (this->bind_marks & 1) != 0;
    if (bound) {                                           // <-- only if marked "bound" (Horse Moon Jump, §5)
        FUN_0379884C(this->player);                        // player +0x328 = 0 unless actor flag 5 is set
        if (this->m_1E8 && this->m_1EC) {
            FUN_03485F68(this->m_1EC);                     // Riding body out of the world
            FUN_03458474(this->m_1E8);                     // the saddle joint removed
        }
        this->m_1CA = 0xFFFF;  this->m_1C8 = 0xFFFF;
        this->bind_marks &= 0xFA;                          // clears 0x1 and 0x4
    }
    // ... the mount (handle at +0x8, FUN_0378DE50): its rider links (+0x548) are cleared through its
    //     vtable +0x41C object: slots +0x13C, +0x144 (that one also gets +0x55C |= 8), +0x14C ...
}
```

---

## 1. Link's bodies: the soul, the actor and the physics controller

Sources: PlayerSoul.md; SpeedCap.md, LockedState.md, MoonJumpGlitch.md, botw-port.md (Round 33). Code checked in Ghidra.

**Root cause (system).** "Soul" = Link's main physics body (his character controller's body). "Actor" = his own position
(`player +0x1F8`), used by his model, shadow and most checks. Every frame the actor is *copied from* the soul; nothing checks
that they match. Pulls move the soul by setting its speed to the distance divided by the physics step (× 30 at 30 fps; cut
to 104.375 m/s), so a pull stopped early leaves real speed behind. On a horse a joint ties the soul to the saddle; in the
two-horse split that joint can survive.

### Key structs & offsets

```cpp
// Character controller (cc): forms of the prism shape
// cc +0x18  -> {count, forms}: forms of 0x24 bytes
//   form +0x4 -> shape: +0x8 radius, +0xC lower ring, +0x10 upper ring, +0x14 top
// cc +0x1E0  form in use: 0 Standing (0.5 / 1.6 / 1.8 m), 1 Crouching (0.5 / 1.0 / 1.1 m), 2 Climbing (0.5 / 1.2 / 1.3 m)
// cc +0x1E4  its final speed
// cc +0x4    its body; cc +0x230 instead while bit 16 of cc +0xE8 is set   (Code: every pull / teleport below)
// cc +0xE4   u16; bit 0x20 set when a nonzero velocity is written (Code: 0x0344AE90)
// cc +0x204  listener told after a teleport (vtable +0xC)                   (Code: 0x0344B8E4 / 0x0344B964)
// Havok body +0x8 = 0 while out of the world
```

The ragdoll has no form of its own: it uses Crouching, so the body drops from 1.8 m to 1.1 m. `PlayerLargeDamage`,
`PlayerSlippingDown` and `PlayerLargeDamageUp` set Crouching at start and Standing at end through `FUN_0344A830`
(form numbers at `player +0x1700` Standing, `+0x1704` Crouching). `PlayerDead` leaves the form unchanged.
`FUN_0344A830(cc, form)` does it for the alternative body too when cc `+0xE8` bit 16 is set (`FUN_0344A6B4`), then
`FUN_0344A798`.

### Decompiled code

**Soul leads, actor follows (normal play).** The copy itself, `0x0379DD70`, is shown in §0. Link's vtable calls it
through this wrapper:

```cpp
// 0x02D67CF4  Link's Actor vtable entry 84 (vtable at +0xE8)
void Player::updateMtxFromPhysics() {
    if (this->vtable->m_B3C(this) == 0)                    // vtable +0xB3C (= 0x02D79B00)
        Actor::updateMtxFromPhysics(this);                 // 0x0379DD70: mMtx, mVelocity / 30, mAngVelocity / 30
}
```

In the split state this copy still runs: vtable `+0xB3C` always says "copy". Nothing in either function compares the
actor with the soul. Which step puts the actor back at the saddle is an open point.

**Pulls and teleports.** Every one of these acts on cc `+0x4`, or on `+0x230` while cc `+0xE8` bit 16 is set.

```cpp
// 0x0344B168  pull to a point
void CharacterController::pullTo(const sead::Vector3f& target) {
    sead::Vector3f v;
    FUN_0348B958(body(), &v, &target, 0);       // v = (target - centre of mass) * (1 / (step * k)), below
    setLinearVelocity(v);                       // 0x0344AE90
}

// 0x0348B958  the velocity that reaches a point in one step (trimmed)
void FUN_0348B958(RigidBody* body, sead::Vector3f* out, const sead::Vector3f* target, bool around_centre) {
    f32 k = FUN_0348846C(body);
    f32 scale = k == 0.0f ? 0.0f : 1.0f / (*(f32*)(*0x1047C3D8 + 0x44) * k);   // physics system +0x44: the step
    sead::Vector3f c;  FUN_034895D0(&c, body);                  // its centre of mass
    // with around_centre and a spinning body, c is moved by the spin first (FUN_03489980, FUN_03488BE0)
    *out = (*target - c) * scale;
}

// 0x0344AE90  set the linear velocity
void CharacterController::setLinearVelocity(const sead::Vector3f& v) {
    FUN_0344AC6C(this, &v, 1, 0);
    if ((this->m_E8 >> 16) & 1)
        FUN_03489708(*(f32*)0x102C7E0C, this->m_230, &v);   // the alternative body too
    if (v != sead::Vector3f::zero)
        this->m_E4 |= 0x20;
}

// 0x0344B07C  pull to a matrix: linear and angular velocity together (skipped while FUN_0203D564() is true)
void CharacterController::pullTo(const sead::Matrix34f& target) {
    if (FUN_0203D564() & 0xFF) return;
    sead::Vector3f v, w;
    FUN_0348B00C(body(), &v, &w, &target);
    setLinearVelocity(v);                       // 0x0344AE90
    setAngularVelocity(w);                      // 0x0344AFC8
}

// 0x0344B964  teleport: the body is placed at once (its motion's vtable +0x1C with the target and 1), no speed made
void CharacterController::teleport(const void* target) {
    FUN_03486CD4(body(), target, 1);            // does nothing but FUN_03486C74(body, 0) while FUN_0203D564() is true
    if (!alt()) FUN_0344B864(this);
    if (this->m_204) this->m_204->vtable[+0xC](this->m_204, this);
}

// 0x0344B8E4  the same shape with no target: the motion's vtable +0x24 (FUN_03486D80); what it resets is not traced
```

The surf pull `0x033615A0` named in PlayerSoul.md was not re-checked here.

**One job a frame.**

```cpp
// 0x0335C590  physics controller tick: the first job that applies
void PlayerPhysicsController::tick(u32 arg) {
    u32 f = this->flags;                                   // +0xB0
    this->flags = f & ~0x1;
    if (f & 0x80000) {                                     // bit 19: nothing this frame
        this->flags = f & 0xFFD7FFFE;                      // also clears 0x80000 and 0x200000
        return;
    }
    if (this->climb->m_34 & 0x2)            FUN_0335AA8C(this, arg);       // climbing      (+0x68)
    else if (this->surf->m_5C & 0x1)        FUN_0335ADCC(this);            // shield surf   (+0x6C)
    else if (this->sand_seal->m_44 & 0x1)   FUN_0335AE08(this);            // sand seal     (+0x70, u16)
    else if (f & 0x2000) {                                                 // ragdoll
        FUN_0335B3B0(this);
        FUN_0335B9B0(0.5f /* 0x102B4C70 */, this, FUN_0344C5C4(this->cc));
        if (FUN_0335BCB4(0.0f /* 0x102B4C6C */, this, nullptr, this->rolling_body))
            this->flags = (this->flags & ~0x800000) | 0x80;   // Ctrl_RagdollOver: the 3 m test (§2)
        else
            this->flags &= ~0x800000;
    } else {                                                               // normal
        if (!(f & 0x20) && FUN_0335BCB4(0.3f /* 0x102B4EF0 */, this, this->cc, nullptr) == 1)
            FUN_0335BD24(this, this->cc, 0);
        FUN_0335C164(this);
        this->flags &= ~0x800000;
    }
    // the climb / surf / sand-seal paths also clear 0x800000 (Ctrl_CheckSavedPt)
    if (!(this->flags & 0x8000) && (!(this->flags & 0x10000) || (this->flags & 0x40000)))
        FUN_034C3FFC(this->owner, (void*)0x10549DD0);
    else
        FUN_0335C4A0(this);
}
```

PlayerSoul.md places the 20 m safety net in `FUN_0335BF9C`. The tick does not call it directly: the normal path goes
through `FUN_0335BCB4` and `FUN_0335BD24`, which were not opened here.

**Saddle bind and joint.**

```cpp
// 0x02D4775C  RideLink: each frame while riding (trimmed)
void RideLink::bindToSaddle() {
    // the mount (handle +0x8) must be alive, of the right class and have a saddle (vtable +0x42C); else marks &= ~0x2
    if (!(this->bind_marks & 0x1)) {                       // first frame
        FUN_0378DCE8(&this->m_158, mount);                 // the horse his model is bound to (+0x158)
        FUN_03798804(this->player, &this->m_158);          // the model bind (player +0x328, §0)
        if (this->joint /* +0x1E8 */ && this->riding /* +0x1EC */ && /* saddle bone found (FUN_0398863C) */) {
            // Riding body placed on the saddle bone's matrix, added to the world (FUN_03486CD4, FUN_03485E4C)
            FUN_03458B08(this->joint, this->riding, soul);   // the joint: Riding <-> his main body (0x037966A8)
            FUN_034583FC(this->joint, this->riding);         // added to the world
        }
        this->bind_marks |= 0x1;
    } else {                                               // later frames
        if (!(this->bind_marks & 0x4) && !(mount_contact && (mount_contact->flags >> 19 & 1))) {
            if (!(this->joint->m_24 & 1)) FUN_03458A10(this->joint, this->riding);   // joint back in the world
            if (!FUN_03485C18(this->riding)) FUN_03485E4C(this->riding);            // body back in the world
            // Riding placed on the saddle bone again
        } else {                                           // mark 0x4 ("off"), or the mount's contact bit 19
            if (this->joint->m_24 & 1) FUN_03458474(this->joint);                    // joint removed
            if (FUN_03485C18(this->riding)) FUN_03485F68(this->riding);              // body out of the world
        }
    }
    if (joint in the world) {
        f32 limit = this->m_1F4 > 0.0f ? this->m_1F4 : 1000000.0f;   // 0x101E46D8 = 1e6
        // ... while the joint's +0x68 owner has pending work, limit = 1e6 ...
        FUN_0345B4D0(limit, this->joint->m_8);             // the break force: 1,000,000 unless +0x1F4 says otherwise
    }
    this->bind_marks &= ~0x2;
}
```

Getting off is `RideLink::unbind` (`0x02D474F0`, §0). It removes the bind and the joint only when mark `0x1` ("bound") is
set. **BUG (Horse Moon Jump, §5):** when the mark says "not bound", neither the bind nor the joint is removed.

**Shield surfing: the pull.** From PlayerSoul.md; these addresses were not re-checked here:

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
player +0x3A0 -> +0x50 = cc          *(player +0x1328) = ctrl (ctrl +0x8 = same cc)
player +0x1F74 +0x1E8 / +0x1EC / +0x1F8 = saddle joint / Riding / marks; +0x1F4 joint break force (0 = 1e6)
```

---

## 2. Speed and spin caps, and the ragdoll snap

Source: SpeedCap.md, with PlayerSoul.md. Code and constants checked in Ghidra.

**Root cause.** Not a glitch itself: it sets the limits hit by the Horse Slide launch, the Ragdoll Lock runaway, the skew
bounce and the Ragdoll Glitch. The ragdoll "snap" is not a speed check: every ragdoll frame the game checks a 3.0 m
distance between the soul and the ragdoll, and a fast ragdoll leaves the soul (one frame late) more than 3 m behind.

### Decompiled code

**Ragdoll start cuts.** The cut values are `.rodata` constants: up `+50` (`0x102B4EF8`), down `−100` (`0x102B4EFC`),
sideways `60` (`0x102B4F00`), hit spin `35` (`0x102B4F04`).

```cpp
// 0x0335C990  PlayerPhysicsController: start the ragdoll (trimmed)
void PlayerPhysicsController::startRagdoll(s32 reason, s32 mode, const sead::Vector3f* push,
                                           const sead::Vector3f* spin, u32 arg) {
    if (this->flags & 0x1000000) {
        // riding: the soul is first moved to within 3 m (0x102B4C74) of the "Riding" body, 0.45 m down (0x102B4EF4)
        this->flags &= ~0x1000000;
    }
    FUN_0335C788(this, reason, arg);
    this->m_194 = 0;  this->m_D0 = this->m_D4 = this->m_D8 = this->m_DC = 0.0f;   // ragdoll timers
    this->flags &= 0xFFBF7EFF;                             // clears 0x400000 (spun too fast), 0x8000, 0x100
    FUN_0345B4D0(10000.0f /* 0x1046DB3C */, this->m_1C->m_8);   // RollingBody joint: break force 10,000
    FUN_034C3A18(this->owner, reason == 0 ? "rolling" : "dead");   // ragdoll physics setup picked by name
    // ... ragdoll controller set up (FUN_03812C1C, FUN_03812E08, FUN_03813B84, FUN_0380FA5C) ...
    FUN_03486D80(this->rolling_body);
    this->m_E0 = 0.0f;
    this->flags = (this->flags & ~0x4080) | 0x2000;        // Ctrl_Ragdoll on, Ctrl_RagdollOver off

    sead::Vector3f v = {0, 0, 0};
    FUN_0344A890(this->cc, &v);                            // the speed he had (the soul's)
    // reason 6: v is first projected on his matrix's axis
    if (v.y > 50.0f)   v.y = 50.0f;
    if (v.y < -100.0f) v.y = -100.0f;
    if (length(v.x, v.z) > 60.0f) { v.x, v.z scaled to 60 m/s; }
    sead::Vector3f w = *spin;
    if (length(w) > 35.0f) w = normalize(w) * 35.0f;

    FUN_03489708(*(f32*)0x102B4EBC, this->rolling_body, &v);   // RollingBody gets the cut speed
    FUN_03489868(this->rolling_body);
    bool no_impulse = this->pending_impulse == sead::Vector3f::zero;      // ctrl +0xB4 (§10)
    if (!no_impulse)
        FUN_0348C8FC(this->rolling_body, &this->pending_impulse, &this->impulse_point);   // applyImpulseAt
    for (RigidBody* bone : this->ragdoll->bones /* +0x18[+0x14] */) {
        FUN_03489708(*(f32*)0x102B4EBC, bone, &v);         // every bone gets the same cut speed
        FUN_03489868(bone);
        FUN_0348CF04(0.0f, bone);
        if (!no_impulse) FUN_0348C8FC(bone, &this->pending_impulse, &this->impulse_point);
    }
    this->pending_impulse = this->impulse_point = {0, 0, 0};    // consumed (§10)
    FUN_0348CA28(this->rolling_body, *push * 0.9f /* 0x1046DB34 */);   // the push of the hit, on top
    FUN_0348CA28(this->first_bone,   *push * 0.9f);
    FUN_0348CB10(this->rolling_body, w * 0.9f);                        // and its spin
    FUN_03485E4C(this->rolling_body);                                 // RollingBody into the world
    FUN_03458B08(this->m_1C, this->rolling_body, this->first_bone);   // joint RollingBody <-> root bone
    FUN_034583FC(this->m_1C, this->rolling_body);
    // ... +0x110..+0x124 cleared, FUN_0335C8D0; mode 1: m_194 = 3 ...
}
```

**The ragdoll tick and its end tests.** The tick (`0x0335C590`, §1) runs these every ragdoll frame:

```cpp
// 0x0335B3B0  ragdoll tick (trimmed)
void PlayerPhysicsController::ragdollTick() {
    f32 step = *(f32*)(*0x1047C3D8 + 0x44);
    if (!(this->flags & 0x100) && !(this->flags & 0x80)) {
        // in water (cc +0xE6 bit 2): m_DC += step
        f32 limit = this->m_D4 <= this->m_168 ? this->m_170 : this->m_16C;   // first m_168 s, then the other
        f32 kmh = length(RollingBody velocity - FUN_0344F17C(cc)) * 3600.0f / 1000.0f;  // 0x102B4ED8 / 0x102B4EDC
        if (kmh < limit) this->m_D8 += step;              // slow for this long ...
        if (this->m_D8 >= this->m_174 || this->m_DC >= this->m_178)
            this->flags |= 0x80;                          // ... or in water this long: ragdoll over
        this->m_D4 += step;
    }
    // ...
    // the soul is pulled toward the ragdoll's matrix (built at +0x80 by FUN_0335A56C from the root bone):
    FUN_0344B168(this->cc, &{this->m_8C, this->m_9C, this->m_AC});   // pull to a point (§1); arrives one frame late
}
// ctrl +0x168 .. +0x178 are the end parameters §0 lists: 5 s, 10 km/h, 5 km/h, 1 s, 1 s in water.
```

**The 3 m test.** The tick's ragdoll path calls `0x0335B9B0` with 0.5 (§1), which leads to this test:

```cpp
// 0x0335B9F0  soul vs a point: 0 near and clear, 1 something in between, 2 too far
s32 FUN_0335B9F0(f32 up, const sead::Vector3f* target, CharacterController* cc, RigidBody* body) {
    sead::Vector3f p;
    if (cc)        { FUN_0344C0B8(cc, &p);   if (!FUN_03449CB8(cc))   return 0; }
    else if (body) { FUN_0348957C(body, &p); if (!FUN_03485C18(body)) return 0; }   // must be in the world
    else return 0;
    p += *(sead::Vector3f*)0x10549DE8 * up;              // raised by `up` (0.5 m from the tick)
    if (distance(p, *target) > 3.0f /* 0x102B4C74 */)
        return 2;                                        // too far: the snap
    // a ray from p to target against layers 8 and 9 (FUN_034C9DF4 / FUN_034CC2CC); a hit on a static body
    // that a second cast confirms returns 1: "a wall or floor is between them"
    return /* hit */ 0 /* or 1 */;
}
// speed that snaps = (0.15 x up + sqrt(9 - 0.0225 + (0.15 x up)^2)) / frame time, up = 1 up, -1 down
// 30 fps: sideways 89.9 m/s, straight down 85.5 m/s (recorded 86), straight up 94.5 m/s   (SpeedCap.md)
```

Afterwards: after the 3 m rule the speed lasts one more frame, then ~1 m/s (stopping code not traced); opening the
paraglider keeps part of it; spinning too fast zeroes the soul and every bone (below).

**Spin cut-off.**

```cpp
// 0x03359ABC  every ragdoll frame (ctrl +0xB0 bit 0x2000), checks all 15 bones (trimmed)
void PlayerPhysicsController::checkRagdollSpin() {
    if (!(this->flags & 0x400000)) {
        f32 slowest = 0, picked = 0, picked_speed = 0;
        for (u32 i = 0; i < this->ragdoll->count; ++i) {
            f32 spin  = length(angular velocity of bone i);     // FUN_03488B8C
            f32 speed = length(linear velocity of bone i);      // FUN_03488AEC
            if (i == 0 || spin < slowest) slowest = spin;
            if (i == 0 || speed < picked)  picked = spin;       // <-- compares a speed with a stored spin,
        }                                                       //     then keeps the spin (developer mistake)
        if (picked > 120.0f /* 0x1046DB40 */ || slowest > 80.0f /* 0x1046DB44 */)
            this->flags |= 0x400000;                            // Ctrl_SpunTooFast
    }
    if (!(this->flags & 0x400000) && (this->m_1C->m_24 & 1) && FUN_0345B4DC(this->m_1C->m_8))
        this->flags |= 0x400000;                                // the ragdoll's joint broke
    if (this->flags & 0x400000) {
        FUN_0345B4D0(0.0f, this->m_1C->m_8);
        FUN_03489708(*(f32*)0x102B4EBC, this->rolling_body, &zero);  FUN_03489868(this->rolling_body);
        for (RigidBody* bone : this->ragdoll->bones) { FUN_03489708(..., bone, &zero);  FUN_03489868(bone); }
        FUN_0344AE90(this->cc, &zero);                          // the soul's speed set to 0 too
        FUN_03359A44(this);
        this->flags |= 0x80;                                    // ragdoll over
    }
    // ...
}
```

The second test's mistake, as the code has it: `picked` is replaced whenever a bone's *linear* speed is below the
stored value, but the stored value is a *spin*. So in practice only spinning triggers the 120 rad/s test, never flying
fast.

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

Source: ApparatusGlitch.md. "Event" = event flow: scripted scenes and prompts run through EventMgr. The stand-still test,
the priority setup, the freeze switch, the event loop and the world manager's countdown were checked in Ghidra; the load
steps, the void and the save read are from ApparatusGlitch.md.

**Root cause.** A shrine's motion-control terminal starts `Demo043_0`, which loads and then plays. The pause menu freezes
all events and normally closing it releases them; the memory screen changes the same switch, and if it has the last word,
events stay frozen with no menu open. The stuck event never takes Link, so after two to six seconds he gives up waiting and
can move, but it already counts as *the* running event, so every other event is refused. After a load there is a second
cause: the load releases the stuck event just as Link should sleep, so it takes him first and he never sleeps.

### Key structs & offsets

```cpp
// EventMgr  *0x1046D3AC
//   +0x17530  events[32]
//   +0x175B0  running event (nonzero = an event is running)
//   +0x1752C  flags word; bit 0x2 = events frozen (only bit 0x2 is set / cleared)   (Code)
//   +0x174B7  respawn refuses events
//   +0x175D0  bit 0x20000: load refuses events; the event loop runs only with bit 12 set and bit 16 clear (Code)
// Event: +0x118 priority (500 = runs next to others); +0x190 u8: runs even while frozen (Code: 0x031C9744)
// Flow: +0x54 entry point name; +0x27C bit 0x1000000 = pause flag (is_pause_non_demo_member) (Code: 0x031D20C0)
// Flow player: phase +0x18, waited-for +0x5C
// Actor: +0x370 bit 31 (stand still); process state +0x54; +0x364 bit 30
// Player: +0xFC (or bit 17 of [+0x4FC]) "Link is in an event"; +0x8E4 bit 0x100 void-out requested
// Load step: word at 0x10463E60;  scene *0x10463EA0 +0x556
// PlayerInfo +0x64: max hearts
// World manager *0x1047BE88: +0x60C set weather (+0x649 which); +0x614..+0x628 hot/cold/burning air counters
```

### Decompiled code

**Does an actor stand still for an event?** `FUN_037A3D84` asks this each frame for every actor.

```cpp
// 0x031CBCB4  EventMgr: must this actor stand still? (1 = stand still -> actor +0x370 bit 31) (trimmed)
bool EventMgr::mustStandStill(Actor* actor) {
    Flow* flow = currentFlow();                            // 0x031CB354
    if (flow == nullptr) return false;
    if (flow->entry == "RollResult_Npc_Bowling_StepStart") return false;
    if (FUN_03797790(actor, 0x1C)) return false;           // actor flag 0x1C
    if (!(flow->m_27C & 0x1000000)) return false;          // 0x031D20C0: the pause flag is off -> everyone moves
    if (Event* e = FUN_031CA408(this, 0); e && FUN_0378DA58(e, actor)) return false;   // takes part in it
    // ... the actor's +0x4FC +0x28 member table, slot 0x1D, matches the event's actor -> false ...
    if (!FUN_031CAD5C(this))                               // the usual case:
        return actor->m_FC == 0 && (actor->m_4FC == nullptr || !((*actor->m_4FC >> 17) & 1));
    // exceptions, all "move": Animal_Sunazarashi_A; Enemy_Dragon*; a rider of type 1 (vtable +0x41C, +0x100);
    // bit 30 of +0x364 with a certain parent; korok props during Demo017_0<HiddenKorok_Ground / _Air>
    // (FldObj_KorokStoneLift_A_01, KorokAnswerResponce, LinkTagOr, SwitchTimeLag, Obj_LiftRock*_A_01,
    // FldObj_PushRock_Korok); Enemy_Ganon during Demo717_0 and HyruleCastle<GanonDead>
    return true;
}
// Every Demo043_0 entry has is_pause_non_demo_member off, so the flag test above lets everything keep moving.
// The flag neither gives nor takes Link's control.
```

**Which events may run side by side.**

```cpp
// 0x031E00D4  event request setup (trimmed): not a getter; it WRITES the priority into +0x118
void EventRequest::setup(const EventDesc* d) {
    // ... copies the matrix, flags, names (FUN_031CFA3C), +0x12C ...
    EventInfo info;
    if (!FUN_031C786C(EventInfoData::sInstance, &info, &d->names->flow /* +0x14 */, &d->names->entry /* +0x60 */))
        return;
    const char* mode = nullptr;
    if (FUN_0396C384(&info, &mode, "mode" /* 0x102934BC */) && mode == "Async" /* 0x102934B4 */) {
        this->priority /* +0x118 */ = 500;                 // runs next to others
        this->m_120 = 1;
    }
    if (d->names->flow == "SDemo_D-6" /* 0x102934CC */)
        return;
    if (this->priority != 500 && !startsWith(d->names->flow, "Demo" /* 0x102934C4 */)) {
        bool pause = true;
        FUN_0396C6C8(&info, &pause, "is_pause_non_demo_member" /* 0x102934D8 */);
        if (!pause)
            this->priority = 500;                          // a non-Demo event that pauses nobody runs alongside
    }
}
// EventMgr::request (0x031C80B4) treats priority != 500 as a normal, refusable event.
// Demo043_0: flag off but a Demo name -> stays normal and runs alone:
// as harmless to the world as a background event, as exclusive as a cutscene.
```

**The freeze switch.** Bit `0x2` of EventMgr `+0x1752C`:

| Who | What | Where |
|---|---|---|
| pause menu opens (any pause) | `|= 2` | `freezeWorld` `0x02E350FC` |
| memory screen starts | `&= ~2` (it wants to play an event itself) | `0x02F11524` |
| memory screen ends | `|= 2` | `0x02F115D4` |
| pause menu closes (all pauses off) | `&= ~2` | `unfreezeWorld` `0x02E34F90` |

**BUG:** in the glitch the memory screen's end comes last, so the bit stays on with no menu open. The two memory-screen
sites (raw; they are not in defined functions):

```asm
02f11524  lis    r12, 0x1047
02f11528  lwz    r12, -0x2c54(r12)   ; *0x1046D3AC = EventMgr
02f1152c  cmpwi  r12, 0
02f11530  beq    +0x14
02f11534  addis  r12, r12, 1
02f11538  lwzu   r0, 0x752c(r12)     ; EventMgr +0x1752C
02f1153c  rlwinm r0, r0, 0, 31, 29   ; &= ~0x2   (start: events released)
02f11540  stw    r0, 0(r12)
...
02f115e8  lwzu   r0, 0x752c(r12)     ; same load at the end site
02f115ec  ori    r0, r0, 0x2         ; |= 0x2    (end: events frozen)
02f115f0  stw    r0, 0(r12)
```

```cpp
// 0x031C9744  EventMgr: update every event (trimmed)
void EventMgr::updateEvents() {
    if (!((this->flags /* +0x175D0 */ >> 12) & 1) || ((this->flags >> 16) & 1))
        return;
    // ...
    for (u32 i = 0; i < 32; ++i) {
        Event* e = this->events[i];                        // +0x17530
        if (e == nullptr) continue;
        if ((this->m_1752C & 2) && !e->m_190)              // frozen: skipped, so a loading event loads for ever
            continue;
        // ... runs it (FUN_031D8158); a finished one is removed, and +0x175B0 / +0x175B4 cleared if it was them ...
    }
}
```

**Effects before a load** (all from EventMgr `+0x175B0 != 0`; "Link is in an event" is false here):

```cpp
// 0x031C80B4  EventMgr::request (MenuToolDecomp.md §6): while an event runs, a request with priority != 500 is
//             refused, not queued: no trigger, prompt, void-out or cutscene.

// 0x02D44414  each frame, incl. damage over time (trimmed)
void FUN_02D44414(Object* self) {
    FUN_02AE25A8(self);
    if (actor ok && !FUN_02DDF554()) {                     // FUN_02DDF554: an event is running -> nothing below
        FUN_02D442B0(self);
        // ... the three timers at +0xE0 / +0xE4 / +0xE8 count down (FUN_0379241C); at 0 the state changes ...
    }
}
// From ApparatusGlitch.md, not re-checked here:
//   FUN_02D43CC0 also returns early -> no burning, freezing, shocking (that it covers all three: likely)
//   FUN_02D61180 -> FUN_02D90838: running out of stamina never marked while an event is active
//   hearts are NOT endless: a ragdoll took the last quarter heart four times
//   FUN_0365F558 (time) and FUN_03666714 (weather) skip work; FUN_02E3BFF4: cannot save
```

**The void** (ApparatusGlitch.md; not re-checked here):

```cpp
// PlayerNormal touches a BottomTag
void onBottomTag() {
    requestEvent("Demo048_0");                  // FUN_02DDFD30: refused while another event runs
    player->flags_8e4 |= 0x100;                 // marked requested
    enterState("PlayerHellStartWait");          // re-requests Demo048_0 every frame (frame 0x02C986D4)
}
```

**A load, and where it misses Link.** The load steps are from ApparatusGlitch.md (`0x02C268D0` was not re-opened):

```cpp
// 0x02C268D0  load; step = *(u32*)0x10463E60
//   step 3     scene marked loading
//   step 5     resident actors, Link included, asked to sleep
//   step 0x10  every running event cancelled; new ones allowed again
//   step 0x12  all other actors deleted
//   new map    GameROMPlayer woken (FUN_02C294DC -> FUN_02E398C8)
```

```cpp
// 0x0378B838  BaseProc: wake from sleep
void BaseProc::wake() {
    if (this->state /* +0x54 */ == 3 || (this->state_flags /* +0x64 */ & 1))
        return;                                            // being deleted
    this->vtable->onWake(this);                            // vtable (+0xE8) +0x54
    if (this->state_flags & 1)
        return;
    this->state = 1;
    FUN_037904C8(BaseProcMgr::sInstance, this);
    if (this->m_E0) { FUN_0378D114(this->m_E0, this);  this->m_E0 = nullptr; }
}
// Link's +0x54 (ApparatusGlitch.md, not re-checked): restart his AI, clear the ride link (re-tied if the save says
// he rode), clear flags and speeds, and - unless player +0x364 bit 0x10 (death state) - read the save with
// 0x02D5A948: hearts, stamina, position, gravity, body settings, effects. The only place Link is reset.
```

Between step 5 (sleep asked) and step 0x10 (events cancelled) the load releases the stuck event, which goes
loading → playing and takes Link (`Demo_Unequip`). An event wakes the actors it takes, and waking cancels a sleep request
(`FUN_031C0BF4`). Link stays awake, so on the new map there is nothing to wake and nothing is read: he voids out at once
near (0, 0, 0) (*unknown* why there), keeps his old max hearts, and a horse save leaves him on foot. Sleeping even one
frame sufficed to load the new save's hearts.

**Stored weather and heat.**

```cpp
// 0x03678C38  world manager, each frame (trimmed)
void WorldManager::calc(u32 arg) {
    if (this->m_530 == 0 || (*(u32*)(*0x1047E408 + 0x330) & 1) || FUN_03677D04())
        return;
    this->m_478 = 1;
    FUN_03677D58(this, arg);
    // ... +0x604 / +0x640 / +0x64A counters ...
    if (!EventMgr::isActive(EventMgr::sInstance) || this->m_53C != 0)   // 0x031CA674
        FUN_03677EF0(this);   // counts the effects down: +0x60C, +0x614..+0x628; at 0 the effect ends
    // <-- during Apparatus Storage the counters never drop; a source nearby resets its counter to 4 frames
    FUN_036781FC(this);
    FUN_036783E0(FUN_036782D0(this));
}
```

### Call path

```
terminal -> Demo043_0<EntryGyro_039_1> loading -> pause -> memory screen ends (0x02F115D4) -> events frozen
-> Link leaves PlayerEventStartWait -> Demo043_0 still "running" (EventMgr +0x175B0)
-> all other events refused (EventMgr::request 0x031C80B4)
```

---

## 4. Ragdoll Lock: a ragdoll nobody switches off

Source: RagdollLock.md, with ApparatusGlitch.md. The ragdoll stop, the glider switches, the glider move, the camera test,
the SensorForArea move and the spin request were checked in Ghidra.

**Root cause.** Link's ragdoll is a physics switch (`ctrl +0xB0`, bit 0x2000), not an AI state. `PlayerSlippingDown` turns it
on and should turn it off when it ends, except when Link is dead or being voided out: then it leaves the ragdoll on, because
the following death/void-out event will clean up. Here that event is refused, because another event counts as running. Link
eats, is alive again, and continues in normal states, and nobody is left to turn the ragdoll off.

### Decompiled code

**The skipped cleanup.**

```cpp
// 0x03349988  PlayerSlippingDown ends
void PlayerSlippingDown::leave() {
    auto* p = this->actor->vtable->m_40C(this->actor);     // player vtable (+0xE8) +0x40C
    if (p->vtable->m_1C4(p) && !p->vtable->m_1CC(p)) {     // alive and no void-out requested (RagdollLock.md)
        stopRagdoll(p->vtable->getCtrl(p));                // vtable +0x74 -> ctrl; 0x03359A44 (thunk)
        CharacterController* cc = getMainBody(this->actor);   // 0x037966A8
        u32 v = FUN_0344A538(cc, nullptr) ^ 1;
        FUN_0344A898(cc, &v);
        cc->setLinearVelocity(zero);                       // 0x0344AE90: the soul stops
    }
    // else  <-- BUG: leave it on; the event that follows is supposed to deal with it,
    //           but it is refused (EventMgr::request 0x031C80B4: an event is already running)
    if (CharacterController* cc = getMainBody(this->actor))
        FUN_0344A830(cc, p->vtable->m_28C(p));             // back to the standing form (§1)
}

// 0x03359A44  stop the ragdoll
void PlayerPhysicsController::stopRagdoll() {
    FUN_03485F68(this->rolling_body);                      // RollingBody out of the world
    FUN_03458474(this->m_1C);                              // the RollingBody <-> root bone joint removed
    FUN_0380FA5C(this->ragdoll, 2);
    this->flags &= 0xFFBF8F3F;                             // clears 0x004070C0: ragdoll, over, camera, spin ...
    s32 one = 1;  FUN_0344A898(this->cc, &one);
    this->m_D0 = 0.0f;
}
// Void-out request: PlayerNormal marks player +0x8E4 bit 0x100 and leaves PlayerSlippingDown (FUN_02D164E8)
// Eating: life >= 1, waiting states end; none touches the ragdoll (0x02D04760)
// Normal states (standing, walking, gliding) never look at the ragdoll switch
```

Everything that stops a ragdoll (seven): `PlayerSlippingDown` ending alive and not voiding out; the death action (only from
the game-over event); `PlayerHell` / `PlayerHellNoFade` (only from the void-out event); placing Link by force, e.g. a warp
(`FUN_02D66ABC`); starting a new ragdoll (stops the old one first); spinning too fast (`FUN_03359ABC`, the only one that
runs every frame regardless of state).

Each frame the physics controller picks one job, first that applies (`0x0335C590`, §1): climbing, shield surfing, sand
seal, ragdoll, normal. The AI is not asked, so Link can draw weapons and "walk" while limp, and shield surfing (which comes
before ragdoll) works while the ragdoll waits.

**The glider that speeds up without end.**

```cpp
// 0x0335D704  open the glider
void PlayerPhysicsController::openGlider(bool full) {
    if (full) this->flags |= 0x150000;
    else      this->flags = (this->flags & ~0x100000) | 0x50000;
    this->m_180 = this->m_190 = 0.0f;
}

// 0x0335D74C  close it
void PlayerPhysicsController::closeGlider() {
    FUN_0380FA5C(this->ragdoll, 2);
    FUN_0335D52C(this);
    this->flags &= 0xFFEAFFFF;                             // clears 0x150000
    this->m_E8 = this->m_EC = this->m_F0 = 0.0f;
}

// 0x0335D224  start the ragdoll with the camera bit: flags |= 0x40, then startRagdoll (0x0335C990, §2)

// 0x03359ABC  every ragdoll frame: the part before the spin check (§2) (trimmed)
void PlayerPhysicsController::ragdollFrame() {
    if (this->flags & 0x10000) {                           // glider open
        f32 step = *(f32*)(*0x1047C3D8 + 0x44);
        sead::Vector3f v;  FUN_0344A890(this->cc, &v);     // the soul's speed
        sead::Vector3f g = *(sead::Vector3f*)(*0x1047C3D8 + 0x28);   // the physics system's gravity
        sead::Vector3f move = v * step + g * step * (step - this->m_190);
        sead::Matrix34f m = *(sead::Matrix34f*)(this->m_7C + 0x34);  // the model's root matrix (ctrl +0x7C)
        m.translation += move;                              // "Link's (drawn) matrix + soul speed x frame"
        *(u8*)(this->m_7C + 0x7C) |= 1;
        *(sead::Matrix34f*)(this->m_7C + 0x34) = m;
        this->m_190 = step;
    }
    // normal glide: soul speed = glide speed -> puts him where the soul is about to be
    // <-- BUG (lock): soul speed = pull = gap x 30; x 1/30 s = the gap itself
    //     -> gap doubles every frame (21 m -> 2.9 km in 8 frames)
    // ... spin check (§2) ...
}
```

The ragdoll tick (`0x0335B3B0`, §2) pulls the soul to the ragdoll each frame. A normal ragdoll more than 3 m apart sets
`ctrl +0xB0` bit 0x80 ("over"), which `PlayerSlippingDown` reads to end. In the lock that state is gone: the bit is set,
unread, and the pull goes on. That the pull's speed is the one in the body at that moment is *likely*. With the shield
under his feet the surf job runs instead: no pull, stayed within 104.4 m/s. That `ctrl +0x7C` is his model (whose root
matrix is at `+0x34`) is *inferred* from PlayerSoul.md's model layout.

**The camera point.**

```cpp
// 0x02D32F64  is Link a ragdoll for the camera?
bool Player::isRagdollForCamera() {
    auto* ctrl = this->vtable->getCtrl(this);              // player vtable +0x844
    return (ctrl->flags & 0x40) || (ctrl->flags & 0x200);
}

// 0x02D4E254  Link's camera point (player +0x1268) every frame; the camera reads only this
//             (RagdollLock.md; the body was not re-opened here)
void updateCameraPoint() {
    if (!isRagdollForCamera()) {
        player->camera_point = playerPos() + smallFixedOffset();   // crouching, swimming, riding ...
        return;
    }
    sead::Vector3f wanted = rollingBody.position - playerPos();    // sideways only
    easeToward(player->eased_offset /* +0x1B34 */, wanted);        // limited step
    player->camera_point = playerPos() + player->eased_offset;
    player->camera_point.y = rollingBody.position.y;              // height at once, not eased
}
// Bit 0x40 turns on with the ragdoll (0x0335D224), off in stopRagdoll (0x03359A44), the routine the glitch skips.
// <-- so in the lock the camera always does the ragdoll case
// 0x02D4EFE4  Link's attention position (actor +0x28C): only copies the camera point (all seven instructions:
//             MenuToolDecomp.md §2)
```

Prompts whose area check has `FromPlayer` false test whether Link's attention point is inside an area on the object
(`AttCheckArea::check` `0x035D67F0`); with `FromPlayer` true the area is on Link. Other checks: `Line` (`0x035D65D8` →
`0x0339C0E0`), `Angle` (`0x035DB464`), `Screen` (`0x035D6778` → `0x03190100`); the first failure ends it (`0x035DFDA8`).
The code of each is in MenuToolDecomp.md §10.

**SensorForArea spinning.**

```cpp
// 0x02D62838  the only routine that moves SensorForArea (it hangs on no bone)
void Player::moveSensorForArea() {
    if (!(this->m_8DC & 0x4)) FUN_02D62744(this); else FUN_02D62650(this);
    if (this->physics /* +0x3A0 */) {
        auto* res = FUN_034BCBBC(this->physics, "AreaCheck");
        RigidBody* sensor = res ? FUN_034A9A10(res, "SensorForArea") : nullptr;
        if (sensor)
            FUN_0348A4BC(*(f32*)0x101E5534, sensor, &this->position /* +0x1238 */, false);
    }
}

// 0x0348A4BC  pull a body to a point: speed = (target - centre) / (step * k), like 0x0348B958 (§1)
void FUN_0348A4BC(f32 f, RigidBody* body, const sead::Vector3f* target, bool keep_spin) {
    // ... v computed as in 0x0348B958 ...
    motion(body)->vtable->m_5C(motion, &v);                 // linear velocity request
    if (!keep_spin)
        motion(body)->vtable->m_6C(motion, &zero);          // "spin 0" (0x10549DD0), never a direction
}

// 0x034A3BDC  motion accessor: angular velocity request
bool MotionAccessor::requestAngularVelocity(const sead::Vector3f& w) {
    if (|w - this->copy /* +0x38 */| within [0x102CB34C, 0x102CB350] on every axis)
        return false;                       // <-- BUG: compares with the game's copy, not the body:
                                            //     the copy says 0, so "spin 0" is never passed on
    this->copy = w;
    FUN_0349EC2C(this, 0x80);               // request flag 0x80: angular velocity queued
    return true;
}

// 0x040CCB88  Havok, every physics step: speed / spin sanity check (RotationBug.md, GlitchDecomp §11)
//   any component over 1,000,000 (0x1047FFF0 = 0x49742400) or not a number
//   -> linear and angular velocity reset to (1, 0, 0)    <-- emergency stop; 1 rad/s about X
```

What starts it: Link's position ran away and the sensor was told to follow (45 km in one frame, 1.35 million m/s), so the
engine reset it to (1, 0, 0). The spin is never requested, so it stays.

What ends it: loading a save in Apparatus Storage. Freezing an actor's bodies (`FUN_0348D708`) keeps the body's real speed
and spin; release (`FUN_034A4FA0`) re-requests them, so the real (1, 0, 0) passes and next frame "spin 0" also differs from
the copy and gets through. A normal load puts Link to sleep and places him again, discarding kept values (`FUN_034C044C`,
`FUN_034A5150` sets them to 0). Note: `FUN_034A5150` is not a function in the Wii U 1.5 Ghidra pull; the address is not a
function entry and is not inside any defined function. That the sleep discards them, and the stuck event prevents it, is
*likely*.

### Call path

```
PlayerSlippingDown (ragdoll on, 0x0335C990) -> BottomTag -> void-out requested, leave (FUN_02D164E8)
-> PlayerSlippingDown::leave (0x03349988): dead or void-out -> ragdoll left on
-> void-out / death event refused (0x031C80B4) -> eat -> normal states, ragdoll still on
```

---

## 5. Horse Moon Jump: Link on two horses at once

Source: MoonJumpGlitch.md, with PlayerSoul.md. `HorseRiddenAI`'s start, the tie, the get-off, the partner swap, the mount
step and the fall check were checked in Ghidra; the event script is from the event flows.

**Root cause.** The Mounted Archery mini game ends by putting Link on his registered horse, and only gets him off his
current horse if it thinks he is not on his registered horse. While he tames a wild horse, the registered horse is still
the last ridden, so the get-off is skipped and he is put on the registered horse while still on the wild one. Everything
after is a leftover of the wild horse that nothing cleans up: the model stays on the wild horse, and the stuck saddle
disables the ground check: mid-air jumps, a frozen respawn and save point, and MJWW (MoonJump Wrong Warp), where every
save is sent back to the place saved before a medallion warp.

### Key structs & offsets

```cpp
// Ride link (player +0x1F74): see section 0
// player +0x328  bind in use; 0 = model follows his position. While set, the ground check does not run
// player +0x68   the actor he is updated after (partner); +0x6C the one updated after him, +0x70 the request
// player +0x1D14 respawn point; +0x1D20 the copy that is saved
// player +0x1170 one forced point (position +0x1174, angle +0x1180)
// Ride data (horse vtable +0x41C): +0x0 flags (0x800 wild nature, 0x200 set while it bucks);
//   +0x100 low byte rider (0 none, 1 Link, 2 enemy, 3 NPC), 0x400 being tamed; +0x108 bit 0   (Code: 0x032D9714)
// HorseMgr *0x1046D780: +0x10 registered horse, +0x1C horse ridden last; +0x180 u16 state bits
// Warp manager *0x104698F8: +0x37E old save place pending; +0x380 position, +0x38C map type, +0x3D8 map name, +0x424 angle
```

### Decompiled code (and event scripts)

**"Last ridden" is set late for a wild horse.**

```cpp
// 0x032D9714  HorseRiddenAI::enter (trimmed)
void HorseRiddenAI::enter() {
    RideData* d = horse->vtable->getRideData(horse);       // vtable (+0xE8) +0x41C
    if (d == nullptr) { FUN_030EA2E0(this); return; }
    if (d->vtable->m_164(d)) atomic_or(&d->flags, 0x200); else atomic_and(&d->flags, ~0x200);
    FUN_0331E314(&d->m_100);                               // her A prompts Ride, Ride2, JumpRide off
    switch (d->m_100 & 0xFF) {                             // the rider
    case 0: FUN_030EA2E0(this); break;
    case 1:                                                // Link
        if (d->m_108 & 1) { /* ... */ changeChild(0x102AA508); }
        else if (!(d->m_100 & 0x400)) {                    // not being tamed
            HorseMgr::setLastRidden(*0x1046D780, horse, 1);     // 0x03317400: at once
            changeChild(0x102AA500);
        } else {                                           // being tamed
            if (!(d->flags & 0x800))                       // not wild by nature
                HorseMgr::setLastRidden(*0x1046D780, horse, 1);
            changeChild(0x102AA518);                       // <-- a wild horse: only when the taming succeeds
        }
        break;
    case 2: /* enemy: child with "CanEscape" */ break;
    case 3: /* NPC */ break;
    }
}
```

`HorseRiddenAI::calc` (`0x032D9AB4`) sets the last ridden horse when the taming succeeds (MoonJumpGlitch.md; not
re-opened here). `Horse_Is_LastRidden_Owned` should mean "registered (`+0x10`) == last ridden (`+0x1C`)". The HorseMgr
update `0x03310B90` writes its horse flags from bits of its own state word `+0x180`, through flag handles kept at
`+0x13C`, `+0x140`, …, so the comparison is not visible there. A static search found only one reference to the flag's
string (`0x101F55B0`) and handle (`0x10465258`): the handle's start-up init inside `FUN_02DE6BF4`, at `0x02DF1C08`.
While a wild horse (nature 2) is being tamed the flag stays on. With nature 0 it turns off as soon as Link lands, and the
glitch fails.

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

**Two horses.** `Demo_RideHorse` goes `FUN_032D5DA0` → `FUN_033053BC` → `0x03305188`:

```cpp
// 0x03305188  RideLink: tie to a horse
bool RideLink::attach(Rideable* horse, bool quiet) {
    FUN_030E0FAC(horse);
    if (horse->m_4 == 0 || !this->vtable->m_2C(this, horse))   // ride-link vtable (+0x1C) +0x2C: sets the handle
        return false;
    this->flags = (this->flags & 0xFFCD) | 1;                    // riding
    // <-- BUG: never checks that he is already on a horse: the wild horse's handle is simply replaced
    if (!quiet) {
        FUN_030E58B0(horse, this->player, 0);                    // the horse's rider becomes Link
        s32 st = 3;  FUN_0344A898(getMainBody(this->player), &st);
        // ... physics FUN_034C44A4, a constraint from player vtable +0x16C kept at +0x4, +0x14 = FUN_030E16F8(horse)
    }
    return true;
}
// Each horse's rider mark (ride data +0x100) and its own link to its rider stay "Link" on both.

// 0x0330556C  RideLink: untie (getting off), trimmed
void RideLink::detach() {
    this->vtable->m_34(this);
    Actor* horse = FUN_0378DE50(&this->handle /* +0x8 */, this->player);   // null if Link may not touch it now
    if (horse && (auto* ride = horse->vtable->m_42C(horse)))
        FUN_0331E24C(ride, 0, ...);                          // her rider type cleared
    horse = FUN_0378DE50(&this->handle, this->player);
    if (FUN_0378AF6C(this->player) == horse)                // only if his partner is the horse he leaves
        FUN_0378B1F0(this->player, 0);                       // release the partner tie
    FUN_0378DA14(&this->handle);
    this->flags &= ~1;                                       // riding off
    // ... his body: state 1, speed and spin 0 (0x0344AE90, 0x0344AFC8); physics; constraint +0x4 released ...
    this->m_14 = 0;
}
```

Why he cannot mount the registered horse again: before clearing her rider mark and link, the get-off asks whether Link may
touch her (`FUN_0378DE50` → `FUN_0378F2D4`). The answer is no, because he is still tied to the wild horse, so both steps are
skipped. Her `HorseRiddenAI` turns her A prompts `Ride`, `Ride2`, `JumpRide` off when it starts (`FUN_0331E314`, above) and
on when it ends (`FUN_0331E264`), which needs no rider (`0x032D9AB4`). A horse with a rider does not accept a new one
(`FUN_0331DFAC`).

**The model stays on the wild horse.**

```cpp
// 0x02D470A8  mounting (trimmed)
bool RideLink::onMount(Rideable* horse) {
    // refused while any of the 4 equipment slots (player +0xFC +0x10, 8 bytes apart) holds one of two named items
    if (!FUN_02AFB36C(this, horse) || !FUN_030E1470(horse)) return false;
    // ... the horse's own check (vtable +0x3C); a "HorseRide (Owned / ByPlayer / ByEnemy / ByNPC)" report ...
    this->bind_marks &= ~0x1;                              // marked "not bound"
    // leaves player +0x328 and the old saddle joint in place
    FUN_0335D52C(this->player->vtable->m_83C(this->player));   // the physics controller
    return true;
}
```

The bind and joint step `0x02D4775C` (§1) binds again only while the mark says "not bound". It quits when it cannot read
the horse: `FUN_0378DE50` → `FUN_0378F2D4`. That fails here because Epona is not his partner. Getting off (`0x02D474F0`,
§0) clears `+0x328` only while the mark says "bound", so `+0x328` is not cleared.

```cpp
// 0x0378B8CC  link two processes: `child` is updated after `parent` (one partner each way)
void FUN_0378B8CC(BaseProc* parent, BaseProc* child, u32, u8 flag) {
    if (child == nullptr) return;
    if (parent->m_6C != nullptr) return;                   // the parent already has a child
    if (child->m_68 != nullptr) return;                    // 0x0378B8E0 area: <-- request for Epona dropped
    if (parent->state == 3 || (parent->state_flags & 1)) return;
    if (child->state == 3 || (child->state_flags & 1)) return;
    parent->m_6C = child;
    child->m_68 = parent;
    parent->m_57 = flag;
}
// 0x0378B094  calc-parent request: child +0x70 = parent, state flag 8 (§0)
```

One partner at a time: landing on the wild horse ties Link to it; `Demo_RideHorse` asks for a tie to Epona and is dropped;
the bind step then cannot read Epona; getting off releases the tie only if the partner is the horse he gets off
(`0x0330556C`, above), and it is the wild horse. The tie goes when the wild horse unloads; `+0x328` stays set.

`Body` and `AtkPlayerBody` follow `Spine_1` (with the model, on the wild horse); `TgtChemical` and `SensorForArea` follow no
bone (with Link's main body; `SensorForArea` is pulled to his position each frame, §4). Shield surfing moves him because
the surf has its own body, `SurfingCharacter`.

**The moon jump.**

```cpp
// PlayerNormal (FUN_02D164E8), the fall check around 0x02D19894 (trimmed): stay standing / walking unless all hold
if (!(p->m_8DC & (0x2 | 0x40 | 0x80 | 0x400 | 0x4000000))
    && !(p->m_8E0 & (0x10000 | 0x200000 | 0x800000))
    && !(p->m_8DC & 0x80000)                              // ragdoll
    && !p->vtable->m_58C(p)) {                            // riding
    if (!(p->m_1E7C & (0x8 | 0x10))                       // frozen, shocked (u16)
        && !(p->m_8EC & 0x1)                              // <-- standing on something: the one that stays on
        && !(p->m_894 & 0x10000) && !(p->m_844 & 0x100000)) {
        // a ray straight down from his position (+0x1238), DAT_101E03A4 up and down (FUN_02D85374) -> falling
    }
}

// 0x02D1068C  jump: from standing or walking; checks button, braking animation, two state bits, but NOT the ground

// 0x02AF5CD8  Link's update (MoonJumpGlitch.md; not re-opened here)
//   if (player->saddle_bind == nullptr)   groundCheck();   // FUN_02D4A4D0 (vtable +0x50C): clears the standing
//                                                          // bit, sets it if ground
//   <-- with the bind stuck this never runs
// PlayerMove (FUN_02CB3180) sets the standing bit itself when it starts (0x02CB3284)
// -> get the saddle stuck, then take one step: every jump press works in mid-air
```

**Respawn / save point.** The full code of `0x02D635FC` and `0x02D633B8` is in MenuToolDecomp.md §5. What matters here:

```cpp
// 0x02D635FC  every frame, keeps player +0x1D14 (summary of the real code)
//   blocked: +0x854 bit 0x20000000, +0x8E0 bit 0x100, +0x844 bit 0x400000, PSavePosNotUpdate (0x02E1A810),
//            a WorldMgr check, +0x8DC bit 0x80000 (ragdoll), +0x8D4 bit 0x8, off the ground (+0x8D4 bit 0x200 clear)
//            and not riding (vtable +0x58C), or a "no update" cell of the map grid (*0x1046D688)
//   not blocked: warp manager +0x37E = 0 (the pending old place is dropped), then
//       on foot:  +0x1D14 = his position (+0x1238), kept in a moving platform's space too
//       riding:   a ray down from the horse on frames both its foot checks pass, or the horse's contact point
//       then the save point is written (0x02D633B8)
//   blocked:  off the ground on a platform, re-placed from the platform's space; while +0x37E is set, the old
//             place is written into the save (MJWW, below)
```

#### MJWW (MoonJump Wrong Warp)

**What it is.** After a Travel Medallion warp made in the moon-jump state, every save — including every save loaded
afterwards, in any slot — is rewritten to the place you saved at *before* the warp, map included. Run 1 had saved in the
Final Trial, so every save went to the Final Trial; run 2 had saved in a shrine, so it went to the shrine. Nothing about
it is specific to one map. It lasts until Link counts as grounded once, the game is closed, or another medallion warp
is made.

**The flag handles** it touches (`.data` words filled at start-up by `FUN_02DE6BF4`, `0xFFFFFFFF` in the file; checked
by following each name getter to the store after it):

| Handle | Flag | Get / set |
|---|---|---|
| `0x10467704` | `PlayerSavePos` | `0x02E1A4D0` / `0x02E1A4E0` |
| `0x1046770C` | `PlayerSavePosMapName` (string `0x10205538`, stored at `0x02E10074`) | `0x02E1A510` / `0x02E1A520` |
| `0x10467710` | `PlayerSavePosMapType` (string `0x10205550`, stored at `0x02E100AC`) | `0x02E1A530` / `0x02E1A540` |
| `0x10467AB8` | `WarpDLC_DestPos` (string `0x101F0CA8`, stored at `0x02E133DC`) | `0x02E1AE4C` / `0x02E1AE5C` |

`PlayerSavePosAngleYDegree` is read with `0x02E1A4F0` and written with `0x02E1A500`. (`0x02E164D8` reads a vec3 flag
by handle and `0x02E165A4` writes one.)

**Step 1, the medallion is chosen: the old place is copied.** The warp is a scene change. `0x02139DB8` picks the event
that plays after the load; it is where the copy is made.

```cpp
// 0x02139DB8  choose the event that plays after a scene change (trimmed to the medallion branch)
void FUN_02139DB8(DemoChangeScene* self, const SafeString* map, const SafeString* start_pos) {
    if (self->evfl_name /* +0x14 */ != "") { FUN_02C2D878(&self->evfl_name, &self->entry_name); return; }
    if (map starts with "MainFieldDungeon/" && start_pos == "Entrance_1") { FUN_02C2D878(..., "Remains"); return; }
    if (map contains "/WarpIcon") {                         // the Travel Medallion
        WarpMgr* w = *(WarpMgr**)0x104698F8;
        if (!*(u8*)0x10463ED1) {                            // the save is not in an AocField map
            FUN_02E1A4D0(&w->pos /* +0x380 */, 0);          // <-- PlayerSavePos: where you last saved
            w->map_type /* +0x38C */ = getString(0x02E1A530);  // PlayerSavePosMapType, e.g. "MainFieldDungeon"
            w->map_name /* +0x3D8 */ = getString(0x02E1A510);  // PlayerSavePosMapName, e.g. "FinalTrial"
            w->angle    /* +0x424 */ = FUN_02E1A4F0(0);     // PlayerSavePosAngleYDegree
        } else {                                            // Trial of the Sword: you cannot save in there
            FUN_02DA8D70(*0x10463F64, "MasterSword", &spot, "MainField");   // the Master Sword's StartPos
            w->pos = spot.pos;  w->map_type = "MainField";  w->map_name = "F-2";  w->angle = spot.angle;
        }
        FUN_02C2D878(&self->evfl_name, "WarpMarker");       // after the load: Demo005_1<WarpMarker>
        return;
    }
    // ... "Clear_Remains" / "StartPos_Tower" / "StartPos_CDungeon" -> CDungeonSP / CDungeon_Tower / Field ...
}
```

**Step 2, arrival: pending is set.** `Demo005_1<WarpMarker>` runs after the load. On the first frame it plays, its flow
player marks the warp manager:

```cpp
// 0x02DD4918  flow player, phase 3 ("Playing"): first frame (trimmed to the medallion part)
if (flow->name == "Demo005_1" /* 0x101ED310 */ && flow->entry /* +0x54 */ == "WarpMarker") {
    for (Actor* a : flow->actors /* +0xE8 */) {
        if (a->name != "GameROMPlayer") continue;
        sead::Vector3f p = { a->mMtx.m[0][3], a->mMtx.m[1][3], a->mMtx.m[2][3] };   // +0x204 / +0x214 / +0x224
        FUN_02E1AE5C(&p, 0);                              // WarpDLC_DestPos = where Link arrived
        FUN_02EA24E0(*0x104698F8, &p);                     // an effect at that point (MainField only)
        *(u8*)(*0x104698F8 + 0x37E) = 1;                   // <-- pending: the old place is still the save
    }
}
```

**Step 3, every frame while it is pending and the save point is blocked: the old place is written back.**

```cpp
// 0x02D635FC  the blocked path (the end of the function)
if (*(u8*)(*0x104698F8 + 0x37E)) {
    WarpMgr* w = *(WarpMgr**)0x104698F8;
    FUN_02E1A4E0(&w->pos, 0);          // PlayerSavePos            <- the old place
    FUN_02E1A500(w->angle, 0);         // PlayerSavePosAngleYDegree
    FUN_02E1A540(&w->map_type, 0);     // PlayerSavePosMapType     <- e.g. MainFieldDungeon
    FUN_02E1A520(&w->map_name, 0);     // PlayerSavePosMapName     <- e.g. FinalTrial
    FUN_02E1AE4C(&this->m_1D14, 0);    // his respawn point (+0x1D14) <- WarpDLC_DestPos (read)
}
```

**Step 4, the first unblocked frame: pending is dropped.** The not-blocked path of `0x02D635FC` begins with
`*(u8*)(*0x104698F8 + 0x37E) = 0`. Normally that is a moment after landing. In the moon-jump state it never comes: he
is neither riding nor "on the ground", because the ground check does not run while `+0x328` is set (above). So step 3
runs every frame for good.

Why each part of what was seen follows from this:

- **Only the Travel Medallion:** only `Demo005_1<WarpMarker>` sets the byte.
- **It spreads to every save loaded afterwards:** the warp manager (`*0x104698F8`) is made once and is not part of a
  save, so loading or starting a new game leaves `+0x37E` set; step 3 overwrites the loaded save's place on its first
  blocked frame. A file saved after that holds the wrong place; the other files are only wrong once loaded.
- **Closing the game ends it:** the manager is made again at start-up.
- **Mounting ends it:** riding unblocks `0x02D635FC`, which drops the byte.
- **Another medallion warp replaces the place:** step 1 copies again (run 2's shrine replaced run 1's Final Trial).
- **The respawn point can become (0, 0, 0):** step 3 sets it *from* `WarpDLC_DestPos`, which is part of a save; a save
  that never placed a medallion has (0, 0, 0) there.
- **From the Trial of the Sword every save goes to the Master Sword (F-2):** the `0x10463ED1` branch of step 1.

Other events with `Demo_RideHorse`: `MiniGame_HorseRace` finish (no get-off, no check; softlock if he lands after the event
started), `OldKorok_Help` (Hestu; cycle removed by `vanish_motorcycle`), `Find_Impa` guard talk (works from a bucking wild
horse), `HyruleCastle` `BeastGanonBattleReady` (`Demo_RideHorseForEvent` ties him only if not riding, `FUN_032D63D0`).

---

## 6. Locked State: Link leaves the saddle without getting off

Source: LockedState.md. The riding state's leave, `PlayerIce`'s start, the ride link update and the step test were checked
in Ghidra.

**Root cause.** Mounting ties Link to the mount (the ride link) and takes his physics body out of the world. Both are
undone in one place, when `PlayerRideHorse` ends, and that code skips both while an event is active, assuming he will go
back to riding afterwards. If Link is frozen in those same frames, the freeze ends the riding state instead, and nothing
sends him back. He is on foot for his actions, but still tied to the mount and without a physics body.

### Decompiled code

```cpp
// 0x02D29AFC  PlayerRideHorse::leave (trimmed)
void PlayerRideHorse::leave() {
    // ... player flags reset (+0x83C, +0x840, +0x844, +0x848, +0x8E0 |= 0x200), Attention reset, camera ...
    // ... his current action DamageS / WeaponThrow / Cut*HorseRide: an extra step (FUN_02D4B3D4) ...
    RideLink* link = &player->ride_link;                     // +0x1F74; flags at +0x1F8C = link +0x18
    if (!(link->flags & 1)) {                                // not riding
        FUN_0344A064(getMainBody(player));                   // body back into the world
        return;
    }
    // ... his position (+0x1238) is set from the saddle bone ...
    bool lost_woods = /* the running flow is DarkWoods<EntryPoint0> (FUN_031CB9EC) */;
    bool seal_race  = *0x104637C0 && (*0x104637C0)->m_FF && FUN_02A32E08(*0x104637C0, player);
    bool alive      = *player->vtable->getLife(player) > 0;  // vtable +0x2BC
    if (seal_race || lost_woods || (!FUN_02DDF554() /* no event running */ && alive)) {
        link->detach();                                      // 0x0330556C: riding bit off, the mount told (§5)
        CharacterController* cc = getMainBody(player);
        cc->setLinearVelocity(player->mVelocity * *(f32*)0x101E16F0);   // his speed back on the body (x30)
        if (seal_race) cc->setLinearVelocity(zero);
        FUN_0344A064(cc);                                    // body back into the physics world
        player->m_850 |= 8;
        // ...
    } else {                                                 // an event is running, or he is dead
        atomic_or(&mount->vtable->getRide(mount)->m_8, 2);   // the mount's ride object +0x8 |= 2 (vtable +0x42C)
        if (!alive)
            FUN_0344A064(getMainBody(player));               // dead: body back
        // <-- BUG: alive -> nothing else happens: still tied, body still out of the world
    }
    // ... FUN_02DA33B0, +0x19F0, the physics controller (vtable +0x83C) told his position ...
}

// 0x0344A064  put the character body back into the world (not while the alternative body is in use)
void CharacterController::addToWorld() {
    if ((this->m_E8 >> 16) & 1) return;
    FUN_03485E4C(this->body /* +0x4 */);
}

// 0x02C9E50C  PlayerIce::enter (trimmed)
void PlayerIce::enter() {
    // ...
    if (!FUN_02D8E888(player)) {                             // 0 only when life <= 0 and no revival (vtable +0xB4C, +0xA74)
        player->m_8E0 |= 0x100;
        if (player->vtable->m_58C(player)) {                 // riding
            player->ride_link.detach();                      // 0x0330556C
            getMainBody(player)->setLinearVelocity(player->mVelocity * k);
            player->m_850 |= 8;
        }
    }
    // <-- alive: the ride link stays, and the body is never put back (no FUN_0344A064 here)
    // ...
}
```

Sequence: mount attaches the ride link (`0x03305188`, §5) and `PlayerRideHorse` removes the body from the world
(`FUN_02D225F4` → `FUN_0344A078` → `FUN_03485F68`); the sign's event becomes active; the freeze makes `PlayerNormal`
switch from riding to `PlayerIce` (`FUN_02D164E8`, at `0x02D176CC`); the leave skips getting off; after the thaw normal
states never put the body back. For a normal event the skip is right: when `PlayerNormal` starts again (`FUN_02D0A9A8`)
it finds the riding bit and returns to riding. `PlayerIce` has no such check. It needs a mount because on foot the wait
for an event is `PlayerEventStartWait`, during which `PlayerNormal` returns before looking at freezing.

**Why he behaves as he does.**

```cpp
// 0x03449CB8  may the character controller step?
bool CharacterController::isInWorld() {
    return FUN_03485C18(this->body /* +0x4 */);           // RigidBody +0x50 bit 0x8: in the physics world
    // <-- body out of the world: the step returns early, walking / jumping / gliding cannot move him
}
// Shield surfing moves him: driven by its own rigid body, SurfingCharacter
// 0x02D1FD28  mount check in PlayerNormal: refuses while the riding bit is set

// 0x03305818  RideLink::update (trimmed)
void RideLink::update() {
    if (!FUN_0378DA88(&this->handle)) {                    // the mount is gone
        if (this->flags & 1) { this->flags &= 0xFFCF;  this->detach(); }   // untied ...
        // ... bits 0x10 / 0x20: physics FUN_034C44A4 ...
        // <-- ... but nothing puts the body back (no FUN_0344A064)
    } else if (!(this->flags & 2)) {
        // the mount's ride object learns its rider once (FUN_0331E24C), flags |= 2
    }
    // ...
}
```

While tied, his position (actor `+0x1F8`) stays on the mount; the surf board goes wherever he surfs. The Master Cycle's
riding action `MotorcycleRiddenByPlayer` (calc `0x02084F30`) reads his stick and buttons itself (player `+0x1298`).
Invisible model (*likely, not confirmed*): `FUN_02C06E80` (updatePlayerAlpha) sets opacity from depth measured by
`FUN_02C06680` from Link's position, not his model; opacity is the product of `+0x334`, `+0x338`, `+0x33C` (`FUN_037B1394`).
Other ways in (not tried): shock (`PlayerElectric`, `FUN_02C89550`), heavy hit (`PlayerLargeDamage`, `FUN_02CA9AE0`),
`PlayerLaunch` (`FUN_02CAD904`, condition not decoded).

---
## 7. Horse Slide: the ledge guard's push-back plane outlives a ride

Source: HorseSlide.md, with botw-port.md Round 32. Arming, the step's skip test and the step's end were checked in
Ghidra; the push itself (inside the 100 KB controller step) is from HorseSlide.md.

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
// cc: +0x1C plane block; FUN_0344BF90(cc) -> its ground material word (floor code bits 10-14; 12 = NoPreventFall);
//     +0xE4 u16 / +0xE8 step flags; +0xFC u8 step pending (0 = none); +0x1E0 active shape
```

### Pointer chain

```
0x10463F38 -> player info -> player (info +0x30, vtable 0x101E5FFC) -> ctrl (*(player +0x1328))
           -> cc (ctrl +0x8) -> plane block (cc +0x1C)
```

### Decompiled code

**Arm.** The player update `0x02D61180` sets or clears ctrl bit `0x400` each frame from `FUN_02D60824` (the guard), then
calls:

```cpp
// 0x0335A008  arm the ledge plane
void PlayerPhysicsController::updateLedgePlane() {
    u32 f = this->flags;                                       // +0xB0
    if (!(f & 0x1)) return;                                    // controller enabled
    if (((*FUN_0344BF90(this->cc) >> 10) & 0x1F) == 12) return;   // floor code NoPreventFall
    if (!(f & 0x400)) return;                                  // guard applies this frame
    GroundCheck* g = this->ground_check;                       // +0x74
    if (!(g->m_1B8 & 0x2) && !(g->m_1B8 & 0x800)) return;      // not at an edge
    sead::Vector3f point = g->m_170;
    sead::Vector3f normal = -g->m_17C;
    FUN_0344F078(this->cc, &point, &normal);
}

// 0x0344F078  CharacterController: set the plane
void CharacterController::setLedgePlane(const sead::Vector3f* point, const sead::Vector3f* normal) {
    PlaneBlock* p = this->m_1C;
    p->armed = 1;
    p->point = *point;
    p->normal = *normal;
}
```

Guard on (`FUN_02D60824`, HorseSlide.md), each frame: with ZL, ZL held and none of player `+0x8E0` bit `0x80000`,
RuneMgr `+0x4C` bit `0x20`, player `+0x840` bit `0x2000`, player `+0x83C` bit `0x2`; without ZL, any of player `+0x8E0`
bit `0x80000` or RuneMgr `+0x4C` bit `0x20`; player `+0x840` bit `0x100` with `+0x901 == 0`; player `+0x19B0` 3 or 4; a
bow animation (`FUN_02D8A680`); rune 4's check (`FUN_02D33B84`) with `FUN_02D35A20`; held item (`+0x91C`) =
`Item_Magnetglove`.

**Use.**

```cpp
// 0x0344CECC  controller step (first part as Ghidra has it; the rest trimmed)
s32 CharacterController::step() {
    this->m_E4 &= ~0x8;
    if (FUN_037FFEC8(*0x1047C3D8)                              // physics world paused
        || !this->isInWorld()                                  // 0x03449CB8: body out of the world (§6)
        || (this->m_E8 & 0x4)) {
        this->m_E4 |= 0x8;  return 0;                          // <-- riding lands here: skipped, plane kept
    }
    if ((this->m_E4 & 0x2) || ((this->m_E4 & 0x1) && !(this->m_E4 & 0x20) && !(this->m_E8 & 0x80))) {
        this->m_E4 |= 0x8;  return 0;
    }
    if (FUN_0344BC68(this)) { this->m_E4 |= 0x8;  FUN_034905A8(this->body, 1);  return 1; }
    // ...
    PlaneBlock* p = this->m_1C;
    if (p->armed) {
        // HorseSlide.md: past = radius - signed distance of Link's capsule to the plane; if past > 0 his velocity
        // along p->normal is set from it (metres past + radius, per second); not traced line by line here
    }
    // ... end: FUN_0345282C -> FUN_0345234C adds the plane as a contact only if cc [+0x8] +0xE4 bit 0x800
    //     and Link is close to it ...
}
```

**Clear.**

```cpp
// 0x0344DF94  finish the controller step (via FUN_037A6EC4, top of the next frame) (trimmed)
bool CharacterController::finishStep() {
    if (FUN_03485BE0(this->body)) this->m_E4 &= ~0x1; else this->m_E4 |= 0x1;
    if ((this->m_E4 & 0x8)                                     // the step was skipped
        || !this->isInWorld()                                  // 0x03449CB8
        || (this->m_E8 & 0x4)
        || (this->m_E4 & 0x2)
        || this->m_FC == 0                                     // no step pending
        || ((this->m_E4 & 0x1) && !(this->m_E4 & 0x20) && !(this->m_E8 & 0x80))) {
        FUN_034905A8(this->body, 1);
        return false;
    }
    this->m_FC = 0;
    // ... integrate Link's body: its velocity (FUN_03488AEC), the step's result, the controller's own speed ...
    this->m_1C->armed = 0;                                     // <-- the ONLY place the plane is cleared
    this->m_E4 = (this->m_E4 & ~0x20) | 0x10;
    return true;
}
```

cc `+0xE4` values seen: `3C00`/`3C20` on foot (step runs); `3C29` riding (mount, ride, dismount; skipped);
`3C18`/`3C38`/`3C08`/`3C10` paused; `3C00` during a load (physics update paused). Meanings of individual bits are inferred.

**Why the ride keeps it.** On the frame Link leaves the ground for the horse the guard still applies, so the plane is armed;
then cc `+0xE4` = `3C29` and the step returns before clearing. Back on foot, the first step finds him far past, sets the
velocity and clears it: one kick along the normal, toward the plane through the mount point, capped near 104.4 m/s (the
soul's own limit, §2).

**Why one more step runs when the game pauses.** Frame N, Link's calc: `0x0344CECC` uses the plane and marks a step
pending (`+0xFC`). Top of frame N+1: `FUN_037A6EC4` calls `0x0344DF94` before its paused-actor check, so a pending step
still finishes and clears the plane. At the dismount's end frame N's `0x0344CECC` was itself skipped (`3C29`): nothing
pending, so the plane survives pause, warp and load. Player and controller objects are unchanged across warps.

**Why a jump loses the protection but a mount keeps it.** A normal jump's next normal step uses and clears the plane; a
mount takes Link's body out of the world (§6), so the step skips (`3C29`).

---

## 8. Shield-surf skew (snap) glitch

Source: SkewGlitch.md, with botw-port.md Rounds 21 to 27. The surf object's creation, layout and per-frame tick were
checked in Ghidra. The put-away and the event that applies the snap are still from logs and not traced.

**Root cause.** The shield surf runs on its own Havok rigid body, SurfingCharacter. A put-away freezes it without clearing
its angular velocity, so an early put-away on a slope freezes in the board's pitch rate, which lasts indefinitely because
damping acts only while the body steps. Each later surf start, end or put-away steps the board, integrating the stored spin
into a rotation |ω|·dt; the surf pose takes it and Link's matrix copies it the same frame: the snap. Second, smaller
carrier: the surf object's stored pose (`+0x18`).

### Key structs & offsets

```cpp
struct SurfObject {                        // ctrl +0x6C, 0x148 bytes, vtable 0x102B516C
    /* +0x004 */ ksys::phys::RigidBody* surfing_body;       // "SurfingBody" (its +0x50 |= 0x200 at creation)
    /* +0x008 */ ksys::phys::RigidBody* surfing_character;  // "SurfingCharacter"
    /* +0x014 */ CharacterController*   cc;                 // Link's
    /* +0x018 */ sead::Matrix34f stored_pose;   // identity at construction; up axis (column 2) = stored tilt
    /* +0x054 */ f32  m_54;                     // drops each tick to a floor, passed to both bodies (FUN_0348CFA4)
    /* +0x058 */ s32  state;                    // -2 at construction; -2 / 1 around a start or end (logs)
    /* +0x05C */ u32  flags;                    // see below
    /* +0x070 */ sead::Matrix34f body_transform; // identity at construction
    /* +0x0B8 */ void* m_B8;                    // FUN_034598AC(SurfingBody, cc shape), made by the creator
    /* +0x0BC */ sead::Vector3f ground_normal;  // under the shield, written by 0x0335E468
    /* +0x0C8 */ sead::Vector3f board_up;       // follows +0xBC; both start as the vector at 0x10549DE8 (up)
    /* +0x128 */ s32  probe_frames;             // counts tick frames while bit 0x100 is set
};

// +0x5C flags, as the code uses them:
//   0x001  the surf tick runs (0x03361D94 returns at once without it). Logs saw it on surf start / end / put-away frames
//   0x002  ground under the shield within 75 deg of up (0x0335E468; the log reading was "shield out")
//   0x004, 0x020  set or cleared by 0x0335E468
//   0x100  logs: set while frozen after a put-away. Code: while set, the tick sweeps the cc's shape each frame;
//          a hit sets 0x200; no hit after the first frames sets the cc's mode to 6 (FUN_0344BACC) and clears 0x100
//   0x200  the sweep hit: the tick stops running

// SurfingCharacter Havok body (hkpMotion based at +0x2FC)        (SkewGlitch.md; not re-checked here)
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
0x10463F38 -> player info -> player (info +0x30) -> physics controller (*(player +0x1328), FUN_03359438)
  -> surf object (controller +0x6C) -> SurfingCharacter ksys RigidBody (surf object +0x8)
  -> Havok body (RigidBody +0x4; hkpRigidBody at +0x21C; motion at +0x2FC)
```

### Decompiled code

```cpp
// 0x0335E1A4  create the surf object (trimmed)
SurfObject* createSurfObject(PhysicsSetup* setup, Heap* heap) {
    auto* player_set = setup->getRigidBodySet("Player");                 // FUN_034BCBBC
    // ... "Surfing" / "SurfingBody" looked up in the setup's lists ...
    SurfObject* s = new (heap) SurfObject(player_set->get("SurfingBody"),          // FUN_034A9A10
                                          player_set->get("SurfingCharacter"),
                                          /*...*/, setup->m_50 /* cc */);          // 0x0335DCA4
    atomic_or(&s->surfing_body->m_50, 0x200);
    s->m_B8 = FUN_034598AC(s->surfing_body, s->cc->shape());
    return s;
}

// 0x03361D94  surf tick (called from FUN_02CCCFA8) (trimmed)
void SurfObject::tick(Controller* ctrl, u32 arg) {
    if (!(this->flags & 0x1) || (this->flags & 0x200)) return;
    SurfFrame f = {};                                    // identity poses
    this->update(&f, ctrl);                              // 0x0335E468: ground normal +0xBC, flags 0x2/0x4/0x20
    FUN_0335FA34(this, &f);
    FUN_0335FBD0(this);
    this->m_54 = max(this->m_54 - k, floor);             // k at 0x102B50EC, floor at 0x1046DC78
    FUN_0348CFA4(this->surfing_body, this->m_54);
    FUN_0348CFA4(this->surfing_character, this->m_54);
    // ... a per-body value from 0x1046DC70 (on ground, bit 0x2) or 0x1046DC74 (in the air) ...
    // ... gravity * m_54 * dt added to +0x48; on-ground / in-air paths (FUN_0335FCE0 / FUN_033607E0, FUN_033609B0) ...
    // ... velocity for both bodies (FUN_03489708) ...
    if (this->cc->isInWorld()) {                         // 0x03449CB8
        // ... cc pose and velocity from the board (FUN_0344AFC8, FUN_0344AE90) ...
        if (this->flags & 0x100) {
            if (this->probe_frames != 0) {
                // sweep the cc's shape (FUN_034CC1F8 ... FUN_034CC2CC)
                if (hit) this->flags |= 0x200;
                else if (this->probe_frames > 1) { FUN_0344BACC(this->cc, 6); this->flags &= ~0x100; }
            }
            this->probe_frames++;
        }
    }
    // ... FUN_0336113C, FUN_033615A0, FUN_03361AC4; SurfingBody position -> +0xE0, velocity -> +0xD4 ...
}

// 0x0335E468  surf update: drives the board toward ground normal +0xBC
void SurfObject::update(SurfFrame* f, Controller* ctrl) {
    // ...
    this->ground_normal = n;
    bool flat = atan2(|cross(n, up)|, dot(n, up)) * 57.2958f <= *(f32*)0x1046DCD0;   // 75.0
    // ...
    this->flags = flat ? this->flags | 0x2 : this->flags & ~0x2;
    // ... bits 0x4 and 0x20 ...
    // on a slope the board pitches toward n, so +0x3DC gets a real pitch or roll rate about a level axis
}
```

The put-away and the next event, from logs (functions not traced; SkewGlitch.md):

```cpp
// Shield put-away
void onShieldPutAway() {
    surf->flags |= 0x100;
    freeze(surf->surfing_character);     // Havok swaps the motion in, stops integrating
    // <-- BUG: nothing zeroes +0x3DC or +0x3CC
    // completed put-away: settled, level board, leftover ~0.1 rad/s; writes +0x18 upright
    // early put-away:     full pitch rate kept, typically 8-11 rad/s; +0x18 keeps the slope's tilt
    // +0xBC / +0xC8 reset to (0, 1, 0) regardless
}

// Next surf start, end or put-away (frames with surf +0x5C bit 0x1)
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

Open: the code that freezes the board on a put-away and resets it from `+0x18`; what decides one or two steps; the code
copying the board's rotation into Link's matrix, and the code righting him. The surf tick (`0x03361D94`, from the
surf state's calc `FUN_02CCCFA8`) and the calls it makes are where to look next.

---

## 9. Link's whole-body flip

Source: botw-port.md, Round 33 (no standalone file). The candidate righting function and its helper were checked in
Ghidra; the recorded rates are from the run log.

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
// 0x0379DD70  Actor::updateMtxFromPhysics (see section 0)
// copies the main body into +0x1F8, and its velocities x 1/30 into +0x25C / +0x268.
// So +0x268 is a result, not the source: the flip lives in the main body.

// Recorded (upside_ring run 1): up turned about his X by +89.7 deg in one step (the 90 deg/frame skew);
// then the righting turns him the other way: -9, -13.5, ... steady ~17 deg/frame, past 180,
// through a full turn to exactly upright.
// Righting rate ~ 0.145 x (180 - flip) deg/frame, capped near 17 (0.3 rad):
//   grows away from 180 and is 0 at exactly 180  <-- why a perfect 180 stays upside down
// Link copies the board's rotation only on the board's own steps; in between, his matrix turns by this spin.
```

The function the doc used to name as the candidate does not fit:

```cpp
// 0x0344B2BC  CharacterController: turn the body to face dir, keeping it upright (cleaned)
void CharacterController::faceDirUpright(const sead::Vector3f* dir) {
    sead::Matrix34f cur;
    FUN_03488A30(this->body /* +0x4 */, &cur);                // body transform; its up column is read ...
    sead::Vector3f side = cross(*(sead::Vector3f*)0x10549DE8 /* world up */, *dir);
    side.y = 0.0f;
    if (side.x * side.x + side.z * side.z > 0.0f) side = normalize(side);
    sead::Vector3f up = cross(*dir, side);                     // ... and overwritten here: unused
    if (lengthSq(up) > 0.0f) up = normalize(up);
    sead::Matrix34f target = columns(side, up, *dir);          // translation 0
    sead::Vector3f lin, ang;
    RigidBody* b = (this->m_E8 & (1 << 16)) ? this->m_230 : this->body;   // same switch as addToWorld (§6)
    FUN_0348B00C(b, &lin, &ang, &target);
    FUN_0344AFC8(this, &ang);                                  // set angular velocity
}

// 0x0348B00C  RigidBody: velocities that reach a target transform in one step (trimmed)
void RigidBody::velocitiesTo(sead::Vector3f* lin, sead::Vector3f* ang, const sead::Matrix34f* target) {
    // target rotation -> quaternion (largest diagonal term first), times the inverse of the current one
    // lin = (target position - current position) / dt
    if (lengthSq(q.xyz) <= *(f32*)0x105BB330) { *ang = 0; return; }   // only "no rotation" gives 0
    // axis = normalize(q.xyz); angle from FUN_03F96270; q.w < 0 flips the axis (short way round)
    *ang = axis * angle / dt;                                  // the whole turn in one step, no cap
}
```

Why it is not Link's righting: it has 28 callers across the game (other actors at `0x0211A09C`, `0x0222AC6C`,
`0x032BE518`, …; for the player, the slipping-down state `FUN_033492DC` with dir from his velocity, the surf tick's
`FUN_033615A0` (§8), `FUN_02C78D08`, `FUN_02939144`). Its result turns the body the whole way in one step: at 180° the
quaternion's vector part has length 1, so the turn is full speed, not 0, and there is no 0.3 rad cap. The recorded
rate (about 0.145 × (180 − flip), zero at 180°, capped near 17°/frame) instead behaves like a spin proportional to
`cross(bodyUp, worldUp)` (length sin θ, zero at 180°) with a cap. That routine is not found; a live write-breakpoint on
Havok angular velocity `+0x1C0` while flipped will show it. The grounded bytes `+0x290` / `+0x291` stayed 1 while Link
stood flipped upside down; their writer was not found.

---

## 10. Ragdoll Glitch

Source: RagdollGlitch.md; botw-port.md Round 29. Store, consume, clear and the impulse path were checked in Ghidra; the
bone table and the normal-vs-broken flags are from logs.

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
void PlayerPhysicsController::setRagdollImpulse(const sead::Vector3f* impulse, const sead::Vector3f* point) {
    this->pending_impulse = *impulse;   // +0xB4
    this->impulse_point   = *point;     // +0xC0
}
// Callers: only FUN_02CCCFA8 (the surf state's calc, which also runs the surf tick of §8), at 0x02CCDE40 and
// 0x02CCE0CC. The point is built from the surf body's transform (FUN_03488A30) plus offsets (source doc).
// Open: which conditions pick each store site, and the exact point offsets.
```

**Consume and clear.**

```cpp
// 0x0335C990  ragdoll start (§2): the only reader of ctrl +0xB4 (impulse part, trimmed)
void PlayerPhysicsController::startRagdoll(/* ..., */ const sead::Vector3f* velocity, const sead::Vector3f* spin) {
    // ... launch velocity v from the player's velocity, capped (§2) ...
    FUN_03489708(this->rolling_body /* +0x10 */, &v);          // set linear velocity
    FUN_03489868(this->rolling_body);
    bool noImpulse = this->pending_impulse.x == 0 && this->pending_impulse.y == 0 && this->pending_impulse.z == 0;
    if (!noImpulse)
        FUN_0348C8FC(this->rolling_body, &this->pending_impulse, &this->impulse_point);   // <-- stale P at old p

    Ragdoll* r = this->ragdoll;                                // +0x0C
    for (s32 i = 0; i < r->bone_count /* +0x14 */; ++i) {
        RigidBody* bone = r->bones /* +0x18 */[i];
        FUN_03489708(bone, &v);
        FUN_03489868(bone);
        FUN_0348CF04(bone, k);                                 // k at 0x102B4C68
        if (!noImpulse)
            FUN_0348C8FC(bone, &this->pending_impulse, &this->impulse_point);  // <-- same impulse, all 15 bones
    }
    this->pending_impulse = {0, 0, 0};                         // +0xB4..+0xC8 cleared
    this->impulse_point   = {0, 0, 0};
    // ... the push x 0.9 (0x1046DB34, §2) to the rolling body and first bone, body added to the world ...
}
// No other code reads or clears the slot. A surf ended by unequipping the shield never reaches a ragdoll start,
// so the impulse stays until the next ragdoll start, however much later.
```

**Impulse application.**

```cpp
// 0x0348C8FC  RigidBody::applyImpulseAt
void RigidBody::applyImpulseAt(const sead::Vector3f* P, const sead::Vector3f* p) {
    if (FUN_037FFEC8(*0x1047C3D8)) return;                     // physics world paused
    if (this->m_50 & 0x400) return;
    if (this->m_50 & 0x40)  return;
    if (this->m_50 & 0x1)   return;                            // IsSensor (Switch name)
    // no NaN / infinity check on P or p (the Switch version adds one)
    FUN_034A00E0(FUN_03486014(this) /* motion entity */, P, p);
}

// 0x034A00E0  motion entity: applyPointImpulse (cleaned)
bool MotionEntity::applyPointImpulse(const sead::Vector3f* P, const sead::Vector3f* p) {
    if (FUN_0349EC1C(this) || !cachedMotion()) return false;   // must be dynamic, with a cached motion
    if (|P.x|, |P.y|, |P.z| all <= *(f32*)0x1046FE58) return false;   // too small to matter
    if (flag(0x20))  { /* copy the motion's state into the cache (+0x10..+0x4C; +0x60..+0x6C with 0x800) */ }
    if (flag(0x40))  cached->vtable[0xA4](cached, &this->m_D0);  // pending linear velocity in first
    if (flag(0x80))  cached->vtable[0xAC](cached, &this->m_E0);  // pending angular velocity in first
    cached->vtable[0xCC](cached, P, p);                          // Havok applyPointImpulse
    setFlag(0x40);  setFlag(0x80);                               // both velocities now pending for the world
    return true;
}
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

Sources: RotationBug.md and boomerang-nan-research.md (byte-identical; one document, two names). The emergency stop, its
caller and the constants were checked in Ghidra; the contact callback is from the Switch decomp and the onset from logs.

**Root cause.** Water contacts are disabled but stay in the solver. Havok disables a contact by setting the point's target
speed to −HIGH, and the solver keeps that target as the point's solver data, so the boomerang's 8 disabled water points
hold −HIGH (−1.845e19). While the boomerang is alone with the fixed water nothing breaks; when a second loose object is
solved with them, the solver mixes the points' values, HIGH-sized products overflow, and `FFC00000` (NaN) lands in the
kept values of every pair in the touching group. Bodies with broken velocities then hit Havok's emergency stop.

### Decompiled code

**The end state: the emergency stop.**

```cpp
// 0x040CA114  Havok: per-step pass over every body's motion (section 0's speed-check call site is in this loop)
void checkMotions(const hkStepInfo* step, hkpMotion** motions, u32 count, s32 offset) {
    for (u32 i = 0; i < count; ++i) {                          // unrolled 8 at a time
        hkpMotion* m = (hkpMotion*)((u8*)motions[i] + offset);
        if (m->type /* +0x8 */ != 5)                           // 5 = fixed: skipped
            FUN_040CCB88(step, &m->linearVelocity /* +0xD0 */, &m->angularVelocity /* +0xE0 */, &m->state /* +0x10 */);
    }
}

// 0x040CCB88  integrate one motion's swept transform, with the velocity limit (1,848 bytes; paired-single code, trimmed)
void integrateMotion(const hkStepInfo* step, hkVector4* lin, hkVector4* ang, hkMotionState* state) {
    f32 limit = *(f32*)0x1047FFF0;                             // 1e6
    if (any(abs(*lin) > limit) || any(abs(*ang) > limit) || isNaN(*lin) || isNaN(*ang)) {
        *lin = *(hkVector4*)0x105BB2C0;                        // (1, 0, 0, 0): +X is east, 1 m/s
        *ang = *(hkVector4*)0x105BB2C0;                        // 1 rad/s about east-west (a full turn every 6.3 s)
    }
    // ... swept transform and centre of mass advanced by step->deltaTime (state +0x40..+0x9C) ...
}
// 0x105BB2C0 is a .bss copy of HK_QUADREAL_1000 at 0x103FE330, made at start-up (section 12).
// FUN_040CBC80 also calls 0x040CCB88, there on stack copies (section 12).
// Likely: a body nothing else gives speed to keeps (1, 0, 0) (a door waiting for its event);
// a freely moving body gets gravity, contacts and water drag next step, so only the shake shows.
```

**Disabled water contacts.**

```cpp
// contactPointCallbackImpl (Switch decomp physEntityContactListener.cpp; Wii U address not found; not re-checked here)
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

> Constant note (re-read in U-King.rpx): `0x103FE330..0x103FE36F` is the 4x4 identity (`HK_QUADREAL_1000`, `0100`,
> `0010`, `0001`), `0x103FE370` = `7F7FFFEE` x4 (`HK_QUADREAL_MAX`), `0x103FE380` = `5F7FFFF0` x4 (`HK_QUADREAL_HIGH`),
> as RotationBug.md says; an older GlitchSummary note put HIGH at `0x103FE330`. See section 12 for the table copy.

---

## 12. The boomerang NaN leaving box water

Sources: boomerang-nan-explanation.md (Wii U v1.5.0); decompilation findings section 11. The clamp was re-read
instruction by instruction in Ghidra; how box water feeds HIGH into it is still open.

**Root cause.** A bug in Havok's speed cap, which after each physics step pulls a too-fast body back to a maximum speed
using `1 / sqrt(speed²)`. If a velocity is already enormous, `speed²` overflows to infinity, `1/sqrt(inf)` = 0, and the
next instruction computes `1 − (inf × 0)`, which is NaN, written straight into the body's velocity. The sanity check after
the cap tests `speed²` before the NaN exists, when it is still +inf, and +inf == +inf, so the reset is skipped.

### Decompiled code

```cpp
// 0x040CBC80  per-body velocity update after the solver (r17 = motion, r22 = 0x105BB0F0), cleaned from the asm.
// Callers: FUN_040DF494 (StIntegrateMotions, 0x040DF5A0), FUN_040BC904, FUN_040BEADC.
for (each motion m, solver result r) {
    switch (m->type /* +0x8 */) {                        // 0x040CBDAC
        // types 0/6, 2/7, 3: write the solved velocities into m +0xD0 / +0xE0 (types 0/6 also use the reciprocals of m +0xC0 / +0xC8)
        // types 0/6, 2/7, 4: FUN_040CCB88 on STACK COPIES (sp +0x110 / +0xD0): its reset never reaches m
    }
    // ... FUN_03FA2D94 / FUN_03FA2D44 for types needing it ...
    float lin2 = dot(m->lin, m->lin);                    // 0x040CC060..80, f22
    float ang2 = dot(m->ang, m->ang);                    // f23
    float maxLin = hkUFloat8(m->m_BA);                   // FUN_03FA003C: (b << 12) + 0x3B800000; 0 -> f29
    float maxAng = hkUFloat8(m->m_BB);                   // (rigid body +0x3B6 / +0x3B7 = motion +0x2FC + 0xBA / 0xBB, §8)

    if (lin2 > maxLin * maxLin || lin2 != lin2) {        // 0x040CC0FC fcmpu / bgt; 0x040CC120 fcmpu f22,f22
        float r  = rsqrte(lin2);                         // 0x040CC128: rsqrte(+inf) = +0
        float e  = 1.0f - lin2 * (r * r);                // 0x040CC13C ps_nmsub: 1 - inf*0 = NaN   <-- NaN created
        float ri = r + e * (r * 0.5f);                   // 0x040CC140 (one Newton step) -> NaN
        ri = (lin2 - 1.17549e-38f >= 0) ? ri : 0;        // 0x040CC150 ps_sel (tiny speeds -> 0)
        m->lin *= maxLin * ri;                           // 0x040CC158..170: stored velocity = NaN
        if (lin2 != lin2)                                // 0x040CC164 fcmpu f22,f22; 0x040CC174 beq skips
            m->lin = *(hkVector4*)(r22 + 0x1D0);         // 0x040CC178: (1, 0, 0) from 0x105BB2C0
        // <-- BUG: lin2 is +inf, and +inf == +inf, so the reset is skipped and NaN stays
    }
    // angular: the same code at 0x040CC188..0x040CC1F4 (ps_nmsub at 0x040CC1B4)
}
// FUN_040CA374 (taken instead when flag byte +0x3C is set) has the same clamp and flaw.
// FUN_040CA114 / FUN_040CA374 call FUN_040CCB88 in place on +0xD0 / +0xE0 (section 11), which would reset
// such a NaN to (1, 0, 0) on a later pass if that path runs for the body.
```

Constants: `f26` = 1.0 (`0x1040C4A0`), `f27` = 0.5 (`0x1040C4A4`), `f28` = smallest normal float (`0x1040C4A8`,
`0x00800000`).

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

**Constant table.** The copy routine at `0x03F8E588` (start-up code, not a defined function in the Ghidra database)
copies the constants from .rodata (`0x103FE160`) into .bss (`0x105BB0F0`…), keeping offsets: `0x103FE330`
(`HK_QUADREAL_1000` = 1,0,0,0) lands at `0x105BB2C0` (= r22 + `0x1D0`), the "(1,0,0)" reset vector; HIGH (`0x103FE380`)
lands at `0x105BB310`. `FUN_03F8E3D0`, credited in the Rotation Bug notes, is a hash-map remove.

---

## 13. `IsPlayed_DemoXXX_X` flags: a reference system

Source: IsPlayedDemoFlags.md. Not a glitch: catalogues access and checks of the `IsPlayed_DemoXXX_X` GameData flags,
cross-referenced with the Switch decompilation and `decode/demo_names.json`. Included because several glitches above turn
on events (`Demo043_0`, `Demo017_0`, `Demo005_0`, `Demo048_0`) and their played state. The access paths, the
Captured Memories check, the quest step and the flag table were checked in Ghidra; the per-subsystem table was not.

### Access mechanisms

```cpp
// 1. By name
// 0x02E1CC84  get a bool flag by name from one of GameDataMgr's two buffers
bool getFlagByName(const sead::SafeString* name, s32 which) {
    bool v = false;
    if (GameDataMgr::sInstance) {
        if (which == 0) FUN_0320FA14(**(void***)(sInstance + 0x710), &v, name, *(u8*)(sInstance + 0x714));
        else            FUN_0320FA14(**(void***)(sInstance + 0x700), &v, name, *(u8*)(sInstance + 0x704));
    }
    return v;
}
// FUN_0320FA14 hashes the name (FUN_0320F45C) and reads the bool (FUN_0320F994 -> FUN_03234A64);
// FUN_0320FA78 does the same through FUN_0320F9A4. FUN_032002D4 sets a bool by name.
// Source doc: +0x710 is the save/reset buffer, +0x700 the active one; the quest checks below read +0x700.

// 2. Pre-resolved handles (gdtCommonFlags)
// 0x02E194E4  first IsPlayed getter
bool isPlayed_Demo010_0(s32 arg) { return FUN_02E141CC(*(u32*)0x10466430, arg); }   // getBool
// FUN_02DE6BF4 (185,812 bytes) fills the whole gdtCommonFlags handle table at start-up, not just these 66.
// The 66 IsPlayed handles are 0x10466430..0x10466534 (4 bytes each; 0x1046642C is IsOtherFairyRevivalForGreatFairy4).
// Getters / setters 0x02E194E4..0x02E19604 wrap FUN_02E141CC (getBool) and FUN_02E142DC (setBool).

// 3. Built at run time
// 0x02F3E100  Captured Memories: has memory i been seen?
bool isMemorySeen(s32 i) {
    char name[48];
    FUN_02F43928(name, "IsPlayed_Demo%03d_0" /* 0x1022BF84 */, FUN_02F3E08C(i) /* 126..137, i clamped 0..11 */);
    return getFlagByName(name, 0);                             // 0x02E1CC84, buffer +0x710
}
// "%s%3d_%1d" with "IsPlayed_Demo" (0x10224320) in FUN_02F0D758: Adventure Log / memory replay (source doc)
```

### Checks by subsystem

Source doc; not re-checked here.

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
// 0x034EA474  quest step update (reached from FUN_034E5E88; the step's own flags come from the quest data)
void QuestStep::update(/* ... */) {
    this->m_25 = 0;                                  // step done this frame?
    if (!FUN_034EA204(this)) {                       // NextFlag (handle +0x34, here FirstTower_Finish) not set yet
        if (!FUN_034EA29C(this)) return;             // DependencyFlag (handle +0x18, here IsPlayed_Demo164_0) not met:
                                                     //   type +0x20: 0 bool true, 1 float > k, 2 s32 >= 1
        FUN_034E8D5C(this, 1);                       // set NextFlag = 1
    }
    this->m_25 = 1;
}
// Source doc: a step is only updated once the step before it finished, so without FirstTower_Activated
// Steps[1] is never reached.
```

**Dynamic paths.** Captured Memories: index table `0x1022bf54`–`0x1022bf80` (126–137), `FUN_02f3e08c(index)` (clamped
0..11), checker `FUN_02f3e100`. Adventure Log: prefix stored by `FUN_02f143d0`, formatter `FUN_02f0d758` (stride `0x46`),
checker `FUN_02f0d8f4`.

### The 66 `gdtCommonFlags` (`0x102012a8`–`0x102017bc`)

The full table is in IsPlayedDemoFlags.md §4. Handles run `0x10466430`–`0x10466534`, 4 bytes each (`0x1046642c` is `IsOtherFairyRevivalForGreatFairy4`);
wrappers exist for indices 1, 3, 5 (get/set), 6–11, 26–29, 37 and 61–64.

---

## 14. Shared mechanisms and cross-connections

A summary of §0–§13; each line points to the section with the checked code. Re-checked against those sections and
Ghidra: the event refusal (`FUN_031C80B4`), the dismount (`FUN_02D474F0`) and the pull's source.

**Events that count as running but never take Link.**

```cpp
// Apparatus Storage: Demo043_0 stuck loading = running event (EventMgr +0x175B0) -> FUN_031C80B4 refuses others
//                    (a new request still gets in at priority 500, or when it is forced)
// Ragdoll Lock:      refused void-out/death event = PlayerSlippingDown's expected cleanup -> ragdoll stays on
// Locked State:      PlayerRideHorse::leave (FUN_02D29AFC) skips untying during an event (except the Lost Woods
//                    entry and the sand seal race); PlayerIce then ends riding (§6)
// Horse Moon Jump:   race variant softlock: race event pauses non-members (is_pause_non_demo_member, FUN_031CBCB4)
```

**Cleanups skipped when a state is left by an unexpected path.**

```cpp
// Ragdoll Lock       PlayerSlippingDown leaves ragdoll on for a death/void-out that never comes
// Horse Moon Jump    dismount (FUN_02D474F0) clears player +0x328 and the saddle joint only if the rider link's
//                    +0x1F8 bit 0x1 ("bound") is set (§5)
// Locked State       PlayerIce unties only if Link is dead for good (FUN_02D8E888); no state puts the body back (§6)
// Horse Slide        plane cleared only by a step that runs (0x0344DF94); riding skips it (§7)
// Skew glitch        put-away freezes SurfingCharacter without clearing +0x3DC (logs; function not traced, §8)
// Ragdoll Glitch     stored impulse cleared only by ragdoll start 0x0335C990 (§10)
```

**Riding and the physics body.** Riding removes Link's body from the world (`FUN_02D225F4` → `FUN_0344A078` →
`FUN_03485F68`), so the controller step (`0x0344CECC`) and its end (`0x0344DF94`) skip: the body is not in the world
(`0x03449CB8`, §6, §7). Locked State: body stays out; Horse Slide: the plane
survives. Shield surfing moves Link via SurfingCharacter.

**The soul's pulls and limits.** Pull = distance × 30 (`0x0348B958` and the wrappers in §1), cut to 104.375 m/s, the
soul's max-speed byte `0x75` (§2). (`FUN_03448D34`, cited here before, builds the character controller.) Ragdoll Lock runaway: that pull
plus the glider code in `FUN_03359ABC` adding the gap to the position each frame → doubling. Ragdoll 3 m rule
(`FUN_0335B9F0`) → snap at ~86 m/s falling.

**The early shield put-away.** Ends the surf → skew glitch (frozen board spin), whole-body flip (90 deg/frame stored skew),
the Ragdoll Glitch (stored impulse stays; warp stales its point).

**Havok's (1, 0, 0) emergency stop.** `FUN_040CCB88` (§11) sets speed/spin to (1, 0, 0) if any component exceeds
1,000,000 or is NaN: Ragdoll Lock's SensorForArea spin, the Rotation Bug's east slide. Boomerang NaN: in `FUN_040CBC80` it checks stack
copies; in `FUN_040CA374` / `FUN_040CA114` it runs in place on `+0xD0` / `+0xE0`; the clamp at `0x040CC13C` makes the NaN
and its own reset (from `0x105BB2C0`) is skipped.

**HIGH, −HIGH and NaN in water contacts.** Rotation Bug: −HIGH on the boomerang's disabled water points → `FFC00000` when a
second loose object joins the island. Boomerang NaN: HIGH-sized velocity overflows `speed²` in the speed cap.

**Loads and Link never sleeping.** Link is resident and reset only on waking from sleep (`0x0378B838`, the generic actor wake, §3). A load during
Apparatus Storage: the stuck event takes him → never sleeps; hearts, position and riding state carry over; broken glider;
SensorForArea's kept spin gets through, so "spin 0" stops it.

**SensorForArea and bodies that follow no bone.** SensorForArea and TgtChemical follow no bone: they move with Link's main
body in the Moon Jump split; SensorForArea keeps the (1, 0, 0) spin in Ragdoll Lock.

---

## 15. Where sources differed

| Topic | Difference |
|---|---|
| `boomerang-nan-research.md` vs `RotationBug.md` | identical; used once |
| Soul speed limit | 104.375 m/s (PlayerSoul.md) vs 104.4 m/s (SpeedCap.md, RagdollLock.md, HorseSlide.md). **Settled:** byte `0x75` → table entry `0x750C` → 104.375 exactly; 104.4 is rounded |
| Surf ground limit | 17.4 m/s vs 17.36 m/s (SkewGlitch.md, hkUFloat8 `0x5A`). **Settled:** `0x5A` → `0x60AE` → 17.359375 |
| Spin cap | 202.8 rad/s vs 202.81 rad/s (SkewGlitch.md, RagdollGlitch.md, byte `0x7F`). **Settled:** `0x7F` → `0x7CAD` → 202.8125 |
| Where the (1, 0, 0) reset is applied | RotationBug.md, RagdollLock.md: `FUN_040CCB88` resets the body's speed and spin. Boomerang NaN findings: in `FUN_040CBC80` it checks stack copies; the stored-velocity clamp makes the NaN. **Settled (1.5 code):** both are right. In `FUN_040CBC80` `FUN_040CCB88` runs on stack copies and the clamp's own reset loads `0x105BB2C0`; in `FUN_040CA374` / `FUN_040CA114` `FUN_040CCB88` runs in place on `+0xD0` / `+0xE0` |
| Constant table copy | RotationBug.md: `FUN_03F8E3D0` copies to heap. Later: `0x03F8E588` copies into .bss (`0x105BB0F0`…, HIGH `0x105BB310`); `FUN_03F8E3D0` is a hash-map remove. **Settled (1.5 code):** `0x03F8E588` copies `0x103FE160` -> `0x105BB0F0`; `FUN_03F8E3D0` is an open-addressing hash-map remove |
| `ctrl +0xB0` flags | `0x800000` "check the saved point" (PlayerSoul.md) vs `0x400000` "spun too fast" (SpeedCap.md, RagdollLock.md). Different bits, both in the code (§1, §2) |
| `0x103FE330` | an older GlitchSummary note said it holds `HK_QUADREAL_HIGH`; RotationBug.md puts HIGH at `0x103FE380`. **Settled (re-read):** `0x103FE330` = `HK_QUADREAL_1000` (1,0,0,0), `0x103FE370` = `HK_QUADREAL_MAX`, `0x103FE380` = `HK_QUADREAL_HIGH` |
| Speed bytes | hkUFloat8 bytes decode through the table at `0x103FEB30` (`FUN_03FA003C`, 2 bytes per entry): float bits = (entry << 12) + `0x3B800000` (§12) |
| Corrections from the Ghidra pass | §1: the tick calls `FUN_0335BCB4` / `FUN_0335BD24`, not `FUN_0335BF9C`; `0x0344B8E4` takes no target. §4: the glider moves the model matrix, not `mMtx`; SensorForArea is pulled, not placed. §5: respawn summary and map type/name strings (`0x1054F638` type, `0x1054F664` name). §7: one skip test is a call (`FUN_0344BC68`), not a body flag. §8: `+0x5C` bits as the code uses them differ from the log reading. §9: `FUN_0344B2BC` is not Link's righting. §14: `FUN_03448D34` builds the character controller; it is not the pull |
