# Why the Boomerang Goes NaN Leaving Box Water — Plain-English Writeup

Breath of the Wild, Wii U v1.5.0 (U-King.rpx). Traced live in Ghidra via GhidraMCP. All analysis read-only.

## 1. The exact cause
There's a bug in Havok's speed cap — the code that, after each physics step, pulls any body moving too fast back down to a maximum speed. The cap does `1 / sqrt(speed²)` to get a scale factor. If a velocity is already enormous, `speed²` overflows to infinity, `1/sqrt(infinity)` comes out as 0, and the very next instruction computes `1 − (infinity × 0)`. Infinity times zero is undefined, so the hardware produces **NaN**, and that NaN gets written straight into the body's velocity.

On the Wii U binary this is the instruction at `0x040CC13C` (`ps_nmsub`) for linear velocity, and `0x040CC1B4` for angular. The trigger is any velocity component reaching about 1.84×10¹⁹ — exactly Havok's internal "HIGH" sentinel value — or already being infinite. One HIGH-sized component is enough to overflow `speed²` (HIGH² = 3.40282e38, right at the float maximum).

## 2. The call chain
Each frame, the integrate-motions step (`FUN_040DF494`, Havok's "StIntegrateMotions") runs after the solver. It calls the per-body update loop (`FUN_040CBC80`, or the sibling `FUN_040CA374` when the flag byte at +0x3C is set), which reads each body's motion-type byte at body+8, writes the solved velocity into the body, and then runs the speed cap — where the NaN is born. The hop from *box-water exit* into the solver carrying the HIGH value is not yet traced in code (inference; see confidence).

## 3. Why the post-solver reset doesn't catch it
Right after the cap, there's a sanity check that's supposed to catch bad velocities and reset them to (1,0,0). But it tests for NaN by comparing `speed²` with itself. That check runs on the value *before* the NaN is created — when `speed²` is still `+infinity`, not NaN. And `+infinity == +infinity` is true, so the value looks "fine" and the reset is skipped (`040cc164`/`040cc174`). The one case the reset *does* catch is a velocity already NaN going in; a merely-infinite one slips through and is turned into NaN by the cap itself. The guard and the bug are mismatched by one step.

## 4. What a fix would look like
- **Clamp or reject before squaring.** Check each component against HIGH (or just `isfinite`) *before* computing `speed²`, and reset to a safe velocity then, so the overflow never happens.
- **Fix the NaN guard's ordering.** Make the sanity check test the *scaled result* for NaN/inf (after the cap), not `speed²` beforehand.
- **Stop the HIGH value from reaching the solver (root cause).** When a water contact point is disabled on exit, its stale ±HIGH solver data is never cleared, so re-enabling the point feeds HIGH back in. Clearing that solver data on teardown/re-enable removes the input entirely.

## Confidence
- **Confirmed from the binary:** the NaN arithmetic, the skipped reset, the addresses, the constants, the dispatch, and the constant-table copy.
- **Likely:** that this is the boomerang's NaN specifically.
- **Unknown:** the boomerang's runtime motion type; the body of `someFunction2` (buoyancy); the solver instruction that turns −HIGH into a velocity; how water exit leads into the solver.

## How to confirm in Cemu
1. Execution breakpoint at `0x040CC13C` (or `0x040CC1B4` for angular) for when f22/f23 = 0x7F800000 (+inf). r17 is the body (entity + 0xE0).
2. Memory-write breakpoint on the boomerang's body + 0xD0. The NaN write should come from `0x040CC16C`.
3. On hit, read the solver's velocity for that body at r30 + 0x10 and + 0x20 — should hold ~1.8e19.

---
Full technical detail, every address, and the constant-table mapping are in `/workspace/condensed/botw-decomp-findings.md`, section 11.
