import asyncio
from dataclasses import dataclass

import httpx2
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

from cherry.integrations.models import McpServerConfig, McpTransport


@dataclass(frozen=True, slots=True)
class McpToolSummary:
    name: str
    description: str | None


@dataclass(frozen=True, slots=True)
class McpProbeResult:
    server_id: str
    connected: bool
    server_name: str | None = None
    protocol_version: str | None = None
    tools: tuple[McpToolSummary, ...] = ()
    error: str | None = None


async def _inspect_session(
    config: McpServerConfig,
    read_stream,
    write_stream,
    timeout_seconds: float,
) -> McpProbeResult:
    async with ClientSession(
        read_stream,
        write_stream,
        read_timeout_seconds=timeout_seconds,
    ) as session:
        initialized = await session.initialize()
        tools_result = await session.list_tools()
        tools = tuple(
            McpToolSummary(name=tool.name, description=tool.description)
            for tool in tools_result.tools
        )
        return McpProbeResult(
            server_id=config.id,
            connected=True,
            server_name=initialized.server_info.name,
            protocol_version=initialized.protocol_version,
            tools=tools,
        )


async def probe_server(
    config: McpServerConfig,
    timeout_seconds: float = 12.0,
) -> McpProbeResult:
    """Connect, initialize, and list tools without keeping the MCP process alive."""
    async with asyncio.timeout(timeout_seconds):
        if config.transport is McpTransport.STDIO:
            parameters = StdioServerParameters(
                command=config.command or "",
                args=config.args,
                env=config.env or None,
                cwd=config.working_directory,
            )
            async with stdio_client(parameters) as streams:
                return await _inspect_session(config, *streams, timeout_seconds)

        async with httpx2.AsyncClient(headers=config.headers) as http_client:
            async with streamable_http_client(
                config.url or "",
                http_client=http_client,
            ) as streams:
                return await _inspect_session(config, *streams, timeout_seconds)


async def probe_server_safely(
    config: McpServerConfig,
    timeout_seconds: float = 12.0,
) -> McpProbeResult:
    try:
        return await probe_server(config, timeout_seconds)
    except TimeoutError:
        return McpProbeResult(
            server_id=config.id,
            connected=False,
            error=f"Connection timed out after {timeout_seconds:g} seconds",
        )
    except Exception as error:  # The UI should report connector failures, not crash.
        return McpProbeResult(
            server_id=config.id,
            connected=False,
            error=str(error) or type(error).__name__,
        )
