"""One-shot probe: how far the water heightfield lies above / below the terrain around Link (botw.livecollision
LiveTerrain's grid), to choose when a point counts as wet. Writes <data folder>/botw/terrain_water.txt."""
from cemu import event
from ww import paths
from botw import game, livecollision as lc

STATE = dict(terrain=None, done=False)


class Kept(lc.LiveTerrain):
    def build(self):
        self.kept = (array_copy(self.heights), array_copy(self.water_heights), self.centre)
        super().build()


def array_copy(values):
    return None if values is None else list(values)


@event.on_frameadvance
def frame():
    if STATE["done"]:
        return
    position = game.player_position()
    if position is None:
        return
    terrain = STATE["terrain"]
    if terrain is None:
        terrain = STATE["terrain"] = Kept()
        terrain.want_water = True
    terrain.step(position)
    if not getattr(terrain, "kept", None):
        return
    STATE["done"] = True
    ground, water, centre = terrain.kept
    n = terrain.size
    lines = [f"Link {position}, grid centre {centre}, {n} x {n} points 2 m apart"]
    diffs = [w - g for g, w in zip(ground, water) if g == g and w == w]
    lines.append(f"{len(diffs)} points with both heights; water above ground at {sum(d > 0 for d in diffs)}")
    for low, high in ((-1e9, -10), (-10, -2), (-2, -0.5), (-0.5, 0), (0, 0.02), (0.02, 0.1), (0.1, 0.5),
                      (0.5, 2), (2, 10), (10, 1e9)):
        lines.append(f"  water - ground in [{low:g}, {high:g}): {sum(low <= d < high for d in diffs)}")
    lines.append(f"cells drawn as water: {len(terrain.water_triangles) // 18} of {(n - 1) ** 2}")
    rows = []
    for j in range(0, n, 8):
        rows.append(" ".join(f"{(water[j * n + i] - ground[j * n + i]):+5.1f}"
                             if water[j * n + i] == water[j * n + i] and ground[j * n + i] == ground[j * n + i]
                             else "  nan" for i in range(0, n, 8)))
    lines.append("water - ground every 16 m (rows: z, columns: x):")
    lines += rows
    path = paths.ensure("botw") / "terrain_water.txt"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {path}")
