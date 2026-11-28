from pathlib import Path

import pytest
from pydantic import ValidationError

from cherry.integrations.models import McpServerConfig, McpTransport
from cherry.integrations.registry import McpRegistry


class MemoryMcpSecrets:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def set(self, server_id: str, secret: str) -> None:
        self.values[server_id] = secret

    def get(self, server_id: str) -> str | None:
        return self.values.get(server_id)

    def delete(self, server_id: str) -> None:
        self.values.pop(server_id, None)


def test_registry_round_trip(tmp_path: Path) -> None:
    registry_path = tmp_path / "mcp_servers.json"
    registry = McpRegistry(registry_path)
    registry.upsert(
        McpServerConfig(
            id="resolve",
            name="DaVinci Resolve",
            transport=McpTransport.STDIO,
            command="python",
            args=["server.py"],
            app_matchers=["Resolve.exe"],
        )
    )

    reloaded = McpRegistry(registry_path)

    assert reloaded.get("resolve") is not None
    assert [server.id for server in reloaded.matching_servers("resolve.EXE")] == ["resolve"]


def test_registry_can_disable_server(tmp_path: Path) -> None:
    registry = McpRegistry(tmp_path / "mcp_servers.json")
    registry.upsert(
        McpServerConfig(
            id="browser",
            name="Browser",
            transport=McpTransport.STREAMABLE_HTTP,
            url="http://127.0.0.1:9000/mcp",
            app_matchers=["chrome.exe"],
        )
    )

    registry.set_enabled("browser", False)

    assert registry.matching_servers("chrome.exe") == []


def test_server_without_app_matchers_is_available_for_every_app(tmp_path: Path) -> None:
    registry = McpRegistry(tmp_path / "mcp_servers.json")
    registry.upsert(
        McpServerConfig(
            id="global-server",
            name="Global server",
            transport=McpTransport.STDIO,
            command="python",
        )
    )

    assert [server.id for server in registry.matching_servers("Resolve.exe")] == [
        "global-server"
    ]


def test_remote_server_rejects_non_http_url() -> None:
    with pytest.raises(ValidationError):
        McpServerConfig(
            id="bad",
            name="Bad server",
            transport=McpTransport.STREAMABLE_HTTP,
            url="file:///tmp/server",
        )


def test_remote_bearer_token_is_resolved_without_entering_json(tmp_path: Path) -> None:
    secrets = MemoryMcpSecrets()
    path = tmp_path / "servers.json"
    registry = McpRegistry(path, secrets)
    registry.upsert(
        McpServerConfig(
            id="remote",
            name="Remote",
            transport=McpTransport.STREAMABLE_HTTP,
            url="https://example.test/mcp",
        ),
        bearer_token="secret-token",
    )

    resolved = registry.get_resolved("remote")

    assert resolved is not None
    assert resolved.headers["Authorization"] == "Bearer secret-token"
    assert "secret-token" not in path.read_text(encoding="utf-8")

