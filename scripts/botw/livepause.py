"""The game's pause screen with the world still running, as Npc_OldKorok's Demo_OpenPouchAddStockNum shows it.

How the pause screen pauses (USA v208, Ghidra): the UI manager (*0x1046BDD8) opens it through FUN_03058688. When its
state (+0x40808) reaches 3 it asks the pause manager for a pause (kind 1, or 2 when +0x40804 is 3 / 4) unless bit
0x2 of its flags (+0x40814) is set; at state 5 it asks for it to end. FUN_03049C68 clears bits 0x1 / 0x2 again.
The pause manager keeps its requests at 0x105296B4 {+0 kinds to turn on, +4 kinds to turn off, +8 kinds on now} and
applies them every frame (FUN_02E35A34 -> FUN_02E352DC): empty -> not empty freezes the world (FUN_02E350FC: the
BaseProcMgr job groups 0x7F, physics / world, Awareness, Attention, EventMgr +0x1752C | 2, effects and a graphics
flag, so the screen shows a frozen, captured picture of the world); back to empty undoes all of that (FUN_02E34F90).

The Old Korok's pouch screen opens the same screen without asking for a pause: in game, with it up, every word that
differs between the running world and the pause screen had its running value. So a live pause screen sets bit 0x2
first and the pause is never asked for: checked in game, Plus then opened the screen with no pause kind on, the
world running and the live world behind the menu.
Fallback: if the pause screen's pause is on anyway, the game is asked to turn it off again (0x105296B8 | 2), which
runs its own unfreeze (the world runs, but the screen keeps a dark backdrop, as the pause had started).
"""
from cemu import memory

UI_MANAGER = 0x1046BDD8
UI_FLAGS = 0x40814                          # in the UI manager
NO_PAUSE = 0x2                              # open the pause screen without asking for a pause (FUN_03058688)
SCREEN_UP = 0x4                             # set while the pause screen is up (seen: 0x9000000 -> 0x9000004 / 6)
# FUN_03057D74: with 0x80000 set, once the pause screen (type 46) is up the UI sends it 0x6800008 (close) and sets
# 0x100000. A 0x80000 left over from an earlier pause screen or quick menu would close the next one at once.
CLOSE_PENDING = 0x80000 | 0x100000
PAUSE_REQUESTS = 0x105296B4                 # {on, off, now}
TURN_ON, TURN_OFF, NOW = PAUSE_REQUESTS, PAUSE_REQUESTS + 4, PAUSE_REQUESTS + 8
PAUSE_SCREEN = 1 << 1                       # the kind the pause screen asks for
GAME_STATE = 0x1046F57C                     # 0 running, 1 / 2 paused (FUN_02E3596C)
# The backdrop (blur and darkening behind the pause screen) is its own screen, PauseMenuBG_00: type 29 in the screen
# manager (*0x1047E650: +0x14 count, +0x18 array of screens by type, the names at 0x1047B24C, FUN_036097EC). The u16
# at +0x96 of a screen is 0x200 on the screens being drawn (it went 0 -> 0x200 on PauseMenu_00 when the pause screen
# opened); PauseMenuBG_00 keeps 0x200. Written 0 every frame, the pause screen was drawn straight over the world, no
# blur or darkening, its 3D Link shown (checked in game); written back to 0x200 it is as before.
SCREEN_MGR, BACKDROP, DRAW = 0x1047E650, 29, 0x96


def ui_manager():
    if not memory.is_valid_address(UI_MANAGER, 4):
        return None
    base = memory.read_u32(UI_MANAGER)
    return base if base and memory.is_valid_address(base + UI_FLAGS, 4) else None


class LivePause:
    def __init__(self):
        self.always = False        # every pause screen keeps the world running
        self.armed = False         # the next pause screen does (Open live pause screen)
        self.seen_open = False     # the armed pause screen came up
        self.waiting = 0           # frames left for the armed pause screen to open
        self.set_by_us = False     # NO_PAUSE was set here (cleared again when no longer wanted)
        self.cancelled = 0         # fallback cancels of the pause screen's pause
        self.hide_backdrop = False # no blur / darkening behind the pause screen
        self.backdrop_saved = None # (screen, value) the game had, written back when switched off

    def arm(self, frames=120):
        """For the next pause screen: no pause, and no close request left over from an earlier menu."""
        self.armed, self.waiting, self.seen_open = True, frames, False
        self.set_no_pause()
        base = ui_manager()
        if base is not None:
            flags = memory.read_u32(base + UI_FLAGS)
            if not flags & SCREEN_UP and flags & CLOSE_PENDING:
                memory.write_u32(base + UI_FLAGS, flags & ~CLOSE_PENDING)

    def flags(self):
        base = ui_manager()
        return memory.read_u32(base + UI_FLAGS) if base is not None else 0

    def set_no_pause(self):
        base = ui_manager()
        if base is None:
            return False
        flags = memory.read_u32(base + UI_FLAGS)
        if not flags & NO_PAUSE:
            memory.write_u32(base + UI_FLAGS, flags | NO_PAUSE)
            self.set_by_us = True
        return True

    def clear_no_pause(self):
        base = ui_manager()
        if base is not None and self.set_by_us:
            memory.write_u32(base + UI_FLAGS, memory.read_u32(base + UI_FLAGS) & ~NO_PAUSE)
        self.set_by_us = False

    @staticmethod
    def backdrop_screen():
        if not memory.is_valid_address(SCREEN_MGR, 4):
            return None
        mgr = memory.read_u32(SCREEN_MGR)
        if not mgr or not memory.is_valid_address(mgr + 0x14, 8) or memory.read_u32(mgr + 0x14) <= BACKDROP:
            return None
        at = memory.read_u32(mgr + 0x18) + 4 * BACKDROP
        screen = memory.read_u32(at) if memory.is_valid_address(at, 4) else 0
        return screen if screen and memory.is_valid_address(screen + DRAW, 2) else None

    def update_backdrop(self):
        screen = self.backdrop_screen()
        if self.hide_backdrop:
            if screen is None:
                return
            value = memory.read_u16(screen + DRAW)
            if value:
                if self.backdrop_saved is None or self.backdrop_saved[0] != screen:
                    self.backdrop_saved = (screen, value)
                memory.write_u16(screen + DRAW, 0)
        elif self.backdrop_saved is not None:
            saved, value = self.backdrop_saved
            if screen == saved:
                memory.write_u16(screen + DRAW, value)
            self.backdrop_saved = None

    def update(self):
        """Every frame: keep the no-pause bit set while live; cancel the pause screen's pause if it is on anyway;
        keep the backdrop hidden while asked."""
        self.update_backdrop()
        wanted = self.always or self.armed
        if not wanted:
            if self.set_by_us:
                self.clear_no_pause()
            return
        if self.always:
            self.set_no_pause()                 # the game clears it when a menu closes: set it again
        if self.armed:
            up = bool(self.flags() & SCREEN_UP)
            if up:
                self.seen_open = True
            else:
                self.waiting -= 1
            if (self.seen_open and not up) or self.waiting <= 0:
                self.armed = False             # it closed (on its own or not), or it never opened:
                if not self.always:            # the next pause screen pauses again
                    self.clear_no_pause()
        if memory.is_valid_address(PAUSE_REQUESTS, 12) and memory.read_u32(NOW) & PAUSE_SCREEN:
            memory.write_u32(TURN_OFF, memory.read_u32(TURN_OFF) | PAUSE_SCREEN)
            self.cancelled += 1
