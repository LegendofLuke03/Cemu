#!/usr/bin/env python3
"""Host tests for the BotW picture and font pipeline (textures.py, decode.py, assets.py).

Everything runs on synthetic files; the last class also checks the user's own dump and decode folder and is
skipped without them. The address checksums come from a C++ program built from this repository's
src/Cafe/HW/Latte/LatteAddrLib, not from textures.py.

    python3 scripts/tests/test_botw_assets.py
"""
from array import array
import contextlib
import io
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import types
import unittest
import zlib

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
sys.dont_write_bytecode = True

frame, stops, calls, images = [1], [], [], {}
limits = {"fail": None}


def load_image(width, height, rgba):
    if limits["fail"]:
        raise limits["fail"]
    assert len(rgba) == width * height * 4 and 1 <= width <= 2048 and 1 <= height <= 2048
    number = load_image.last = load_image.last + 1
    images[number] = width, height, bytes(rgba)
    return number


def free_image(number):
    del images[number]


def image(number, a, b, uv0=(0.0, 0.0), uv1=(1.0, 1.0), color=0xFFFFFFFF):
    assert number in images, "draws an image that is not loaded"
    calls.append(("image", number, a, b, uv0, uv1, color))


load_image.last = 0
cemu = types.ModuleType("cemu")
cemu.overlay = types.SimpleNamespace(load_image=load_image, free_image=free_image, image=image,
                                     text=lambda *args: calls.append(("text", *args)))
cemu.event = types.SimpleNamespace(get_frame_count=lambda: frame[0], on_stop=stops.append)
sys.modules["cemu"] = cemu
from botw import assets, decode, textures                                        # noqa: E402

# width, height, bits, tile mode, swizzle field, pitch, aligned height, CRC32 of the little endian u32 indices
ADDRESSES = [
    (96, 96, 32, 4, 0xD0000, 96, 96, 0x7001590C),
    (96, 96, 32, 4, 0x700, 96, 96, 0x89B28881),
    (100, 37, 8, 4, 0x500, 128, 48, 0x337BC744),
    (256, 256, 64, 4, 0x200, 256, 256, 0xFF9C4208),
    (64, 64, 128, 4, 0x300, 64, 64, 0x5F5332F1),
    (96, 64, 16, 5, 0x100, 96, 64, 0x416C4ED6),
    (64, 64, 32, 6, 0x600, 64, 64, 0xC0C4B306),
    (128, 96, 32, 8, 0x200, 128, 96, 0xA25EE978),
    (40, 24, 32, 2, 0x0, 40, 24, 0xE254943A),
    (70, 20, 8, 1, 0x0, 256, 20, 0x47D3BC99),
]


# ------------------------------------------------------------------------------------ synthetic files
def tile(rows, width, height, bits, mode, swizzle, pitch, size):
    """The inverse of textures.deswizzle for element sizes up to 64 bits."""
    unit, out = bits // 8, bytearray(size)
    for i, element in enumerate(textures.elements(width, height, bits, mode, swizzle, pitch)):
        out[element * unit:element * unit + unit] = rows[i * unit:i * unit + unit]
    return bytes(out)


def make_fres(name, pixels, width, height, swizzle=0xD0000, select=b"\0\1\2\3", surface=0x41A):
    pitch, rows = textures.layout(width, height, 32, 4)
    size = pitch * rows * 4
    data = bytearray(0x800)
    data[:8] = b"FRES\x04\x05\x00\x03"
    struct.pack_into(">HHI", data, 8, 0xFEFF, 0x10, 0)
    group, texture, text = 0x6C, 0x94, 0x15C
    struct.pack_into(">I", data, 0x24, group - 0x24)
    struct.pack_into(">II", data, group, 0x28, 1)
    struct.pack_into(">IHHII", data, group + 8, 0xFFFFFFFF, 1, 0, 0, 0)
    struct.pack_into(">IHHII", data, group + 24, 0, 0, 1, text - (group + 32), texture - (group + 36))
    struct.pack_into(">4s16I", data, texture, b"FTEX", 1, width, height, 1, 1, surface, 0, 1, size, 0, 0, 0, 4,
                     swizzle, 0x800, pitch)
    data[texture + 0x88:texture + 0x8C] = select
    struct.pack_into(">I", data, texture + 0xB0, 0x800 - (texture + 0xB0))
    data[text:text + len(name) + 1] = name.encode() + b"\0"
    return bytes(data) + tile(pixels, width, height, 32, 4, swizzle, pitch, size)


def gradient(width, height):
    return bytes(v for y in range(height) for x in range(width) for v in (x * 2 & 255, y * 2 & 255, 40, x + y & 255))


def make_sarc(files):
    nodes, names, body = [], b"", b""
    for name, data in files.items():
        nodes.append((zlib.crc32(name.encode()), 0x01000000 | len(names) // 4, len(body), len(body) + len(data)))
        names += (name.encode() + b"\0").ljust(len(name) // 4 * 4 + 4, b"\0")
        body += data
    table = b"SFAT" + struct.pack(">HHI", 12, len(nodes), 0x65) + b"".join(struct.pack(">4I", *n) for n in nodes)
    table += b"SFNT" + struct.pack(">HH", 8, 0) + names
    start = 0x14 + len(table)
    return b"SARC" + struct.pack(">HHIII", 0x14, 0xFEFF, start + len(body), start, 0x01000000) + table + body


CELL = 6, 8                                                          # the synthetic font's glyph cell
CODES = {65: 0, 66: 1, 0xE9: 2, 0xE040: 3, 86: 4}


def make_font(kind=1, sheets=2):
    """An A8 font whose glyph n is a solid block of 50 + n; one row of cells per 8 sheet columns."""
    width, height, columns, rows = 64, 32, 2, 1                      # 2 glyphs per sheet, so 3 sheets are needed
    sheets = max(sheets, 3)
    pitch, tall = textures.layout(width, height, 8, 4)
    size, body = pitch * tall, b""
    for number in range(sheets):
        sheet = bytearray(width * height)
        for cell in range(2):
            for y in range(CELL[1]):
                at = (1 + y) * width + 1 + cell * (CELL[0] + 1)
                sheet[at:at + CELL[0]] = bytes([50 + 2 * number + cell]) * CELL[0]
        flipped = b"".join(bytes(sheet[y * width:(y + 1) * width]) for y in range(height - 1, -1, -1))
        body += tile(flipped, width, height, 8, 4, number << 9, pitch, size)
    start = 0x200
    tglp = struct.pack(">4BI6HI", *CELL, sheets, 8, size, 7, 8, columns, rows, width, height, start)
    tglp = b"TGLP" + struct.pack(">I", start - 0x34 + len(body)) + tglp
    cwdh = struct.pack(">2HI", 0, 4, 0) + b"".join(struct.pack(">b2B", *w) for w in
                                                  ((-1, 6, 7), (0, 5, 6), (1, 4, 6), (0, 6, 8), (0, 3, 5)))
    blocks = [(b"CWDH", cwdh),
              (b"CMAP", struct.pack(">4HI", 65, 66, 0, 0, 0) + struct.pack(">2H", 0, 0)),
              (b"CMAP", struct.pack(">4HI", 0xE8, 0xE9, 1, 0, 0) + struct.pack(">2H", 0xFFFF, 2)),
              (b"CMAP", struct.pack(">4HI", 0, 0xFFFF, 2, 0, 0) + struct.pack(">5H", 2, 0xE040, 3, 86, 4)),
              (b"KRNG", struct.pack(">3H", 1, 65, 3) + struct.pack(">HHh", 1, 86, -2))]
    tail = b""
    for magic, data in blocks:
        data = data.ljust(len(data) + 3 & ~3, b"\0")
        tail += magic + struct.pack(">I", len(data) + 8) + data
    finf = struct.pack(">4B2Hb3B3I", kind, 10, 8, 9, 12, 0, 0, 6, 6, 1, 0x3C, 0, 0)
    finf = b"FINF" + struct.pack(">I", 8 + len(finf)) + finf
    head = b"FFNT" + struct.pack(">2H2I2H", 0xFEFF, 0x14, 0x03000000, 0, 2 + len(blocks), 0)
    return (head + finf + tglp).ljust(start, b"\0") + body + tail


class Textures(unittest.TestCase):
    def test_addresses_match_latteaddrlib(self):
        for width, height, bits, mode, swizzle, pitch, tall, crc in ADDRESSES:
            with self.subTest(width=width, height=height, bits=bits, mode=mode, swizzle=hex(swizzle)):
                self.assertEqual(textures.layout(width, height, bits, mode), (pitch, tall))
                index = array("I", textures.elements(width, height, bits, mode, swizzle, pitch))
                if sys.byteorder != "little":
                    index.byteswap()
                self.assertEqual(zlib.crc32(index.tobytes()), crc)

    def test_known_icon_addresses(self):
        index = textures.elements(96, 96, 32, 4, 0xD0000, 96)
        found = [4 * index[y * 96 + x] for x, y in ((0, 0), (1, 0), (4, 0), (8, 0), (0, 1), (0, 8), (16, 0), (32, 0),
                                                    (0, 16), (95, 95))]
        self.assertEqual(found, [0, 4, 32, 768, 16, 256, 1024, 2048, 7168, 35580])
        self.assertEqual(sorted(index), list(range(96 * 96)))

    def test_swizzle_field(self):
        plain = textures.elements(64, 64, 32, 4, 0, 64)
        self.assertEqual(plain, textures.elements(64, 64, 32, 4, 0xD0000, 64))       # upper half: not pipe or bank
        for swizzle in range(1, 8):
            self.assertNotEqual(plain, textures.elements(64, 64, 32, 4, swizzle << 8, 64))

    def test_wide_elements(self):
        rows = bytes(i & 255 for i in range(32 * 16 * 16))
        tiled = bytearray(len(rows))
        for i, element in enumerate(textures.elements(32, 16, 128, 4, 0x100, 32)):
            tiled[16 * element:16 * element + 16] = rows[16 * i:16 * i + 16]
        self.assertEqual(textures.deswizzle(bytes(tiled), 32, 16, 128, 4, 0x100, 32), rows)

    def test_errors(self):
        with self.assertRaises(ValueError):
            textures.elements(8, 8, 32, 7, 0, 32)                    # thick tiles
        with self.assertRaises(ValueError):
            textures.elements(64, 8, 32, 4, 0, 32)                   # pitch below width
        with self.assertRaises(ValueError):
            textures.deswizzle(bytes(100), 32, 16, 32, 4, 0, 32)

    def test_fres(self):
        pixels = gradient(96, 96)
        for swizzle in (0xD0000, 0x300, 0x700):
            (texture,) = textures.fres_textures(make_fres("Some_Actor", pixels, 96, 96, swizzle)).values()
            self.assertEqual((texture.name, texture.width, texture.height), ("Some_Actor", 96, 96))
            self.assertEqual(texture.rgba(), pixels)
        (texture,) = textures.fres_textures(make_fres("A", pixels, 96, 96, select=b"\2\1\4\5")).values()
        self.assertEqual(texture.rgba()[:16], bytes(v for x in range(4) for v in (40, 0, 0, 255)))
        (texture,) = textures.fres_textures(make_fres("A", pixels, 96, 96, surface=0x431)).values()
        self.assertRaises(ValueError, texture.rgba)

    def test_bc4(self):
        def block(a, b, *indices):
            return bytes([a, b]) + sum(v << 3 * i for i, v in enumerate(indices)).to_bytes(6, "little")
        self.assertEqual(b"".join(textures.bc4_block(block(255, 0, *range(8), *range(8)))[:2]),
                         bytes([255, 0, 219, 182, 146, 109, 73, 36]))
        self.assertEqual(b"".join(textures.bc4_block(block(0, 255, *range(8), *range(8)))[:2]),
                         bytes([0, 255, 51, 102, 153, 204, 0, 255]))
        solid = [block(v, v) for v in (10, 20, 30, 40)]
        rows = textures.bc4(b"".join(solid), 8, 8)
        self.assertEqual([rows[0], rows[7], rows[8 * 4], rows[-1]], [10, 20, 30, 40])
        self.assertEqual(len(textures.bc4(b"".join(solid), 7, 5)), 35)

    def test_font(self):
        font = textures.Font(make_font())
        self.assertEqual(font.glyphs, CODES)
        self.assertEqual((font.height, font.line_feed, font.ascent, font.baseline), (10, 12, 9, 7))
        self.assertEqual(font.widths[0], (-1, 6, 7))
        self.assertEqual(font.kerning, {65: {86: -2}})
        for code, index in CODES.items():                            # glyph 2 and up: later sheets, bank swizzled
            rows = font.glyph_rows(index)
            self.assertEqual(len(rows), CELL[1])
            self.assertEqual(set(b"".join(rows)), {50 + index}, hex(code))
            self.assertEqual({len(row) for row in rows}, {font.widths[index][1]})
        width, height, pixels, placed = font.atlas(CODES, 32)
        self.assertEqual(len(pixels), width * height * 4)
        for code, (x, y, w, h, left, advance) in placed.items():
            self.assertEqual({pixels[4 * (v * width + u) + 3] for v in range(y, y + h) for u in range(x, x + w)},
                             {50 + CODES[code]})
            self.assertEqual((left, w, advance), font.widths[CODES[code]])
            around = [(u, v) for v in (y - 1, y + h) for u in range(x - 1, x + w + 1)]
            self.assertEqual({pixels[4 * (v * width + u) + 3] for u, v in around}, {0})
        self.assertEqual(set(pixels[0::4]), {255})

    def test_border_font(self):
        _width, _height, pixels, _placed = textures.Font(make_font(kind=2)).atlas(CODES)
        self.assertEqual(set(pixels[0::4]), {0})                     # 50-54 are all border, at 50/128 and up
        self.assertEqual(max(pixels[3::4]), 54 * 255 // 128)


class Decoder(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.game, self.out = Path(self.folder.name, "game (RO)"), Path(self.folder.name, "decode")
        self.put(0, "UI/StockItem/Old.sbitemico", make_fres("Old", gradient(96, 96), 96, 96))
        self.put(0, "UI/StockItem/Both.sbitemico", make_fres("Both", bytes(96 * 96 * 4), 96, 96))
        self.put(1, "UI/StockItem/Both.sbitemico", make_fres("Both", b"\xC0" * (96 * 96 * 4), 96, 96))
        self.put(0, "Font/Font_US.sbfarc", make_sarc({"Test_00.bffnt": make_font()}))

    def put(self, layer, name, data):
        path = self.game / decode.LAYERS[layer] / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def run_all(self, pillow=True):
        saved = sys.modules.get("PIL")
        if not pillow:
            sys.modules["PIL"] = None
        try:
            index, log = decode.Index(str(self.out)), io.StringIO()
            with contextlib.redirect_stdout(log):
                decode.fonts(decode.Dump(str(self.game)), index)
                decode.pictures(decode.Dump(str(self.game)), index)
            index.save()
        finally:
            sys.modules.pop("PIL", None)
            if saved is not None:
                sys.modules["PIL"] = saved
        return log.getvalue()

    def files(self):
        return {p.relative_to(self.out).as_posix(): p.read_bytes() for p in self.out.rglob("*") if p.is_file()}

    def test_layers_resume_and_determinism(self):
        log = self.run_all(pillow=False)
        self.assertIn("icons: 2 decoded, 0 already up to date, 0 failed", log)
        index = json.loads((self.out / "pictures.json").read_text())
        self.assertEqual(sorted(index["icons"]), ["Both", "Old"])
        entry = index["icons"]["Old"]
        self.assertEqual((entry["width"], entry["height"], entry["file"]), (96, 96, "icons/Old.z"))
        self.assertEqual(zlib.decompress((self.out / "icons/Old.z").read_bytes()), gradient(96, 96))
        self.assertEqual(set(zlib.decompress((self.out / "icons/Both.z").read_bytes())), {0xC0})     # newest layer
        first = self.files()
        self.assertFalse([name for name in first if name.endswith(".part")])
        self.assertIn("icons: 0 decoded, 2 already up to date", self.run_all(pillow=False))
        self.assertEqual(self.files(), first)
        (self.out / "icons/Old.z").unlink()                          # an interrupted or cleaned folder
        self.assertIn("icons: 1 decoded, 1 already up to date", self.run_all(pillow=False))
        self.assertEqual(self.files(), first)
        self.put(1, "UI/StockItem/Old.sbitemico", make_fres("Old", bytes(96 * 96 * 4), 96, 96))      # a new source
        self.assertIn("icons: 1 decoded, 1 already up to date", self.run_all(pillow=False))
        self.assertEqual(set(zlib.decompress((self.out / "icons/Old.z").read_bytes())), {0})

    def test_damaged_source(self):
        self.put(0, "UI/StockItem/Bad.sbitemico", b"FRES" + bytes(64))
        self.put(0, "UI/StockItem/Cut.sbitemico", make_fres("Cut", gradient(96, 96), 96, 96)[:5000])
        log = self.run_all(pillow=False)
        self.assertIn("icons: 2 decoded, 0 already up to date, 2 failed", log)
        self.assertIn("icons/Cut", log)
        self.assertEqual(sorted(json.loads((self.out / "pictures.json").read_text())["icons"]), ["Both", "Old"])

    def test_without_pillow(self):
        self.put(0, "UI/PictureBook/Enemy.jpg", b"not read")
        self.assertIn("Pillow", self.run_all(pillow=False))
        index = json.loads((self.out / "pictures.json").read_text())
        self.assertEqual(index["compendium"], {})
        index["compendium"]["Enemy"] = {"width": 1, "height": 1, "file": "compendium/Enemy.z", "source": "x"}
        (self.out / "pictures.json").write_text(json.dumps(index))
        self.run_all(pillow=False)                                   # earlier photos stay listed
        self.assertIn("Enemy", json.loads((self.out / "pictures.json").read_text())["compendium"])

    def test_photos(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is not installed")
        for layer, colour in ((0, (200, 0, 0)), (1, (0, 200, 0))):
            data = io.BytesIO()
            Image.new("RGB", (512, 300), colour).save(data, "JPEG")
            self.put(layer, "UI/PictureBook/Enemy.jpg", data.getvalue())
        self.put(0, "UI/PictureBook/Broken.jpg", b"\xFF\xD8nothing")
        log = self.run_all()
        self.assertIn("compendium: 1 decoded, 0 already up to date, 1 failed", log)
        entry = json.loads((self.out / "pictures.json").read_text())["compendium"]["Enemy"]
        self.assertEqual((entry["width"], entry["height"]), (256, 150))
        pixels = zlib.decompress((self.out / entry["file"]).read_bytes())
        self.assertEqual(len(pixels), 256 * 150 * 4)
        self.assertTrue(pixels[1] > 180 > 40 > pixels[0] and pixels[3] == 255)

    def test_font_metrics(self):
        self.run_all(pillow=False)
        metrics = json.loads((self.out / "fonts/Test_00.json").read_text())
        self.assertEqual(sorted(map(int, metrics["glyphs"])), sorted(CODES))
        self.assertEqual(metrics["kerning"], {"65": {"86": -2}})
        self.assertEqual((metrics["line_height"], metrics["line_feed"], metrics["ascent"]), (10, 12, 9))
        pixels = zlib.decompress((self.out / metrics["file"]).read_bytes())
        self.assertEqual(len(pixels), metrics["width"] * metrics["height"] * 4)

    def test_interrupted(self):
        for i in range(decode.SAVE_EVERY + 5):
            self.put(0, f"UI/StockItem/N{i:03d}.sbitemico", make_fres("N", bytes(16 * 16 * 4), 16, 16))
        real, seen = decode.icon, []

        def stop(source):
            seen.append(1)
            if len(seen) > decode.SAVE_EVERY + 2:
                raise KeyboardInterrupt
            return real(source)
        decode.icon, arguments = stop, sys.argv
        sys.argv = ["decode.py", "--no-data", "--no-fonts", "--game", str(self.game), "--out", str(self.out)]
        try:
            with self.assertRaises(KeyboardInterrupt):
                decode.main()
        finally:
            decode.icon, sys.argv = real, arguments
        listed = json.loads((self.out / "pictures.json").read_text())["icons"]
        self.assertEqual(len(listed), decode.SAVE_EVERY + 2)
        self.assertIn(f"icons: 5 decoded, {decode.SAVE_EVERY + 2} already", self.run_all(pillow=False))


class Loader(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.index = {"icons": {}, "compendium": {}, "fonts": {}}
        for name in ("Own", "Alias", "Alias.03", "Dyed", "Dyed.02", *(f"N{i}" for i in range(20))):
            self.put("icons", name, 96, 96)
        self.put("compendium", "Wide", 200, 100)
        (self.root / "actors.json").write_text(json.dumps({
            "Upgrade": {"itemUseIconActorName": "Alias"}, "Own": {"itemUseIconActorName": "Alias"},
            "Lost": {"itemUseIconActorName": "Nowhere"}, "Alias": {"itemUseIconActorName": "Alias"}}))
        font = textures.Font(make_font())
        width, height, pixels, _placed = font.atlas(CODES)
        _w, _h, _p, files = decode.glyphs("Test_00", make_font())
        self.put("fonts", "Test_00", width, height, pixels)
        (self.root / "fonts/Test_00.json").write_bytes(files[0][1])
        frame[0] = 100
        calls.clear()
        images.clear()
        stops.clear()
        limits["fail"] = None

    def put(self, kind, name, width, height, pixels=None):
        path = self.root / kind / (name + ".z")
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(zlib.compress(pixels or bytes(width * height * 4)))
        self.index[kind][name] = {"width": width, "height": height, "file": f"{kind}/{name}.z", "source": "x"}

    def make(self, **options):
        (self.root / "pictures.json").write_text(json.dumps(self.index))
        options.setdefault("load_seconds", 60.0)
        return assets.Assets(str(self.root), **options)

    def test_names(self):
        a = self.make()
        self.assertEqual(a.problem, "")
        self.assertEqual(a.resolve("N1"), "N1")
        self.assertEqual(a.resolve("Upgrade"), "Alias")
        self.assertEqual(a.resolve("Own"), "Alias")                  # the game's order: the alias comes first
        self.assertEqual(a.resolve("Alias"), "Alias")
        self.assertEqual(a.resolve("Upgrade", dye=3), "Alias.03")
        self.assertEqual(a.resolve("Upgrade", dye=4), "Alias")
        self.assertEqual(a.resolve("Dyed", dye=2), "Dyed.02")
        self.assertIsNone(a.resolve("Lost"))
        self.assertIsNone(a.resolve("Unknown"))
        self.assertIsNone(a.resolve("Own", "compendium"))
        self.assertTrue(a.has("Upgrade") and not a.has("Lost"))
        self.assertFalse(images)                                     # names never load anything

    def test_draw_keeps_shape(self):
        a = self.make()
        self.assertTrue(a.draw_icon("N1", (10, 10), (58, 58), 0x80FFFFFF))
        self.assertTrue(a.draw_compendium("Wide", (0, 0), (100, 100)))
        self.assertEqual(calls[0][2:], ((10, 10), (58, 58), (0.0, 0.0), (1.0, 1.0), 0x80FFFFFF))
        self.assertEqual(calls[1][2:4], ((0, 25), (100, 75)))
        self.assertFalse(a.draw_icon("Unknown", (0, 0), (1, 1)))

    def test_frame_budget(self):
        a = self.make(loads=3)
        drawn = [a.draw_icon(f"N{i}", (0, 0), (9, 9)) for i in range(10)]
        self.assertEqual(drawn, [True] * 3 + [False] * 7)
        self.assertEqual((a.waiting, len(images)), (7, 3))
        for _ in range(3):
            frame[0] += 1
            drawn = [a.draw_icon(f"N{i}", (0, 0), (9, 9)) for i in range(10)]
        self.assertEqual((drawn, a.waiting, len(images)), ([True] * 10, 0, 10))
        a = self.make(load_bytes=96 * 96 * 4 * 2)
        self.assertEqual(sum(a.draw_icon(f"N{i}", (0, 0), (9, 9)) for i in range(5)), 2)
        a = self.make(load_bytes=1, load_seconds=0.0)                # always one, however small the budget
        self.assertEqual(sum(a.draw_icon(f"N{i}", (0, 0), (9, 9)) for i in range(5)), 1)

    def test_least_recently_used(self):
        a = self.make(max_images=4, loads=100)
        for i in range(4):
            a.get(f"N{i}")
        self.assertFalse(a.draw_icon("N4", (0, 0), (9, 9)))          # all four may still be on screen
        frame[0] += 1
        a.get("N0")
        self.assertIsNone(a.get("N4"))
        frame[0] += 1
        first = {key[1]: picture.id for key, picture in a._cache.items()}
        self.assertIsNotNone(a.get("N4"))                            # N1 is the oldest
        self.assertNotIn(first["N1"], images)
        self.assertIn(first["N0"], images)
        self.assertEqual(len(images), 4)
        a = self.make(max_bytes=96 * 96 * 4 * 3, loads=100)
        images.clear()
        for i in range(8):
            frame[0] += 2
            a.get(f"N{i}")
        self.assertEqual((len(images), a.stats()["bytes"]), (3, 96 * 96 * 4 * 3))
        a.free()
        self.assertEqual((images, a.stats()["bytes"]), ({}, 0))

    def test_cemu_limit(self):
        a = self.make(loads=100)
        a.get("N0")
        limits["fail"] = RuntimeError("Overlay image limit reached")
        frame[0] += 5
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertIsNone(a.get("N1"))
        self.assertFalse(images)                                     # N0 made room
        limits["fail"] = None
        frame[0] += 5
        self.assertIsNone(a.get("N1"))                               # not every frame
        frame[0] += 60
        self.assertIsNotNone(a.get("N1"))

    def test_time_budget_is_not_swallowed(self):
        a = self.make()
        limits["fail"] = TimeoutError("execution budget")            # TimeoutError is an OSError
        self.assertRaises(TimeoutError, a.get, "N0")
        limits["fail"] = None
        self.assertTrue(a.has("N0"))

    def test_damaged_files(self):
        self.put("icons", "Short", 96, 96, bytes(100))
        self.put("icons", "Gone", 96, 96)
        (self.root / "icons/Gone.z").unlink()
        self.put("icons", "Noise", 96, 96)
        (self.root / "icons/Noise.z").write_bytes(b"not zlib")
        self.index["icons"]["Odd"] = {"width": 96}
        self.index["icons"]["Huge"] = {"width": 4096, "height": 1, "file": "icons/Own.z"}
        a, log = self.make(loads=100), io.StringIO()
        with contextlib.redirect_stdout(log):
            for _ in range(3):
                for name in ("Short", "Gone", "Noise", "Odd", "Huge"):
                    self.assertFalse(a.draw_icon(name, (0, 0), (9, 9)))
                    self.assertFalse(a.has(name))
        self.assertEqual(len(log.getvalue().splitlines()), 5)        # each one reported once
        self.assertFalse(images)

    def test_without_files(self):
        a = assets.Assets(str(self.root / "nothing"))
        self.assertIn("read from the running game", a.problem)
        self.assertFalse(a.draw_icon("N0", (0, 0), (9, 9)) or a.has("N0"))
        font = a.font("Normal")
        self.assertFalse(font.available)
        self.assertGreater(font.measure("Text", 20), 0)
        font.draw((5, 6), 0xFF112233, "Text", 20)
        o = min(1.0, max(0.6, 20 * assets.OUTLINE_WIDTH))                  # a thin dark outline, then the text
        self.assertEqual(calls, [("text", (5 + dx, 6 + dy), assets.OUTLINE, "Text", 20)
                                 for dx, dy in ((-o, 0.0), (o, 0.0), (0.0, -o), (0.0, o))]
                         + [("text", (5, 6), 0xFF112233, "Text", 20)])

    def test_reload_picks_up_new_pictures(self):
        """After the game data builder finishes, Assets.reload() must see the new pictures.json without a restart."""
        empty = self.root / "empty"
        empty.mkdir()
        a = assets.Assets(str(empty))
        self.assertIn("read from the running game", a.problem)
        self.assertFalse(a.has("N0"))
        self.index.setdefault("maptex", {})
        self.put("icons", "N0", 96, 96)
        self.put("compendium", "Wide", 200, 100)
        self.put("maptex", "MapTex1_D-6", 16, 16)
        (self.root / "pictures.json").write_text(json.dumps(self.index))
        a.reload(str(self.root))
        self.assertEqual(a.problem, "")
        self.assertTrue(a.has("N0") and a.has("Wide", "compendium") and a.has("MapTex1_D-6", "maptex"))
        self.assertTrue(a.draw_icon("N0", (0, 0), (9, 9)))

    def test_lazy_json_reset(self):
        path = self.root / "flags.json"
        path.write_text(json.dumps({"1": ["One", "bool", 0, 0, 0]}))
        data = assets.LazyJSON(str(path))
        self.assertEqual(data.get("1")[0], "One")
        path.write_text(json.dumps({"2": ["Two", "s32", 0, 0, 0]}))
        data.reset()
        self.assertFalse(data.loaded)
        self.assertEqual(data.get("2")[0], "Two")
        self.assertNotIn("1", data)

    def test_old_cemu(self):
        saved = cemu.overlay.image
        del cemu.overlay.image
        try:
            a = self.make()
            self.assertIn("overlay.image", a.problem)
            self.assertFalse(a.draw_icon("N0", (0, 0), (9, 9)) or a.has("N0"))
            self.assertFalse(a.font("Test").available)
            a.font("Test").draw((5, 6), 0xFF112233, "Text", 200)
            self.assertEqual(calls[-1], ("text", (5, 6), 0xFF112233, "Text", 128.0))
            self.assertEqual(len(calls), 5)                                 # four outline copies first
        finally:
            cemu.overlay.image = saved

    def test_restart(self):
        a = self.make()
        a.get("N0")
        self.assertEqual(len(stops), 1)
        a.get("N1")
        self.assertEqual(len(stops), 1)
        images.clear()                                               # Cemu frees a stopped script's images
        stops[0]()
        self.assertTrue(a.draw_icon("N0", (0, 0), (9, 9)))           # loaded again, with a new stop callback
        self.assertEqual(len(stops), 2)

    def test_font(self):
        a = self.make()
        font = a.font("Test")
        self.assertIs(font, a.font("Test"))
        self.assertTrue(font.available)
        self.assertAlmostEqual(font.measure("AB", 10), 7 + 6)
        self.assertAlmostEqual(font.measure("AB", 20), 26)
        self.assertAlmostEqual(font.measure("AV", 10), 7 - 2 + 5)    # kerned
        self.assertAlmostEqual(font.measure("A?", 10), 7 + 6)        # an unknown character is a blank
        self.assertAlmostEqual(font.measure("A\nBB", 10), 12)
        self.assertAlmostEqual(font.line_height(20), 24)
        width = font.draw((100, 50), 0xFF00FF00, "AB", 20)
        self.assertAlmostEqual(width, 26)
        self.assertEqual(len(calls), 10)                                    # 4 outline copies of each glyph first
        self.assertTrue(all(c[6] == assets.OUTLINE for c in calls[:8]))
        (kind, number, start, end, uv0, uv1, color), second = calls[8:]
        self.assertEqual((kind, color, number), ("image", 0xFF00FF00, second[1]))
        self.assertEqual((start, end), ((98, 54), (110, 70)))        # left -1, baseline 2 below, cell 6x8, doubled
        self.assertEqual(second[2][0], 114)
        metrics = json.loads((self.root / "fonts/Test_00.json").read_text())
        x, y, w, h, _left, _advance = metrics["glyphs"]["65"]
        self.assertAlmostEqual(uv0[0] * metrics["width"], x)
        self.assertAlmostEqual(uv1[1] * metrics["height"], y + h)
        calls.clear()
        font.draw((100, 50), 0xFFFFFFFF, "AB", 20, shadow=0x80000000, align=0.5)
        self.assertEqual([c[6] for c in calls], [0x80000000] * 8 + [0xFFFFFFFF] * 2)   # the shadow colour outlines
        self.assertAlmostEqual(calls[8][2][0], 100 - 13 - 2)
        self.assertEqual(len(a._cache), 1)

    def test_font_while_loading(self):
        a = self.make(loads=1)
        a.get("N0")
        a.font("Test").draw((0, 0), 0xFFFFFFFF, "AB", 20)
        self.assertEqual(calls[-1][0], "text")                       # the atlas waits for its turn
        frame[0] += 1
        a.font("Test").draw((0, 0), 0xFFFFFFFF, "AB", 20)
        self.assertEqual(calls[-1][0], "image")


GAME = os.path.join(decode.ROOT, "CGames(ReadOnly)", "BotW")
OUT = os.path.join(decode.ROOT, "decode")
SOURCES = decode.Dump(GAME).folder("UI/StockItem", ".sbitemico")


@unittest.skipUnless(SOURCES and os.path.isfile(os.path.join(OUT, "pictures.json")),
                     "needs the game dump and its decode folder")
class UserFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(OUT, "pictures.json"), encoding="utf-8") as stream:
            cls.index = json.load(stream)

    def test_everything_is_listed(self):
        self.assertEqual(sorted(self.index["icons"]), sorted(SOURCES))
        for kind, entries in self.index.items():
            for name, entry in entries.items():
                with open(os.path.join(OUT, entry["file"]), "rb") as stream:
                    data = zlib.decompress(stream.read())
                self.assertEqual(len(data), entry["width"] * entry["height"] * 4, f"{kind}/{name}")

    def test_tiles_join(self):
        """Neighbouring pixels differ as much across the 8 pixel tile borders as inside the tiles."""
        for name in sorted(SOURCES)[::60]:
            with open(os.path.join(OUT, "icons", name + ".z"), "rb") as stream:
                pixels = zlib.decompress(stream.read())
            inside, across = [0, 0], [0, 0]
            for channel in range(4):
                plane = pixels[channel::4]
                for y in range(95):
                    for x in range(95):
                        here = plane[96 * y + x]
                        for step, at in ((1, x), (96, y)):
                            bucket = across if at % 8 == 7 else inside
                            bucket[0] += abs(here - plane[96 * y + x + step])
                            bucket[1] += 1
            self.assertLess(across[0] / across[1], 1.6 * inside[0] / inside[1] + 1.0, name)



class Robustness(unittest.TestCase):
    def test_yaz0_size_is_bounded(self):
        from botw import formats
        with self.assertRaises(ValueError):
            formats.yaz0(b"Yaz0" + (0x7FFFFFFF).to_bytes(4, "big") + bytes(8) + bytes(64))

    def test_decode_refuses_a_missing_dump(self):
        import subprocess, tempfile
        with tempfile.TemporaryDirectory() as out:
            index = os.path.join(out, "pictures.json")
            with open(index, "w") as stream:
                stream.write('{"icons": {"A": {"width": 1, "height": 1, "file": "icons/A.z", "source": "x"}}}')
            run = subprocess.run([sys.executable, "-I", str(SCRIPTS / "botw" / "decode.py"), "--game",
                                  os.path.join(out, "nowhere"), "--out", out], capture_output=True, text=True)
            self.assertNotEqual(run.returncode, 0)
            self.assertIn("no game dump", run.stderr)
            with open(index) as stream:
                self.assertIn('"A"', stream.read())


if __name__ == "__main__":
    unittest.main()
