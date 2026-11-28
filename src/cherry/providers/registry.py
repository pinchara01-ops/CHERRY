import json
import os
from pathlib import Path
from typing import Protocol

import keyring
from keyring.errors import PasswordDeleteError

from cherry.providers.models import ModelProviderConfig, ProviderKind

KEYRING_SERVICE = "CHERRY Model Providers"


class SecretStore(Protocol):
    def set(self, provider_id: str, secret: str) -> None: ...

    def get(self, provider_id: str) -> str | None: ...

    def delete(self, provider_id: str) -> None: ...


class WindowsCredentialStore:
    def set(self, provider_id: str, secret: str) -> None:
        keyring.set_password(KEYRING_SERVICE, provider_id, secret)

    def get(self, provider_id: str) -> str | None:
        return keyring.get_password(KEYRING_SERVICE, provider_id)

    def delete(self, provider_id: str) -> None:
        try:
            keyring.delete_password(KEYRING_SERVICE, provider_id)
        except PasswordDeleteError:
            pass


def default_provider_registry_path() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    base_directory = Path(local_app_data) if local_app_data else Path.home() / ".cherry"
    return base_directory / "CHERRY" / "providers.json"


class ProviderRegistry:
    def __init__(
        self,
        path: Path | None = None,
        secret_store: SecretStore | None = None,
    ) -> None:
        self.path = path or default_provider_registry_path()
        self.secret_store = secret_store or WindowsCredentialStore()
        self._providers: dict[str, ModelProviderConfig] = {}
        self._active_provider_id: str | None = None
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            self._providers = {}
            self._active_provider_id = None
            return
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        providers = [
            ModelProviderConfig.model_validate(item) for item in payload.get("providers", [])
        ]
        self._providers = {provider.id: provider for provider in providers}
        active_provider_id = payload.get("active_provider_id")
        self._active_provider_id = (
            active_provider_id if active_provider_id in self._providers else None
        )
        if self._active_provider_id is None and providers:
            self._active_provider_id = self.list_providers()[0].id

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 2,
            "active_provider_id": self._active_provider_id,
            "providers": [
                provider.model_dump(mode="json")
                for provider in sorted(
                    self._providers.values(), key=lambda item: item.name.lower()
                )
            ],
        }
        temporary_path = self.path.with_suffix(".tmp")
        temporary_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        temporary_path.replace(self.path)

    def list_providers(self) -> list[ModelProviderConfig]:
        return sorted(self._providers.values(), key=lambda item: item.name.lower())

    def get(self, provider_id: str) -> ModelProviderConfig | None:
        return self._providers.get(provider_id)

    @property
    def active_provider_id(self) -> str | None:
        return self._active_provider_id

    def set_active_provider(self, provider_id: str) -> None:
        if provider_id not in self._providers:
            raise ValueError(f"Unknown model provider: {provider_id}")
        if self._active_provider_id == provider_id:
            return
        self._active_provider_id = provider_id
        self.save()

    def upsert(self, provider: ModelProviderConfig, api_key: str | None = None) -> None:
        self._providers[provider.id] = provider
        if self._active_provider_id is None:
            self._active_provider_id = provider.id
        if api_key:
            self.secret_store.set(provider.id, api_key)
        self.save()

    def remove(self, provider_id: str) -> None:
        provider = self._providers.pop(provider_id, None)
        if not provider:
            return
        if provider.kind is not ProviderKind.OLLAMA:
            self.secret_store.delete(provider_id)
        if self._active_provider_id == provider_id:
            remaining = self.list_providers()
            self._active_provider_id = remaining[0].id if remaining else None
        self.save()

    def has_credentials(self, provider_id: str) -> bool:
        provider = self.get(provider_id)
        if not provider:
            return False
        if provider.kind is ProviderKind.OLLAMA:
            return True
        return bool(self.secret_store.get(provider_id))

    def get_api_key(self, provider_id: str) -> str | None:
        return self.secret_store.get(provider_id)
