from typing import Any

from cherry.core.tools import ToolDefinition
from cherry.integrations.client import call_server_tool
from cherry.integrations.models import McpServerConfig


class McpToolExecutor:
    """Runs MCP tools for the Turn Pipeline."""

    def __init__(self, server_configs: list[McpServerConfig]) -> None:
        self.servers = {server.id: server for server in server_configs}

    async def execute(self, tool: ToolDefinition, arguments: dict[str, Any]) -> str:
        if not tool.source.startswith("mcp:"):
            raise ValueError(f"Unknown tool source: {tool.source}")
        server_id = tool.source.removeprefix("mcp:")
        server = self.servers.get(server_id)
        if not server:
            raise ValueError(f"MCP server is no longer configured: {server_id}")
        return await call_server_tool(server, tool.original_name or tool.name, arguments)
