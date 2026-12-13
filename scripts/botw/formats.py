"""Readers for the file formats in the user's own game dump: Yaz0, SARC, BYML (textures.py: FRES/FTEX, fonts).

Pure Python (standard library only) so the same module runs inside Cemu and from a terminal.
Big endian (Wii U) throughout.
"""
import struct


MAX_YAZ0 = 512 * 1024 * 1024


def yaz0(data):
    """Decompress Yaz0; returns data unchanged when it is not compressed."""
    if data[:4] != b"Yaz0":
        return bytes(data)
    size = struct.unpack_from(">I", data, 4)[0]
    # A Yaz0 group (1 code byte + 8 back references of 3 bytes) expands to at most 8 * 0x111 bytes.
    if size > min(MAX_YAZ0, (len(data) - 16) * 8 * 0x111 // 25 + 8 * 0x111):
        raise ValueError(f"Yaz0 header claims {size} bytes, more than this file can hold")
    out = bytearray(size)
    src, dst = 16, 0
    while dst < size:
        code = data[src]
        src += 1
        for bit in range(7, -1, -1):
            if dst >= size:
                break
            if code >> bit & 1:
                out[dst] = data[src]
                src += 1
                dst += 1
                continue
            first, second = data[src], data[src + 1]
            src += 2
            distance = ((first & 15) << 8 | second) + 1
            length = first >> 4
            if length:
                length += 2
            else:
                length = data[src] + 18
                src += 1
            length = min(length, size - dst)
            start = dst - distance
            if start < 0:
                raise ValueError("Corrupt Yaz0 back reference")
            if distance >= length:
                out[dst:dst + length] = out[start:start + length]
            else:
                for i in range(length):
                    out[dst + i] = out[start + i]
            dst += length
    return bytes(out)


def sarc(data):
    """{name: bytes} of a SARC archive (decompressing the archive itself if needed)."""
    data = yaz0(data)
    if data[:4] != b"SARC":
        raise ValueError("Not a SARC archive")
    header, data_offset = struct.unpack_from(">H", data, 4)[0], struct.unpack_from(">I", data, 12)[0]
    count = struct.unpack_from(">H", data, header + 6)[0]
    nodes = header + 12
    names = nodes + 16 * count + 8
    files = {}
    for i in range(count):
        digest, attributes, start, end = struct.unpack_from(">IIII", data, nodes + 16 * i)
        name = f"{digest:08x}"
        if attributes >> 24:
            at = names + (attributes & 0xFFFF) * 4
            name = data[at:data.index(b"\0", at)].decode("utf-8", "replace")
        files[name] = data[data_offset + start:data_offset + end]
    return files


def aamp(data):
    """The objects of an AAMP parameter archive (bphysics, bxml, ...): [(path of list name CRC32s, object name CRC32,
    {parameter name CRC32: value})]. Little endian (version 2). Values: bool, float, int, tuple of floats (vectors,
    colours, quaternions), str, or None for the types not read here (curves, buffers)."""
    if data[:4] != b"AAMP":
        raise ValueError("Not an AAMP file")
    pio_offset = struct.unpack_from("<I", data, 0x14)[0]
    floats = {3: 2, 4: 3, 5: 4, 6: 4, 15: 4}
    found = []

    def read_object(at, path):
        name, info = struct.unpack_from("<2I", data, at)
        values = {}
        for i in range(info >> 16):
            param = at + (info & 0xFFFF) * 4 + 8 * i
            key, where = struct.unpack_from("<2I", data, param)
            value_at, kind = param + (where & 0xFFFFFF) * 4, where >> 24
            if kind == 0:
                value = bool(data[value_at])
            elif kind == 1:
                value = struct.unpack_from("<f", data, value_at)[0]
            elif kind in (2, 16):
                value = struct.unpack_from("<i" if kind == 2 else "<I", data, value_at)[0]
            elif kind in floats:
                value = struct.unpack_from(f"<{floats[kind]}f", data, value_at)
            elif kind in (7, 8, 14, 20):
                value = data[value_at:data.index(b"\0", value_at)].decode("utf-8", "replace")
            else:
                value = None
            values[key] = value
        found.append((path, name, values))

    def read_list(at, path):
        name, lists, objects = struct.unpack_from("<3I", data, at)
        path = path + (name,)
        for i in range(objects >> 16):
            read_object(at + (objects & 0xFFFF) * 4 + 8 * i, path)
        for i in range(lists >> 16):
            read_list(at + (lists & 0xFFFF) * 4 + 12 * i, path)
    read_list(0x30 + pio_offset, ())
    return found


class Byml:
    """BYML v1-v3 to Python values. Integers stay ints; hash nodes are dicts."""

    def __init__(self, data):
        data = yaz0(data)
        if data[:2] != b"BY":
            raise ValueError("Not a big-endian BYML file")
        self.data = data
        keys, strings, root = struct.unpack_from(">III", data, 4)
        self.keys = self._strings(keys) if keys else []
        self.strings = self._strings(strings) if strings else []
        self.root = self._container(root) if root else None

    def _u24(self, at):
        return int.from_bytes(self.data[at:at + 3], "big")

    def _strings(self, at):
        count = self._u24(at + 1)
        offsets = struct.unpack_from(f">{count + 1}I", self.data, at + 4)
        result = []
        for offset in offsets[:-1]:
            start = at + offset
            result.append(self.data[start:self.data.index(b"\0", start)].decode("utf-8", "replace"))
        return result

    def _value(self, kind, at):
        raw = self.data[at:at + 4]
        number = int.from_bytes(raw, "big")
        if kind == 0xA0:
            return self.strings[number]
        if kind in (0xC0, 0xC1):
            return self._container(number)
        if kind == 0xD0:
            return bool(number)
        if kind == 0xD1:
            return struct.unpack(">i", raw)[0]
        if kind == 0xD2:
            return struct.unpack(">f", raw)[0]
        if kind == 0xD3:
            return number
        if kind == 0xD4:
            return struct.unpack_from(">q", self.data, number)[0]
        if kind == 0xD5:
            return struct.unpack_from(">Q", self.data, number)[0]
        if kind == 0xD6:
            return struct.unpack_from(">d", self.data, number)[0]
        if kind == 0xFF:
            return None
        raise ValueError(f"Unknown BYML node 0x{kind:02X}")

    def _container(self, at):
        kind, count = self.data[at], self._u24(at + 1)
        if kind == 0xC0:
            values = at + 4 + (count + 3 & ~3)
            return [self._value(self.data[at + 4 + i], values + 4 * i) for i in range(count)]
        if kind == 0xC1:
            result = {}
            for i in range(count):
                entry = at + 4 + 8 * i
                result[self.keys[self._u24(entry)]] = self._value(self.data[entry + 3], entry + 4)
            return result
        raise ValueError(f"Unknown BYML container 0x{kind:02X}")


def byml(data):
    return Byml(data).root
