"""Read-only probe for Apparatus Storage and Ragdoll Lock. The explanation and what each line should show:
docs/BotW/Glitches/ApparatusGlitch.md, docs/BotW/Glitches/RagdollLock.md and botw/apparatus.py.

What to do: run it inside the shrine, then do the glitch. Three runs are useful, each with a save loaded at the end:
  1. Apparatus Storage, take a hit, use the paraglider, then load a save with fewer hearts and one saved on a horse.
  2. Apparatus Storage, jump into the void, load a save.
  3. Ragdoll Lock: with less than a heart, ragdoll into the void, eat, walk, shield surf, glide with and without the shield.

On screen: the event that is running, his state, and in red the stages that hold.
Logs to <scripting data folder>/botw/apparatus.txt. A change is written as "what: before -> after". Extra lines:
  STAGE      one of the two glitches, or hearts from another save, begins or ends
  save says riding / horse in the save   the flags Horse_IsRide and Horse_Pos: a load with Link taken by the stuck
             event still reads them, and the next real load puts him back on that horse
  LOAD       every step of taking the old map down and putting the new one up, with Link's process and address
  area sensor  how SensorForArea turns: its real spin and the one the game believes it has. They should be equal
  MOVE       the places and speeds, twice a second while something is wrong, and every 5 frames over 30 m/s
  GLIDE      each 3 frames with the paraglider open: how fast he sinks and every switch that could differ. A good glide sinks
             3.3 m/s. Record one good and one broken glide of at least a second, then compare
  main body +A8   a word of Link's main RigidBody: 0000000A in good glides, 0000000E in broken ones (run 8). When it
             changes shows what sets it
  DUMP       3 and 30 frames after the glider opens: raw memory of the character controller and its parts, Link's main
             Havok body, the physics controller, Link's glide fields and his animation controller, to compare glides
             byte by byte. Best: two good glides, then the glitch and a broken one, so what is merely left over from
             an earlier glide shows up in the second good one too"""
import math

from botw import apparatus, assets, eventpanel, speedcap
from cemu import event, overlay
from ww import paths

WATCH, FLOW = apparatus.Apparatus(), eventpanel.FlowEvents(assets.DECODE)
WHITE, DIM, RED = 0xFFFFFFFF, 0xFFB0B0B0, 0xFFFF5252
KEEP, FAST, GLIDE_EVERY, DUMP_AT = 12000, 30.0, 3, (3, 30)
S = dict(frame=0, last={}, now=None, stages=[], lines=[], dirty=False, nodes=set(), node="", event="", glided=0)


def log(line):
    S["lines"].append(f"frame {S['frame']:6d}  {line}")
    del S["lines"][:-KEEP]
    S["dirty"] = True


def point(value):
    return "(" + " ".join(f"{v:.2f}" for v in value) + ")" if value else "-"


def metres(value):
    return "(" + " ".join(f"{v:.0f}" for v in value) + ")" if value else "-"


def hearts(quarters):
    return "?" if quarters is None else f"{quarters / 4:g}"


def facts(now):
    """What is compared with the frame before: {name: text}."""
    running, world = now["event"], now["world"]
    found = {"map": now["map"] or "-", "Link": f"@{now['link']:08X} id {now['id']:X}, {now['process']}" if now["link"] else "gone",
             "LOAD": ("loading" if now["loading"] else "no") + f", step 0x{now['unload']:X}", "respawn step": str(now["respawn"]),
             "event": (running["name"] or "none") + (f" ({running['phase']})" if running["phase"] else ""),
             "event waits for": running["waits"] or "-",
             "event stops the others": {True: "yes", False: "no", None: "-"}[running["stops"]],
             "events stand still": "yes" if running["frozen"] else "no", "new events refused": running["refuses"] or "no",
             "most hearts in the save": hearts(now["saved"]["MaxHartValue"]),
             "save says riding": {True: "yes", False: "no", None: "?"}[now["saved"].get("Horse_IsRide")],
             "horse in the save": metres(now["saved"].get("Horse_Pos"))}
    if world:
        found["weather somebody set"] = world["weather"] or "none"
        found["world timers running"] = ", ".join(sorted(world["timers"])) or "none"
    if now["link"]:
        yes = lambda value: "yes" if value else "no"                                         # noqa: E731
        found.update({
            "state": f"{now['action']} {now['state']}" + (" [moved by an event]" if now["demo"] else ""), "job": now["job"],
            "counts as in an event": yes(now["in_event"]), "stopped by an event": yes(now["paused"]),
            "main body +A8": "-" if now.get("main_word") is None else f"{now['main_word']:08X}",
            "hearts": f"{hearts(now['life'])} of {hearts(now['most'])}", "void-out asked for": yes(now["void_asked"]),
            "dying": yes(now["dying"]), "ragdoll job": yes(now["ragdoll"]), "riding": yes(now["riding"]), "area sensor": turning(now["area"]),
            "gravity": f"x{now['gravity']:.2f}, falling limit {now['fall']:.1f} m/s"})
    return found


def turning(area):
    """SensorForArea's spin in words, in steps of half a rad/s so a steady spin is one line."""
    if not area or area["spin"] is None:
        return "not found" if not area else "broken numbers"
    text = lambda spin: "?" if spin is None else point([round(2 * v) / 2 + 0.0 for v in spin])                # noqa: E731
    real, stored = text(area["spin"]), text(area["stored"])
    still = text((0.0, 0.0, 0.0))
    return "still" if real == stored == still else f"real spin {real} rad/s, the game's copy {stored}"


def node(now):
    """Each step of the event the first time it runs (a terminal's event goes round the same few for ever), and the one
    it was on when it ended."""
    running = now["event"]
    if running["name"] != S["event"]:
        if S["node"]:
            log(f"the event was on: {S['node']}")
        S["event"], S["nodes"], S["node"] = running["name"], set(), ""
    text = "; ".join(FLOW.describe(running["flow"], n) for n in running["nodes"])
    S["node"] = text or S["node"]
    if text and text not in S["nodes"]:
        S["nodes"].add(text)
        log(f"  event step: {text}")


def gliding(now):
    sideways, up = speedcap.split(now["velocity"]) if now["velocity"] else (math.nan, math.nan)
    text = lambda value: (f"{value:08X}" if isinstance(value, int) else f"{value:.3f}" if isinstance(value, float)  # noqa: E731
                          else point(value))
    return f"{up:.1f} up, {sideways:.1f} sideways, gravity x{now['gravity']:.2f}, limit {now['fall']:.0f}, " + ", ".join(
        f"{name} {text(value)}" for name, value in now["glide"].items())


def movement(now):
    rolling, camera = now["rolling"], now["camera"]
    parts = [f"speed {now['speed']:.1f}", f"soul {point(now['body'])}", f"position {point(now['actor'])}",
             f"model {point(now['model'])}"]
    if now["velocity"]:
        sideways, up = speedcap.split(now["velocity"])
        parts[0] += f" ({sideways:.1f} sideways, {up:.1f} up)"
    if rolling:
        parts.append(f"RollingBody {point(rolling['place'])} {rolling['speed']:.1f} m/s"
                     + ("" if rolling["in_world"] else " out of the world"))
    if camera:
        parts.append(f"camera looks at {point(camera[1])}")
    if now["camera_point"]:
        parts.append(f"camera point {point(now['camera_point'])}, eased offset {point(now['camera_offset'])}")
        parts.append(f"attention point {point(now['attention'])}")
    if now["area"] and now["area"]["tilt"] is not None:
        parts.append(f"area sensor {point(now['area']['place'])} tilted {now['area']['tilt']:.0f} degrees")
    if now["world"]:
        hour = now["world"]["time"] / 15.0
        parts.append(f"time {int(hour) % 24:02d}:{int(hour * 60) % 60:02d}")
    stamina = now["stamina"]
    return ", ".join(parts + [f"stamina {stamina:g}" if stamina is not None else "stamina ?"])


def show(now):
    overlay.clear()
    running = now["event"]
    rows = [(WHITE, f"event: {running['name'] or 'none'}" + (" (standing still)" if running["frozen"] else ""))]
    if now["link"]:
        rows += [(WHITE, f"{now['action']} ({now['job']})" + (", in an event" if now["in_event"] else "")),
                 (DIM, f"hearts {hearts(now['life'])} of {hearts(now['most'])}, save {hearts(now['saved']['MaxHartValue'])}   "
                       f"speed {now['speed']:.1f} m/s")]
        if now["area"] and turning(now["area"]) != "still":
            rows.append((RED, f"area sensor: {turning(now['area'])}"))
    if now["world"] and now["world"]["timers"]:
        rows.append((DIM, "world timers: " + ", ".join(sorted(now["world"]["timers"]))))
    rows += [(RED, stage) for stage in now["stages"]]
    for index, (color, text) in enumerate(rows):
        overlay.text((16, 420 + 20 * index), color, text, 16)


print("apparatus: watching; log goes to botw/apparatus.txt")


@event.on_frameadvance
def step():
    S["frame"] += 1
    now = S["now"] = WATCH.read(S["frame"])
    found = facts(now)
    node(now)
    for name, value in found.items():
        before = S["last"].get(name)
        if before != value:
            log(f"{name}: {before if before is not None else '?'} -> {value}")
    S["last"].update(found)
    for stage in now["stages"]:
        if stage not in S["stages"]:
            log(f"STAGE {stage} begins")
    for stage in S["stages"]:
        if stage not in now["stages"]:
            log(f"STAGE {stage} ends")
    S["stages"] = now["stages"]
    if now["link"]:
        fast = math.isfinite(now["speed"]) and now["speed"] >= FAST
        if S["frame"] % (5 if fast else 15) == 0 and (fast or now["stages"] or now["loading"] or now["ragdoll"]):
            log(f"  MOVE {movement(now)}")
        if now["glide"] and S["frame"] % GLIDE_EVERY == 0:
            log(f"  GLIDE {gliding(now)}")
        S["glided"] = S["glided"] + 1 if now["glide"] else 0
        if S["glided"] in DUMP_AT:
            for name, start, data in apparatus.glide_dump(now["link"], now["controller"], now["ctrl"]):
                log(f"  DUMP glide frame {S['glided']}, {name} +{start:X}: {data}")
    show(now)
    if S["frame"] % 30 == 0 and S["dirty"]:
        save()


def save():
    S["dirty"] = False
    (paths.ensure("botw") / "apparatus.txt").write_text("\n".join(S["lines"]) + "\n", encoding="utf-8")


@event.on_stop
def stop():
    overlay.clear()
    if S["lines"]:
        save()
