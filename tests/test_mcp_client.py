import asyncio
import sys
from pathlib import Path

from cherry.integrations.client import (
    call_server_tool,
    discover_server_tools,
    probe_server,
    probe_server_safely,
)
from cherry.integrations.models import McpServerConfig, McpTransport


def test_probe_local_stdio_server() -> None:
    fixture = Path(__file__).parent / "fixtures" / "echo_mcp.py"
    config = McpServerConfig(
        id="test-echo",
        name="Test echo",
        transport=McpTransport.STDIO,
        command=sys.executable,
        args=[str(fixture)],
    )

    result = asyncio.run(probe_server(config, timeout_seconds=60))

    assert result.connected
    assert result.server_name == "CHERRY test server"
    assert [tool.name for tool in result.tools] == ["echo"]


def test_safe_probe_reports_spawn_failure() -> None:
    config = McpServerConfig(
        id="missing",
        name="Missing server",
        transport=McpTransport.STDIO,
        command="this-command-does-not-exist-cherry",
    )

    result = asyncio.run(probe_server_safely(config, timeout_seconds=1))

    assert not result.connected
    assert result.error


def test_discover_and_call_local_stdio_tool() -> None:
    fixture = Path(__file__).parent / "fixtures" / "echo_mcp.py"
    config = McpServerConfig(
        id="test-echo",
        name="Test echo",
        transport=McpTransport.STDIO,
        command=sys.executable,
        args=[str(fixture)],
        trusted=True,
    )

    tools = asyncio.run(discover_server_tools(config, timeout_seconds=60))
    output = asyncio.run(call_server_tool(config, "echo", {"text": "hello"}))

    assert tools[0].name == "mcp_test-echo_echo"
    assert tools[0].original_name == "echo"
    assert "hello" in output
