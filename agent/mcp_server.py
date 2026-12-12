"""
MCP server exposing the read-only analytics tools, so any MCP client (Claude Desktop, Claude Code, ...)
can answer questions from the governed metric layer.

    python agent/mcp_server.py          # stdio transport

Claude Code:  claude mcp add payments-ops -- python /path/to/agent/mcp_server.py
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent.tools import TOOLS

try:                                   # mcp >= 2
    from mcp.server.mcpserver import MCPServer as Server
except ImportError:                    # mcp 1.x
    from mcp.server.fastmcp import FastMCP as Server

server = Server(
    "payments-ops-analytics",
    instructions=("Answer questions about payments and operations using these tools only. "
                  "Always call list_metrics or explain_metric first if unsure which metric fits, "
                  "and state the metric definition you used. Data is synthetic."),
)
for fn in TOOLS:
    server.tool()(fn)

if __name__ == "__main__":
    server.run()
