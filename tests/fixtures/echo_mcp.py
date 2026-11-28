from mcp.server.mcpserver import MCPServer

server = MCPServer("CHERRY test server")


@server.tool(description="Echo text back to CHERRY")
def echo(text: str) -> str:
    return text


if __name__ == "__main__":
    server.run(transport="stdio")
