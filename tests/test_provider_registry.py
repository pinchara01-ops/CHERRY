from pathlib import Path

from cherry.providers.models import ModelProviderConfig, ProviderKind
from cherry.providers.registry import ProviderRegistry


class MemorySecretStore:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def set(self, provider_id: str, secret: str) -> None:
        self.values[provider_id] = secret

    def get(self, provider_id: str) -> str | None:
        return self.values.get(provider_id)

    def delete(self, provider_id: str) -> None:
        self.values.pop(provider_id, None)


def test_cloud_provider_keeps_api_key_out_of_json(tmp_path: Path) -> None:
    secrets = MemorySecretStore()
    path = tmp_path / "providers.json"
    registry = ProviderRegistry(path, secrets)
    registry.upsert(
        ModelProviderConfig(
            id="openai",
            name="OpenAI",
            kind=ProviderKind.OPENAI,
            model="test-model",
            base_url="https://api.openai.com/v1",
        ),
        api_key="super-secret",
    )

    assert registry.has_credentials("openai")
    assert "super-secret" not in path.read_text(encoding="utf-8")


def test_removing_cloud_provider_deletes_secret(tmp_path: Path) -> None:
    secrets = MemorySecretStore()
    registry = ProviderRegistry(tmp_path / "providers.json", secrets)
    provider = ModelProviderConfig(
        id="anthropic",
        name="Anthropic",
        kind=ProviderKind.ANTHROPIC,
        model="test-model",
        base_url="https://api.anthropic.com",
    )
    registry.upsert(provider, api_key="secret")

    registry.remove("anthropic")

    assert secrets.get("anthropic") is None


def test_local_ollama_requires_no_credentials(tmp_path: Path) -> None:
    registry = ProviderRegistry(tmp_path / "providers.json", MemorySecretStore())
    registry.upsert(
        ModelProviderConfig(
            id="ollama",
            name="Local Ollama",
            kind=ProviderKind.OLLAMA,
            model="qwen3:8b",
            base_url="http://127.0.0.1:11434",
        )
    )

    assert registry.has_credentials("ollama")
