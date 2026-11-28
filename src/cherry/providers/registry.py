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
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            self._providers = {}
            return
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        providers = [
            ModelProviderConfig.model_validate(item) for item in payload.get("providers", [])
        ]
        self._providers = {provider.id: provider for provider in providers}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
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

    def upsert(self, provider: ModelProviderConfig, api_key: str | None = None) -> None:
        self._providers[provider.id] = provider
        if api_key:
            self.secret_store.set(provider.id, api_key)
        self.save()

    def remove(self, provider_id: str) -> None:
        provider = self._providers.pop(provider_id, None)
        if not provider:
            return
        if provider.kind is not ProviderKind.OLLAMA:
            self.secret_store.delete(provider_id)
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
