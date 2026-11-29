import asyncio

from cherry.integrations.client import discover_server_tools
from cherry.integrations.models import McpServerConfig
from cherry.runtime.pipeline import ToolSet

MAXIMUM_TOOLS = 64


async def build_tool_catalog(
    servers: list[McpServerConfig],
    maximum_tools: int = MAXIMUM_TOOLS,
) -> ToolSet:
    """Discover MCP tools. One unreachable server never takes the others down."""

    tools = []
    warnings: list[str] = []
    discoveries = await asyncio.gather(
        *(discover_server_tools(server) for server in servers),
        return_exceptions=True,
    )
    seen_names: set[str] = set()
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
    return ToolSet(tuple(tools), tuple(warnings))
