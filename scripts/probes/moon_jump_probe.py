"""Read-only probe for the Horse Moon Jump (the Mounted Archery Camp glitch). The explanation, the offsets and what each
line should show: docs/BotW/Glitches/MoonJumpGlitch.md and botw/moonjump.py.

What to do: run it, then do the glitch as usual: start the mini game on your registered horse, ride off the cliff, jump
off, land on a wild horse, and let the time run out while it bucks. Then walk, jump and shield surf; warp away; save;
and warp to the Travel Medallion from another map. Mount something at the end.
Worth a second run: the same on a gentle horse. The code says the glitch should fail there.

Logs to <scripting data folder>/botw/moon_jump.txt. A change is written as "what: before -> after", with the stages that
hold, his AI state and event, and where his body, position, model, TgtChemical and SensorForArea are. Extra lines:
  STAGE      a stage of the write-up begins or ends
  JUMP       every jump, and whether anything was under him (MIDAIR JUMP = the moon jump)
  while something is wrong, the positions twice a second"""
import math

from botw import moonjump
from cemu import event
from ww import paths

WATCH = moonjump.MoonJump()
AIRBORNE = 3                            # frames with nothing under him before a jump counts as made in mid-air
FROM_HORSE = ("PlayerHorseJump", "PlayerRideJump")      # off a horse and onto one: never from the ground
JUMPS = ("PlayerJump", "PlayerTwiceJump", *FROM_HORSE)
S = dict(frame=0, last=None, stages=[], action="", air=0, lines=[], dirty=False, saved=None)


def log(line):
    line = f"frame {S['frame']:6d}  {line}"
    S["lines"].append(line)
    del S["lines"][:-12000]
    S["dirty"] = True
    print("moon_jump:", line)


def point(value, digits=2):
    return "(" + " ".join(f"{v:.{digits}f}" for v in value) + ")" if value else "-"


def near(value, step=1.0):
    """A position for "has it moved": its metre, so standing still writes nothing."""
    return tuple(round(v / step) for v in value) if value else None


def facts(now):
    """What is compared with the frame before: {name: (key, text)}."""
    flags, horse = now["flags"], moonjump.horse_text
    yes = lambda value: {True: "on", False: "off", None: "?"}[value]                         # noqa: E731
    paused = ["Link"] * now["paused"] + ["the horse he rides"] * bool(now["mount"] and now["mount"]["paused"])
    found = {
        "event": now["event"] or "none", "paused by the event": ", ".join(paused) or "nobody",
        "riding bit": yes(now["riding"]),
        "ride link": horse(now["mount"]), "model bound to": horse(now["bound_to"]),
        "bind": f"{'in use' if now['bind_in_use'] else 'not in use'}, byte {now['bind_byte']:02X}",
        "saddle joint in the world": yes(now["saddle_joint"]), "updated after": now["partner"] or "nothing",
        "registered horse": horse(now["registered"]), "last ridden": horse(now["last_ridden"]),
        "flag Horse_Is_LastRidden_Owned": yes(flags["owned"]), "flag Horse_IsRide": yes(flags["saved riding"]),
        "body in the world": yes(now["body_in_world"]), "controller state": str(now["controller_state"]),
        "under him": f"{now['contacts']} {', '.join(now['under'])}".strip(),
        "cannot fall because": ", ".join(now["no_fall"]) or "nothing: he can fall",
        "save point": "open" + (", riding" if now["save_riding"] else ", forced point" if now["save_forced"] else "") if now["save_open"]
        else "BLOCKED: " + ", ".join(now["blocked"]),
        "save gates": ", ".join(now["gates"] + (("PlayerUpdateOnlyBottomComebackPos",)
                                                if flags["PlayerUpdateOnlyBottomComebackPos"] else ())) or "none",
        "map": " ".join(now["map"]),
        "save before the warp": f"{'PENDING ' if now['pending'] else 'not pending '}{' '.join(now['pending_map'])} "
                                + point(now["pending_position"]),
        "medallion": point(flags["medallion"])}
    if S["saved"]:
        found["saved map"] = " ".join(str(v) for v in S["saved"])
    found = {name: (text, text) for name, text in found.items()}
    found["respawn point"] = near(now["ground_point"], 5.0), point(now["ground_point"])
    found["saved position"] = near(flags["save position"], 5.0), point(flags["save position"])
    for name, body in now["bodies"].items():
        found[f"{name} in the world"] = (body and body["in_world"],) * 2
    return found


def where(now):
    """His parts, with the distance of each from his position."""
    words, position = [f"position {point(now['position'])}"], now["position"]
    parts = {"body": now["body"], "model": now["model"], "ride link horse": (now["mount"] or {}).get("position"),
             "bound horse": (now["bound_to"] or {}).get("position"), "respawn": now["ground_point"]}
    parts.update({name: body and body["position"] for name, body in now["bodies"].items()})
    for name, value in parts.items():
        if value:
            words.append(f"{name} {point(value)}" + (f" {math.dist(value, position):.1f} m" if position else ""))
    return ", ".join(words)


def describe(now):
    raw = " ".join(f"{offset:X}={value:08X}" for offset, value in now["words"].items())
    return (f"    AI {' > '.join(now['classes']) or '?'}  event {now['event'] or '-'}\n"
            f"    {where(now)}\n    words {raw}")


print("moon_jump: watching Link and his horses; log goes to botw/moon_jump.txt")


@event.on_frameadvance
def step():
    S["frame"] += 1
    now = WATCH.read(S["frame"])
    if now is None:
        if S["last"] is not None:
            log("Link is not loaded")
        S["last"], S["stages"], S["action"] = None, [], ""
    else:
        S["saved"] = now["saved_map"] or S["saved"]
        stages, action, found = moonjump.stages(now), now["classes"][-1] if now["classes"] else "", facts(now)
        for stage in stages:
            if stage not in S["stages"]:
                log(f"STAGE begins: {stage}")
        for stage in S["stages"]:
            if stage not in stages:
                log(f"STAGE ends: {stage}")
        if action in JUMPS and S["action"] != action:
            midair = S["air"] >= AIRBORNE and action not in FROM_HORSE
            log(("MIDAIR JUMP" if midair else "JUMP") + f": {action} after {S['action'] or '?'}, under "
                f"him {found['under him'][1]} for {S['air']} frames; cannot fall because {found['cannot fall because'][1]}\n" + describe(now))
        before = S["last"]
        changes = [f"{name}: {before[name][1]} -> {text}" if before and name in before else f"{name}: {text}"
                   for name, (key, text) in found.items() if not before or name not in before or before[name][0] != key]
        if changes or action != S["action"] or stages != S["stages"]:
            log("\n    ".join(changes or [f"{S['action'] or '?'} -> {action or '?'}"]) + "\n" + describe(now))
            S["last"] = found
        elif stages and S["frame"] % 15 == 0:
            log(f"[{'; '.join(stages)}] {where(now)}")
        S["stages"], S["action"], S["air"] = stages, action, 0 if now["contacts"] else S["air"] + 1
    if S["dirty"] and S["frame"] % 15 == 0:
        save()


def save():
    S["dirty"] = False
    (paths.ensure("botw") / "moon_jump.txt").write_text("\n".join(S["lines"]) + "\n", encoding="utf-8")


@event.on_stop
def stop():
    if S["lines"]:
        save()
