"""Port of record_inputs.py: records Wii U GamePad samples, one row per script frame."""
import csv
from datetime import datetime
from ww.paths import ensure

from cemu import event
from ww import game
from ww.input import HEADERS, FORMAT, read_state
from ww.profile import require_supported

require_supported()
_directory = ensure("input-logs")
_path = _directory / ("vpad-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".csv")
with _path.open("x", newline="", encoding="utf-8") as _stream:
    csv.DictWriter(_stream, fieldnames=HEADERS).writeheader()
_start = game.frame()
print(f"Recording VPAD to {_path}. Stop this script to finish.")


@event.on_frameadvance
def update():
    require_supported()
    row = dict(format=FORMAT, frame=game.frame() - _start, **read_state())
    with _path.open("a", newline="", encoding="utf-8") as stream:
        csv.DictWriter(stream, fieldnames=HEADERS).writerow(row)
