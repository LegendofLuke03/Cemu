"""Port of the Dolphin control bridge; commands run in Cemu's frame callback.

The bridge serves local files only and is idle while emulation is paused.
"""
import json
import time

import cemu
from cemu import event
from ww import actor, control, game
from ww.actors import Player
from ww.profile import require_supported

require_supported()
control.ensure_directory()
print(f"WWHD control bridge ready: {control.DIRECTORY}")


def dispatch(operation, arguments):
    require_supported()
    if operation == "ping":
        return "pong"
    if operation == "status":
        return cemu.get_game_info()
    if operation == "frame":
        return game.frame()
    if operation == "snapshot":
        return game.snapshot()
    if operation == "actors":
        return [item.snapshot() for item in actor.iter_actors()]
    if operation == "warp":
        game.warp(**arguments)
        return game.next_stage()
    if operation == "teleport":
        player = Player()
        player.teleport(**arguments)
        return player.pos3d()
    if operation == "speed":
        player = Player()
        player.set_speed(arguments["value"])
        return player.true_speed()
    if operation == "health":
        game.set_health(arguments["value"])
        return game.player_status()
    raise ValueError(f"Unsupported command: {operation}; use wwctl.py --help for supported commands.")


@event.on_frameadvance
def update():
    for path in sorted(control.DIRECTORY.glob("*.request.json"))[:8]:
        request_id = path.name.removesuffix(".request.json")
        try:
            response = control.response_path(request_id)
        except ValueError:
            continue
        try:
            if path.stat().st_size > control.MAX_REQUEST_BYTES:
                raise ValueError("Request exceeds 16 KiB.")
            data = json.loads(path.read_text(encoding="utf-8"))
            if float(data["expires"]) < time.time():
                path.unlink(missing_ok=True)
                continue
            result = dict(ok=True, result=dispatch(data["operation"], data.get("arguments", {})))
        except Exception as error:
            result = dict(ok=False, error=str(error))
        control.write_json(response, result)
        path.unlink(missing_ok=True)
