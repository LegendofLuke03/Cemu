"""Typed big-endian guest-memory helpers, preserving the Dolphin library names."""
from cemu import memory as _memory

for _kind in ("u8", "s8", "u16", "s16", "u32", "s32", "u64", "s64", "f32", "f64", "bytes"):
    for _operation in ("read", "write"):
        _name = _operation + "_" + _kind
        globals()[_name] = getattr(_memory, _name)


def add_code_hook(address, ranges, expected_opcode=None):
    """cemu.memory.add_code_hook (copy memory when the game executes `address`); raises RuntimeError
    when this Cemu build has no code hooks."""
    factory = getattr(_memory, "add_code_hook", None)
    if factory is None:
        raise RuntimeError("Code hooks are not available in this build")
    return factory(address, ranges, expected_opcode=expected_opcode)


def add_patch_hook(address, register, expected_opcode=None):
    """cemu.memory.add_patch_hook (add float offsets to the object in `register` when the game
    executes `address`); raises AttributeError when this Cemu build has no patch hooks."""
    factory = getattr(_memory, "add_patch_hook", None)
    if factory is None:
        raise AttributeError("Patch hooks are not available in this build")
    return factory(address, register, expected_opcode=expected_opcode)


def is_valid_address(address, size=1):
    return bool(address and _memory.is_valid_address(address, size))


def read_pointer(address, size=1):
    pointer = read_u32(address)
    return pointer if is_valid_address(pointer, size) else None


def require_pointer(address, size=1):
    pointer = read_pointer(address, size)
    if pointer is None:
        raise RuntimeError(f"Pointer at 0x{address:08X} is null or unmapped; wait for gameplay.")
    return pointer


def deref_chain(base_address, *offsets):
    pointer = read_pointer(base_address)
    for offset in offsets:
        if pointer is None:
            return None
        pointer = read_pointer(pointer + offset)
    return pointer


def read_string(address, size=8):
    return bytes(read_bytes(address, size)).split(b"\0", 1)[0].decode("ascii", "replace")
