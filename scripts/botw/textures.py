"""GX2 (Wii U, R600 family) surfaces from the user's own dump: deswizzling, FTEX icons and FFNT fonts.

Pure Python, standard library only, big endian. Used offline by decode.py; the running scripts only
read its output. The addressing follows Cemu's own src/Cafe/HW/Latte/LatteAddrLib for mip 0, slice 0 of
single sample colour surfaces in the thin tile modes; anything else raises ValueError.
"""
from array import array
import functools
import struct
import zlib

from . import formats

# Hardware format (surface format & 0x3F) -> bits per element, block size
R8, RGBA8, BC4 = 0x01, 0x1A, 0x34
FORMATS = {R8: (8, 1), RGBA8: (32, 1), BC4: (64, 4)}
# Bits of the element index inside an 8x8 micro tile, lowest first (non depth surfaces).
MICRO = {8: "x0 x1 x2 y1 y0 y2", 16: "x0 x1 x2 y0 y1 y2", 32: "x0 x1 y0 x2 y1 y2", 64: "x0 y0 x1 x2 y1 y2",
         128: "y0 x0 x1 x2 y1 y2"}
LINEAR, MICRO_TILED = (0, 1, 16), 2
ASPECT = {4: 1, 5: 2, 6: 4, 8: 1, 9: 2, 10: 4, 12: 1, 14: 1}          # thin macro tiled modes
BANK_SWAPPED, SWAP_ORDER = (8, 9, 10, 14), (0, 1, 3, 2)
PIPES, BANKS, GROUP, ROW, SPLIT, SWAP = 2, 4, 256, 2048, 2048, 256
CODES = {8: "B", 16: "H", 32: "I", 64: "Q", 128: "Q"}


def align(value, step):
    return (value + step - 1) // step * step


def swap_width(bits, mode, pitch):
    """Columns after which the bank swapped modes change their bank order (in elements)."""
    width = max((SWAP >> 1) // bits, 1) * 8 * BANKS
    largest = PIPES * BANKS * ROW // (ASPECT[mode] * PIPES * bits)
    width = max(width, GROUP * 8 * BANKS // (8 * bits)) if largest >= width else largest
    while width >= 2 * pitch:
        width >>= 1
    return width


def layout(width, height, bits, mode):
    """(pitch, height) in elements that GX2 gives a base level surface of this size in elements."""
    if mode == 0 or mode == 16:
        return width, height
    if mode == 1:
        return align(width, max(64, 8 * GROUP // bits)), height
    if mode == MICRO_TILED:
        return align(width, max(8, GROUP // bits)), align(height, 8)
    if mode not in ASPECT:
        raise ValueError(f"Unsupported tile mode {mode}")
    macro_width, macro_height = 8 * BANKS // ASPECT[mode], 8 * PIPES * ASPECT[mode]
    pitch_align = max(macro_width, macro_width * (GROUP // bits // 8))
    if mode in BANK_SWAPPED:
        pitch_align = max(pitch_align, swap_width(bits, mode, width))
    return align(width, pitch_align), align(height, macro_height)


@functools.lru_cache(maxsize=8)
def elements(width, height, bits, mode, swizzle, pitch):
    """The index (in elements) inside a tiled surface of every element, row by row from the top.

    swizzle is the surface's whole swizzle field: bit 8 is the pipe swizzle, bits 9-10 the bank swizzle."""
    if bits not in MICRO:
        raise ValueError(f"Unsupported element size {bits}")
    if pitch < width:
        raise ValueError("The surface pitch is smaller than its width")
    if mode in LINEAR:
        return array("I", (x + pitch * y for y in range(height) for x in range(width)))
    if mode != MICRO_TILED and mode not in ASPECT:
        raise ValueError(f"Unsupported tile mode {mode}")
    size, tile_bytes = bits // 8, 8 * bits
    inside = [sum(((x if source[0] == "x" else y) >> int(source[1]) & 1) << bit
                  for bit, source in enumerate(MICRO[bits].split())) * size for y in range(8) for x in range(8)]
    aspect = ASPECT.get(mode, 1)
    macro_width, macro_height = 8 * BANKS // aspect, 8 * PIPES * aspect
    macro_bytes = macro_width * macro_height * bits // 8
    swap = swap_width(bits, mode, pitch) if mode in BANK_SWAPPED else 0
    result = array("I", bytes(4 * width * height))
    for top in range(0, height, 8):
        for left in range(0, width, 8):
            if mode == MICRO_TILED:
                base = tile_bytes * (left // 8 + pitch // 8 * (top // 8))
                cell = [base + offset for offset in inside]
            else:
                pipe = (top >> 3 ^ left >> 3) & 1
                row = top >> 4 & 3
                bank = ((row >> 1 | row << 1) ^ left >> 3) & 3
                pipe ^= swizzle >> 8 & 1
                bank ^= swizzle >> 9 & 3
                if swap:
                    bank ^= SWAP_ORDER[left // macro_width * macro_width // swap & 3]
                # A macro tile holds one micro tile per pipe and bank; the address interleaves them every
                # 256 bytes: offset bits 0-7, pipe, bank (2 bits), then the rest of the offset.
                base = (left // macro_width + pitch // macro_width * (top // macro_height)) * macro_bytes >> 3
                select = pipe << 8 | bank << 9
                cell = [(base + offset & ~255) << 3 | base + offset & 255 | select for offset in inside]
            columns = min(8, width - left)
            for y in range(min(8, height - top)):
                at = (top + y) * width + left
                result[at:at + columns] = array("I", [offset // size for offset in cell[8 * y:8 * y + columns]])
    return result


def deswizzle(data, width, height, bits, mode, swizzle, pitch):
    """Tightly packed rows (top first) of a tiled surface; width, height and pitch in elements."""
    index = elements(width, height, bits, mode, swizzle, pitch)
    code, unit = CODES[bits], min(bits, 64) // 8
    if bits == 128:
        index = [i for element in index for i in (2 * element, 2 * element + 1)]
    source = memoryview(data)[:len(data) // unit * unit].cast(code)
    try:
        return array(code, map(source.__getitem__, index)).tobytes()
    except IndexError:
        raise ValueError("The surface data is shorter than its layout") from None


# ------------------------------------------------------------------------------------------ BC4
@functools.lru_cache(maxsize=1 << 16)
def bc4_block(block):
    """The 16 values of one BC4 (unsigned) block, as four 4 byte rows."""
    a, b = block[0], block[1]
    if a > b:
        palette = [a, b] + [((7 - i) * a + i * b + 3) // 7 for i in range(1, 7)]
    else:
        palette = [a, b] + [((5 - i) * a + i * b + 2) // 5 for i in range(1, 5)] + [0, 255]
    bits = int.from_bytes(block[2:], "little")
    values = bytes(palette[bits >> 3 * i & 7] for i in range(16))
    return values[:4], values[4:8], values[8:12], values[12:]


def bc4(data, width, height):
    """8 bit values of BC4 blocks stored row by row; width and height in pixels."""
    columns = (width + 3) // 4
    rows = []
    for at in range(0, columns * ((height + 3) // 4) * 8, columns * 8):
        blocks = [bc4_block(data[i:i + 8]) for i in range(at, at + columns * 8, 8)]
        rows.extend(b"".join(block[y] for block in blocks)[:width] for y in range(4))
    return b"".join(rows[:height])


# ------------------------------------------------------------------------------------------ BC1
@functools.lru_cache(maxsize=1 << 16)
def bc1_block(block):
    """16 RGBA pixels (4 rows of 16 bytes) of one 8-byte BC1 block (little endian, as on GX2)."""
    c0, c1, bits = struct.unpack("<HHI", block)

    def rgb(c):
        r, g, b = c >> 11 & 31, c >> 5 & 63, c & 31
        return (r << 3 | r >> 2, g << 2 | g >> 4, b << 3 | b >> 2)

    a, b = rgb(c0), rgb(c1)
    if c0 > c1:
        colors = [a + (255,), b + (255,), tuple((2 * x + y) // 3 for x, y in zip(a, b)) + (255,),
                  tuple((x + 2 * y) // 3 for x, y in zip(a, b)) + (255,)]
    else:
        colors = [a + (255,), b + (255,), tuple((x + y) // 2 for x, y in zip(a, b)) + (255,), (0, 0, 0, 0)]
    pixels = [bytes(colors[bits >> 2 * i & 3]) for i in range(16)]
    return tuple(b"".join(pixels[4 * row:4 * row + 4]) for row in range(4))


def bc1(data, width, height):
    """RGBA bytes of BC1 blocks stored row by row (already deswizzled); width and height in pixels."""
    columns = (width + 3) // 4
    rows = []
    for at in range(0, columns * ((height + 3) // 4) * 8, columns * 8):
        blocks = [bc1_block(data[i:i + 8]) for i in range(at, at + columns * 8, 8)]
        rows.extend(b"".join(block[y] for block in blocks)[:4 * width] for y in range(4))
    return b"".join(rows[:height])


# ------------------------------------------------------------------------------------------ FRES / FTEX
class Texture:
    """One FTEX of a FRES file: name, width, height, format, tile_mode, swizzle, pitch and its base level."""

    def __init__(self, data, at, name):
        if data[at:at + 4] != b"FTEX":
            raise ValueError("Not an FTEX texture")
        (self.dim, self.width, self.height, self.depth, self.mips, self.format, self.aa, _use, self.size, _pointer,
         _mip_size, _mip_pointer, self.tile_mode, self.swizzle, _alignment, self.pitch) = struct.unpack_from(
            ">16I", data, at + 4)
        self.name, self.select = name, tuple(data[at + 0x88:at + 0x8C])
        block = 4 if self.format & 0x3F in (0x31, 0x32, 0x33, 0x34, 0x35) else 1      # BC formats: pitch in 4x4 blocks
        if not (1 <= self.width <= 4096 and 1 <= self.height <= 4096 and self.width <= self.pitch * block <= 8192 * 4):
            raise ValueError(f"Texture size {self.width}x{self.height} (pitch {self.pitch}) is out of range")
        offset = struct.unpack_from(">I", data, at + 0xB0)[0]
        start = at + 0xB0 + offset
        if not offset or self.size > len(data) - start:
            raise ValueError("Texture data is missing or shorter than its size")
        self.data = data[start:start + self.size]

    def rgba(self):
        """Straight alpha RGBA bytes of the base level, row 0 at the top (sRGB textures stay sRGB encoded)."""
        # Only what the icons use; add formats here when another texture needs them.
        if self.format & 0x3F == 0x31 and self.dim == 1 and self.depth == 1 and not self.aa:      # BC1 (map tiles)
            blocks = deswizzle(self.data, (self.width + 3) // 4, (self.height + 3) // 4, 64, self.tile_mode,
                               self.swizzle, self.pitch)
            return bc1(blocks, self.width, self.height)
        if self.format & 0x3F != RGBA8 or self.format & 0xB00 or self.dim != 1 or self.depth != 1 or self.aa:
            raise ValueError(f"Unsupported texture format 0x{self.format:X} (dimension {self.dim})")
        pixels = deswizzle(self.data, self.width, self.height, 32, self.tile_mode, self.swizzle, self.pitch)
        if self.select == (0, 1, 2, 3):
            return pixels
        result = bytearray(b"\xFF" * len(pixels))
        for channel, source in enumerate(self.select):               # 0-3 a channel, 4 zero, 5 one
            if source < 4:
                result[channel::4] = pixels[source::4]
            elif source == 4:
                result[channel::4] = bytes(len(pixels) // 4)
        return bytes(result)


def fres_textures(data):
    """{name: Texture} of a Wii U FRES file (decompressing it if needed)."""
    data = formats.yaz0(data)
    if data[:4] != b"FRES":
        raise ValueError("Not a FRES file")

    def relative(at):
        offset = struct.unpack_from(">I", data, at)[0]
        return at + offset if offset else None

    group = relative(0x24)                                           # the second dictionary: FTEX
    if group is None:
        return {}
    result = {}
    for i in range(struct.unpack_from(">I", data, group + 4)[0]):
        entry = group + 8 + 16 * (i + 1)                             # entry 0 is the tree's root
        at = relative(entry + 8)
        name = data[at:data.index(b"\0", at)].decode("utf-8")
        result[name] = Texture(data, relative(entry + 12), name)
    return result


# ------------------------------------------------------------------------------------------ FFNT (BFFNT)
class Font:
    """A Wii U FFNT v3 font: metrics, code points (CMAP), widths (CWDH), kerning (KRNG) and glyph sheets.

    glyphs {code point: glyph index}, widths [(left, glyph width, advance)], kerning {first: {second: dx}}."""
    SHEET_FORMATS = {8: R8, 12: BC4}                                 # TGLP sheet format -> hardware format

    def __init__(self, data):
        if data[:4] != b"FFNT" or data[4:6] != b"\xFE\xFF":
            raise ValueError("Not a big-endian FFNT font")
        self.data, self.version = data, struct.unpack_from(">I", data, 8)[0]
        at, blocks = struct.unpack_from(">H", data, 6)[0], struct.unpack_from(">H", data, 16)[0]
        self.glyphs, self.widths, self.kerning, tglp = {}, {}, {}, None
        for _ in range(blocks):
            magic, size = data[at:at + 4], struct.unpack_from(">I", data, at + 4)[0]
            if magic == b"FINF":
                (self.kind, self.height, self.width, self.ascent, self.line_feed, self.alternate, left, glyph,
                 advance, self.encoding) = struct.unpack_from(">4B2Hb3B", data, at + 8)
                self.default = left, glyph, advance
            elif magic == b"TGLP":
                tglp = at
            elif magic == b"CWDH":
                first, last = struct.unpack_from(">2H", data, at + 8)
                for i in range(first, last + 1):
                    self.widths[i] = struct.unpack_from(">b2B", data, at + 16 + 3 * (i - first))
            elif magic == b"CMAP":
                self._cmap(at)
            elif magic == b"KRNG":
                self._krng(at + 8)
            at += size
            if not size or at >= len(data):
                break
        if tglp is None:
            raise ValueError("The font has no glyph sheets")
        (self.cell_width, self.cell_height, self.sheet_count, self.max_width, self.sheet_size, self.baseline,
         self.sheet_format, self.columns, self.rows, self.sheet_width, self.sheet_height,
         self.sheet_data) = struct.unpack_from(">4BI6HI", data, tglp + 8)
        self._sheets = {}

    def _cmap(self, at):
        first, last, method = struct.unpack_from(">3H", self.data, at + 8)
        values = at + 20
        if method == 0:                                              # direct: consecutive glyphs
            glyph = struct.unpack_from(">H", self.data, values)[0]
            self.glyphs.update((code, glyph + code - first) for code in range(first, last + 1))
        elif method == 1:                                            # table: one glyph per code, FFFF = none
            table = struct.unpack_from(f">{last - first + 1}H", self.data, values)
            self.glyphs.update((first + i, glyph) for i, glyph in enumerate(table) if glyph != 0xFFFF)
        elif method == 2:                                            # scan: (code, glyph) pairs
            count = struct.unpack_from(">H", self.data, values)[0]
            pairs = struct.unpack_from(f">{2 * count}H", self.data, values + 2)
            self.glyphs.update((code, glyph) for code, glyph in zip(pairs[::2], pairs[1::2]) if glyph != 0xFFFF)
        else:
            raise ValueError(f"Unknown CMAP method {method}")

    def _krng(self, at):
        count = struct.unpack_from(">H", self.data, at)[0]
        for i in range(count):
            first, offset = struct.unpack_from(">2H", self.data, at + 2 + 4 * i)
            pairs = at + 2 * offset                                  # offsets are in 16 bit units
            total = struct.unpack_from(">H", self.data, pairs)[0]
            values = struct.unpack_from(">" + "Hh" * total, self.data, pairs + 2)
            self.kerning[first] = dict(zip(values[::2], values[1::2]))

    def sheet(self, number):
        """One byte per pixel (row 0 at the top) of a glyph sheet.

        Found by comparing every swizzle of every sheet: the sheets are 2D tiled (mode 4), sheet n has bank
        swizzle n, and their rows are stored bottom up."""
        if number not in self._sheets:
            if self.sheet_format not in self.SHEET_FORMATS:
                raise ValueError(f"Unsupported glyph sheet format {self.sheet_format}")
            kind = self.SHEET_FORMATS[self.sheet_format]
            bits, block = FORMATS[kind]
            width, height = -(-self.sheet_width // block), -(-self.sheet_height // block)
            pitch, rows = layout(width, height, bits, 4)
            if pitch * rows * bits // 8 != self.sheet_size:
                raise ValueError("Unexpected glyph sheet layout")
            start = self.sheet_data + number * self.sheet_size
            data = deswizzle(self.data[start:start + self.sheet_size], width, height, bits, 4, number << 9, pitch)
            if kind == BC4:
                data = bc4(data, self.sheet_width, self.sheet_height)
            across = self.sheet_width
            self._sheets[number] = b"".join(data[at:at + across] for at in range(len(data) - across, -1, -across))
        return self._sheets[number]

    def glyph_rows(self, index):
        """The glyph's pixels: cell_height rows of as many bytes as the glyph is wide."""
        per_sheet = self.columns * self.rows
        number, cell = index // per_sheet, index % per_sheet
        sheet = self.sheet(number)
        left = 1 + cell % self.columns * (self.cell_width + 1)       # cells are one pixel apart
        top = 1 + cell // self.columns * (self.cell_height + 1)
        width = min(self.widths.get(index, self.default)[1], self.sheet_width - left)
        return [sheet[y * self.sheet_width + left:y * self.sheet_width + left + width]
                for y in range(top, top + self.cell_height)]

    def atlas(self, codes, width=512):
        """(width, height, RGBA bytes, {code: [x, y, w, h, left, advance]}) of the given code points.

        Glyphs sit on shelves one transparent pixel apart. They are white with the coverage as alpha, except in
        fonts of kind 2 (NormalS), whose values 0-128 are the opacity of a border and 128-255 blend from the
        border to the glyph: those get a black border, so tinting colours the glyph and keeps the border."""
        wanted = [(code, self.glyphs[code]) for code in sorted(codes) if code in self.glyphs]
        step, x, y, placed, spots = self.cell_height + 1, 1, 1, {}, {}
        for _code, index in wanted:
            if index in spots:
                continue
            across = self.widths.get(index, self.default)[1]
            if across > width - 2:
                raise ValueError("A glyph is wider than the atlas")
            if x + across + 1 > width:
                x, y = 1, y + step
            spots[index] = x, y, across
            x += across + 1
        height = y + step
        if height > 2048:
            raise ValueError("The glyphs do not fit a 2048 pixel atlas")
        coverage = bytearray(width * height)
        for index, (left, top, across) in spots.items():
            rows = self.glyph_rows(index) if across else []
            for line, row in enumerate(rows):
                at = (top + line) * width + left
                coverage[at:at + len(row)] = row
        for code, index in wanted:
            left, _across, advance = self.widths.get(index, self.default)
            placed[code] = [*spots[index], self.cell_height, left, advance]
        pixels, alpha = bytearray(b"\xFF" * (4 * len(coverage))), coverage
        if self.kind == 2:
            alpha = coverage.translate(bytes(min(255, value * 255 // 128) for value in range(256)))
            light = coverage.translate(bytes(max(0, value - 128) * 255 // 127 for value in range(256)))
            pixels[0::4] = pixels[1::4] = pixels[2::4] = light
        pixels[3::4] = alpha
        return width, height, bytes(pixels), placed


def pack(pixels):
    """zlib data of raw pixels, always the same for the same input."""
    return zlib.compress(pixels, 9)
