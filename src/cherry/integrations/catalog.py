import asyncio
from dataclasses import dataclass

from cherry.core.tools import ToolDefinition
from cherry.desktop.automation import desktop_tool_definitions
from cherry.integrations.client import discover_server_tools
from cherry.integrations.models import McpServerConfig


@dataclass(frozen=True, slots=True)
class ToolCatalog:
    tools: tuple[ToolDefinition, ...]
    warnings: tuple[str, ...] = ()


async def build_tool_catalog(
    servers: list[McpServerConfig],
    maximum_tools: int = 20,
) -> ToolCatalog:
    tools = desktop_tool_definitions()
    warnings: list[str] = []
    discoveries = await asyncio.gather(
        *(discover_server_tools(server) for server in servers),
        return_exceptions=True,
    )
    seen_names = {tool.name for tool in tools}
    for server, result in zip(servers, discoveries, strict=True):
        if isinstance(result, BaseException):
            warnings.append(
                f"{server.name} was unavailable: {str(result) or type(result).__name__}"
            )
            continue
        for tool in result:
            if tool.name in seen_names:
                warnings.append(f"Skipped duplicate tool name {tool.name} from {server.name}.")
                continue
            if len(tools) >= maximum_tools:
                warnings.append(
                    f"Tool limit reached; some tools from {server.name} were not loaded."
                )
                break
            tools.append(tool)
            seen_names.add(tool.name)
    return ToolCatalog(tuple(tools), tuple(warnings))
