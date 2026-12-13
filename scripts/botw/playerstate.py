"""Player State watcher of the BotW menu: the AI state Link is in and the branch of his AI it belongs to. Player page > "Player State panel" shows it over the game (Options > Move player state panel).

The states come from lockedstate.ai_path (player +0x390, his AI tree from the root to the action running now)."""
import re

from . import theme
from .theme import BLUE, DIM, GOLD, TEXT

WORDS = {"Atn": "Lock-on", "Parashawl": "Paraglider", "Squat": "Crouch", "Hell": "Void-out", "Cut": "Attack",
         "Demo": "Event", "ASAdapt": "Animation"}       # the game's words that say little


def readable(name):
    """PlayerAtnMove -> "Lock-on Move"."""
    if name == "PlayerSlippingDown":
        return "Ragdoll"
    text = name[6:] if name.startswith("Player") and len(name) > 6 else name
    parts = re.findall(r"ASAdapt|[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", text) or [text]
    return " ".join(WORDS.get(part, part) for part in parts)


class PlayerState:
    WIDTH = 380.0

    def __init__(self, style):
        self.style, self.enabled, self.origin = style, False, (884.0, 180.0)
        self.path = []

    def update(self, path):
        """Once a frame. `path`: [(class, state name)] from the root to the action, or empty while Link is not there."""
        self.path = [row for row in path or [] if row[0]]

    def summary(self):
        """(text, colour) for one row."""
        return (self.path[-1][0], GOLD) if self.path else ("n/a", DIM)

    def rows(self):
        """[(name, value, colour)] under the state's own line."""
        if not self.path:
            return [("State", "Link is not loaded", DIM)]
        return [("State", self.path[-1][0], TEXT),
                ("AI", " > ".join(readable(name) for name, _text in self.path[:-1]) or "-", BLUE)]

    def draw(self, highlight=False):
        if not self.enabled and not highlight:
            return
        rows, style, (x, y) = self.rows(), self.style, self.origin
        height = 66 + 19 * len(rows)
        theme.panel(x, y, x + self.WIDTH, y + height, theme.PANEL, 8)
        if highlight:
            theme.outline(x - 5, y - 5, x + self.WIDTH + 5, y + height + 5, 10, BLUE, 2.0)
        style.text((x + 14, y + 8), DIM, "Player State", 14, shadow=theme.SHADOW)
        title = readable(self.path[-1][0]) if self.path else "-"
        style.text((x + 14, y + 26), GOLD, style.fit(title, self.WIDTH - 28, 22), 22, shadow=theme.SHADOW)
        for index, (name, value, color) in enumerate(rows):
            top = y + 58 + 19 * index
            style.text((x + 14, top), DIM, name, 14, shadow=theme.SHADOW)
            style.text((x + 76, top), color, style.fit(value, self.WIDTH - 90, 14), 14, shadow=theme.SHADOW)
