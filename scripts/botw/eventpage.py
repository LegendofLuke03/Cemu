"""Event flowchart viewer of the BotW menu: the flows decoded into decode/eventflows (decode.py, evfl library).

List: D-pad picks a flow, Left / Right its entry point (the list scrolls; hold Y for a page at a time), A opens the
chart, Plus searches by name (keyboard). Flows come from Event/*.sbeventpack and from inside the packs (Bootup.pack,
TitleBG.pack: Demo008_1, the Tips and AutoPlacement flows, ...). L / R (tap) switch tabs: Flows, Running (the event
running now: A its chart, X find it in Flows, Y pin the panel over the game, right stick click end it) and Demo calls.
Demo calls: every Demo_CallDemo action found in the flows (decode/demos.json), with the demo's description from
decode/demo_names.json when that file is there; X runs the demo now, A opens its chart.
Chart: the events reachable from the entry, left to right by depth. D-pad moves between events (Right: next
event, Left: back, Up / Down: same column), A follows a sub flow into its own chart (a Demo_CallDemo action
becomes one), X runs the entry point in the game now (a Demo_CallDemo action runs its demo), Y copies the event's
text, B goes back (from a sub flow to the flow that called it).
"""
import json
import os
import re
from collections import deque

from cemu import overlay
from ww import menu as base
from . import form as forms, theme
from .pages import BOTTOM, LEFT, RIGHT, SPLIT, TOP, Grid, label
from .theme import BLUE, DIM, GOLD, RULE_FAINT, RULE_SOFT, TEXT

KIND_COLORS = {"Action": 0xFF8CD6EE, "Switch": 0xFFD6B872, "Fork": 0xFFA5D6A0, "Join": 0xFFA5D6A0,
               "SubFlow": 0xFFE8AE5C, "Demo call": 0xFFE58FC8}
NODE_W, NODE_H, STEP_X, STEP_Y = 200, 44, 250, 58
ENTRY_PAGE = 15                                   # entry points shown at once in the list's right panel
DEMO_CALL = "EventSystemActor.Demo_CallDemo"      # the action that starts one demo from another flow


def demo_call_of(event):
    """(demo, entry) when this chart event is a Demo_CallDemo action with a literal demo name, else None."""
    if event[1] == "Action" and event[2] == DEMO_CALL and isinstance(event[3], dict):
        demo = str(event[3].get("DemoName", ""))
        if re.fullmatch(r"Demo\d+_\d+", demo):
            return demo, str(event[3].get("EntryPointName", ""))
    return None


class Chart:
    def __init__(self, flow, entry, graph):
        self.flow, self.entry, self.events = flow, entry, graph["events"]
        start = graph["entries"].get(entry)
        self.columns, self.place = [], {}
        if start is None:
            return
        queue, depth = deque([start]), {start: 0}
        while queue:
            node = queue.popleft()
            while len(self.columns) <= depth[node]:
                self.columns.append([])
            self.place[node] = (depth[node], len(self.columns[depth[node]]))
            self.columns[depth[node]].append(node)
            for _label, target in self.events[node][4]:
                if target not in depth:
                    depth[target] = depth[node] + 1
                    queue.append(target)
        self.selected = start

    def position(self, node):
        column, row = self.place[node]
        return column * STEP_X, row * STEP_Y


class EventFlowPage(Grid):
    title, tabs = "Event flows", ("Flows", "Running", "Demo calls")

    def __init__(self, style, assets, decode):
        self.caller = None                     # botw.calls.EventCall: X runs an entry point
        super().__init__(style, assets)
        self.decode, self.flows, self.query = decode, None, ""
        self.index, self.entry_index, self.chart, self.stack, self.form = 0, 0, None, [], None
        self.graphs = {}
        self.panel = None                      # botw.eventpanel.EventPanel: the Running tab, pinned over the game
        self.demos, self.demo_index = None, 0

    def load(self):
        if self.flows is None:
            try:
                with open(os.path.join(self.decode, "eventflows.json"), encoding="utf-8") as stream:
                    self.flows = json.load(stream)
            except (OSError, ValueError):
                self.flows = []
        needle = self.query.lower()
        if not needle:
            return self.flows
        names = self.demo_names()
        return [flow for flow in self.flows
                if needle in flow[0].lower() or needle in names.get(flow[0], "").lower()]

    def demo_names(self):
        """{DemoNNN_N: its description} from demo_names.json ({"Demo000_0": {"description": ...}}), when there is
        one in the data folder or in this user's botw scripting folder."""
        if getattr(self, "_demo_names", None) is None:
            from . import gamedata
            from .assets import DEV_DECODE
            found = {}
            for folder in (self.decode, gamedata.base_folder(), DEV_DECODE):   # your own list: not made from the game
                if not folder:
                    continue
                try:
                    with open(os.path.join(folder, "demo_names.json"), encoding="utf-8") as stream:
                        found = json.load(stream)
                    break
                except (OSError, ValueError):
                    continue
            self._demo_names = {name: str((info or {}).get("description", "")) for name, info in found.items()
                                if isinstance(info, dict) and info.get("description")}
        return self._demo_names

    def demo_rows(self):
        """[(demo, entry, callers, description)] from decode/demos.json and decode/demo_names.json."""
        if self.demos is None:
            def read(name, default):
                try:
                    with open(os.path.join(self.decode, name), encoding="utf-8") as stream:
                        return json.load(stream)
                except (OSError, ValueError):
                    return default
            calls, names = read("demos.json", []), self.demo_names()
            self.demos = [(row[0], row[1], row[2], names.get(row[0], ""))
                          for row in calls if isinstance(row, list) and len(row) >= 3]
        needle = self.query.lower()
        return [row for row in self.demos if needle in row[0].lower() or needle in row[3].lower()] \
            if needle else self.demos

    def graph(self, flow):
        if flow not in self.graphs:
            if len(self.graphs) > 8:
                self.graphs.pop(next(iter(self.graphs)))
            try:
                with open(os.path.join(self.decode, "eventflows", f"{flow}.json"), encoding="utf-8") as stream:
                    self.graphs[flow] = json.load(stream)
            except (OSError, ValueError):
                self.graphs[flow] = {"entries": {}, "events": []}
        return self.graphs[flow]

    def open_chart(self, flow, entry, menu):
        graph = self.graph(flow)
        if entry not in graph["entries"]:
            menu.toast(f"{flow} has no entry point {entry}", base.C_ERR)
            return
        if self.chart is not None:
            self.stack.append(self.chart)
        self.chart = Chart(flow, entry, graph)

    # ------------------------------------------------------------------ input
    def handle(self, menu):
        pad = menu.pad
        if self.form is None:
            self.form = forms.Form(menu, self.style, self.assets)
        if self.form.overlay is not None:
            self.form.handle(pad)
            return
        if self.chart is not None:
            self.handle_chart(menu, pad)
            return
        kind, name = menu.shoulder.update(pad)
        if pad.hit("B"):
            menu.leave()
            return
        if kind == "tap":
            self.turn(1 if name == "R" else -1)
            return
        if self.tab == 1:
            self.handle_running(menu, pad)
            return
        if pad.hit("Plus"):
            self.form.open_keyboard("Search event flows" if self.tab == 0 else "Search demos", self.query, 40,
                                    self.search)
            return
        if self.tab == 2:
            self.handle_demos(menu, pad)
            return
        flows = self.load()
        if not flows:
            return
        moves = {"Down": 1, "Up": -1, "ZR": 15, "ZL": -15}
        for button, step in moves.items():
            if pad.hit(button, True):
                self.index, self.entry_index = max(0, min(len(flows) - 1, self.index + step)), 0
        flow = flows[min(self.index, len(flows) - 1)]
        step = ENTRY_PAGE if pad.down("Y") else 1                  # hold Y: a page of entry points at a time
        count = max(1, len(flow[2]))
        if pad.hit("Right", True):
            self.entry_index = min(count - 1, self.entry_index + step) if step > 1 else (self.entry_index + 1) % count
        if pad.hit("Left", True):
            self.entry_index = max(0, self.entry_index - step) if step > 1 else (self.entry_index - 1) % count
        if pad.hit("A") and flow[2]:
            self.open_chart(flow[0], flow[2][self.entry_index % len(flow[2])], menu)
        elif pad.hit("X") and flow[2]:
            self.run(menu, flow[0], flow[2][self.entry_index % len(flow[2])])

    def handle_running(self, menu, pad):
        """Running tab: A opens the chart of the flow running now, Y pins the panel over the game, right stick
        (click) ends the event (EventMgr's end-all, as a respawn does)."""
        panel = self.panel
        if panel is None:
            return
        if pad.hit("Y"):
            panel.enabled = not panel.enabled
            menu.toast("Event panel pinned over the game" if panel.enabled else "Event panel unpinned", base.C_OK)
        elif pad.hit("StickR"):
            if self.caller is None:
                menu.toast("Ending events needs a Cemu build with guest calls", base.C_ERR)
            elif panel.now is None:
                menu.toast("No event is running", base.C_ERR)
            else:
                try:
                    menu.toast(self.caller.end_all(), base.C_OK)
                except RuntimeError as error:
                    menu.toast(str(error), base.C_ERR)
        elif pad.hit("A") and panel.now and panel.now["flows"]:
            flow, entry = panel.now["flows"][-1][:2]
            self.open_chart(flow, entry, menu)
        elif pad.hit("X"):
            self.show_running(menu, panel)
            self.tab = 0

    def handle_demos(self, menu, pad):
        rows = self.demo_rows()
        if not rows:
            return
        moves = {"Down": 1, "Up": -1, "ZR": 15, "ZL": -15}
        for button, step in moves.items():
            if pad.hit(button, True):
                self.demo_index = max(0, min(len(rows) - 1, self.demo_index + step))
        demo, entry, _callers, _text = rows[min(self.demo_index, len(rows) - 1)]
        if pad.hit("A"):
            self.open_chart(demo, entry, menu)
        elif pad.hit("X"):
            self.run(menu, demo, entry)

    def show_running(self, menu, panel):
        """Put the cursor on the event running now (its innermost flow and entry point)."""
        info = panel.now
        if not info or not info["flows"]:
            menu.toast("No event is running", base.C_ERR)
            return
        flow, entry = info["flows"][-1][:2]
        self.query = ""
        flows = self.load()
        index = next((i for i, row in enumerate(flows) if row[0] == flow), None)
        if index is None:
            menu.toast(f"{flow} is not in the game data's event flows", base.C_ERR)
            return
        self.index = index
        self.entry_index = flows[index][2].index(entry) if entry in flows[index][2] else 0
        menu.toast(f"Running: {flow}<{entry}>", base.C_OK)

    def run(self, menu, flow, entry):
        """Start the entry point in the game now (EventMgr, botw.calls.EventCall)."""
        if self.caller is None:
            menu.toast("Running events needs a Cemu build with guest calls", base.C_ERR)
            return
        try:
            menu.toast(self.caller.start(flow, entry), base.C_OK)
        except RuntimeError as error:
            menu.toast(str(error), base.C_ERR)

    def search(self, text):
        self.query, self.index, self.demo_index = text, 0, 0

    def handle_chart(self, menu, pad):
        chart = self.chart
        if pad.hit("B"):
            self.chart = self.stack.pop() if self.stack else None
            return
        if not chart.place:
            return
        column, row = chart.place[chart.selected]
        if pad.hit("Right", True):
            nxt = [t for _l, t in chart.events[chart.selected][4] if chart.place.get(t, (0,))[0] == column + 1]
            if nxt:
                chart.selected = nxt[0]
            elif column + 1 < len(chart.columns):
                chart.selected = chart.columns[column + 1][min(row, len(chart.columns[column + 1]) - 1)]
        if pad.hit("Left", True) and column > 0:
            parents = [i for i in chart.columns[column - 1] if any(t == chart.selected for _l, t in chart.events[i][4])]
            chart.selected = parents[0] if parents else chart.columns[column - 1][0]
        if pad.hit("Down", True):
            chart.selected = chart.columns[column][min(row + 1, len(chart.columns[column]) - 1)]
        if pad.hit("Up", True):
            chart.selected = chart.columns[column][max(row - 1, 0)]
        event = chart.events[chart.selected]
        if pad.hit("Y"):
            menu.copy(f"{event[0]} {event[1]} {event[2]} {json.dumps(event[3])}")
        if pad.hit("X"):
            self.run(menu, chart.flow, chart.entry)
        if pad.hit("A") and event[1] == "SubFlow":
            flow, _lt, entry = event[2].partition("<")
            flow = chart.flow if flow == "(this flow)" else flow
            self.open_chart(flow, entry.rstrip(">"), menu)

    # ------------------------------------------------------------------ drawing
    def draw(self, menu):
        if self.chart is not None:
            self.draw_chart(menu)
        elif self.tab == 1:
            self.draw_running(menu)
        elif self.tab == 2:
            self.draw_demos(menu)
        else:
            self.draw_list(menu)
        if self.form is not None:
            self.form.draw_overlay(menu.pulse)
        self.finish(menu)

    def draw_list(self, menu):
        flows, style = self.load(), self.style
        status = f"{len(flows)} flows" + (f"   search: {self.query}" if self.query else "")
        panel = getattr(self, "panel", None)
        if panel is not None:
            status = (f"running: {panel.label(panel.now)}   " if panel.now else "no event running   ") + status
        self.frame(menu, status, [("Pad", "Flow / entry"), ("Y", "Hold: entries by page"), ("A", "Open chart"),
                                  ("X", "Run entry now"), ("Plus", "Search"), (("ZL", "ZR"), "Page"),
                                  (("L", "R"), "Tab"), ("B", "Back")])
        if not flows:
            from . import gamedata
            if gamedata.is_complete():
                note = "No event flows in the game data (the decode step that reads .bfevfl may have been skipped)."
            elif os.path.isfile(os.path.join(self.decode, "eventflows.json")):
                note = "No event flows found in the game data yet."
            else:
                note = "No event flows yet: the game data is still being read from the running game."
            self.draw_note([note])
            return
        self.index = min(self.index, len(flows) - 1)
        names = self.demo_names()
        rows, top = 17, TOP + 16
        first = max(0, min(self.index - rows // 2, len(flows) - rows))
        for i, (name, count, entries) in enumerate(flows[first:first + rows]):
            y = top + i * 29
            selected = first + i == self.index
            if selected:
                theme.fill(LEFT + 12, y - 3, SPLIT - 24, y + 25, 4, theme.fade(GOLD, 0.16))
                theme.outline(LEFT + 12, y - 3, SPLIT - 24, y + 25, 4, GOLD, 1.2)
            shown = style.fit(name, 520, 18)
            style.text((LEFT + 24, y), GOLD if selected else TEXT, shown, 18)
            counts = f"{len(entries)} entries, {count} events"
            style.text((SPLIT - 36, y), DIM, counts, 15, align=1.0)
            described = names.get(name)
            if described:                       # a demo: its name beside it
                x = LEFT + 24 + style.measure(shown, 18) + 14
                room = SPLIT - 36 - style.measure(counts, 15) - 18 - x
                if room > 40:
                    style.text((x, y + 2), BLUE, style.fit(described, room, 16), 16)
        name, count, entries = flows[self.index]
        style.text((SPLIT + 24, TOP + 18), TEXT, style.fit(name, RIGHT - SPLIT - 50, 24), 24)
        if names.get(name):
            style.text((SPLIT + 24, TOP + 46), BLUE, style.fit(names[name], RIGHT - SPLIT - 50, 15), 15)
        chosen = self.entry_index % max(1, len(entries))
        style.text((SPLIT + 24, TOP + (66 if names.get(name) else 52)), DIM, f"{count} events   entry {chosen + 1} / {len(entries)}" if entries
                   else f"{count} events, no entry points", 16)
        # The entry points scroll with the cursor (Left / Right): flows such as StolenBook have 60.
        first = max(0, min(chosen - ENTRY_PAGE // 2, len(entries) - ENTRY_PAGE))
        for i, entry in enumerate(entries[first:first + ENTRY_PAGE]):
            y = TOP + 90 + i * 27
            selected = first + i == chosen
            if selected:
                theme.fill(SPLIT + 16, y - 3, RIGHT - 24, y + 23, 4, theme.fade(GOLD, 0.16))
            style.text((SPLIT + 24, y), GOLD if selected else TEXT,
                       style.fit(("> " if selected else "  ") + entry, RIGHT - SPLIT - 60, 17), 17)
        if len(entries) > ENTRY_PAGE:
            menu.scroll_bar(RIGHT - 14, TOP + 90, TOP + 90 + 27 * ENTRY_PAGE - 4, first, ENTRY_PAGE, len(entries))

    def draw_running(self, menu):
        """The event running now (botw.eventpanel): its flows, how long, and what ended before it."""
        panel, style = self.panel, self.style
        info = panel.now if panel is not None else None
        pinned = panel is not None and panel.enabled
        status = ("running: " + panel.label(info)) if info else "no event running"
        self.frame(menu, status, [("A", "Open its chart"), ("X", "Find in Flows"), ("Y", "Unpin" if pinned else "Pin"),
                                  ("StickR", "End the event"), (("L", "R"), "Tab"), ("B", "Back")])
        if panel is None:
            self.draw_note(["The event panel is not set up"])
            return
        left, right = LEFT + 22, SPLIT - 30
        y = TOP + 18
        if info is None:
            style.text((left, y), DIM, "No event is running.", 20)
            style.text((left, y + 34), DIM, style.fit("Start one from the Flows or Demo calls tab (X), or play: "
                                                     "this tab follows the game's EventMgr.", right - left, 16), 16)
        else:
            style.text((left, y), GOLD, style.fit(panel.label(info), right - left, 24), 24)
            y += 44
            rows = [("Flowchart", f"{info['file'] or '?'}.bfevfl", TEXT),
                    ("Running for", f"{panel.seconds():.1f} s", TEXT),
                    ("Event object", f"0x{info['address']:08X}", DIM)]
            for depth, (flow, entry, steps, state, nodes) in enumerate(info["flows"]):
                current = depth == len(info["flows"]) - 1
                rows.append(("Started at" if depth == 0 else f"Sub flow {depth}",
                             f"{flow}<{entry}>  {state + ', ' if state else ''}{steps} steps", BLUE if current else TEXT))
                for index in nodes:
                    rows.append(("  Doing", panel.flow_events.describe(flow, index), GOLD if current else DIM))
            for name, value, color in rows:
                style.text((left, y), DIM, name, 17)
                style.text((right, y), color, style.fit(value, right - left - 170, 17), 17, align=1.0)
                overlay.line((left, y + 25), (right, y + 25), RULE_FAINT, 1.0)
                y += 29
        x0 = SPLIT + 24
        from .eventpanel import start_status
        status, color = start_status(info, self.panel.link_ready if self.panel else None)
        style.text((x0, TOP + 18), TEXT, "New events", 20)
        style.text((x0, TOP + 52), color, style.fit(status, RIGHT - SPLIT - 50, 17), 17)
        for i, line in enumerate(style.wrap("EventMgr takes a call unless a respawn is running (+0x174B7) or "
                                            "flag 0x20000 (+0x175D0) is set; while an event runs only a call that "
                                            "outranks it starts. Link must be able to start one too (on the "
                                            "ground, not swimming or climbing); only events marked "
                                            "is_startable_air skip that.", RIGHT - SPLIT - 50, 15, lines=8)):
            style.text((x0, TOP + 86 + 20 * i), DIM, line, 15)
        if pinned:
            style.text((x0, BOTTOM - 34), BLUE, "Pinned: shown over the game (Y to unpin)", 15)

    def draw_demos(self, menu):
        """Every Demo_CallDemo in the flows: the demo, its entry point, its description and who calls it."""
        rows, style = self.demo_rows(), self.style
        status = f"{len(rows)} demo calls" + (f"   search: {self.query}" if self.query else "")
        self.frame(menu, status, [("Pad", "Demo"), ("A", "Open chart"), ("X", "Run it now"), ("Plus", "Search"),
                                  (("ZL", "ZR"), "Page"), (("L", "R"), "Tab"), ("B", "Back")])
        if not rows:
            self.draw_note(["No demo calls yet: they are read from the running game with the event flows (demos.json)"])
            return
        self.demo_index = min(self.demo_index, len(rows) - 1)
        visible, top = 17, TOP + 16
        first = max(0, min(self.demo_index - visible // 2, len(rows) - visible))
        for i, (demo, entry, _callers, text) in enumerate(rows[first:first + visible]):
            y = top + i * 29
            selected = first + i == self.demo_index
            if selected:
                theme.fill(LEFT + 12, y - 3, SPLIT - 24, y + 25, 4, theme.fade(GOLD, 0.16))
                theme.outline(LEFT + 12, y - 3, SPLIT - 24, y + 25, 4, GOLD, 1.2)
            style.text((LEFT + 24, y), GOLD if selected else TEXT, style.fit(f"{demo}<{entry}>", 300, 17), 17)
            style.text((SPLIT - 36, y), DIM, style.fit(text, 230, 15), 15, align=1.0)
        if len(rows) > visible:
            menu.scroll_bar(SPLIT - 15, TOP + 14, BOTTOM - 14, first, visible, len(rows))
        demo, entry, callers, text = rows[self.demo_index]
        x0 = SPLIT + 24
        style.text((x0, TOP + 18), TEXT, style.fit(f"{demo}<{entry}>", RIGHT - SPLIT - 50, 22), 22)
        for i, line in enumerate(style.wrap(text or "(no description)", RIGHT - SPLIT - 50, 16, lines=3)):
            style.text((x0, TOP + 52 + 20 * i), BLUE, line, 16)
        style.text((x0, TOP + 122), DIM, f"Called from {len(callers)} flow{'s' if len(callers) != 1 else ''}", 16)
        for i, caller in enumerate(callers[:14]):
            style.text((x0, TOP + 150 + 24 * i), TEXT, style.fit(caller, RIGHT - SPLIT - 50, 16), 16)

    def draw_chart(self, menu):
        chart, style = self.chart, self.style
        crumbs = " > ".join(f"{c.flow}<{c.entry}>" for c in self.stack + [chart])
        self.frame(menu, style.fit(crumbs, 600, 18), [("Pad", "Move"), ("A", "Open sub flow"), ("X", "Run this entry"), ("Y", "Copy"),
                                                      ("B", "Back")])
        overlay.rect_filled((LEFT + 4, TOP + 4), (SPLIT - 12, BOTTOM - 4), 0x40000000)
        if not chart.place:
            self.draw_note(["This entry point has no events"])
            return
        sx, sy = chart.position(chart.selected)
        x0, y0, x1, y1 = LEFT + 10, TOP + 10, SPLIT - 18, BOTTOM - 10
        ox, oy = x0 + 40 - min(sx, max(0, sx - 250)), (y0 + y1) / 2 - sy - NODE_H / 2

        def box(node):
            x, y = chart.position(node)
            return x + ox, y + oy

        def visible(x, y):
            return x0 - NODE_W < x < x1 and y0 - NODE_H < y < y1

        for node in chart.place:
            ax, ay = box(node)
            for edge_label, target in chart.events[node][4]:
                if target not in chart.place:
                    continue
                bx, by = box(target)
                if not (visible(ax, ay) or visible(bx, by)):
                    continue
                start, end = (ax + NODE_W, ay + NODE_H / 2), (bx, by + NODE_H / 2)
                if bx <= ax:                                            # a loop back: route above
                    end = (bx + NODE_W / 2, by)
                start, end = clip(start, x0, y0, x1, y1), clip(end, x0, y0, x1, y1)
                overlay.line(start, end, RULE_SOFT, 1.2)
                if edge_label and x0 < (start[0] + end[0]) / 2 < x1:
                    style.text(((start[0] + end[0]) / 2, (start[1] + end[1]) / 2 - 16), GOLD,
                               edge_label[:12], 13, align=0.5)
        for node in chart.place:
            x, y = box(node)
            if not (x0 <= x and x + NODE_W <= x1 and y0 <= y and y + NODE_H <= y1):
                continue
            name, kind, text, _params, _edges = chart.events[node]
            color = KIND_COLORS.get(kind, TEXT)
            selected = node == chart.selected
            theme.fill(x, y, x + NODE_W, y + NODE_H, 6, theme.fade(color, 0.28 if selected else 0.12))
            theme.outline(x, y, x + NODE_W, y + NODE_H, 6, GOLD if selected else color, 2.0 if selected else 1.0)
            style.text((x + 8, y + 3), color, f"{kind}  {name}", 13)
            style.text((x + 8, y + 21), TEXT, style.fit(short(text), NODE_W - 14, 15), 15)
        name, kind, text, params, edges = chart.events[chart.selected]
        style.text((SPLIT + 24, TOP + 18), KIND_COLORS.get(kind, TEXT), f"{kind} event", 20)
        lines = [("Name", name), ("Does", text)] + [(str(k), str(v)) for k, v in list(params.items())[:12]]
        lines += [(f"-> {lbl or 'next'}", chart.events[t][0]) for lbl, t in edges[:6]]
        y = TOP + 54
        for key, value in lines:
            for i, line in enumerate(style.wrap(f"{key}: {value}", RIGHT - SPLIT - 50, 15, lines=2)):
                if y > BOTTOM - 24:
                    return
                style.text((SPLIT + 24, y), TEXT if i == 0 and key in ("Name", "Does") else DIM, line, 15)
                y += 19


def short(text):
    actor, _dot, action = text.partition(".")
    return f"{label(actor)}: {action}" if action else text


def clip(point, x0, y0, x1, y1):
    return max(x0, min(x1, point[0])), max(y0, min(y1, point[1]))
