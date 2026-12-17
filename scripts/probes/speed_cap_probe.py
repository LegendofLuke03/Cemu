"""Read-only probe: Link's state, his speed and spin, and whether a limit is holding him. Explanation: docs/BotW/Systems/SpeedCap.md
and botw/speedcap.py.

What to do: run it and play. Useful: a long fall, a knock-down on a steep slope, a bomb or Guardian hit while he is a
ragdoll, shield surfing on the ground and in the air, a sand seal, a horse.

On screen: his state, his speed and spin against the limits, and in red what is capped.
Logs to <scripting data folder>/botw/speed_cap.txt. At the top, a table of every state: the fastest it got and for how many
frames it was at a limit. Then the events:
  CAPPED       a limit is reached, and how long it lasted
  LIMIT        the game changed a body's limit
  RAGDOLL      start speed, every frame (speed, distance to the soul, the speed that would cancel it), why it ended, and
               his speed in the 12 frames after it
  FAST         his speed sideways and up, every 5 frames while he is over 60 m/s"""
from botw import speedcap
from cemu import event, overlay
from ww import paths

WATCH = speedcap.SpeedCap()
WHITE, DIM, RED = 0xFFFFFFFF, 0xFFB0B0B0, 0xFFFF5252
KEEP, AFTER, FAST = 12000, 12, 60.0
S = dict(frame=0, last=None, caps={}, held={}, table={}, lines=[], dirty=False, start=0, after=0)


def log(line):
    S["lines"].append(f"frame {S['frame']:6d}  {line}")
    del S["lines"][:-KEEP]
    S["dirty"] = True


def note(now, limits):
    """Adds the frame to the table of states."""
    for name, part in now["bodies"].items():
        row = S["table"].setdefault((now["job"], now["action"], name), dict(frames=0, speed=0.0, spin=0.0, fall=0.0,
                                                                            caps=set(), spin_caps=set(), capped=0))
        row["frames"] += 1
        row["speed"], row["spin"] = max(row["speed"], part["speed"]), max(row["spin"], part["spin"])
        row["caps"].add(round(part["cap"], 1))
        row["spin_caps"].add(round(part["spin_cap"], 1))
        row["capped"] += any(limit.startswith(name) for limit in limits) or (name == "soul" and "falling speed" in limits)
        if name == "soul" and now["fall"]:
            row["fall"] = max(row["fall"], now["fall"][0])


def limits_changed(now):
    for name, part in now["bodies"].items():
        caps = round(part["cap"], 1), round(part["spin_cap"], 1)
        if name != "fastest bone" and S["caps"].get(name) != caps:
            before = S["caps"].get(name)
            log(f"LIMIT {name}: " + (f"{before[0]} m/s, {before[1]} rad/s -> " if before else "")
                + f"{caps[0]} m/s, {caps[1]} rad/s")
            S["caps"][name] = caps


def ragdoll(now, last):
    was = last is not None and last["job"] == "ragdoll"
    if now is not None and now["job"] == "ragdoll":
        rolling = now["bodies"].get("RollingBody")
        if not was:
            S["start"] = S["frame"]
            log(f"RAGDOLL starts after {last['action'] if last else '?'}, soul {last['bodies']['soul']['speed'] if last else 0:.1f} m/s")
        if rolling:
            spin = "bones {:.0f} to {:.0f} rad/s".format(*now["bones"]) if now["bones"] else ""
            log(f"  ragdoll {rolling['speed']:.1f} m/s, cancelled at {speedcap.snap_speed(rolling['velocity'], now['step']):.1f}, "
                f"{now['gap']:.2f} m from the soul, soul {now['bodies']['soul']['speed']:.1f} m/s, {spin}, step {now['step'] * 1000:.0f} ms")
    elif was:
        soul = f", soul now {now['bodies']['soul']['speed']:.1f} m/s" if now else ""
        log(f"RAGDOLL over after {S['frame'] - S['start']} frames -> {now['action'] if now else 'Link is gone'}{soul}. "
            + speedcap.ragdoll_end(last, now))
        S["after"] = AFTER


def movement(now):
    """His own speed after a ragdoll, and while he is fast."""
    soul, after = now["bodies"]["soul"], S["after"] > 0 and now["job"] != "ragdoll"
    S["after"] = max(0, S["after"] - 1)
    if after or (now["job"] != "ragdoll" and soul["speed"] >= FAST and S["frame"] % 5 == 0):
        sideways, up = speedcap.split(soul["velocity"])
        log(f"  {'after the ragdoll' if after else 'FAST'}: {soul['speed']:.1f} m/s, {sideways:.1f} sideways, {up:.1f} up, "
            f"in {now['action']} ({now['job']})")


def show(now, limits):
    overlay.clear()
    soul = now["bodies"]["soul"]
    rows = [(WHITE, f"{now['action']}  ({now['job']})"),
            (WHITE, f"soul {soul['speed']:.1f} / {soul['cap']:.1f} m/s   spin {soul['spin']:.1f} / {soul['spin_cap']:.1f} rad/s")]
    if now["fall"]:
        rows.append((DIM, f"falling {max(0.0, now['fall'][0]):.1f} / {now['fall'][1]:.1f} m/s"))
    for name, part in now["bodies"].items():
        if name != "soul":
            rows.append((DIM, f"{name} {part['speed']:.1f} / {part['cap']:.1f} m/s   spin {part['spin']:.1f} / {part['spin_cap']:.1f}"))
    if now["gap"] is not None:
        cancel = speedcap.snap_speed(now["bodies"]["RollingBody"]["velocity"], now["step"])
        rows.append((RED if now["gap"] > speedcap.TEAR else DIM, f"ragdoll {now['gap']:.2f} / 3.00 m from the soul, "
                                                                 f"cancelled at {cancel:.0f} m/s"))
    rows += [(RED, f"CAPPED: {limit}, {text}") for limit, text in limits.items()]
    for index, (color, text) in enumerate(rows):
        overlay.text((16, 420 + 20 * index), color, text, 16)


print("speed_cap: watching Link's speed; log goes to botw/speed_cap.txt")


@event.on_frameadvance
def step():
    S["frame"] += 1
    now, last = WATCH.read(), S["last"]
    limits = speedcap.capped(now) if now else {}
    if now is None:
        overlay.clear()
        if last is not None:
            log("Link is not loaded")
    else:
        if last is None or (last["action"], last["job"]) != (now["action"], now["job"]):
            log(f"{last['action'] + ' (' + last['job'] + ')' if last else '?'} -> {now['action']} ({now['job']}), "
                f"soul {now['bodies']['soul']['speed']:.1f} m/s")
        limits_changed(now)
        note(now, limits)
        show(now, limits)
    ragdoll(now, last)
    if now:
        movement(now)
    for limit, text in limits.items():
        if limit not in S["held"]:
            S["held"][limit] = S["frame"]
            log(f"CAPPED {limit}: {text}, in {now['action']} ({now['job']})")
    for limit in [limit for limit in S["held"] if limit not in limits]:
        log(f"no longer capped: {limit}, after {S['frame'] - S['held'].pop(limit)} frames")
    S["last"] = now
    if S["frame"] % 30 == 0 and (S["dirty"] or S["table"]):
        save()


def table():
    head = f"{'job':<10} {'action':<26} {'body':<17} {'frames':>7} {'top m/s':>8} {'limit':>13} {'top rad/s':>9} {'limit':>13} {'fall m/s':>8} {'capped':>7}"
    rows = [head]
    join = lambda values: "/".join(f"{v:g}" for v in sorted(values))                        # noqa: E731
    for (job, action, name), row in sorted(S["table"].items()):
        rows.append(f"{job:<10} {action:<26} {name:<17} {row['frames']:>7} {row['speed']:>8.1f} {join(row['caps']):>13} "
                    f"{row['spin']:>9.1f} {join(row['spin_caps']):>13} {row['fall']:>8.1f} {row['capped']:>7}")
    return rows


def save():
    S["dirty"] = False
    (paths.ensure("botw") / "speed_cap.txt").write_text("\n".join(table() + [""] + S["lines"]) + "\n", encoding="utf-8")


@event.on_stop
def stop():
    overlay.clear()
    if S["lines"]:
        save()
