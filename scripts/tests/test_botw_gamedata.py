"""botw.gamedata / botw.decode.GameFiles: the menu's data read from the running game (cemu.files), no dump needed."""
import json
import os
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from botw import decode, gamedata                                                  # noqa: E402

USA = 0x00050000101C9400


class FakeFiles:
    """cemu.files over a dict {path: bytes}; folders are implied by the paths."""

    def __init__(self, files):
        self.files, self.reads = files, []

    def available(self):
        return True

    def read(self, path):
        self.reads.append(path)
        return self.files.get(path)

    def listdir(self, path):
        prefix, found = path.rstrip("/") + "/", {}
        for name in self.files:
            if name.startswith(prefix):
                first, _slash, rest = name[len(prefix):].partition("/")
                found[first] = found.get(first, False) or bool(rest)
        return sorted(found.items()) if found else None


class GameFilesTest(unittest.TestCase):
    def setUp(self):
        self.files = FakeFiles({
            "/vol/content/Map/MainField/A-1/A-1_Static.smubin": b"a",
            "/vol/content/Map/MainField/A-1/A-1_Dynamic.smubin": b"b",
            "/vol/content/Map/MainField/Static.smubin": b"s",
            "/vol/content/Pack/Bootup.pack": b"p",
            "/vol/content/Event/Demo001_0.sbeventpack": b"e",
            "/vol/aoc0005000c101c9400/0010/Map/AocField/B-2/B-2_Static.smubin": b"d"})
        self.game = decode.Dump(files=decode.GameFiles(self.files), layers=decode.game_layers(USA))

    def test_layers(self):
        self.assertEqual(decode.game_layers(USA), ["/vol/content", "/vol/aoc0005000c101c9400/0010"])

    def test_find_glob_folder(self):
        self.assertEqual(self.game.read("Map/MainField/Static.smubin"), b"s")
        self.assertIsNone(self.game.find("Map/MainField/Missing.smubin"))
        found = self.game.glob("/vol/content", "Map/MainField/*/*_*.smubin")
        self.assertEqual(found, ["/vol/content/Map/MainField/A-1/A-1_Dynamic.smubin",
                                 "/vol/content/Map/MainField/A-1/A-1_Static.smubin"])
        self.assertEqual(self.game.relative("/vol/content", found[0]), "Map/MainField/A-1/A-1_Dynamic.smubin")
        self.assertEqual(self.game.glob(self.game.layers[1], "Map/AocField/*/*_*.smubin"),
                         ["/vol/aoc0005000c101c9400/0010/Map/AocField/B-2/B-2_Static.smubin"])
        self.assertEqual(self.game.folder("Event", ".sbeventpack"),
                         {"Demo001_0": "/vol/content/Event/Demo001_0.sbeventpack"})
        self.assertFalse(self.game.fs.isfile("/vol/content/Map"))             # a folder, not a file
        self.assertTrue(self.game.fs.isdir("/vol/content/Map"))

    def test_run_skips_a_missing_layer(self):
        game = decode.Dump(files=decode.GameFiles(FakeFiles({"/vol/content/x": b""})), layers=decode.game_layers(USA))
        lines = []
        decode.LOG = lines.append
        try:
            with tempfile.TemporaryDirectory() as out:
                parts = types.SimpleNamespace(**{part: False for part in decode.PARTS})
                self.assertTrue(decode.run(game, out, parts))
        finally:
            decode.LOG = print
        self.assertEqual(game.layers, ["/vol/content"])
        self.assertIn("aoc0005000c101c9400", lines[0])


class BuilderTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.info = {"title_id": USA, "version": 208, "rpx_hash": 0x12345678, "running": True}

    def test_wanted(self):
        out = self.folder.name
        self.assertTrue(gamedata.wanted(self.info, out))                       # nothing built yet
        self.assertFalse(gamedata.wanted(dict(self.info, running=False), out))
        self.assertFalse(gamedata.wanted(dict(self.info, title_id=0x0005000010143500), out))   # not BotW
        gamedata.write_stamp(out, dict(gamedata.stamp_of(self.info), complete=True))
        self.assertFalse(gamedata.wanted(self.info, out))                      # complete is enough; collision is optional
        self.assertTrue(gamedata.collision_pending(out))
        gamedata.write_stamp(out, dict(gamedata.stamp_of(self.info), complete=True, collision=True))
        self.assertFalse(gamedata.wanted(self.info, out))
        self.assertFalse(gamedata.collision_pending(out))
        self.assertTrue(gamedata.wanted(dict(self.info, version=176), out))   # another version: build again
        gamedata.write_stamp(out, dict(gamedata.stamp_of(self.info), complete=False))
        self.assertTrue(gamedata.wanted(self.info, out))                       # half built

    def test_build_in_the_background(self):
        out, calls = self.folder.name, []
        release = threading.Event()

        def fake_run(game, folder, parts, stop=None):
            calls.append((game.layers, folder, parts.collision, parts.pictures))
            decode.say("eventflows: 3 flowcharts")
            release.wait(5)
            return not stop()

        builder = gamedata.Builder(out, FakeFiles({}), self.info)
        real = decode.run
        decode.run = fake_run
        try:
            self.assertTrue(builder.start())
            self.assertTrue(builder.running())
            for _ in range(200):
                if builder.lines:
                    break
                threading.Event().wait(0.01)
            self.assertIn("eventflows: 3 flowcharts", builder.status())
            self.assertFalse(gamedata.is_complete(out))                       # marked as started, not complete
            release.set()
            builder.thread.join(5)
        finally:
            decode.run = real
        self.assertEqual(builder.state, "done")
        self.assertEqual(calls, [(decode.game_layers(USA), out, False, True)])
        self.assertTrue(gamedata.is_complete(out))
        self.assertFalse(gamedata.wanted(self.info, out))
        self.assertIn("the menu loads it now", builder.status())
        self.assertIs(decode.LOG, print)

    def test_pictures_usable(self):
        out = self.folder.name
        self.assertFalse(gamedata.pictures_usable(out))
        with open(os.path.join(out, "pictures.json"), "w", encoding="utf-8") as stream:
            json.dump({"icons": {f"I{i}": {} for i in range(100)},
                       "maptex": {f"M{i}": {} for i in range(50)}}, stream)
        self.assertTrue(gamedata.pictures_usable(out))
        with open(os.path.join(out, "pictures.json"), "w", encoding="utf-8") as stream:
            json.dump({"icons": {f"I{i}": {} for i in range(50)}, "maptex": {}}, stream)
        self.assertFalse(gamedata.pictures_usable(out))

    def test_complete_build_skips_offline_collision(self):
        """A normal start finishes at complete= without decoding offline collision (avoids GIL hitches)."""
        out, calls = self.folder.name, []

        def fake_run(*_args, **_kwargs):
            calls.append("run")
            return True

        def fake_collision(*_args, **_kwargs):
            calls.append("collision")

        builder = gamedata.Builder(out, FakeFiles({}), self.info)
        real_run, real_collision = decode.run, decode.collision
        decode.run, decode.collision = fake_run, fake_collision
        try:
            builder.start()
            builder.thread.join(5)
        finally:
            decode.run, decode.collision = real_run, real_collision
        self.assertEqual(builder.state, "done")
        self.assertEqual(calls, ["run"])
        self.assertTrue(gamedata.is_complete(out))
        self.assertFalse(gamedata.read_stamp(out).get("collision"))
        self.assertTrue(gamedata.collision_pending(out))

    def test_only_collision_when_ensure_collision(self):
        """ensure_collision() with pictures already good: collision only (no multi-minute re-decode)."""
        out, calls = self.folder.name, []
        gamedata.write_stamp(out, dict(gamedata.stamp_of(self.info), complete=True))
        with open(os.path.join(out, "pictures.json"), "w", encoding="utf-8") as stream:
            json.dump({"icons": {f"I{i}": {} for i in range(100)},
                       "maptex": {f"M{i}": {} for i in range(50)}}, stream)

        def fake_collision(game, folder, stop=None):
            calls.append("collision")

        def fake_run(*_args, **_kwargs):
            calls.append("run")
            return True

        builder = gamedata.Builder(out, FakeFiles({}), self.info)
        real_run, real_collision = decode.run, decode.collision
        decode.run, decode.collision = fake_run, fake_collision
        try:
            self.assertTrue(builder.ensure_collision())
            builder.thread.join(5)
        finally:
            decode.run, decode.collision = real_run, real_collision
        self.assertEqual(builder.state, "done")
        self.assertEqual(calls, ["collision"])
        self.assertEqual(builder.last_build, "collision-only")
        self.assertTrue(gamedata.is_complete(out))
        self.assertTrue(gamedata.read_stamp(out).get("collision"))

    def test_stop(self):
        builder = gamedata.Builder(self.folder.name, FakeFiles({}), self.info)
        real = decode.run
        decode.run = lambda game, folder, parts, stop=None: (builder.stop(), not stop())[1]
        try:
            builder.start()
            builder.thread.join(5)
        finally:
            decode.run = real
        self.assertEqual(builder.state, "stopped")
        self.assertFalse(gamedata.is_complete(self.folder.name))

    def test_waits_while_a_frame_runs(self):
        """The builder's stop() check waits for the menu's frame to end (Cemu's per-frame time budget)."""
        import time
        builder = gamedata.Builder(out=tempfile.mkdtemp())
        builder.frame_begin()
        threading.Timer(0.05, builder.frame_end).start()
        start = time.monotonic()
        self.assertFalse(builder.check())
        self.assertGreaterEqual(time.monotonic() - start, 0.04)
        start = time.monotonic()
        builder.stop()
        self.assertTrue(builder.check())                     # between frames: no wait
        self.assertLess(time.monotonic() - start, 0.04)

    def test_unavailable(self):
        files = FakeFiles({})
        files.available = lambda: False
        builder = gamedata.Builder(self.folder.name, files, self.info)
        self.assertFalse(builder.start())
        self.assertEqual(builder.state, "unavailable")

    def test_folder(self):
        old = os.environ.get("CEMU_BOTW_DATA")
        try:
            os.environ["CEMU_BOTW_DATA"] = self.folder.name
            self.assertEqual(gamedata.folder(), self.folder.name)
        finally:
            if old is None:
                os.environ.pop("CEMU_BOTW_DATA", None)
            else:
                os.environ["CEMU_BOTW_DATA"] = old
        self.assertTrue(gamedata.folder().endswith(os.path.join("Cemu", "scripting", "botw", "gamedata")))


if __name__ == "__main__":
    unittest.main()
