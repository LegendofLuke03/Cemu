"""Button combinations of the BotW menu that work while the menu is closed.

A combination fires when all of its buttons are held and one of them was pressed this frame. When two fire together
the one whose buttons are a subset of the other is dropped, so a longer combination never also fires a shorter one it contains.
"""
from cemu import controller

OLD_MENU = (("Down", "L", "StickR"), ("Down", "L", "Plus"))      # earlier defaults: saved settings move to the new one
OLD = {"menu": OLD_MENU, "isolate": (("Down", "L", "R", "ZR", "Y"),), "focus": (("Down", "L", "R", "ZL"),)}   # the same for the other combinations
DEFAULTS = {
    "menu": ("L", "R", "StickL"),
    "move_link": ("Down", "L", "R", "X"),
    "freecam": ("Down", "L", "R", "B"),
    "isolate": ("Down", "L", "R", "ZR"),
    "focus": ("L", "R", "StickR"),
    "despawn": ("Down", "L", "R", "Minus"),
    "spawn": ("Down", "L", "R", "Plus"),
    "despawn_freecam": ("L", "R", "Minus"),
    "spawn_freecam": ("L", "R", "Plus"),
}
LABELS = {"menu": "Open / close the menu", "move_link": "Move Link", "freecam": "Free camera",
          "isolate": "Only the centre object's generation group (or only the live actor)",
          "focus": "Inspect only the centre object or live actor: the free camera circles it, X switches to moving "
                   "it with the sticks and back (again: all off)",
          "despawn": "Despawn the centre object's live actor (the game's deleteLater)",
          "spawn": "Spawn the centre map object at its map place",
          "despawn_freecam": "Despawn, while the free camera is on",
          "spawn_freecam": "Spawn, while the free camera is on"}
NAMES = {"Down": "Down", "Up": "Up", "Left": "Left", "Right": "Right", "StickL": "LS", "StickR": "RS", "Plus": "+"}


def text(buttons):
    return " + ".join(NAMES.get(name, name) for name in buttons)


class Combos:
    def __init__(self):
        self.buttons = dict(DEFAULTS)
        self.actions = {}                    # name -> callable() returning a message or None

    def on(self, name, action):
        self.actions[name] = action

    def fired(self, pad):
        """Names of the combinations that fire this frame (supersets win)."""
        hits = []
        for name, buttons in self.buttons.items():
            if name == "menu":
                continue
            pressed = getattr(pad, "raw_pressed", pad.pressed)
            if all(pad.down(b) for b in buttons) and any(pressed & controller.BUTTONS[b] for b in buttons):
                hits.append(name)
        sets = {name: set(self.buttons[name]) for name in hits}
        return [name for name in hits if not any(sets[name] < sets[other] for other in hits if other != name)]

    def update(self, pad):
        messages = []
        for name in self.fired(pad):
            action = self.actions.get(name)
            if action is None:
                continue
            try:
                message = action()
            except (RuntimeError, ValueError) as error:
                message = str(error)
            if message:
                messages.append(message)
        return messages
