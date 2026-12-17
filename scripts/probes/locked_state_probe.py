"""Read-only probe for the Locked State glitch: Link stuck on his horse or the Master Cycle after being frozen on the
frame an event starts. The cause and every offset: docs/BotW/Glitches/LockedState.md and botw/lockedstate.py.

What to do: run it, mount up, drop an ice Chuchu Jelly by a sign, and shoot it on the frame you read the sign. Then
try to walk off, jump, shield surf, send the mount away, and mount something again. For the invisible Link: while the
mount is still there, shield surf well away from it until he disappears, and steer the mount from there.

Logs to <scripting data folder>/botw/locked_state.txt: every change of Link's AI state, the riding bit, the mount, his
physics body (in / out of the world), his model's opacity (in tenths), the event and its phase, the frozen / shocked bits and the controller's step
words. Each line also has the positions of the mount, the surf board, his physics body
and his model (its pelvis bone), how far Link's position is in front of the camera
(depth, negative behind it) and the camera (eye, target). Every third frame while he surfs locked; every frame while he rides with an event active and for 2 s after each change of lock state; and a line each
time he gets LOCKED (by what, during which event) or RELEASED (by what)."""
import math

from botw import calls, lockedstate, soul
from cemu import event
from ww import paths

AFTER = 60
MOVED = 0.05                            # metres: "does he move" is logged once a second
WATCH = lockedstate.LockedState()
SOUL = soul.Soul()
S = dict(frame=0, last=None, state=None, after=0, lines=[], dirty=False, place=None, travelled=0.0)


def log(line):
    line = f"frame {S['frame']:6d}  {line}"
    S["lines"].append(line)
    del S["lines"][:-8000]
    S["dirty"] = True
    print("locked_state:", line)


def describe(now):
    e4, e8, fc = now["step"]
    position, mount, board = (("(" + " ".join(f"{v:.2f}" for v in now[key]) + ")") if now[key] else "-"
                              for key in ("position", "mount_position", "board"))
    parts = SOUL.update() or {}
    body, model = (("(" + " ".join(f"{v:.2f}" for v in parts[key]) + ")") if parts.get(key) else "-"
                   for key in ("body", "model"))
    view = calls.camera()
    camera = "(" + " ".join(f"{v:.2f}" for v in (*view[0], *view[1])) + ")" if view else "-"
    opacity = "?" if now["opacity"] is None else f"{now['opacity']:.2f}"
    depth = "?" if now["depth"] is None else f"{now['depth']:.2f}"
    body = {True: "in", False: "OUT", None: "?"}[now["in_world"]] + ("+adding" if now["adding"] else "")
    hit = "".join((" frozen" * now["frozen"], " shocked" * now["shocked"]))
    return (f"[{WATCH.state}] riding {int(now['riding'])} (flags {now['ride_flags']:04X}) mount "
            f"{now['mount_name'] or '-'} body {body}{hit} life {now['life']}  event {now['event_text'] or '-'}  "
            f"AI {' > '.join(now['classes']) or '?'}  step e4 {e4:04X} e8 {e8:08X} fc {fc}  Link {position} at {mount} "
            f"board {board} body {body} model {model}  opacity {opacity} depth {depth} camera {camera}")


print("locked_state: watching Link, his mount and events; log goes to botw/locked_state.txt")


@event.on_frameadvance
def step():
    S["frame"] += 1
    before = S["state"]
    state = WATCH.update(S["frame"])
    now = WATCH.now
    if now is not None:
        if state != before:
            S["state"], S["after"] = state, AFTER
            if state in lockedstate.LOCKED and before not in lockedstate.LOCKED:
                cause = WATCH.cause or dict(by="?", event="")
                log(f"LOCKED by {cause['by']} during {cause['event'] or 'an event that is over'}")
                S["place"], S["travelled"] = now["position"], 0.0
            elif before in lockedstate.LOCKED and state not in lockedstate.LOCKED:
                log(f"RELEASED: {WATCH.release}")
            elif state == lockedstate.LOOSE:
                log("the mount is gone: the riding bit is clear, the body is still out of the world")
        key = (now["link"], now["classes"], now["ride_flags"], now["mount"], now["in_world"], now["adding"],
               now["event_text"], now["frozen"], now["shocked"], now["step"][:2], state,
               None if now["opacity"] is None else round(now["opacity"], 1))
        away = state in lockedstate.LOCKED and now["board"] is not None and S["frame"] % 3 == 0
        if key != S["last"] or S["after"] > 0 or state == lockedstate.ARMED or away:
            S["last"] = key
            log(describe(now))
        elif state in lockedstate.LOCKED and S["frame"] % 30 == 0 and S["place"] and now["position"]:
            moved = math.dist(S["place"], now["position"])
            if abs(moved - S["travelled"]) > MOVED:
                S["travelled"] = moved
                log(f"locked, {moved:.2f} m from where it started  " + describe(now))
        S["after"] = max(0, S["after"] - 1)
    elif before is not None:
        S["state"] = S["last"] = None
        log("Link is not loaded" + (f"; RELEASED: {WATCH.release}" if before in lockedstate.LOCKED else ""))
    if S["dirty"] and S["frame"] % 15 == 0:
        S["dirty"] = False
        (paths.ensure("botw") / "locked_state.txt").write_text("\n".join(S["lines"]) + "\n", encoding="utf-8")


@event.on_stop
def stop():
    if S["lines"]:
        (paths.ensure("botw") / "locked_state.txt").write_text("\n".join(S["lines"]) + "\n", encoding="utf-8")
