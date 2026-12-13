"""Run once after editing DESTINATION. Uses the verified HD pending-stage structure."""
from ww.game import warp

DESTINATION = dict(stage="sea", spawn=0, room=44, layer=-1)
warp(**DESTINATION)
print(f"Queued destination: {DESTINATION}")
