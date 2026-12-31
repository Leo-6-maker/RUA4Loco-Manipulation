"""Optional MCP stdio transport for one host-bound mobile tool session."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from rua.agents.mobile_tools import MobileTools


def make_server(tools: MobileTools):
    from mcp import types
    from mcp.server.lowlevel import Server

    server = Server("rua-mobile")

    @server.list_tools()
    async def list_tools():
        return [types.Tool(**spec) for spec in tools.mcp_tools()]

    # Use the same strict validator and error projections as direct tool calls.
    @server.call_tool(validate_input=False)
    async def call_tool(name, arguments):
        result = tools.call(name, arguments)
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=json.dumps(result, allow_nan=False))],
            structuredContent=result,
            isError=result.get("status") == "error",
        )

    return server


async def serve(tools: MobileTools) -> None:
    """Serve the injected session until stdin closes. Keep stdout for MCP only."""
    from mcp.server.stdio import stdio_server

    server = make_server(tools)
    try:
        async with stdio_server() as (reader, writer):
            await server.run(reader, writer, server.create_initialization_options())
    finally:
        tools.close()
