# The shield-surf skew (snap) glitch and the SurfingCharacter rigid body

Breath of the Wild, Wii U, USA v208 (U-King.rpx). Addresses are guest addresses in that executable or in guest memory.
Guest memory is big-endian. A frame is one 30 fps game frame, which is one physics step (dt = 1/30 s) for the board.

## Summary

The shield surf is driven by its own Havok rigid body, **SurfingCharacter**. On a shield put-away the body is frozen,
but its angular velocity is not cleared. An early put-away on a slope therefore freezes the board's pitch rate into
it. That rate survives indefinitely, because damping only acts while the body steps.

Every later surf start, end or put-away steps the board. The step integrates the stored spin into a rotation of
|ω|·dt, the surf pose takes that rotation, and Link's matrix copies it on the same frame. That is the snap. The spin
is still there afterwards, so it repeats.

The surf object's stored pose (`+0x18`) is a second, smaller carrier: a tilt the next surf starts from.

## Reproduction

1. Shield surf down a slope.
2. Put the shield away early, while the board is still pitching to the slope.
3. Start another surf, or take out and put away the shield.

Link snaps to a tilt about a level axis, then rights himself. This repeats on every later surf start or put-away.

## The SurfingCharacter rigid body

### Pointer chain

| Step | Offset | Contents |
|---|---|---|
| Player info | `0x10463F38` | → player info |
| Player | info `+0x30` | Link's player actor |
| Physics controller | player `+0x1328` | `FUN_03359438` |
| Surf object | controller `+0x6C` | 0x148 bytes, vtable `0x102B516C`, built by `FUN_0335DCA4` from the "SurfingBody" and "SurfingCharacter" rigid bodies |
| SurfingCharacter ksys RigidBody | surf object `+0x8` | also in the controller's `+0x10` body list |
| Havok body | RigidBody `+0x4` | hkpRigidBody at `+0x21C` (vtable `0x10409FA8`); motion at `+0x2FC` |

### Surf object

| Offset | Type | Meaning |
|---|---|---|
| `+0x8` | ptr | SurfingCharacter RigidBody |
| `+0x18` | 3x4 f32 | **stored pose**. It is stored by rows, so the axes are its columns. Identity at construction. The up axis (column 2) is the stored tilt. |
| `+0x58` | s32 | surf state (-2 / 1 around a start or end) |
| `+0x5C` | u32 | flags: `0x1` on a surf start, end or put-away event; `0x2` while the shield is out; `0x100` while frozen after a put-away |
| `+0x70` | 3x4 f32 | the rigid body's own transform (upright) |
| `+0xBC` | vec3 | ground normal under the shield, written by the surf update `FUN_0335E468`. Set to exactly (0, 1, 0) on a start or end, or when there is no contact. |
| `+0xC8` | vec3 | board up, which follows `+0xBC` |

### Havok body (hkpMotion based at `+0x2FC`)

| Offset | Type | Meaning |
|---|---|---|
| `+0x22C` | ptr | collidable shape: hkpCapsuleShape (vtable `0x10401B14`, type byte 4) |
| `+0x30C` | 3 × vec4 | rotation columns |
| `+0x33C` | vec3 | position (origin) |
| `+0x34C` | vec3 | centre of mass, world (origin + 0.725 along local Y) |
| `+0x36C` / `+0x37C` | quat | swept rotation, start and end of the step |
| `+0x39C` | vec4 | delta angle of the last step |
| `+0x3AC` | f32 | object radius (1.063) |
| `+0x3B0` | hkHalf ×2 | linear / angular damping: 0 / 0.05 |
| `+0x3B4` | hkHalf | time factor: 1.0 |
| `+0x3B6` | hkUFloat8 | max linear velocity: `0x5A` = 17.36 m/s |
| `+0x3B7` | hkUFloat8 | max angular velocity: `0x7F` = 202.81 rad/s (387.3°/frame) |
| `+0x3B8` | u8 | deactivation class: 2 |
| `+0x3BC` | vec4 | inverse inertia (local) and inverse mass: (0.002, 0.1, 0.002), 1.0 |
| `+0x3CC` | vec3 | linear velocity (m/s, world) |
| `+0x3DC` | vec3 | **angular velocity** (rad/s, world): the stored spin |
| `+0x5DC` | hkpMaxSizeMotion | saved motion (transform `+0x5EC`, angular cap byte `+0x697`) |

Properties derived from the table:

- **Mass and inertia:** 1 kg, with an inertia of 500 about local X and Z and 10 about Y. Contacts barely pitch or roll
  the board, so its tilt rate comes from the surf code.
- **Shape:** a capsule of radius 0.55. The segment runs from local (0, 0.55, 0) to (0, 0.9, 0), so the board spans
  0–1.45 m up with its centre of mass at the middle.
- **Velocity caps:** the surf sets them. Player_Link.bphysics lists 100 m/s and 200 rad/s.
- **Saved motion:** Havok swaps it in on every frozen ↔ active switch. Its `+0x697` then restores `+0x3B7`, so a cap
  change must be written to both.

### hkUFloat8

`FUN_03F76E4C` encodes by binary search over a 256-entry u16 table at `0x103FEB30`. To decode, take float bits
`entry * 0x1000 + 0x3B800000` (entry 0 decodes to 0.0).

- `0x5A` → 17.36
- `0x7F` → 202.81
- `0x80` → 216.75
- `0xFF` → 999936

The steps are about 7.5% apart. The 200 rad/s default comes from hkpRigidBodyCinfo (`FUN_0407EFCC`).

## Mechanism

1. **Surfing.** `FUN_0335E468` drives the board toward the ground normal in `+0xBC`. On a slope this gives the board
   a real pitch or roll rate in `+0x3DC`, about a level axis.
2. **Put-away.** `+0x5C` gains `0x100` and the body is frozen: Havok swaps the motion and stops integrating it. Nothing
   zeroes `+0x3DC` or `+0x3CC`. The two cases differ in what is left:
   - **A completed put-away** happens on a settled, level board, so the leftover is about 0.1 rad/s.
   - **An early put-away** keeps the full pitch rate, typically 8–11 rad/s.
3. **Persistence.** Angular damping (0.05/s) is applied only in an integration step, about 0.17% per step. A frozen
   body never steps, so the spin is effectively permanent.
4. **Next event** (a `+0x5C` bit `0x1` surf start, end or put-away):
   1. The board's transform is reset from the `+0x18` pose.
   2. The board is stepped once or twice.
   3. Each step rotates it by θ = |ω|·dt about ω̂. For example, 9 rad/s is 0.30 rad, or 17.2°, per step.
   4. `+0x39C` records the step.
   5. The resulting rotation is written back into `+0x18`.
5. **Link.** His matrix takes the board's rotation that frame, then his own orientation code returns him upright over
   the following frames.
6. **Repeat.** The spin is not consumed, so step 4 recurs on every event until `+0x3DC` is overwritten.

How big the snap is:

- **Degrees per step:** |ω| × 1.9099.
- **Ordinary early put-away:** 15–21° per step.
- **Bullet-time surf on a slope:** builds 300+ °/frame (157+ rad/s). That turns the board past 90° in one step and
  launches Link: the "skew bounce".
- **Upper bound:** the `+0x3B7` cap.

### The pose carrier

A completed put-away writes `+0x18` back upright. A cut-short one skips that, so `+0x18` keeps the tilt of the slope.
`+0xBC` / `+0xC8` are reset to (0, 1, 0) regardless, so they do not hold the skew. The next surf starts from the kept
pose.

## Direction convention

The tools use these conventions. Yaw 0° is +Z and 90° is +X.

- **Writing:** a spin of `s` °/frame toward `d` is written as `ω = (r·cos d, 0, −r·sin d)`, with
  `r = radians(s) / dt`.
- **Why it points that way:** rotating (0, 1, 0) about ω̂ tips it toward (sin d, 0, cos d).
- **Reading:** `s = degrees(|ω|·dt)` and `d = atan2(−ω.z, ω.x)`.

## Fix options

- **Zero `+0x3DC` and `+0x3CC` when `+0x5C` gains `0x100`.** This removes the snap at its source; a frozen board needs
  no velocity.
- **Or zero them before the step on the next bit `0x1` event.**
- **Write `+0x18` upright on every put-away.** This removes the pose carrier.
- **Lower `+0x3B7` and `+0x697`.** This only bounds the skew bounce.

In this fork:

- **Reset Skews** (Player page) writes `+0x18`, `+0xBC` and `+0xC8` upright and zeroes `+0x3DC`.
- **Fields:**
  - Shield Tilt / Tilt Direction: `+0x18`.
  - Shield Skew (Spin) / Skew Direction: `+0x3DC`.
  - Skew Cap: `+0x3B7` and `+0x697`.
  - Board Velocity: `+0x3CC`.
- **The "Shield surf board (rigid body)" view** draws:
  - the capsule (red at the cap);
  - the axes;
  - the spin arrow and arc;
  - a next-snap ghost;
  - the velocity;
  - the pose up;
  - a line to Link when they are apart.

## Open points

- **The event step:** the function that resets the board from `+0x18` and steps it on a bit `0x1` event is not
  traced. Neither is what decides one step or two.
- **Large turns:** at large turns, `+0x39C` does not match 2·sin(θ/2).
- **Link's side:** the code that copies the board's rotation into Link's matrix, and the code that rights him, are
  not located.
