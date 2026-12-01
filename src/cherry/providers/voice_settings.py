"""Voice preferences in a small file; the API key only in Windows Credential Manager."""

import json
import os
from enum import StrEnum
from pathlib import Path

from cherry.desktop.push_to_talk import Shortcut
from cherry.providers.registry import SecretStore

SECRET_ID = "elevenlabs"
KEYRING_SERVICE = "CHERRY Voice"


class SpeakReplies(StrEnum):
    WHEN_SPOKEN_TO = "voice"
    ALWAYS = "always"
    NEVER = "never"


class MemorySecrets:
    def __init__(self) -> None:
        self._values: dict[str, str] = {}

    def set(self, identifier: str, secret: str) -> None:
        self._values[identifier] = secret

    def get(self, identifier: str) -> str | None:
        return self._values.get(identifier)

    def delete(self, identifier: str) -> None:
        self._values.pop(identifier, None)


class CredentialSecrets:
    def set(self, identifier: str, secret: str) -> None:
        import keyring

        keyring.set_password(KEYRING_SERVICE, identifier, secret)

    def get(self, identifier: str) -> str | None:
        import keyring

        return keyring.get_password(KEYRING_SERVICE, identifier)

    def delete(self, identifier: str) -> None:
        import keyring
        from keyring.errors import PasswordDeleteError

        try:
            keyring.delete_password(KEYRING_SERVICE, identifier)
        except PasswordDeleteError:
            pass


class VoiceSettings:
    """In memory unless given a path, so tests never touch the user's settings."""

    def __init__(self, path: Path | None = None, secrets: SecretStore | None = None) -> None:
        self.path = path
        self.secrets = secrets or MemorySecrets()
        self.voice_id = ""
        self.shortcut = Shortcut.BOTH_CTRL
        self.speak = SpeakReplies.WHEN_SPOKEN_TO
        self._load()

    @classmethod
    def persistent(cls) -> "VoiceSettings":
        local = os.environ.get("LOCALAPPDATA")
        base = Path(local) if local else Path.home() / ".cherry"
        return cls(base / "CHERRY" / "voice.json", CredentialSecrets())

    def _load(self) -> None:
        if not self.path or not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.voice_id = str(data.get("voice_id", ""))
            self.shortcut = Shortcut(data.get("shortcut", self.shortcut))
            self.speak = SpeakReplies(data.get("speak", self.speak))
        except (OSError, ValueError, AttributeError):
            return  # Unreadable preferences fall back to the defaults.

    def save(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"voice_id": self.voice_id, "shortcut": self.shortcut, "speak": self.speak}
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        temporary.replace(self.path)

    @property
    def api_key(self) -> str | None:
        return self.secrets.get(SECRET_ID)

    def set_api_key(self, key: str) -> None:
        if key.strip():
            self.secrets.set(SECRET_ID, key.strip())
        else:
            self.secrets.delete(SECRET_ID)

    def should_speak(self, spoken_request: bool) -> bool:
        if not self.api_key or self.speak is SpeakReplies.NEVER:
            return False
        return spoken_request or self.speak is SpeakReplies.ALWAYS
