# Glitch Summary

Breath of the Wild, Wii U, USA v208 (`U-King.rpx`, game 1.5.0). Addresses are guest addresses; guest memory is
big-endian. A frame is one 30 fps frame (1 m a frame = 30 m/s).

One short entry per glitch or system: cause, how to do it, what matters, and what is still open. The checked code for each
is in [GlitchDecomp.md](GlitchDecomp.md) (same section numbers); full runs and tables are in the files of
[Glitches/](Glitches/) and [Systems/](Systems/). Statements marked *likely*, *assumed* or *not traced* are not confirmed.
The menu's own game systems are in [MenuToolDecomp.md](MenuToolDecomp.md).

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
10. Ragdoll Glitch
11. The Rotation Bug (Boomerang, Lizalfos and Hinox Curse)
12. The boomerang NaN leaving box water
13. `IsPlayed_DemoXXX_X` flags: a reference system
14. Shared mechanisms
15. Where sources differed

> **Legend:** 🧩 <span style="color:#2563eb">section</span> · 🔴 <span style="color:#dc2626">cause</span> ·
> 🟢 <span style="color:#16a34a">fix</span> · 🟣 <span style="color:#9333ea">open</span> ·
> 🔗 <span style="color:#0891b2">connections</span> · ⚙️ <span style="color:#6b7280">addresses</span>

## <span style="color:#2563eb">🧩 1. Link's bodies: the soul, the actor and the physics controller</span>

Sources: PlayerSoul.md, SpeedCap.md, LockedState.md, MoonJumpGlitch.md.

- **Soul:** Link's main physics body, the body of his character controller (`cc`). **Actor:** his own position and
  matrix (`player +0x1F8`), used by his model, shadow and most checks. Many glitches below are these two coming apart.
- **Shape:** an 18-point prism, 0.7 m wide, mass 200, pointed foot (a cone up to 0.5 m, so he steps over edges). Forms at
  `cc +0x1E0`: 0 standing (top 1.8 m), 1 crouching (1.1 m, also used by the knock-down ragdoll), 2 climbing (1.3 m).
  No arms or shield: hits use `TgtChemical` and capsules on his bones. Stand-ins: `RollingBody` in a ragdoll,
  `SurfingBody` / `SurfingCharacter` on the shield.
- **Normal play:** the action sets a speed, Havok moves the soul, and `Actor::updateMtxFromPhysics` (`0x0379DD70`, via
  Link's `0x02D67CF4`) copies the soul's matrix into the actor and its velocities × 1/30 into `+0x25C` / `+0x268`. The
  soul leads; nothing checks that the two match.
- **On a horse:** `0x02D4775C` binds his model to the saddle (`player +0x328`) and joins the soul to a body `Riding` with
  a Havok joint (breaks only at 1,000,000). Getting off (`0x02D474F0`) removes both only if the rider link's mark says
  "bound" (`+0x1F74 +0x1F8` bit 0x1).
- **Pulls:** `0x0344B168` (to a point), `0x0344B07C` (to a matrix), the surf tick: speed = (target − centre) / step,
  so distance × 30, meant to arrive next frame. The speed is real, walls still stop it. `0x0344B964` places the body at
  once (no speed); `0x0344B8E4` takes no target.
- **Controller tick** (`0x0335C590`): one job a frame: climbing, surfing, sand seal, ragdoll or normal. Normal: soul leads.
  Surfing: board leads, soul pulled. Ragdoll: `RollingBody` leads, soul pulled.
- **Speed after a pull:** Havok keeps a body's speed until changed. A pull stopped before arriving (another action, e.g.
  the paraglider) leaves its full speed, up to 104.375 m/s; in the air nothing removes it, on the ground it is gone in a
  frame or two.

🟣 **<span style="color:#9333ea">Open.</span>** When the leftover saddle joint pulls the soul back to the actor (seen
walking, after a hard landing, surfing); the 20 m safety net (PlayerSoul.md puts it in `FUN_0335BF9C`; the tick calls
`FUN_0335BCB4` / `FUN_0335BD24` instead, not opened).

⚙️ **<span style="color:#6b7280">Addresses.</span>** Player: `*(0x10463F38) +0x30`. cc: `*(player +0x3A0) +0x50`
(`0x037966A8`), its body `+0x4` (`+0x230` while `+0xE8` bit 16). ctrl (physics controller): `player +0x1328`, a separate
0x214-byte object; `+0x8` cc, `+0xC` ragdoll, `+0x10` `RollingBody`, `+0x14` first bone, `+0x6C` surf object, `+0xB0`
flags (`0x2000` ragdoll, `0x80` over, `0x400000` spun too fast, `0x800000` check saved point). Ride link `player +0x1F74`.

🔗 **<span style="color:#0891b2">Connections.</span>** The pull and its 104.375 m/s cap drive Ragdoll Lock's runaway
glider, the Moon Jump split and the Horse Slide launch.

## <span style="color:#2563eb">🧩 2. Speed and spin caps, and the ragdoll snap</span>

Sources: SpeedCap.md, PlayerSoul.md. Not a glitch: the limits the others run into.

- **Caps:** Havok stores each limit in one byte, so only some values exist (table `0x103FEB30`): soul and `RollingBody`
  104.375 m/s (asked for 100); bones and other bodies 202.8125 (asked for 200); spin 202.8125 rad/s, `RollingBody` 44.
  Surf board 17.36 m/s on the ground, 145.5 in the air; sand seal 22.6. Falling (not ragdoll): 60 m/s down. The cap is on
  the whole speed, so no state goes faster than the soul's 104.375 m/s. Teleports and warps have no limit.
- **Ragdoll start** (`0x0335C990`): his speed is cut to 60 m/s sideways, 50 up, 100 down, spin 35 rad/s; the hit's push
  (× 0.9) comes on top; the ragdoll joint breaks at 10000.
- 🔴 **<span style="color:#dc2626">The snap.</span>** Not a speed check: every ragdoll frame `0x0335B9F0` measures from
  the soul (0.5 m up) to `RollingBody`, which the soul follows one frame late. Over 3.0 m: ragdoll over. So a falling
  ragdoll ends at about 86 m/s (recorded), ~90 sideways, ~94.5 up. Falling gains 0.52 m/s a frame: about 240 m of fall.
- **Spin cut-off** (`0x03359ABC`): ends the ragdoll if the slowest-turning bone passes 80 rad/s, or one picked bone 120.
  The second test picks the bone by its speed in m/s but compares its spin: a developer mistake, so flying fast never
  ends a ragdoll. Also ends it if the joint physics breaks.
- **Afterwards:** the snap loses the speed (one more frame, then ~1 m/s); the paraglider keeps about half; the spin
  cut-off zeroes every body.

🟣 **<span style="color:#9333ea">Open.</span>** Snap speeds other than falling are worked out, not measured; whether the
time step lengthens below 30 fps; which code removes speed after the snap.

## <span style="color:#2563eb">🧩 3. Apparatus Storage: an event that never begins</span>

Source: ApparatusGlitch.md.

🔴 **<span style="color:#dc2626">Cause.</span>** A shrine terminal starts `Demo043_0`, which stays "loading" because the
event freeze is left on. One switch freezes all events (EventMgr `+0x1752C` = 2; `0x031C9744` skips frozen events): the
pause menu turns it on, a memory screen turns it off and on again (`0x02F11524` / `0x02F115D4`), closing the menu turns it
off. If the memory screen has the last word, the menu is closed but events stay frozen. The stuck event has not taken
Link, so after 2–6 s he stops waiting (`PlayerEventStartWait` → `PlayerWait`) and can move, but it already counts as the
running event (`+0x175B0`), and `0x031C80B4` refuses every other event (unless it is a priority-500 event or forced).

**Reproduction.** Shield out at a terminal, press crouch + Camera rune together; use the terminal; pause, hold an item,
unpause; pause, watch a memory.

**Effects while it runs.**

- No triggers, prompts, cutscenes, void-out or game over: refused, not queued.
- No burning, freezing or shock (`0x02D44414` returns early during an event, *likely* all three); endless stamina; time
  and weather stand still; no saving. Hearts are not endless.
- The void: `PlayerNormal` asks for `Demo048_0` (player `+0x8E4` bit 0x100), it is refused, and Link waits in
  `PlayerHellStartWait`, asking again every frame.
- Stored weather and heat: the world manager (`0x03678C38`) counts its effect timers down only when no event runs, so one
  touch of a set weather or hot/cold air stays.

**After a load.** Link is never deleted; he is reset only when he wakes from sleep (`0x0378B838`, the generic actor
wake), which also reads the new save. A load asks him to sleep (step 5) but cancels events only at step 0x10. In between
the stuck event plays and takes him, so he never sleeps and nothing is read: he keeps old hearts (30 hearts in a 3-heart
save), voids out at once near (0, 0, 0), is not mounted on a horse save (a later real wake puts him back on that horse,
wherever it is), and may get a **broken glider** (opens, but he free-falls).

**Ending it.** Open and close the pause menu: the event plays and ends. A second clean load should fix Link (*likely*).

🟣 **<span style="color:#9333ea">Open.</span>** The broken glider: only lead is main RigidBody word `+0xA8` = `0xE`
broken vs `0xA` good.

🔗 **<span style="color:#0891b2">Connections.</span>** Sets up Ragdoll Lock. The same "event active" state makes
`PlayerRideHorse` skip getting off in Locked State.

## <span style="color:#2563eb">🧩 4. Ragdoll Lock: a ragdoll nobody switches off</span>

Source: RagdollLock.md.

🔴 **<span style="color:#dc2626">Cause.</span>** The ragdoll is a physics switch (`ctrl +0xB0` bit 0x2000), not an AI
state. `PlayerSlippingDown` turns it on, and its leave (`0x03349988`) turns it off (`0x03359A44`) only if Link is alive
and no void-out is requested; otherwise it leaves it for the death or void-out event. In Ragdoll Lock that event is
refused (another event runs), Link eats and lives, and no state is left to switch the ragdoll off.

**Reproduction.** Apparatus Storage with under a heart, ragdoll into a void plane, pause, eat, unpause. Overworld: hold
the One-Hit Obliterator and ragdoll into a void as a Korok puzzle completes (`Demo017_0`), eat at the seed prompt.

- **What he can do:** the AI runs normally (weapons, "walking"); only the body is the ragdoll's. Shield surfing comes
  before the ragdoll in the job order, so it works.
- **Runaway glider:** the soul is pulled to `RollingBody` at gap × 30 every frame, and the "over" bit is never read. With
  the glider open (`0x0335D704` sets `+0xB0` bits 0x10000 / 0x40000), `0x03359ABC` adds soul speed × frame time to the
  model's root matrix (`ctrl +0x7C` `+0x34`, *inferred* to be the model) every frame. That is the whole gap, so the gap
  doubles each frame: 21 m → 2.9 km in 8 frames.
- **Camera:** follows a point (player `+0x1268`) that eases toward `RollingBody` whenever `+0xB0` bit 0x40 is set
  (`0x02D32F64`); `0x03359A44`, the skipped stop, is what clears it. Lock-on and prompts measure from the same point.
- **SensorForArea spinning:** it follows no bone; `0x02D62838` pulls it to Link each frame (`0x0348A4BC`) and requests
  spin 0. `0x034A3BDC` compares the request with the game's copy (`+0x38`), not the body, and drops an equal request.
  When the runaway moves it at 1.35 million m/s, Havok's emergency stop (§11) sets its spin to (1, 0, 0); the copy still
  says 0, so "spin 0" never reaches it. It survives loads; a load during Apparatus Storage ends it.

🟢 **<span style="color:#16a34a">Ways out.</span>** A real game over or void-out once no event blocks it, or loading a
save (both recorded); a warp, a new ragdoll, or spinning past the cut-off (not tried).

## <span style="color:#2563eb">🧩 5. Horse Moon Jump: Link on two horses at once</span>

Sources: MoonJumpGlitch.md, PlayerSoul.md.

🔴 **<span style="color:#dc2626">Cause.</span>** The Mounted Archery finish gets Link off his horse only if
`Horse_Is_LastRidden_Owned` is off, then always puts him on his registered horse. While he tames a wild horse the
registered horse is still the last ridden (`HorseRiddenAI` enter `0x032D9714` sets it at once only for non-wild horses),
so the get-off is skipped and the tie (`0x03305188`, no "already riding" check) moves him to the registered horse while
he still sits on the wild one.

**Reproduction.** Start the mini game on your registered horse, jump onto a wild horse from the cliff, let the timer run
out while it bucks.

- **Two horses:** the ride link names only the registered horse; getting off (`0x0330556C`) frees only that one, and only
  partly (Link may not touch her, so her rider mark stays and she cannot be mounted until she reloads).
- **Model stays on the wild horse:** mounting marks the bind "not bound" (`0x02D470A8`); the rebind step needs to read
  the new horse, which needs it to be Link's update partner, but he has room for one partner (the wild horse;
  `0x0378B8E0` drops the second). Getting off clears `player +0x328` only if "bound", so the bind stays for good.
- **Body parts split:** model, hurtbox and actor position stay with the saddle; `TgtChemical` and `SensorForArea` follow
  his main body.
- **Moon jump:** Link's update runs the ground check only while `+0x328` is 0, so the "standing" bit (`+0x8EC` bit 0x1)
  is never cleared once a walk sets it; the fall check (inside `FUN_02D164E8`) and the jump never look at the ground.
  Every jump press works in mid-air. Revali's Gale, a map load or mounting clears it.
- **Frozen respawn and save point:** `0x02D635FC` updates the respawn point (`+0x1D14`) only when Link is on the ground
  or riding; with no ground check he is neither, so it is blocked.

**MJWW (MoonJump Wrong Warp).** A Travel Medallion warp copies your last save place into the warp manager
(`*0x104698F8`, `0x02139DB8`), and on arrival (`Demo005_1` `WarpMarker`, `0x02DD4918`) sets `WarpDLC_DestPos` to Link
and a pending byte (`+0x37E`). While the save point is blocked and pending is set, `0x02D635FC` writes that old place
(map type and name too) into the save every frame and reads the respawn point from `WarpDLC_DestPos`. The first unblocked
frame clears pending; in the glitch it never comes. So every save, including saves loaded later, goes back to where you
saved before the warp (the Final Trial in the first run, a shrine in another). From the Trial of the Sword the copy is the
Master Sword's place (F-2). The respawn point can become (0, 0, 0) in a save that never placed a medallion. Mounting, a
new medallion warp, or closing the game fixes it; a file already saved wrong is not repaired.

🟢 **<span style="color:#16a34a">Fix.</span>** Mount any horse once the wild horse is gone: a new partner tie, a proper
bind, an unblocked save point, and the next get-off clears `+0x328`.

**Other events.** Any event running `Demo_RideHorse` while Link rides something else: the Kakariko guards in `Find_Impa`
work; the horse race finish softlocks (the event pauses non-members, and Link is paused with the wild horse); Hestu and
the Ganon fight do not work.

🔗 **<span style="color:#0891b2">Connections.</span>** The leftover saddle joint is the *likely* source of the soul's
pulls back to the actor (§1).

## <span style="color:#2563eb">🧩 6. Locked State: Link leaves the saddle without getting off</span>

Source: LockedState.md.

🔴 **<span style="color:#dc2626">Cause.</span>** Mounting ties Link to the mount and takes his body out of the physics
world (`FUN_02D225F4` → `FUN_0344A078` → `FUN_03485F68`). `PlayerRideHorse`'s leave (`0x02D29AFC`) undoes both only when
no event is running and he is alive (or at the Lost Woods entry or in the sand seal race); during an event it only flags
the mount, expecting him to ride on afterwards. If he is frozen in the same frames, `PlayerNormal` ends riding for
`PlayerIce`, which unties him only if he is dead for good (`0x02C9E50C`, `FUN_02D8E888`). Nothing puts the body back.

**Reproduction.** Ice Chuchu Jelly by a sign; mount and stop at the sign; shoot the jelly and read the sign on the same
frame.

- Actions work, but walking, jumping and gliding cannot move him: the controller step needs the body in the world
  (`0x03449CB8`, body `+0x50` bit 0x8). Shield surfing moves him (its own body).
- While tied his position stays on the mount, which can still be driven; the Master Cycle reads the stick itself.
- Losing the mount unties him (`0x03305818`) but does not put the body back. Mounting again and getting off normally, or
  loading a save, fixes it.
- Other ways in (not tried): shock (`PlayerElectric`), a heavy hit (`PlayerLargeDamage`), `PlayerLaunch`.

🟢 **<span style="color:#16a34a">Fix options.</span>** In the leave, skip getting off only when `PlayerNormal` itself
ends; untie and restore the body in `PlayerIce` / `PlayerElectric` / `PlayerLargeDamage` whether or not he is dead.

## <span style="color:#2563eb">🧩 7. Horse Slide: the ledge guard's push-back plane outlives a ride</span>

Source: HorseSlide.md.

🔴 **<span style="color:#dc2626">Cause.</span>** At a ledge with the guard on (ZL, among others), `0x0335A008` arms a
plane in the character controller (`[cc +0x1C]`: `+0x28` armed, `+0x2C` point, `+0x38` normal) through the edge, facing
back onto the ground. Each controller step that finds Link's capsule past it sets his velocity along the normal to the
distance past it: a small nudge at a real ledge. Only the end of a step that runs (`0x0344DF94`) clears it. While riding
the step is skipped (body out of the world), so a plane armed on the mount frame lasts the whole ride, and the first step
after getting off finds him tens of metres past it: a launch, capped at the soul's 104.375 m/s.

**Reproduction.** Hold ZL at a ledge on a slope, jump onto the horse, ride away, get off. Warp variant: open the map near
the end of the dismount animation and warp; he is launched on arrival.

- A jump does not keep it (the next normal step uses and clears it); a mount does.
- When the game pauses, the step from the frame before still finishes (`0x037A6EC4` runs it before the pause check) and
  clears the plane, unless that step was itself skipped, as at the end of the dismount.
- Kept by riding, the Master Cycle Zero, loads and paused frames; not by climbing, gliding, surfing or other actions.

🟢 **<span style="color:#16a34a">Fix options.</span>** Clear the armed byte on mount or on any skipped step; ignore a
plane far from Link.

🟣 **<span style="color:#9333ea">Open.</span>** Meanings of the step-flag bits (cc `+0xE4` / `+0xE8`); swimming untested.

## <span style="color:#2563eb">🧩 8. Shield-surf skew (snap) glitch</span>

Source: SkewGlitch.md.

🔴 **<span style="color:#dc2626">Cause</span>** (from logs). The surf runs on its own body, `SurfingCharacter` (surf object
`ctrl +0x6C`, `+0x8`). On a slope the surf update (`0x0335E468`) gives it a real pitch rate. Putting the shield away early
freezes the body without clearing its angular velocity (`+0x3DC`). Damping acts only while a body steps, so the spin
stays. Each later surf start, end or put-away steps the board once or twice, turning it by |ω|·dt (typically 15–21°),
and Link's matrix copies it that frame: the snap. A smaller second carrier is the surf object's stored pose (`+0x18`).

**Reproduction.** Surf down a slope, put the shield away while the board still pitches, then surf again or take the
shield out and away. Bullet-time surfing on a slope can store 157+ rad/s: the "skew bounce", bounded by the 202.8 rad/s
cap.

- Surf flags `+0x5C` as the code uses them: 0x1 the surf tick runs (`0x03361D94`), 0x2 ground within 75° of up, 0x100 a
  per-frame space check (a hit sets 0x200 and stops the tick). The logs read 0x1 as "event", 0x2 as "shield out" and
  0x100 as "frozen after a put-away".

🟢 **<span style="color:#16a34a">Fix options.</span>** Zero `+0x3DC` / `+0x3CC` on a put-away; write `+0x18` upright on
every put-away.

🟣 **<span style="color:#9333ea">Open.</span>** The code that freezes and later steps the board, and the code that copies
its rotation into Link and rights him.

## <span style="color:#2563eb">🧩 9. Link's whole-body flip</span>

Source: botw-port.md Round 33.

🔴 **<span style="color:#dc2626">Cause.</span>** A forward shield jump with a 90°/frame stored skew (§8), unequipping mid
air, rolls Link's main body. The game turns him back upright at about 0.145 × (180 − flip) °/frame, capped near 17; at
exactly 180° that is 0, so he stays upside down. The flip lives in his main Havok body (angular velocity `+0x1C0`), which
`0x0379DD70` copies into `+0x268`.

🟣 **<span style="color:#9333ea">Open.</span>** The righting routine. `FUN_0344B2BC` was the candidate but is ruled out: it
is a generic "face this direction" used by 28 callers and turns the full way in one step, not zero at 180°. A write
breakpoint on body `+0x1C0` while flipped will find it.

## <span style="color:#2563eb">🧩 10. Ragdoll Glitch</span>

Source: RagdollGlitch.md.

🔴 **<span style="color:#dc2626">Cause.</span>** The surf state (`FUN_02CCCFA8`) stores an impulse and the world point
where it applies in the physics controller (`0x0335D254`: `ctrl +0xB4`, `+0xC0`) for a surf crash's ragdoll. Only the
ragdoll start (`0x0335C990`) uses and clears them. Unequipping the shield ends the surf without a ragdoll, so the impulse
stays; a warp leaves its point kilometres away. The next ragdoll (e.g. a bomb) applies it at that point to `RollingBody`
and all 15 bones (`0x0348C8FC` → `0x034A00E0`). The huge lever arm makes every bone spin about one shared axis; Havok
caps it at 202.8 rad/s, but one step still tears the bones apart and the ragdoll ends that frame, leaving them stretched.

**Reproduction.** Shield surf, unequip the shield, warp far away, get ragdolled.

- Spin per bone ∝ its inverse inertia: vs the root, spine 0.56×, head 4.76×, wrists 13.6×.
- Normal bones get request flags `0x41` and ~55 frames; broken ones `0xC1` (spin queued too) and end the same frame.

🟢 **<span style="color:#16a34a">Fix options.</span>** Clear `ctrl +0xB4..+0xC8` whenever Link is not surfing, or when the
point is far from him.

🟣 **<span style="color:#9333ea">Open.</span>** Which conditions pick each store site; whether a normal surf crash uses the
same path (*assumed*); the size of the no-warp kick.

## <span style="color:#2563eb">🧩 11. The Rotation Bug (Boomerang, Lizalfos and Hinox Curse)</span>

Sources: RotationBug.md (= boomerang-nan-research.md).

**What you see.** A spinning boomerang thrown at the bottom of a box-shaped water volume with another object in it stops
at the edge and turns steadily. Solid objects it touches shake, and the shaking spreads by touch (Link too, via a shaking
bomb). A shaking object touching something normally still (a shrine door) makes it slide due east at 1 m/s, turning.

🔴 **<span style="color:#dc2626">Cause.</span>** Disabled water contacts stay in the solver. Havok disables a contact by
setting its target speed to −HIGH (`HK_QUADREAL_HIGH` = 1.8446726e19, at `0x103FE380`), and the solver keeps that as each
point's data: −1.845e19 on all 8 water points. Harmless while the boomerang is alone with the water; when a second loose
object is solved with them, HIGH-sized products overflow and NaN (`FFC00000`) lands in the kept data of every pair in the
touching group (run 11). Each step a pair starts from last step's values, so it spreads by touch (*likely*).

- **The emergency stop:** every step `0x040CA114` runs `0x040CCB88` on each non-fixed body; any velocity component over
  1,000,000 (`0x1047FFF0`) or NaN sets speed and spin to (1, 0, 0) (vector at `0x105BB2C0`): 1 m/s east, 1 rad/s.
  A body nothing else moves keeps it (the door); a loose one only shakes.
- **Where it lives:** in the pair's data, not in either object. Magnesis does not cure it; warping away (unloading the
  bodies) does.
- Lizalfos and Hinox curses are Switch-only; only the Boomerang Curse is known on Wii U.

## <span style="color:#2563eb">🧩 12. The boomerang NaN leaving box water</span>

Source: boomerang-nan-explanation.md.

🔴 **<span style="color:#dc2626">Cause.</span>** A flaw in Havok's speed clamp after the solver (`0x040CBC80`; same in
`0x040CA374`). If speed² is over the limit it scales the velocity by max × 1/√speed². When speed² is +∞,
`rsqrte(∞)` = 0 and the refinement step computes 1 − ∞ × 0 = NaN (`0x040CC13C`; spin `0x040CC1B4`), which is stored into
the body. The reset that follows only fires if speed² is NaN, but it is +∞ (equal to itself), so it is skipped.

- Trigger: any velocity component near HIGH (1.84e19) or already infinite.
- The limits come from the body's speed bytes (`+0xBA` / `+0xBB`), decoded through the table at `0x103FEB30`.

🟢 **<span style="color:#16a34a">Fix.</span>** Check each component is finite before squaring, or test the scaled result.

🟣 **<span style="color:#9333ea">Open.</span>** How leaving box water feeds HIGH into the solver (*suggested*: a water
point disabled on exit keeps its ±HIGH data, and re-enabling clears only the flag).

## <span style="color:#2563eb">🧩 13. `IsPlayed_DemoXXX_X` flags: a reference system</span>

Source: IsPlayedDemoFlags.md (full tables there). Not a glitch.

- **By name:** `0x02E1CC84` reads a bool from GameDataMgr buffer `+0x710` or `+0x700`.
- **By handle:** 66 pre-resolved handles at `0x10466430`–`0x10466534` (names `0x102012A8`…), filled at start-up by
  `FUN_02DE6BF4`; getters and setters `0x02E194E4`–`0x02E19604`.
- **Built names:** Captured Memories `"IsPlayed_Demo%03d_0"` (`0x02F3E100`, 126–137); the Adventure Log.
- **FirstTower quest:** step `Finish` sets `FirstTower_Finish` once its dependency `IsPlayed_Demo164_0` is set
  (`0x034EA474`), but only after the step before it (`FirstTower_Activated`).

## <span style="color:#2563eb">🧩 14. Shared mechanisms</span>

- **Events that run but never take Link:** Apparatus Storage's stuck event blocks all others; that is what Ragdoll Lock
  and Locked State need. The horse race softlock is the opposite: an event that pauses Link with it.
- **Cleanups skipped on an unexpected exit:** `PlayerSlippingDown` (Ragdoll Lock), the get-off's "bound" mark (Horse Moon
  Jump), `PlayerIce` (Locked State), the step that clears the plane (Horse Slide), the put-away (skew), the ragdoll start
  as the only clear (Ragdoll Glitch).
- **Riding takes the body out of the world:** Locked State keeps it out; Horse Slide's plane survives the skipped steps.
- **The early shield put-away:** the skew glitch, the whole-body flip and the Ragdoll Glitch all start with it.
- **Havok's (1, 0, 0) stop:** SensorForArea's spin (§4), the Rotation Bug's east slide (§11), skipped by the NaN clamp
  (§12).
- **Link never sleeping:** a load during Apparatus Storage carries hearts, riding state and SensorForArea's spin over.

## <span style="color:#2563eb">🧩 15. Where sources differed</span>

- **Speed limits:** 104.375 vs 104.4 m/s, 17.36 vs 17.4, 202.81 vs 202.8 are the same values, rounded (table
  `0x103FEB30`: 104.375, 17.359375, 202.8125).
- **Constant table:** `0x103FE330` is `HK_QUADREAL_1000` (1,0,0,0), not HIGH; HIGH is at `0x103FE380`. The copy into
  `.bss` is at `0x03F8E588` (not `FUN_03F8E3D0`, a hash-map remove).
- **The (1, 0, 0) reset:** both readings hold: `0x040CCB88` runs in place from `0x040CA114` / `0x040CA374`, and on stack
  copies in `0x040CBC80`.
- **`ctrl +0xB0`:** `0x800000` (check saved point) and `0x400000` (spun too fast) are different bits.
- **Corrections from the Ghidra pass:** listed in GlitchDecomp.md §15.
