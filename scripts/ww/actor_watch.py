"""Actor watcher: reports each actor the game creates (and, optionally, deletes) as it happens.

Each frame it walks the actor queue (g_fopAcTg_Queue, see ww/process.actor_queue) and compares it with
the previous frame. An actor is keyed by its address and bsPcId (base_process_class +4), so a new
actor that reuses a freed actor's memory still counts as new. A frame that creates more than
`burst` actors at once (a stage or room load) is reported as one summary line instead.
"""
from . import memory, process
from .actor import Actor
from .profile import require_supported

BSPCID = 0x04


class ActorWatcher:
    def __init__(self, limit=80, burst=25):
        self.enabled = False
        self.show_deleted = False
        self.burst = burst
        self.limit = limit
        self.log = []             # dict(frame, created, name, address, pid, room, pos, text)
        self.previous = None      # {(address, bsPcId): info}

    def _info(self, address):
        p = require_supported()
        try:
            actor = Actor(address)
            name = actor.label
            pos = actor.pos3d()
        except (RuntimeError, ValueError):
            name, pos = f"0x{address:08X}", (0.0, 0.0, 0.0)
        return dict(name=name, address=address, pid=memory.read_u32(address + BSPCID),
                    room=memory.read_s8(address + p.actor_room), pos=pos)

    def _read(self):
        current = {}
        for address in process.actor_queue():
            current[(address, memory.read_u32(address + BSPCID))] = address
        return current

    def _add(self, frame, created, info, text=None):
        if not created and not self.show_deleted:
            return
        if text is None:
            x, y, z = info["pos"]
            text = f"{info['name']}  room {info['room']}  ({x:.0f}, {y:.0f}, {z:.0f})"
        entry = dict(frame=frame, created=created, text=text, **{k: info.get(k) for k in
                                                                 ("name", "address", "pid", "room", "pos")})
        self.log.append(entry)
        del self.log[:-self.limit]
        print(f"[actor {frame}] {'NEW' if created else 'deleted'} {text}"
              + (f" @0x{info['address']:08X}" if info.get("address") else ""))

    def update(self, frame):
        """Diff this frame's actors against the last frame's (no-op while disabled)."""
        if not self.enabled:
            self.previous = None
            return
        try:
            current = self._read()
        except (RuntimeError, ValueError):
            self.previous = None                  # title screen / loading
            return
        old, infos = self.previous, {}
        if old is None:
            self.previous = {key: self._info(address) for key, address in current.items()}
            return
        added = [key for key in current if key not in old]
        removed = [key for key in old if key not in current]
        for key, info in old.items():
            if key in current:
                infos[key] = info
        if len(added) > self.burst:
            self._add(frame, True, dict(name="", address=0), text=f"{len(added)} actors created (room / stage load)")
            for key in added:
                infos[key] = self._info(current[key])
        else:
            for key in added:
                info = infos[key] = self._info(current[key])
                self._add(frame, True, info)
        if len(removed) > self.burst:
            self._add(frame, False, dict(name="", address=0), text=f"{len(removed)} actors deleted (room / stage unload)")
        else:
            for key in removed:
                self._add(frame, False, old[key])
        self.previous = infos

    def recent(self, frame, age=300):
        return [entry for entry in self.log if frame - entry["frame"] <= age]

    def alive(self, entry):
        """True while the logged actor still exists (same address and bsPcId)."""
        return bool(self.previous) and (entry.get("address"), entry.get("pid")) in self.previous
