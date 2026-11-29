import asyncio
import json
import re
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import httpx2
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

from cherry.core.models import ToolRisk
from cherry.core.tools import ToolDefinition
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


@asynccontextmanager
async def open_mcp_session(config: McpServerConfig, timeout_seconds: float = 12.0):
    if config.transport is McpTransport.STDIO:
        parameters = StdioServerParameters(
            command=config.command or "",
            args=config.args,
            env=config.env or None,
            cwd=config.working_directory,
        )
        async with stdio_client(parameters) as streams:
            async with ClientSession(
                *streams,
                read_timeout_seconds=timeout_seconds,
            ) as session:
                await session.initialize()
                yield session
        return

    async with httpx2.AsyncClient(headers=config.headers) as http_client:
        async with streamable_http_client(
            config.url or "",
            http_client=http_client,
        ) as streams:
            async with ClientSession(
                *streams,
                read_timeout_seconds=timeout_seconds,
            ) as session:
                await session.initialize()
                yield session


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
        async with open_mcp_session(config, timeout_seconds) as session:
            tools_result = await session.list_tools()
            tools = tuple(
                McpToolSummary(name=tool.name, description=tool.description)
                for tool in tools_result.tools
            )
            initialized = session._initialize_result  # SDK exposes no public accessor.
            return McpProbeResult(
                server_id=config.id,
                connected=True,
                server_name=initialized.server_info.name if initialized else config.name,
                protocol_version=initialized.protocol_version if initialized else None,
                tools=tools,
            )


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


def _namespaced_tool_name(server_id: str, tool_name: str) -> str:
    normalized = re.sub(r"[^a-zA-Z0-9_-]", "_", f"mcp_{server_id}_{tool_name}")
    return normalized[:64]


def _tool_risk(tool) -> ToolRisk:
    annotations = tool.annotations
    if annotations and annotations.destructive_hint:
        return ToolRisk.DESTRUCTIVE
    if annotations and annotations.read_only_hint:
        return ToolRisk.READ
    if annotations and annotations.open_world_hint:
        return ToolRisk.EXTERNAL
    return ToolRisk.WRITE


async def discover_server_tools(
    config: McpServerConfig,
    timeout_seconds: float = 12.0,
) -> list[ToolDefinition]:
    async with asyncio.timeout(timeout_seconds):
        async with open_mcp_session(config, timeout_seconds) as session:
            result = await session.list_tools()
            definitions = []
            for tool in result.tools:
                if config.enabled_tools is not None and tool.name not in config.enabled_tools:
                    continue
                definitions.append(
                    ToolDefinition(
                        name=_namespaced_tool_name(config.id, tool.name),
                        description=(
                            f"MCP server {config.name}: "
                            f"{tool.description or f'Run {tool.name}.'}"
                        ),
                        input_schema=tool.input_schema,
                        risk=_tool_risk(tool),
                        source=f"mcp:{config.id}",
                        original_name=tool.name,
                        trusted=config.trusted,
                    )
                )
            return definitions


async def call_server_tool(
    config: McpServerConfig,
    tool_name: str,
    arguments: dict[str, Any],
    timeout_seconds: float = 30.0,
) -> str:
    async with asyncio.timeout(timeout_seconds):
        async with open_mcp_session(config, timeout_seconds) as session:
            result = await session.call_tool(tool_name, arguments)
            payload = result.model_dump(mode="json", by_alias=True, exclude_none=True)
            serialized = json.dumps(payload, ensure_ascii=False)
            if len(serialized) > 12_000:
                serialized = serialized[:12_000] + "... [truncated by CHERRY]"
            if result.is_error:
                raise RuntimeError(f"The MCP server reported an error: {serialized}")
            return serialized
