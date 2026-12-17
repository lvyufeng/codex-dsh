"""Expose only the compact DSH job interface to Codex."""

import os
import asyncio
from contextlib import asynccontextmanager
import dashboard
import pool_bridge
from tool_schema import compact
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from mcp import types
from dispatch_errors import failure_packet
from controller import (
    dsh_dashboard,
    dsh_swarm,
    dsh_batch,
    dsh_submit,
    dsh_result,
    dsh_evidence,
    dsh_cancel,
    dsh_followup,
)


@asynccontextmanager
async def lifespan(server):
    async with pool_bridge.lifespan(server) as state:
        timer = asyncio.create_task(dashboard.maintain())
        try:
            yield state
        finally:
            timer.cancel()
            await asyncio.gather(timer, return_exceptions=True)


class CompactServer(MCPServer):
    _catalog = None

    async def call_tool(self, name, arguments, context=None):
        try:
            return await super().call_tool(name, arguments, context)
        except (ToolError, UnexpectedToolError) as error:
            if name not in {"dsh_submit", "dsh_batch", "dsh_swarm"}:
                raise
            packet = failure_packet(arguments, error.__cause__)
            return types.CallToolResult(
                content=[types.TextContent(type="text", text=packet)],
                structured_content={"result": packet},
            )

    async def list_tools(self):
        # The eight tools are registered once before this server starts.
        if self._catalog is not None:
            return self._catalog
        tools = await super().list_tools()
        self._catalog = [
            tool.model_copy(
                update=dict(
                    input_schema=compact(tool.input_schema),
                    output_schema=compact(tool.output_schema),
                )
            )
            for tool in tools
        ]
        return self._catalog


if __name__ == "__main__":
    os.umask(0o077)
    server = CompactServer("dsh", lifespan=lifespan)
    for fn in (
        dsh_dashboard,
        dsh_swarm,
        dsh_batch,
        dsh_submit,
        dsh_result,
        dsh_evidence,
        dsh_followup,
        dsh_cancel,
    ):
        server.tool()(fn)
    server.run()
