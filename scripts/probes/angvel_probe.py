"""Read-only probe: who queues the angular velocities on Link's ragdoll bones?

ksys RigidBody motion (vtable 0x102CB260): slot +0x74 (0x0349FE08) is setAngularVelocity. When the value
really changes it stores it and sets request flag 0x80 on the body (+0x54); 0x0349FF34 runs right after the
store. A code hook there copies the stack, so the return addresses show the caller chain of the last call
in a frame. The stack is found by scanning memory for the return addresses setAngularVelocity leaves in its
own frame (0x0349FE50 / 0x0349FF34).

Counting hooks on the RigidBody wrappers say which path ran (hits per frame).

When Link's first ragdoll bone gets request flag 0x80 (the broken start), and when it gets 0x40 without
0x80 (a normal start), it writes <scripting data folder>/botw/angvel_<n>.txt. D-pad Down writes one too."""
import struct

from cemu import controller as pad_buttons, event, memory
from ww import paths
from ww.menu import read_pad

PLAYER_INFO = 0x10463F38
DOWN = pad_buttons.BUTTONS["Down"]
STORE = (0x0349FF34, 0x7FC3F378)                      # setAngularVelocity, after the store
COUNTERS = dict(motion_setAngVel=(0x0349FE08, 0x7C0802A6), rb_a80=(0x03489A80, 0x7C2B0B78),
                rb_rotToAngVel=(0x0348A7CC, 0x7C2B0B78), rb_4bc=(0x0348A4BC, 0x7C2B0B78),
                rb_ab18=(0x0348AB18, 0x9421FFA0))
MARKS = (b"\x03\x49\xfe\x50", b"\x03\x49\xff\x34")
SCAN_START, SCAN_END, CHUNK = 0x10000000, 0x50000000, 0x1000000
BONE = 0x2B0
S = dict(frame=0, link=0, ctrl14=0, hooks={}, store=None, scan=SCAN_START, found=[], regions=[], last={},
         flags=0, count=0, down=False, log=[])


def valid(address, size=4):
    return 0x10000000 <= address < 0xC0000000 and memory.is_valid_address(address, size)


def u32(address):
    return memory.read_u32(address) if valid(address) else 0


def counts():
    out = {}
    for name, hook in S["hooks"].items():
        try:
            out[name] = hook.read()[0]
        except KeyError:
            out[name] = -1
    return out


def scan_step():
    """Scan one chunk of memory for setAngularVelocity's return addresses (left in stack frames)."""
    start = S["scan"]
    end = min(start + CHUNK, SCAN_END)
    S["scan"] = end
    if not valid(start, end - start):
        return
    data = memory.read_bytes(start, end - start)
    for mark in MARKS:
        i = data.find(mark)
        while i >= 0 and len(S["found"]) < 400:
            if not i & 3:
                S["found"].append(start + i)
            i = data.find(mark, i + 4)


def arm_store():
    """Copy each stack region (callers sit above setAngularVelocity's frame) plus Link's first bone."""
    regions, found = [], sorted(S["found"])
    for address in found:
        if regions and address - regions[-1][1] < 0x4000:
            regions[-1][1] = address
        else:
            regions.append([address, address])
    regions = [(lo - 0x200, hi - lo + 0x3000) for lo, hi in regions[:8]]
    S["regions"] = regions
    ranges = [(S["ctrl14"] + 0x50, 0x230)] + regions
    S["store"] = memory.add_code_hook(STORE[0], ranges, expected_opcode=STORE[1])
    S["log"].append(f"stack regions: " + ", ".join(f"0x{a:08X}+0x{n:X}" for a, n in regions)
                    + f" ({len(found)} return-address words found)")


def is_call_return(address):
    if not 0x02000000 <= address < 0x04800000 or address & 3:
        return False
    try:
        x = memory.read_u32(address - 4)
    except Exception:
        return False
    return (x >> 26 == 18 and x & 1) or x == 0x4E800421


def chains(data):
    """Walk back chains from every setAngularVelocity frame found in the copied stack regions."""
    lines, offset = [], 0x230
    for base, size in S["regions"]:
        block = data[offset:offset + size]
        offset += size
        words = struct.unpack(f">{len(block) // 4}I", block[:len(block) // 4 * 4])
        def at(address):
            i = (address - base) // 4
            return words[i] if 0 <= i < len(words) and not (address - base) & 3 else None
        for i, w in enumerate(words):
            if w not in (0x0349FE50, 0x0349FF34):
                continue
            sp = base + 4 * i - 4                     # setAngularVelocity's frame
            chain, seen = [], set()
            for _ in range(24):
                nxt = at(sp)
                if nxt is None or nxt in seen or nxt <= sp or nxt - sp > 0x2000:
                    break
                seen.add(nxt)
                sp = nxt
                ret = at(sp + 4)
                if ret is None:
                    break
                chain.append(f"{ret:08X}" + ("" if is_call_return(ret) else "?"))
            lines.append(f"  frame at 0x{base + 4 * i - 4:08X}: " + " <- ".join(chain))
    return lines


def write(reason):
    n = S["count"]
    S["count"] += 1
    now = counts()
    lines = [f"angvel probe {n}: {reason} (script frame {S['frame']})", *S["log"], "",
             "hook hits this frame (since the last frame):"]
    for name, value in now.items():
        lines.append(f"  {name:<18} {value - S['last'].get(name, value):6d}   total {value}")
    ctrl14 = S["ctrl14"]
    for b in range(15):
        e = ctrl14 + b * BONE
        flags = u32(e + 0x54)
        lin = struct.unpack(">3f", memory.read_bytes(e + 0x260, 12)) if valid(e + 0x260, 12) else (0,) * 3
        ang = struct.unpack(">3f", memory.read_bytes(e + 0x270, 12)) if valid(e + 0x270, 12) else (0,) * 3
        lines.append(f"  bone {b:2d} flags 0x{flags:04X} lin ({lin[0]:9.3f} {lin[1]:9.3f} {lin[2]:9.3f}) "
                     f"ang ({ang[0]:12.1f} {ang[1]:12.1f} {ang[2]:12.1f})")
    if S["store"] is not None:
        hits, frame, data = S["store"].read()
        lines.append("")
        lines.append(f"last setAngularVelocity store: hit {hits}, script frame {frame}")
        if data:
            ang = struct.unpack_from(">3f", data, 0x270 - 0x50)
            flags = struct.unpack_from(">I", data, 4)[0]
            lines.append(f"  Link bone 0 at that moment: flags 0x{flags:04X} ang ({ang[0]:.1f} {ang[1]:.1f} {ang[2]:.1f})")
            lines += chains(data)
    (paths.ensure("botw") / f"angvel_{n}.txt").write_text("\n".join(lines) + "\n")
    print(f"angvel_probe: angvel_{n}.txt written ({reason})")


print("angvel_probe: arming hooks; D-pad Down writes the current state")


@event.on_frameadvance
def step():
    S["frame"] += 1
    info = u32(PLAYER_INFO)
    link = u32(info + 0x30) if info else 0
    ctrl = u32(link + 0x1328) if link else 0
    ctrl14 = u32(ctrl + 0x14) if ctrl else 0
    if not ctrl14:
        return
    if not S["hooks"]:
        S["link"], S["ctrl14"] = link, ctrl14
        for name, (address, opcode) in COUNTERS.items():
            S["hooks"][name] = memory.add_code_hook(address, [(ctrl14 + 0x54, 4)], expected_opcode=opcode)
    if S["store"] is None:
        if S["scan"] < SCAN_END:
            scan_step()
            return
        arm_store()
        print(f"angvel_probe: {S['log'][-1]}")
    flags = u32(S["ctrl14"] + 0x54)
    if flags & 0x80 and not S["flags"] & 0x80:
        write(f"bone 0 request flags 0x{flags:X}: angular velocity queued (broken start)")
    elif flags & 0x40 and not S["flags"] & 0x40:
        write(f"bone 0 request flags 0x{flags:X}: linear only (normal start)")
    S["flags"] = flags
    pressed = bool(read_pad()["buttons"] & DOWN)
    if pressed and not S["down"]:
        write("D-pad Down")
    S["down"] = pressed
    S["last"] = counts()
