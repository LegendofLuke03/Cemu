"""Live event panel of the BotW menu: the event flow running right now (EventMgr), its entry point, the sub flows it
went into, how long it has run, and the last events seen. The Event flows page's Running tab shows it; Y there pins
it over the game (also Menu > Live event panel), drawn while the menu is closed.

Layout (USA v208, Ghidra):
  EventMgr = *(0x1046D3AC); its running event = EventMgr + 0x175B0 (0 when none: FUN_031CA674 tests it)
  event +0x34   SafeString: the flowchart file it loaded ("%s.bfevfl", FUN_031D8158)
  event +0x04   flow count, +0x0C flow pointer array; +0x184 the stack of flow indices (bytes, 8 deep),
                +0x18C the stack depth: the current flow is array[stack[depth]] (FUN_031CB354)
  flow  +0x08   SafeString flow name, +0x54 SafeString entry point name ("[evt:%s<%s>]", FUN_031D3C64)
  flow  +0x234  steps run (FUN_031D3980 counts one per update)
  flow  +0xE0   its player (made by the factory at EventMgr+0x175B8, FUN_02DC9D54; vtable 0x101ED734 at +4):
                +0x18 the phase it is in, named by the game's own table (FUN_02DD7E78): Idle, Loading resources,
                Setup, Playing, Removing, Restoring, Ending, Continue
  flow  +0xE8   -> +0x08 -> +0x04: the flowchart runner; its +0x184 is the head {prev, next} of the list of the
                nodes being run, each {+0 prev, +4 next, +0x1C u16 index of the flowchart event it is on}
                (found in game: Demo480_0<Matome_Zenhan> went 20 PlayerWait, 13 WaitFrame, 26 a message). The index
                is the event's place in decode/eventflows/<flow>.json.
"""
import json
import os
import time

from cemu import memory, overlay
from . import assets, game, theme
from .theme import BAD, BLUE, DIM, GOLD, OK

EVENT_MGR = 0x1046D3AC
ACTIVE = 0x175B0
FILE, COUNT, FLOWS, STACK, DEPTH = 0x34, 0x04, 0x0C, 0x184, 0x18C
FLOW_NAME, ENTRY_NAME, STEPS = 0x08, 0x54, 0x234
PLAYER, PLAYER_VTABLE, PHASE = 0xE0, 0x101ED734, 0x18
PHASES = ("idle", "loading", "setup", "playing", "removing", "restoring", "ending", "continue")
RUNNER, NODES, NODE_EVENT = 0xE8, 0x184, 0x1C
MAX_EVENTS = 4096


def u32(address):
    return memory.read_u32(address) if address and memory.is_valid_address(address, 4) else 0


def node_events(flow):
    """The flowchart event indices the flow's runner is on now (more than one inside a fork), or []."""
    runner = u32(u32(u32(flow + RUNNER) + 8) + 4)
    if not runner or not memory.is_valid_address(runner + NODES, 8):
        return []
    head, found = runner + NODES, []
    previous, node = head, u32(head + 4)
    while node and node != head and len(found) < 8 and memory.is_valid_address(node, NODE_EVENT + 2):
        if u32(node) != previous:                                # not a node of this list
            break
        index = int.from_bytes(memory.read_bytes(node + NODE_EVENT, 2), "big")
        if index >= MAX_EVENTS:
            break
        found.append(index)
        previous, node = node, u32(node + 4)
    return found


class FlowEvents:
    """decode/eventflows/<flowchart>.json events, by index: what a running node does."""

    def __init__(self, decode=None):
        self.decode, self.cache = decode, {}

    def events(self, flowchart):
        if flowchart not in self.cache:
            events = []
            if self.decode and flowchart and "/" not in flowchart:
                try:
                    with open(os.path.join(self.decode, "eventflows", flowchart + ".json"), encoding="utf-8") as f:
                        events = json.load(f).get("events", [])
                except (OSError, ValueError, AttributeError):
                    events = []
            self.cache[flowchart] = events
        return self.cache[flowchart]

    def describe(self, flowchart, index):
        """"Event13 Action: EventSystemActor.Demo_WaitFrame (Frame 30)" for event 13, or "event 13"."""
        events = self.events(flowchart)
        if not 0 <= index < len(events):
            return f"event {index}"
        name, kind, what, params = (events[index] + [None, None, None, None])[:4]
        text = f"{name} {kind}" + (f": {what}" if what else "")
        shown = [f"{k} {v}" for k, v in (params or {}).items() if k != "IsWaitFinish" and v not in ("", None)]
        return text + (f" ({', '.join(shown[:2])})" if shown else "")
HISTORY = 6
RESPAWN_BLOCK, FLAGS = 0x174B7, 0x175D0      # EventMgr: no new events while set / flag 0x20000 blocks them too
STARTER, STARTER_CHECK = 0x174A4, 0xB4       # EventMgr: Link's event starter (player +0x838) and its "can start" virtual
CHECK_EVERY = 15                              # frames between two asks


def name_at(address):
    """A SafeString's text, or "" when it is not readable as a name."""
    if not memory.is_valid_address(address, 4):
        return ""
    at = memory.read_u32(address)
    if not at or not memory.is_valid_address(at, 64):
        return ""
    raw = memory.read_bytes(at, 64).split(b"\0", 1)[0]
    return raw.decode("ascii", "replace") if raw and all(32 <= b < 127 for b in raw) else ""


def phase(flow):
    """The phase the flow's player is in ("playing", ...), or "" when it is another kind of player."""
    player = memory.read_u32(flow + PLAYER)
    if not player or not memory.is_valid_address(player, PHASE + 4) or memory.read_u32(player + 4) != PLAYER_VTABLE:
        return ""
    index = memory.read_u32(player + PHASE)
    return PHASES[index] if index < len(PHASES) else f"phase {index}"


def running():
    """The running event as {address, file, flows: [(flow, entry, steps, phase)] outermost first}, or None."""
    manager = game.pointer(EVENT_MGR)
    if not manager or not memory.is_valid_address(manager + ACTIVE, 4):
        return None
    event = memory.read_u32(manager + ACTIVE)
    if not event or not memory.is_valid_address(event, DEPTH + 4):
        return None
    count, array, depth = memory.read_u32(event + COUNT), memory.read_u32(event + FLOWS), memory.read_u32(event + DEPTH)
    flows = []
    if 0 < count < 64 and depth < 8 and memory.is_valid_address(array, 4 * count):
        stack = memory.read_bytes(event + STACK, 8)
        for level in range(depth + 1):
            index = stack[level]
            if index >= count:
                break
            flow = memory.read_u32(array + 4 * index)
            if not flow or not memory.is_valid_address(flow, STEPS + 4):
                break
            flows.append((name_at(flow + FLOW_NAME), name_at(flow + ENTRY_NAME), memory.read_u32(flow + STEPS),
                          phase(flow), node_events(flow)))
    return dict(address=event, file=name_at(event + FILE), flows=flows)


def start_status(info=None, link_ready=None):
    """Whether EventMgr takes a new event call now, as its request check (FUN_031C80B4) decides: not while
    +0x174B7 is set (the respawn sequence sets it, FUN_02C1E504) or flag 0x20000 of +0x175D0 is; with an event
    running, only a call that outranks it starts. Then FUN_031C7F7C refuses every event that is not marked
    is_startable_air (and is not a priority 500 call) while Link's event starter (EventMgr +0x174A4, the player at
    +0x838; its virtual +0xB4 is FUN_02D32FDC) says no: in the air, swimming, climbing, falling, being hit...
    link_ready is what that virtual answered last (None: not asked)."""
    manager = game.pointer(EVENT_MGR)
    if not manager or not memory.is_valid_address(manager + FLAGS, 4):
        return "unknown (EventMgr not loaded)", DIM
    if memory.read_u8(manager + RESPAWN_BLOCK):
        return "blocked (respawn in progress)", BAD
    if memory.read_u32(manager + FLAGS) & 0x20000:
        return "blocked (EventMgr flag 0x20000)", BAD
    if info is not None:
        return "only higher-priority calls (an event runs)", GOLD
    if link_ready is False:
        return "blocked: Link can't start events now (air...)", BAD
    return "can start", OK


def wrap(text, width, size, lines=4):
    """text as at most `lines` lines that fit `width` pixels of overlay text (broken at spaces, a long word cut)."""
    limit = max(4, int(width / (size * 0.52)))           # base.text_width: about 0.52 em a glyph
    rows, row = [], ""
    for word in str(text).split():
        while len(word) > limit:                          # a path or name longer than a whole line
            if row:
                rows.append(row)
                row = ""
            rows.append(word[:limit])
            word = word[limit:]
        longer = f"{row} {word}" if row else word
        if row and len(longer) > limit:
            rows.append(row)
            row = word
        else:
            row = longer
    rows.append(row)
    if len(rows) > lines:
        rows = rows[:lines]
        rows[-1] = rows[-1][:limit - 2].rstrip() + ".."
    return rows


def shadowed(x, y, color, text, size):
    for dx, dy in ((-0.6, 0), (0.6, 0), (0, -0.6), (0, 0.6)):         # a thin dark outline, as the menu text
        overlay.text((x + dx, y + dy), assets.OUTLINE, text, size)
    overlay.text((x, y), color, text, size)


class EventPanel:
    WIDTH = 360.0
    VALUE = 100.0                             # where the values start

    def __init__(self, decode=None):
        self.enabled, self.origin = False, (16.0, 470.0)
        self.flow_events = FlowEvents(decode)
        self.now, self.key, self.started = None, None, None
        self.history = []                     # [(label, seconds)] newest first
        self.last_seen = 0.0
        self.link_ready, self.check, self.frames = None, None, 0

    def seconds(self):
        return time.time() - self.started if self.started else 0.0

    def label(self, info):
        if not info:
            return ""
        if info["flows"]:
            flow, entry = info["flows"][-1][:2]
            return f"{flow}<{entry}>" if entry else flow
        return info["file"] or f"event 0x{info['address']:08X}"

    def update(self):
        """Every frame (cheap: a few reads): what runs now; an event that ended goes to the history."""
        info = running()
        key = (info["address"], info["file"], info["flows"][0][:2] if info["flows"] else None) if info else None
        now = time.time()
        if key != self.key:
            if self.key is not None and self.now is not None:
                self.history.insert(0, (self.label(self.now) or "?", now - (self.started or now)))
                del self.history[HISTORY:]
            self.key, self.started = key, now if key else None
        self.now = info
        if info:
            self.last_seen = now
        self.ask_link()
        return info

    def ask_link(self):
        """Ask Link's event starter whether it can start an event (a read-only game function), every CHECK_EVERY
        frames; the answer arrives the frame after (memory.call)."""
        self.frames += 1
        if self.check is not None:
            if self.check.done:
                try:
                    self.link_ready = bool(self.check.result()[0] & 0xFF)
                except RuntimeError:
                    self.link_ready = None
                self.check = None
            return
        if self.frames % CHECK_EVERY or not hasattr(memory, "call"):
            return
        manager = game.pointer(EVENT_MGR)
        starter = u32(manager + STARTER) if manager else 0
        function = u32(u32(starter) + STARTER_CHECK) if starter else 0
        if not function or not memory.is_valid_address(function, 4):
            self.link_ready = None
            return
        try:
            self.check = memory.call(function, (starter,), expected_opcode=memory.read_u32(function))
        except (RuntimeError, ValueError, TypeError):
            self.link_ready, self.check = None, None

    def rows(self):
        info, rows = self.now, []
        if info is None:
            rows.append(("Running", "no event", DIM))
        else:
            outer = info["flows"][0][0] if info["flows"] else ""
            rows.append(("Running", info["file"] or outer or f"event 0x{info['address']:08X}", GOLD))   # the
            # flowchart's name alone: flow<entry> wrapped; each entry point has its own row below
            for depth, (flow, entry, _steps, _state, nodes) in enumerate(info["flows"]):
                current = depth == len(info["flows"]) - 1
                color = BLUE if current else DIM
                if depth:                                          # a sub flow's own name (the first is Running's)
                    rows.append(("  sub flow", flow, color))
                if entry:                    # its own line (flow<entry> wrapped); 12 characters fit the 90 px name column
                    rows.append(("entry point:", f"<{entry}>", color))
                for index in nodes:
                    rows.append(("    doing", self.flow_events.describe(flow, index), GOLD if current else DIM))
            rows.append(("Event object", f"0x{info['address']:08X}", DIM))
        status, color = start_status(info, self.link_ready)
        rows.append(("New events", status, color))
        return rows

    def draw(self, highlight=False):
        if not self.enabled and not highlight:
            return
        x, y = self.origin
        step = 17
        room = self.WIDTH - self.VALUE - 10
        rows = [(name if line == 0 else "", text, color) for name, value, color in self.rows()
                for line, text in enumerate(wrap(value, room, 14.0))]
        rows = rows[:max(1, int((716 - y - 32) // step))]          # what fits above the bottom of the screen
        height = 32 + step * len(rows)
        theme.panel(x, y, x + self.WIDTH, y + height, theme.PANEL, 8)
        if highlight:
            theme.outline(x - 5, y - 5, x + self.WIDTH + 5, y + height + 5, 10, BLUE, 2.0)
        shadowed(x + 12, y + 7, GOLD, "Event", 16.0)
        if self.now is not None:
            overlay.circle_filled((x + self.WIDTH - 16, y + 15), 5.0, OK)
        for index, (name, value, color) in enumerate(rows):
            top = y + 28 + step * index
            if name:
                shadowed(x + 10, top, DIM, name, 14.0)
            shadowed(x + self.VALUE, top, color, value, 14.0)
