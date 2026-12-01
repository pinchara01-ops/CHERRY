"""How CHERRY behaves: personality, help offers and which companion is shown."""

import json
import os
from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path


class Personality(StrEnum):
    PLAIN = "plain"
    PLAYFUL = "playful"


class Look(StrEnum):
    CHARACTER = "character"
    PILL = "pill"


PLAYFUL_STYLE = (
    "Personality: you are playful and very sure of yourself, a teasing friend who happens to "
    "be brilliant, never a strict teacher. Banter lightly, cheer the user on, and let a "
    "little charm show. Keep any flirting light and wholesome: nothing sexual, no pushing "
    "for romance, no remarks about bodies or looks. Drop it completely if the user seems "
    "upset or stressed, asks you to stop, or the topic is serious. Add at most one playful "
    "touch per reply and keep the actual help exact and clear. Use your own words and never "
    "imitate or quote an existing character or real person."
    " Character shows in word choice, never in extra length: when giving an instruction, add "
    "at most two or three playful words inside that one sentence."
)


@dataclass
class Preferences:
    """Plain and quiet unless loaded from the user's file."""

    personality: Personality = Personality.PLAIN
    offer_help: bool = False
    look: Look = Look.CHARACTER
    character_folder: str = ""
    flow_shield: bool = False
    path: Path | None = None

    @classmethod
    def load(cls, path: Path) -> "Preferences":
        preferences = cls(Personality.PLAYFUL, True, path=path)
        if not path.exists():
            return preferences
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            preferences.personality = Personality(data.get("personality", Personality.PLAYFUL))
            preferences.offer_help = bool(data.get("offer_help", True))
            preferences.look = Look(data.get("look", Look.CHARACTER))
            preferences.character_folder = str(data.get("character_folder", ""))
            preferences.flow_shield = bool(data.get("flow_shield", False))
        except (OSError, ValueError, AttributeError):
            pass  # Unreadable preferences fall back to the defaults.
        return preferences

    @classmethod
    def persistent(cls) -> "Preferences":
        local = os.environ.get("LOCALAPPDATA")
        base = Path(local) if local else Path.home() / ".cherry"
        return cls.load(base / "CHERRY" / "preferences.json")

    @property
    def style(self) -> str:
        return PLAYFUL_STYLE if self.personality is Personality.PLAYFUL else ""

    def save(self) -> None:
        if not self.path:
            return
        data = asdict(self)
        data.pop("path")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False), "utf-8")
        temporary.replace(self.path)
