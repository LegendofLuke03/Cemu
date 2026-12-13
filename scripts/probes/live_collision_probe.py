"""Read-only check of botw.livecollision: decodes the static collision of Link's map section from the game's memory a
few milliseconds a frame, then writes per body and per shape kind triangle counts and the time it took, next to the
counts of decode/collision (decode.py --collision) when that folder exists. Writes <data folder>/botw/live_collision.txt.
"""
import os
import time
import zlib

from cemu import event
from ww import paths
from botw import game, world
from botw.livecollision import LiveStatic
from botw import assets

STATE = dict(live=None, section=None, started=None, done=False, frames=0)


def report(live, section, seconds):
    lines = [f"section {sorted(section)}: {len(live.keys_for(section))} bodies of {len(live.bodies)} loaded, "
             f"decoded in {seconds:.2f} s over {STATE['frames']} frames ({live.timing[0]:.2f} s of work)"]
    quarters = {}
    for key in live.keys_for(section):
        groups = live.done.get(key, {})
        counts = {kind: len(values) // 9 for kind, values in groups.items()}
        lines.append(f"  {key[2]} body 0x{key[0]:08X}: " + ", ".join(f"{k} {n}" for k, n in sorted(counts.items())))
        quarter = key[2].split("_", 1)[0]
        for kind, n in counts.items():
            quarters.setdefault(quarter, {}).setdefault(kind, 0)
            quarters[quarter][kind] += n
    decode = assets.decode_folder()
    for quarter, counts in sorted(quarters.items()):
        for kind, n in sorted(counts.items()):
            path = os.path.join(decode or "", "collision", "MainField", quarter, f"{kind}.z")
            file_n = len(zlib.decompress(open(path, "rb").read())) // 36 if decode and os.path.isfile(path) else None
            lines.append(f"{quarter} {kind}: live {n}, decoded file {file_n}")
    sample = live.groups(section).get("hkpBvCompressedMeshShape")
    if sample:
        lines.append("first mesh triangle: " + ", ".join(f"{v:.2f}" for v in sample[:9]))
    return lines


@event.on_frameadvance
def frame():
    if STATE["done"]:
        return
    position = game.player_position()
    if position is None:
        return
    if STATE["live"] is None:
        STATE["live"] = LiveStatic()
        STATE["section"] = world.section_of(position[0], position[2])
        STATE["quarters"] = frozenset(f"{STATE['section']}-{i}" for i in range(4))
        STATE["started"] = time.perf_counter()
        print(f"Link at {position}, section {STATE['section']}")
    live = STATE["live"]
    STATE["frames"] += 1
    live.step(STATE["quarters"], budget=0.02)
    if STATE["frames"] % 90 == 1:
        done, total = live.progress()
        job = live.job[0][2] if live.job else "-"
        made = sum(len(v) // 9 for g in live.done.values() for v in g.values())
        print(f"frame {STATE['frames']}: {done}/{total} bodies, {made} triangles, {live.timing[0]:.1f} s of work, "
              f"on {job}")
    if STATE["frames"] > 2 and not live.busy:
        STATE["done"] = True
        lines = report(live, STATE["quarters"], time.perf_counter() - STATE["started"])
        path = paths.ensure("botw") / "live_collision.txt"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print("\n".join(lines[:3]))
        print(f"wrote {path}")
