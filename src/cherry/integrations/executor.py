from typing import Any

from cherry.core.tools import ToolDefinition
from cherry.desktop.automation import DesktopToolExecutor
from cherry.integrations.client import call_server_tool
from cherry.integrations.models import McpServerConfig


class CompositeToolExecutor:
    def __init__(
        self,
        desktop_executor: DesktopToolExecutor,
        server_configs: list[McpServerConfig],
    ) -> None:
        self.desktop_executor = desktop_executor
        self.servers = {server.id: server for server in server_configs}

    async def execute(self, tool: ToolDefinition, arguments: dict[str, Any]) -> str:
        if tool.source == "desktop":
            return await self.desktop_executor.execute(tool, arguments)
        if tool.source.startswith("mcp:"):
            server_id = tool.source.removeprefix("mcp:")
            server = self.servers.get(server_id)
            if not server:
                raise ValueError(f"MCP server is no longer configured: {server_id}")
            return await call_server_tool(
                server,
                tool.original_name or tool.name,
                arguments,
            )
        raise ValueError(f"Unknown tool source: {tool.source}")
