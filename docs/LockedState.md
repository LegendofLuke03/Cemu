# Locked State: Link leaves the saddle without getting off

Breath of the Wild, Wii U, USA v208 (U-King.rpx). Addresses are guest addresses in that executable or in guest memory.
Guest memory is big-endian. A frame is one 30 fps game frame.

**What this rests on:** the cause is read from the game's code in Ghidra, and one recorded run on the Master Cycle
(`locked_state_probe.py`, 9 December 2026) shows the same sequence. Function and class names come from the Switch decomp
and from the class hashes in the game's AI factories. Statements marked *recorded* are from that run; statements marked
*not tested* come from the code only.

## Summary

Mounting does two things to Link: it ties him to the mount (the **ride link**) and takes his **physics body out of the
world**. Both are undone in one place, when his riding AI state (`PlayerRideHorse`) ends.

That code skips both while an event is active. It assumes the event itself is why Link stops riding, and that he will
go back to riding when it is over. If Link is frozen in those same frames, the freeze ends the riding state instead,
and nothing sends him back.

Link is then on foot as far as his actions go, but still tied to the mount and without a physics body. His character
controller never steps, so no action that moves him through it can move him. That is the Locked State.

While the mount is there it carries him along and can still be driven. He can even shield surf away from it, but then
only the board leaves: the game's own idea of where Link is stays on the mount.

## Reproduction

1. Put an ice Chuchu Jelly on the ground next to a sign.
2. Mount a horse or the Master Cycle and stop by the sign.
3. Draw the bow, shoot the jelly, and read the sign on the same frame.

Link freezes standing on the mount. When the ice ends he can sprint, jump, shield surf and glide, but stays on the
mount. Only shield surfing moves him. If the mount despawns or dies he is still locked. Mounting again normally, or loading a
save, fixes it.

## Cause, step by step

| Step | What the game does | Where |
|---|---|---|
| Mount | Attaches the ride link: riding bit on, character state 3 | `FUN_03305188` |
| | Enters `PlayerRideHorse`: takes the body out of the physics world | `FUN_02D225F4` → `FUN_0344A078` → `FUN_03485F68` |
| Read the sign | The event becomes active: EventMgr `+0x175B0` is set | tested by `FUN_02DDF554` |
| Freeze, same frames | `PlayerNormal` sees Link's frozen bit and switches its child state from riding to `PlayerIce` | `FUN_02D164E8`, at `0x02D176CC` |
| Riding ends | `PlayerRideHorse` leave: **an event is active and Link is alive, so it skips getting off** | `FUN_02D29AFC` |
| Frozen | `PlayerIce` unties Link only if he is dead | `FUN_02C9E50C` |
| Thawed | `PlayerNormal` goes on to standing, walking and so on. None of it puts the body back | |

### The skipped code

`PlayerRideHorse` leave, with the parts that matter:

```
if riding:
    if an event is active, or Link is dead:          # two exceptions: the Lost Woods entry and the sand seal race
        tell the mount (rider link +0x8 |= 2)
        if Link is dead: FUN_0344A064(controller)    # alive: nothing else happens
    else:
        FUN_0330556C(ride link)                      # untie: riding bit off, character state back to 1
        FUN_0344A064(controller)                     # put the body back into the physics world
```

The skip is right for a normal event. `PlayerNormal` itself ends, the event's state (`PlayerDemoRoot`) runs, and when
`PlayerNormal` starts again (`FUN_02D0A9A8`) it finds the riding bit and goes straight back to riding.

The same check exists for the states where Link waits for an event or has just been revived. Each of them tests the
riding bit when it ends and returns to riding. `PlayerIce` has no such check, so this is the hole.

### Why it needs a mount

On foot, Link waits for an event in a state of `PlayerNormal` itself (`PlayerEventStartWait`). While that state runs,
`PlayerNormal` returns before it looks at freezing, so a freeze cannot cut in. While riding, the wait is a state inside
`PlayerRideHorse`. `PlayerNormal` only sees "riding" and still reacts to the freeze.

## The recorded run

| Frame | Event |
|---|---|
| 11690 | The sign's event is active ("loading") and Link is in `PlayerIce`, both first seen on this frame. Riding bit on, body out of the world |
| 11691 | The event is gone again. It never took Link over, so nothing sends him back to riding |
| 11858 | The ice ends. He falls over, gets up, and goes on to `PlayerWait` |
| to 16731 | Tied: he jumps, attacks, side steps, glides and surfs. Over that time the bike carries him about 1.2 km |
| 16731 | The bike is gone: riding bit off, body still out. On the next frame his position jumps 26 m, from the bike to the surf board |
| to 22457 | Walking, jumping, gliding and attacking leave his position unchanged to the centimetre. Only surfing changes it. Being knocked down moves it by a few metres at most, and it snaps back when he gets up |
| 22457 | He mounts again: `PlayerRideHorse` runs |
| 22562 to 22581 | A normal get off: riding bit off, the body is queued and then back in the world. Fixed |

## Surfing away from the mount

While he is tied, three things that normally stay together come apart:

| What | Where it is |
|---|---|
| Link's position (actor `+0x1F8`) | on the mount, every frame (*recorded*) |
| The surf board, his own rigid body while he surfs | wherever he surfs to |
| The controls | both at once: the board and the mount |

**Why the mount still obeys:** the Master Cycle runs its own riding action, `MotorcycleRiddenByPlayer`. Its calc
(`0x02084F30`) looks up the rider and reads his stick and buttons itself (player `+0x1298`). It needs a rider, not
Link's riding state, and the ride link still names him.

**Why his model can turn invisible (likely cause, not confirmed yet):** the camera fades Link out when he is too close
to it. `FUN_02C06E80` (updatePlayerAlpha in the Switch decomp) sets his opacity from a depth: how far in front of the
camera he is. `FUN_02C06680` measures that depth from Link's **position**, not from his model. With the position left on
the mount, the mount only has to come close to the camera, or fall behind it, for the depth to drop below the limit. Link
fades out although the surfing Link is in plain view.

The other candidate is that the game stops drawing him because his position, and not his model, is off screen. The two
are easy to tell apart: in the first case his opacity drops to 0, in the second it stays at 1. The probe and the Player
page now show it.

## Why Link behaves the way he does

- **Actions work:** they are chosen by `PlayerNormal` from the buttons, and he is back in `PlayerNormal`'s own states.
- **He does not move:** the controller step returns early when the body is not in the world (`FUN_03449CB8`, the bit
  at body `+0x50`). Walking, jumping and gliding all move him through that step. *Recorded.*
- **Shield surfing moves him:** a surf is driven by its own rigid body, SurfingCharacter (see SkewGlitch.md).
- **He cannot get on again while the mount is there:** the mount check in `PlayerNormal` (`0x02D1FD28`) refuses while
  the riding bit is set.
- **Losing the mount does not free him:** the ride link's own update (`FUN_03305818`) notices that the mount is gone
  and unties him, but does not put the body back. The riding bit is now off, though, so mounting is allowed again.
- **Mounting again fixes it:** the next time he gets off, the same leave code runs without an event and puts the body
  back.
- **Loading fixes it:** Link is created again, with his body in the world.

So there are two forms:

| Form | Riding bit | Body | Way out |
|---|---|---|---|
| Tied | on | out of the world | lose the mount, then the row below |
| Mount gone | off | out of the world | mount anything, then get off |

## Other ways in that the code allows

Not tried in game.

| Way | Reason |
|---|---|
| Shock instead of ice (electric jelly, shock arrow) | `PlayerElectric` (`FUN_02C89550`) also unties Link only when he is dead |
| A heavy hit or an explosion | the same in `PlayerLargeDamage` (`FUN_02CA9AE0`) |
| Any other event that can start while riding, such as talking to someone | the skip tests for any active event |

`PlayerLaunch` (`FUN_02CAD904`) has the same untie code; its condition was not decoded.

The window is from the frame the event becomes active until Link is handed to it, so a freeze does not have to land on
exactly the same frame as the button press. Being a little late should still work (*not tested*). In the recorded run
both were first seen on the same frame.

## Memory layout

### Link's actor

| Offset | Type | Meaning |
|---|---|---|
| `+0x1F74` | struct | ride link |
| ride link `+0x8` / `+0xC` | ptr, u32 | the mount: process unit and id (`0xFFFFFFFF` = none). Unit `+0x3C` id, `+0x40` actor |
| ride link `+0x18` | u16 | bit `0x1`: riding (`FUN_02D32E50`) |
| `+0x390` | ptr | root AI |
| `+0x39C` → `+0x74` | ptr | AI program: AIs {count, array} at `+0x24C`, actions at `+0x254`, 0x68 bytes each |
| `+0x3A0` → `+0x50` | ptr | character controller (`FUN_037966A8`) |
| `+0x1E7C` | u16 | bit `0x8`: frozen, bit `0x10`: shocked |
| `+0x1F8` | 3x4 f32 | his matrix (position = elements 3, 7, 11) |
| `+0x334`, `+0x338`, `+0x33C` | f32 | opacity is the product of the three (`FUN_037B1394`) |
| `+0x1298` | ptr | controller input; `+0x11C` / `+0x120` the left stick as the bike reads it |

The fade's distances are f32 at `0x10467D14` (fully faded) and `0x10467D18` (fully visible).

### Character controller and its body

| Offset | Type | Meaning |
|---|---|---|
| controller `+0x4` | ptr | rigid body |
| controller `+0xE8` | u32 | bit `0x10000`: the body at `+0x230` is used instead |
| body `+0x50` | u32 | bit `0x8`: in the physics world (`FUN_03485C18`) |
| body `+0x54` | u32 | bit `0x1`: waiting to be added, bit `0x2`: waiting to be removed |

### AI node

| Offset | Type | Meaning |
|---|---|---|
| `+0x8` | s16 | index in the AI program. Entry `+0x24`: class name, `+0x28`: state name |
| `+0xC` | ptr | vtable: `+0x64` enter, `+0x74` leave, `+0xD4` current child, `+0x104` calc |
| `+0x10` | u16 | current child (AIs only); `+0x18` count, `+0x1C` array |

## Tools

| Tool | What it does |
|---|---|
| `scripts/probes/locked_state_probe.py` | Read-only. Logs to `botw/locked_state.txt`: Link's AI state, the riding bit, the mount, his body, the event and its phase, frozen / shocked and the step words on every change, every frame while the glitch is possible, and a LOCKED / RELEASED line with the reason. Each line also has his opacity, how far his position is in front of the camera, and where the mount, the surf board, his physics body, his model and the camera are. |
| Player page, "Locked state" rows | Left column, always there. While riding or locked: the ride link, the body, the AI state, the active event and what locked him. Locked adds how visible his model is and how far the board is from his position. Each can be watched. |
| Player page, "Locked state (stuck on a mount)" | World view: a cage around Link. Green: riding. Yellow: riding with an event active, when a freeze locks him. Red and crossed out: locked, with the tie to the mount, where it happened and the cause. Surfing away adds a yellow ring at the board and a line back to his position. |
| Player page, "Soul (physics body vs model)" | World view: his physics body (purple), his position (yellow) and the bones of his model (cyan), with the distance between them. The bones show him even when he is invisible. |
| `scripts/botw/lockedstate.py` | The reader all of these share. |

## Fix options

- In `PlayerRideHorse` leave, skip getting off only when `PlayerNormal` itself is ending.
- In `PlayerIce`, `PlayerElectric` and `PlayerLargeDamage`, untie Link whether or not he is dead, and put the body
  back.
- In the ride link's update, put the body back when the mount is gone. This fixes the second form only.

## Open points

- Which of the two reasons above makes the model invisible. Needs a run of the updated probe while he is invisible.
- Which function keeps Link's position on the mount while `PlayerRideHorse` is not running. That it happens is recorded.
- Why the sign's event ended one frame after the freeze: refused because Link was frozen, or cancelled while loading.
- Whether a later event (talking to someone, a cutscene) frees him. `PlayerNormal` puts the body back each time it
  starts, so one that takes him over should.
