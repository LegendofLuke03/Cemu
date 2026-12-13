"""Port of the original run-once chest-lighting script, using HD's verified float."""
from ww import actor
from ww.actors import TBox
from ww.actors.tbox import chest_proc_id

count = 0
for item in actor.iter_actors(chest_proc_id()):
    TBox(item.base).write_lighting(0.5)
    count += 1
print(f"Set lighting to 0.5 on {count} loaded treasure chests.")
