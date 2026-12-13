"""Port of playback_inputs.py. Copy a recorded VPAD CSV to InputLogs/playback.csv."""
from pathlib import Path

from cemu import event
from ww import game
from ww.input import apply_state, load_csv, release
from ww.profile import require_supported

require_supported()
_path = Path(__file__).resolve().parent / "InputLogs" / "playback.csv"
_rows = load_csv(_path)
if not _rows:
    raise ValueError("The playback CSV has no frames.")
_origin = game.frame()
_first = min(_rows)
_last = max(_rows)
_done = False
print(f"Playing {_path.name}: {_first} through {_last}. Missing frames release the override.")


@event.on_frameadvance
def update():
    global _done
    if _done:
        return
    require_supported()
    frame = game.frame() - _origin - 1 + _first
    if frame > _last:
        release()
        _done = True
        print("Playback complete; controller released.")
    elif frame in _rows:
        apply_state(_rows[frame])
    else:
        release()
