"""Last valid ground of Link and of horses: where a save made now would put them back.

Link (USA v208, Ghidra and botw_probe.py): the player actor keeps it at +0x1D14 (yaw +0x1D2C). FUN_02D635FC runs every
frame from the player update (FUN_02D64980) and clears flag 0x20000 of +0x844 first; the point may only move when none of
these hold: +0x854 & 0x20000000, +0x8E0 bit 8, +0x844 bit 22, +0x8DC bit 19, +0x8D4 bit 3, a WorldMgr check, a
game-data check (0x02E1A810), the "no update" cells of a map grid (0x1046D688), and Link neither on the ground
(+0x8D4 bit 9) nor riding. When it may:
- on foot it becomes Link's position (+0x1238) and +0x844 gets 0x20000; on a moving platform (0x1047C3D8 + 0xF0) the
  point is also kept in the platform's space (+0x1D34) and re-placed from it while Link is off the ground;
- riding, it becomes the hit of a ray cast straight down from the horse, but only on frames where both of the horse's
  foot checks are set (+0x9DC / +0x9E0 -> +0x129), or the horse's own stored point; galloping that is every 30-40
  frames, which is why the circle steps while riding, and against a wall the ray can start inside it.
Other writers: a forced point (+0x1170 flag, +0x1174 position, +0x1180 yaw) used once; a pending scene change
(0x104698F8 + 0x37E); before the paraglider, outside x -1600..-350 / z 1400..2400 it is set to (-1021.7, 253.3, 1792.6)
(FUN_02D164E8); the player reset (0x02D5A948) sets it to Link's position.
FUN_02D633B8 then writes PlayerSavePos from +0x1D20, the previous frame's point (hence the 0.2 difference after a
save), with the yaw and map name, unless saving is blocked (0x10463E6C / E6D / EC4 / ECA, 0x02E1A550). FUN_02D6DBF4 puts
Link (and his horse) back at +0x1D14: the safe-point respawn, used by the drowning state (FUN_02C88D68, SwimDead), the
fall / damage states (FUN_02C96B14, FUN_02C97C80) and FUN_02C79C38. The abyss respawn list (PlayerResetPosMgr) is separate.

The circle is green on frames where the game may move the point (+0x844 & 0x20000) and orange when it may not.

Horses: no such field is known yet, so the horse's last grounded point is kept here: its position whenever its height
has been steady for a few samples (standing or running on the ground), not while it jumps or falls. The saved flag
Last_Ridden_Horse_Pos is shown beside it.
"""
import math

from cemu import memory
from . import game

LINK_GROUND = 0x1D14
LINK_GROUND_YAW = 0x1D2C   # s32 binary angle (2^32 = a full turn); FUN_02D633B8 saves it (a frame late, from +0x1D30)
                           # as PlayerSavePosAngleYDegree
STEADY = 0.06           # height change per sample (every 2 frames) still counted as grounded
SAMPLES = 4
VALID_THIS_FRAME = 0x20000   # +0x844: set by FUN_02D635FC on frames where the point may move
STALE_FRAMES = 50      # the game moves Link's point every 30-40 frames on the ground; longer means he left it


class Grounds:
    def __init__(self, live=None):
        self.live = live
        self.link = None                  # last valid ground of Link (x, y, z)
        self.link_yaw = None              # ... and the way he faced there, degrees (0: +Z, 90: +X)
        self.link_airborne = False
        self.link_changed = None          # frame the game last moved it (it does so about once a second)
        self.frame = 0
        self.horses = {}                  # actor address -> {"name", "position", "ground", "heights"}

    def link_ground(self):
        info = game.pointer(game.PLAYER_INFO)
        player = info and game.pointer(info + 0x30)
        if not player or not memory.is_valid_address(player + LINK_GROUND, 12):
            return None
        point = game.floats(player + LINK_GROUND, 3)
        return point if all(math.isfinite(v) for v in point) and any(point) else None

    def update(self, frame):
        point = self.link_ground()
        if point != self.link:
            self.link_changed = frame
        self.frame = frame
        self.link = point
        position = game.player_position()
        info = game.pointer(game.PLAYER_INFO)
        player = info and game.pointer(info + 0x30)
        self.link_yaw = None
        if player and memory.is_valid_address(player + LINK_GROUND_YAW, 4):
            self.link_yaw = memory.read_s32(player + LINK_GROUND_YAW) * 360.0 / 2 ** 32
        if player and memory.is_valid_address(player + 0x844, 4):
            self.link_airborne = not memory.read_u32(player + 0x844) & VALID_THIS_FRAME
        else:
            stale = self.link_changed is None or frame - self.link_changed > STALE_FRAMES
            self.link_airborne = bool(self.link and position and math.dist(self.link, position) > 0.5 and stale)
        if self.live is None or frame % 2:
            return
        seen = set()
        for item in self.live.items:
            if not item.name.startswith("GameRomHorse"):
                continue
            seen.add(item.address)
            if memory.is_valid_address(item.address + (self.live.matrix_offset or 0), 48):
                self.live.track([item])
            entry = self.horses.setdefault(item.address, {"name": item.name, "ground": None, "heights": []})
            entry["position"] = item.position
            heights = entry["heights"]
            heights.append(item.position[1])
            del heights[:-SAMPLES]
            if len(heights) == SAMPLES and max(heights) - min(heights) <= STEADY * SAMPLES:
                entry["ground"] = item.position
        for address in [a for a in self.horses if a not in seen]:
            del self.horses[address]

    def colored_rows(self):
        """rows() with the colours of their 3D markers (botw.theme MARK_*)."""
        from . import theme
        link = theme.MARK_GROUND_AIR if self.link_airborne else theme.MARK_GROUND
        return [(name, value, link if index == 0 else theme.DIM if index == 1 else theme.MARK_HORSE_GROUND)
                for index, (name, value) in enumerate(self.rows())]

    def rows(self):
        fmt = lambda p: "  ".join(f"{v:.2f}" for v in p) if p else "n/a"         # noqa: E731
        age = f"{self.frame - self.link_changed} frames ago" if self.link_changed is not None else "-"
        rows = [("Last valid ground", fmt(self.link) + ("   (not updating)" if self.link_airborne else "")),
                ("  facing", f"{self.link_yaw:.1f} deg" if self.link_yaw is not None else "n/a"),
                ("  game updated it", age)]
        for entry in self.horses.values():
            rows.append((f"{entry['name'].replace('GameRom', '')} ground", fmt(entry.get("ground"))))
        return rows
