from pathlib import Path

import pytest
from pydantic import ValidationError

from cherry.integrations.models import McpServerConfig, McpTransport
from cherry.integrations.registry import McpRegistry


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

