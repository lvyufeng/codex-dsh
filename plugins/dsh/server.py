"""Expose only the compact DSH job interface to Codex."""

import os
import pool_bridge
from mcp.server.mcpserver import MCPServer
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

if __name__ == "__main__":
    os.umask(0o077)
    server = MCPServer("dsh", lifespan=pool_bridge.lifespan)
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
