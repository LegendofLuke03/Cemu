"""STB paragraph labels and typed values from JStudio's track dispatchers.

Offsets are relative to a PARAGRAPHS command's payload, not to the STB file.
Unknown properties/operations deliberately have no inferred numeric encoding.
"""
import struct


def vector(first, title, axes='XYZ'):
    return {**{first + i: (title + ' ' + axis,) for i, axis in enumerate(axes)},
            first + len(axes): tuple(title + ' ' + axis for axis in axes)}


TRANSFORMS = {**vector(9, 'Translation'), **vector(13, 'Rotation'), **vector(17, 'Scale')}
POSITIONS = {**vector(21, 'Position'), **vector(25, 'Target position')}
COLORS = {29: ('Color R',), 30: ('Color G',), 31: ('Color B',), 32: ('Color A',),
          33: ('Color R', 'Color G', 'Color B'), 34: ('Color R', 'Color G', 'Color B', 'Color A')}
VALUE_PROPERTIES = {
    b'JACT': {**TRANSFORMS, 59: ('Animation frame',), 75: ('Animation transition',)},
    b'JCMR': {**POSITIONS, 38: ('Camera roll',), 39: ('Field of view',), 40: ('Near clip',),
              41: ('Far clip',), 42: ('Near clip', 'Far clip')},
    b'JABL': COLORS,
    b'JFOG': {**COLORS, 43: ('Fog start',), 44: ('Fog end',), 45: ('Fog start', 'Fog end')},
    b'JLIT': {**COLORS, **POSITIONS, 35: ('Direction theta',), 36: ('Direction phi',),
              37: ('Direction theta', 'Direction phi')},
    b'JSND': {21: ('Position X',), 22: ('Position Y',), 23: ('Position Z',),
              24: ('Position X', 'Position Y', 'Position Z'), 46: ('Begin / fade in',),
              47: ('End / fade out',), 61: ('Volume',), 62: ('Pan',), 63: ('Pitch',),
              64: ('Tempo proportion',), 65: ('Effect mix',)},
    b'JPTC': {**TRANSFORMS, **COLORS, 69: ('Secondary color R',), 70: ('Secondary color G',),
              71: ('Secondary color B',), 72: ('Secondary color A',),
              73: ('Secondary color R', 'Secondary color G', 'Secondary color B'),
              74: ('Secondary color R', 'Secondary color G', 'Secondary color B', 'Secondary color A'),
              46: ('Begin / fade in',), 47: ('End / fade out',)},
}
PARENT = {48: 'Parent actor', 49: 'Parent node', 50: 'Parent enabled'}
ACTION_PROPERTIES = {
    b'JACT': {**PARENT, 51: 'Related actor', 52: 'Related node', 53: 'Relation enabled',
              57: 'Shape', 58: 'Animation', 67: 'Animation mode',
              76: 'Texture animation', 78: 'Texture animation mode'},
    b'JCMR': PARENT,
    b'JLIT': {54: 'Light enabled', 55: 'Light type'},
    b'JSND': {56: 'Positioned sound enabled', 60: 'Sound'},
    b'JMSG': {66: 'Message'},
    b'JPTC': {**PARENT, 68: 'Particle effect'},
}
OPERATIONS = {1: 'No value', 2: 'Constant', 3: 'Time rate',
              0x10: 'Function name', 0x12: 'Function index', 0x18: 'Name', 0x19: 'ID'}
RESERVED = {1: 'Flags', 2: 'Wait', 3: 'Relative jump', 0x80: 'Game-specific data',
            0x81: 'Game-specific data with ID', 0x82: 'Reserved data (ignored)'}
GROUP_TITLES = {12: 'Translation XYZ', 16: 'Rotation XYZ', 20: 'Scale XYZ',
                24: 'Position XYZ', 28: 'Target position XYZ', 33: 'Color RGB',
                34: 'Color RGBA', 37: 'Direction theta / phi', 42: 'Near / far clip',
                45: 'Fog start / end', 73: 'Secondary color RGB', 74: 'Secondary color RGBA'}


def text(raw):
    return raw.split(b'\0', 1)[0].decode('shift_jis', errors='replace')


def supported_operations(kind, prop):
    components = VALUE_PROPERTIES.get(kind, {}).get(prop)
    if components is not None:
        return {1, 2, 3, 0x12} | ({0x10} if len(components) == 1 else set())
    if prop not in ACTION_PROPERTIES.get(kind, {}):
        return set()
    if prop in (50, 53, 54, 56):
        return {2, 0x10, 0x12}
    if prop in (55, 67, 78):
        return {2}
    if prop in (48, 51):
        return {0x18}
    if prop in (49, 52):
        return {0x18, 0x19}
    return {0x19}


def paragraph_values(raw, paragraph):
    """Return labels only where both dispatch and encoding are established."""
    start, size = paragraph['data_offset'], paragraph['size']
    typ, kind = paragraph['type'], paragraph['kind']
    values = []

    def value(label, offset, length, fmt):
        if offset < start or offset + length > start + size:
            raise ValueError('Truncated %s value' % label)
        data = raw[offset:offset + length]
        if fmt == 'f32':
            display = '%.9g' % struct.unpack('>f', data)[0]
        elif fmt == 's32':
            display = str(struct.unpack('>i', data)[0])
        elif fmt == 'text':
            display = text(data)
        elif fmt == 'hex':
            display = 'hex:' + data.hex(' ')
        else:
            display = str(int.from_bytes(data, 'big'))
        values.append(dict(label=label, offset=offset, size=length, fmt=fmt, value=display))

    if typ <= 0xFF:
        if typ == 1:
            value('Flag operation (1 OR / 2 AND / 3 XOR)', start + 1, 1, 'uint')
            value('Flag mask', start + 2, 2, 'uint')
        elif typ == 2:
            value('Wait ticks', start, 4, 'u32')
        elif typ == 3:
            value('Relative jump (bytes)', start, 4, 's32')
        elif typ == 0x81:
            if size < 4:
                raise ValueError('Truncated game-specific data ID header')
            length = int.from_bytes(raw[start + 2:start + 4], 'big')
            if 4 + ((length + 3) & ~3) > size:
                raise ValueError('Game-specific data ID outside paragraph')
            value('Data ID size', start + 2, 2, 'uint')
            if length:
                value('Data ID (raw)', start + 4, length, 'u32' if length == 4 else 'hex')
        return values

    prop, op = typ >> 5, typ & 31
    components = VALUE_PROPERTIES.get(kind, {}).get(prop)
    title = ACTION_PROPERTIES.get(kind, {}).get(prop)
    # Enable fields use integer constants, but scalar function references use
    # the shared variable-value path. Operation 0x11 is not implemented there.
    enabled = prop in (50, 53, 54, 56) and title is not None
    if components is not None or enabled and op in (0x10, 0x12):
        components = components or (title,)
        if op in (2, 3, 0x12):
            for i, component in enumerate(components):
                suffix = ' rate' if op == 3 else ' function index' if op == 0x12 else ''
                value(component + suffix, start + i * 4, 4, 'u32' if op == 0x12 else 'f32')
        elif op == 0x10 and len(components) == 1 and size:
            value(components[0] + ' function name', start, size, 'text')
    elif title is not None:
        if op == 2 and (enabled or prop in (55, 67, 78)):
            value(title, start, 4, 'u32')
        elif op == 0x19 and prop in (49, 52, 57, 58, 60, 66, 68, 76):
            value('Message code' if kind==b'JMSG' and prop==66 else title + ' ID', start, 4, 'u32')
        elif op == 0x18 and prop in (48, 49, 51, 52) and size:
            value(title + ' name', start, size, 'text')
    return values


def paragraphs(raw, kind):
    """Walk compact/extended paragraph headers and four-byte payload padding."""
    offset, index = 0, 0
    while offset < len(raw):
        if offset + 4 > len(raw):
            raise ValueError('Truncated paragraph header')
        extended = bool(raw[offset] & 0x80)
        width = 4 if extended else 2
        header_size = width * 2
        if offset + header_size > len(raw):
            raise ValueError('Truncated extended paragraph header')
        size = int.from_bytes(raw[offset:offset + width], 'big') & (0x7FFFFFFF if extended else 0x7FFF)
        typ = int.from_bytes(raw[offset + width:offset + header_size], 'big')
        start = offset + header_size
        following = start + ((size + 3) & ~3)
        if following > len(raw):
            raise ValueError('Paragraph payload outside sequence command')
        prop, op = typ >> 5, typ & 31
        components = VALUE_PROPERTIES.get(kind, {}).get(prop)
        action = ACTION_PROPERTIES.get(kind, {}).get(prop)
        if typ <= 0xFF:
            title = RESERVED.get(typ, 'Reserved paragraph 0x%X (ignored)' % typ)
            operation = ''
        else:
            title = GROUP_TITLES.get(prop, ', '.join(components)) if components else action or 'Unknown property #%d' % prop
            operation = OPERATIONS.get(op, 'Unknown operation 0x%02X' % op)
            if kind==b'JMSG' and prop==66 and op==0x19:operation='Code'
            if (components is not None or action is not None) and op not in supported_operations(kind, prop):
                operation = 'Unsupported operation 0x%02X' % op
        paragraph = dict(index=index, offset=offset, size=size, width=width, type=typ,
                         header_size=header_size, data_offset=start, next=following, kind=kind,
                         title=title, operation=operation, property=prop, op=op)
        try:
            paragraph['values'] = paragraph_values(raw, paragraph)
        except ValueError as exc:
            paragraph.update(values=[], error=str(exc))
        yield paragraph
        offset, index = following, index + 1
