# The broken ragdoll after shield surf, unequip, warp

Breath of the Wild, Wii U, USA v208 (U-King.rpx). Addresses are guest addresses in that executable or in guest memory.

## Summary

The shield-surf action stores an impulse and a world-space application point on Link's physics controller. The
impulse is meant for the ragdoll start of a surf crash. The only code that consumes and clears it is the ragdoll
start.

Ending the surf by unequipping the shield never reaches a ragdoll start, so the impulse stays queued. A warp then
leaves the stored point kilometres from Link.

On the next ragdoll start, for example from a bomb, the impulse is applied at that stale point to the rolling body
and all 15 ragdoll bones. The lever arm `p − c` is kilometres long, so `(p − c) × P` becomes huge: angular velocities
of roughly 10⁴–10⁶ rad/s, all about one shared axis. Havok clamps them to 202.81 rad/s. Even so, one step separates
the bones by metres, the constraints fail, and the game ends the ragdoll on that frame. The bones are left out of the
world in the stretched pose.

## Reproduction

1. Shield surf.
2. Unequip the shield. This ends the surf without a ragdoll.
3. Warp far away.
4. Enter a ragdoll, for example with a bomb blast.

The ragdoll is cancelled after one frame and its joints are scattered.

## Normal vs broken ragdoll start

- **Normal (bomb).** Each bone gets request flags `0x41` (`0x40` = linear velocity queued) and the same launch velocity,
  with no angular velocity. The ragdoll runs for about 55 frames; flag `0x02` marks its last frame.
- **Broken.** Each bone gets request flags `0xC1` (`0x80` = angular velocity queued as well).
  - **Linear velocity:** each bone's is `v₀ + P·m⁻¹`, so bones of equal mass match exactly.
  - **Angular velocity:** every bone spins about the same axis, at a rate proportional to its inverse inertia.
  - **Outcome:** after the clamp and one step, flag `0x02` is set on the same frame.

## Memory layout

### Player

- `[0x10463F38] + 0x30`: the player actor.
- `player + 0x330 → +0x4`: the ragdoll object. Its `+0x118` is the body list, with 15 hkpRigidBody pointers at
  `+0x30..+0x68`.
- `player + 0x1328`: the player physics controller ("ctrl").

### Player physics controller (ctrl)

| Offset | Contents |
|---|---|
| `+0x0C` | ragdoll controller (`+0x14` bone count, `+0x18` array of ksys RigidBody pointers) |
| `+0x10` | the player's main ksys RigidBody (rolling body) |
| `+0x14` | first ragdoll bone's ksys RigidBody (Ragdoll_Skl_Root). The 15 bones are contiguous, 0x2B0 apart. |
| `+0xB0` | state flags |
| **`+0xB4`** | **pending ragdoll impulse P (vec3)** |
| **`+0xC0`** | **world-space point p the impulse acts at (vec3)** |

### ksys RigidBody (0x2B0 bytes)

| Offset | Contents |
|---|---|
| `+0x0C` / `+0x10` | vtables `0x10332F68` / `0x10332F58` |
| `+0x50` | state flags |
| `+0x54` | request flags (`0x40` linear velocity, `0x80` angular velocity, `0x01`, `0x02`, …), applied by the next physics step |
| `+0x5C` | hkpRigidBody ("entity"). `+0x08` world (nonzero = in the world), `+0xE8` motion type, `+0x120` position, `+0x1B0` linear velocity, `+0x1C0` angular velocity. |
| `+0x80` | → motion accessor (embedded at `+0xA8`) |
| `+0xA8` | motion accessor: `+0x0` owner, `+0x0C` vtable `0x102CB260`, `+0x48` → cached motion |
| `+0x190` | cached hkpMotion: `+0x1A0` rotation, `+0x1D0` translation, `+0x1F0` centre of mass, `+0x250` inverse inertia (xyz), `+0x25C` inverse mass, **`+0x260` linear velocity**, **`+0x270` angular velocity** |

### Bone masses and inertia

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

## Code path

### Store

`FUN_0335D254(ctrl, impulse, point)` writes `ctrl+0xB4 = impulse` and `ctrl+0xC0 = point`.

- **Callers:** both in `FUN_02CCCFA8`, at `0x02CCDE40` and `0x02CCE0CC`. That is a method of the shield-surf player
  action: vtable slot at `0x101D7928`, next to the strings SurfingOn, SurfingOff, SurfingJump, SurfingStagger,
  CutShieldRide, ShieldBreakHeight and others.
- **How it reaches the controller:** through the player's vtable slot `+0x83C`.
- **How it builds the point:** from the surf body's transform (`FUN_03488A30` on `[r28+4]`) plus offsets.
- **Initial value:** the constructor zeroes the slot (`0x03358C40`).

### Consume and clear

`FUN_0335C990`, the controller's ragdoll start, is the only reader of `ctrl+0xB4`. It is reached via `FUN_0335D224`,
`FUN_0335D288`, `FUN_0335D2E0`, `FUN_0335D338` and `FUN_0335D3DC`.

```
set linear velocity of ctrl+0x10, clear its angular velocity
noImpulse = (ctrl+0xB4, +0xB8, +0xBC all == 0)
if !noImpulse: applyImpulseAt(ctrl+0x10, P = ctrl+0xB4, p = ctrl+0xC0)
for each bone in (ctrl+0x0C)+0x18:
    setLinearVelocity(bone, launch velocity)
    clear angular velocity
    if !noImpulse: applyImpulseAt(bone, ctrl+0xB4, ctrl+0xC0)
ctrl+0xB4 .. ctrl+0xC8 = 0
```

No other code clears the slot. A surf that ends without a ragdoll leaves it queued until the next ragdoll start,
however much later.

### Impulse application

1. **`FUN_0348C8FC(body, P, p)`: RigidBody::applyImpulseAt.**
   - Returns early if the world is locked (`FUN_037FFEC8`) or if `+0x50` has `0x400`, `0x40` or `0x01` set.
   - Otherwise it calls `FUN_034A00E0`.
2. **`FUN_034A00E0`: the motion's applyPointImpulse.**
   1. Flushes pending `0x40` / `0x80` velocities into the cached motion.
   2. Calls the motion's vtable `+0xCC` (Havok applyPointImpulse on the cached motion).
   3. Raises `0x40` and `0x80`.

This writes the cached velocities directly and bypasses the setAngularVelocity setter (vtable `+0x74`).

### Motion accessor vtable `0x102CB260`

| Slot | Function | Meaning |
|---|---|---|
| `+0x5C` | `0x0349FA98` | setLinearVelocity: queues to cached motion `+0xD0`, flag `0x40` (via `0x0349FA38`) |
| `+0x74` | `0x0349FE08` | setAngularVelocity: queues to cached motion `+0xE0`, flag `0x80` (via `0x0349FDA8`) |
| `+0x6C` | `0x0349FC40` | angular-velocity setter with an epsilon compare (also raises `0x80`) |
| – | `0x0349EC2C` | ORs a mask into the owner's `+0x54` |

Related, but not involved:

- `FUN_03485D78` sets RigidBody `+0x54` under the body's lock.
- `FUN_0348A7CC` turns a target rotation into an angular velocity.
- `FUN_03810890` applies the ragdoll's per-bone contact impulses.

## Why the spins take this form

For a point impulse P at p, a bone i with inverse mass mᵢ⁻¹, world inverse inertia Iᵢ⁻¹ and centre cᵢ gets:

```
Δvᵢ = P · mᵢ⁻¹
Δωᵢ = Iᵢ⁻¹ ((p − cᵢ) × P)
```

- **Equal kicks for equal masses.** Every bone receives the same P, so Δv differs only by inverse mass. Paired bones
  match exactly.
- **One shared axis.** When `|p − Link|` is kilometres, `p − cᵢ ≈ D` for every bone, the bones being under 2 m apart.
  Every bone then spins about the same axis, D × P.
- **Rate scales with inverse inertia.** Compared to the root (0.2276), the spine spins 0.56×, the head 4.76× and the
  wrists 13.6×.
- **Paired bones agree almost exactly.** Their centres are about 0.2 m apart against a kilometre-scale D, so their
  spins differ only around the 5th digit.
- **The point, not the bones, is wrong.** The cached centres of mass are correct and next to Link.
- **The clamp doesn't save it.** Havok's clamp of 202.81 rad/s (hkUFloat8 `0x7F`) still leaves a full step of
  maximum spin, plus the extra Δv. The constraint solver can't hold the bones together, and the ragdoll controller
  ends the ragdoll.

## Role of each repro step

- **Surf:** queues P and p next to Link.
- **Unequip:** ends the surf without a ragdoll start, the only consumer. P stays queued.
- **Warp:** makes `|p − Link|` kilometres. Without it, the leftover only adds a small extra kick and spin.
- **Ragdoll:** `FUN_0335C990` applies the stale P at p to the rolling body and all 15 bones.

## Fix options

1. **Clear at the source.** Zero `ctrl+0xB4..+0xC8` whenever Link is not in the shield-surf action. An intended crash
   ragdoll consumes it while still surfing, so only leftovers are removed.
2. **Range guard.** Zero it when `|ctrl+0xC0 − Link| > a few metres`. This is stateless and keeps any nearby
   legitimate use.
3. **Spin guard (symptom only).** After the start, cap cached `+0x270` where `0x80` is pending. The wrong linear kick
   remains.

The ragdoll start reads the slot once, so 1 and 2 work as plain per-frame memory writes from a script.

## Open points

- **The two store sites:** the conditions in `FUN_02CCCFA8` that pick between them, and the exact offsets added to
  the surf body's position, are not decoded.
- **A surf crash:** that a normal surf crash consumes the impulse through the same ragdoll start is assumed, not
  verified.
- **The no-warp case:** the size of the extra kick from a leftover with no warp is not quantified.
