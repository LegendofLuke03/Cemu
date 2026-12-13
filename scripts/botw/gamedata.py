"""The menu's game data (flags, actors, maps, event flows, icons, fonts, ...), built from the running game.

Nothing derived from the game ships with this Cemu fork. The first time the menu runs with the game, it reads the
game's own files through Cemu (cemu.files: base, update and DLC as the game sees them) on a background thread and
writes what botw/decode.py makes into a folder of this user's (folder()). The game keeps running meanwhile and
nothing is shown over it (the script output says when it starts and ends); the menu then loads that folder in
place (pictures, flags, maps) without a script restart. Later runs reuse the folder and only build again when
the game's version changes.

    folder()                    where the data goes (CEMU_BOTW_DATA overrides it)
    Builder().start()           build it now (the menu does this by itself when the data is missing or old)
"""
import json
import os
import sys
import threading
import time

TITLE_IDS = {0x00050000101C9300: "JPN", 0x00050000101C9400: "USA", 0x00050000101C9500: "EUR"}
STAMP = "gamedata.json"                           # what the folder was built from
FORMAT = 1                                        # raise to build every folder again


def base_folder():
    """This user's folder for script data that should last (not the temp folder)."""
    configured = os.environ.get("CEMU_BOTW_DATA")
    if configured:
        return os.path.expanduser(configured)
    if sys.platform == "win32":
        root = os.environ.get("LOCALAPPDATA") or os.path.expanduser(r"~\AppData\Local")
    elif sys.platform == "darwin":
        root = os.path.expanduser("~/Library/Application Support")
    else:
        root = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(root, "Cemu", "scripting", "botw")


def folder():
    """The data folder: CEMU_BOTW_DATA, or <this user's app data>/Cemu/scripting/botw/gamedata."""
    configured = os.environ.get("CEMU_BOTW_DATA")
    return os.path.expanduser(configured) if configured else os.path.join(base_folder(), "gamedata")


def stamp_of(info):
    """What a folder built from this game would say it was built from."""
    return {"format": FORMAT, "title_id": f"{int(info.get('title_id', 0)):016X}",
            "version": int(info.get("version", 0)), "rpx_hash": f"{int(info.get('rpx_hash', 0)):08X}"}


def read_stamp(path=None):
    try:
        with open(os.path.join(path or folder(), STAMP), encoding="utf-8") as stream:
            return json.load(stream)
    except (OSError, ValueError):
        return None


def is_complete(path=None):
    stamp = read_stamp(path)
    return bool(stamp) and stamp.get("complete") is True


def pictures_usable(path=None):
    """True when pictures.json already has enough icons and map tiles for Inventory / Map.

    Used to finish only the collision pass instead of re-decoding everything when a previous run left
    complete=false (or wiped the stamp) but the picture files are already good."""
    try:
        with open(os.path.join(path or folder(), "pictures.json"), encoding="utf-8") as stream:
            index = json.load(stream)
    except (OSError, ValueError):
        return False
    if not isinstance(index, dict):
        return False
    icons, maptex = index.get("icons") or {}, index.get("maptex") or {}
    return isinstance(icons, dict) and len(icons) >= 100 and isinstance(maptex, dict) and len(maptex) >= 50


def same_game(stamp, info):
    """Whether stamp was built for this running title/version/rpx."""
    return bool(stamp) and all(stamp.get(key) == value for key, value in stamp_of(info or {}).items())


def wanted(info, path=None):
    """True when the running game's data should be built: none yet, half built, or another version's."""
    if not info or not info.get("running") or int(info.get("title_id", 0)) not in TITLE_IDS:
        return False
    stamp = read_stamp(path)
    if not stamp or not stamp.get("complete") or not stamp.get("collision"):
        return True                                # collision files are made last; a later run finishes them
    return any(stamp.get(key) != value for key, value in stamp_of(info).items())


class Builder:
    """Builds the data on a background thread (reading the game through cemu.files never needs the emulated CPU)."""

    def __init__(self, out=None, files=None, info=None):
        self.out = out or folder()
        self.files, self.info = files, info
        self.thread, self.state, self.lines, self.error = None, "idle", [], None
        self.started = self.finished = None
        self.cancel = threading.Event()
        self.idle = threading.Event()             # set between the menu's frames: the builder works only then
        self.idle.set()

    # ------------------------------------------------------------------ control
    def available(self):
        files = self.files or _cemu_files()
        return files is not None and files.available()

    def start(self):
        """Begin building (no-op while one runs). False when this Cemu cannot read the game's files."""
        if self.running():
            return True
        if not self.available():
            self.state, self.error = "unavailable", "This Cemu build cannot read the game's files (cemu.files)"
            return False
        if self.info is None:
            from cemu import get_game_info
            self.info = get_game_info()
        self.cancel.clear()
        self.state, self.error, self.lines, self.started = "running", None, [], time.monotonic()
        self.thread = threading.Thread(target=self.work, name="botw game data", daemon=True)
        self.thread.start()
        return True

    def stop(self):
        """Give up (the pictures continue from where they were next time)."""
        self.cancel.set()

    def running(self):
        return self.thread is not None and self.thread.is_alive()

    def frame_begin(self):
        """The menu's frame callback starts: the builder waits at its next file (Cemu gives each frame a time
        budget, and a thread holding Python's lock eats into it)."""
        self.idle.clear()

    def frame_end(self):
        self.idle.set()

    def check(self):
        """decode.run's stop(): wait out the frame in progress (at most 0.25 s), then True to give up."""
        self.idle.wait(0.25)
        return self.cancel.is_set()

    def status(self):
        """One line for the menu."""
        if self.state in ("running", "collision"):
            seconds = int(time.monotonic() - (self.started or time.monotonic()))
            last = self.lines[-1] if self.lines else "starting"
            return f"Reading game data from the game ({seconds} s): {last}"
        if self.state == "done":
            return "game data ready; the menu loads it now"
        if self.state == "failed":
            return f"Game data: {self.error}"
        if self.state == "stopped":
            return "Game data: stopped (it continues next time)"
        return ""

    # ------------------------------------------------------------------ work
    def say(self, text):
        for line in str(text).splitlines():
            if line.strip():
                self.lines.append(line.strip())
        del self.lines[:-40]

    def work(self):
        from . import decode
        old_interval = sys.getswitchinterval()
        try:
            sys.setswitchinterval(0.001)          # give the GIL back to the game thread often
            files = self.files or _cemu_files()
            os.makedirs(self.out, exist_ok=True)
            previous = read_stamp(self.out) or {}
            # Pictures/flags already complete (or pictures.json already usable), only collision left: finish
            # that without clearing complete= (clearing it made a mid-build script restart treat flag names as
            # missing and freeze a partial pictures.json until the next start — and forced a multi-minute
            # full re-decode even when Inventory/Map icons were already on disk).
            only_collision = (not previous.get("collision") and same_game(previous, self.info)
                              and (previous.get("complete") is True or pictures_usable(self.out)))
            game = decode.Dump(files=decode.GameFiles(files),
                               layers=decode.game_layers(int((self.info or {}).get("title_id", 0))))
            decode.LOG = self.say                  # decode.py's progress lines go to the script output
            finished = True
            try:
                if only_collision:
                    stamp = dict(previous)
                    stamp.update(stamp_of(self.info or {}))
                    if stamp.get("complete") is not True:
                        stamp["complete"] = True
                        stamp["built"] = time.strftime("%Y-%m-%d %H:%M:%S")
                        write_stamp(self.out, stamp)
                    self.state = "collision"
                    self.say("finishing collision files")
                    decode.collision(game, self.out, self.check)
                else:
                    stamp = dict(stamp_of(self.info or {}), complete=False)
                    write_stamp(self.out, stamp)
                    parts = type("Parts", (), {part: part != "collision" for part in decode.PARTS})()
                    finished = decode.run(game, self.out, parts, stop=self.check)
                    if finished:                   # usable from here on; the collision files come last
                        stamp["complete"] = True
                        stamp["built"] = time.strftime("%Y-%m-%d %H:%M:%S")
                        write_stamp(self.out, stamp)
                        self.state = "collision"
                        decode.collision(game, self.out, self.check)
            finally:
                decode.LOG = print
            if not finished or self.cancel.is_set():
                self.state = "stopped"
                return
            stamp["collision"] = True
            write_stamp(self.out, stamp)
            self.state = "done"
        except Exception as problem:                                    # noqa: BLE001 - shown in the menu
            self.state, self.error = "failed", f"{type(problem).__name__}: {problem}"
            self.say(self.error)
        finally:
            sys.setswitchinterval(old_interval)
            self.finished = time.monotonic()


def write_stamp(out, stamp):
    path = os.path.join(out, STAMP)
    with open(path + ".part", "w", encoding="utf-8") as stream:
        json.dump(stamp, stream, indent=1)
    os.replace(path + ".part", path)


def _cemu_files():
    try:
        from cemu import files
    except ImportError:
        return None
    return files
