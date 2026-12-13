"""MCP JSON-RPC protocol and stdio server for Tide operations."""

from tide.mcp.protocol import handle_message
from tide.mcp.server import serve

__all__ = ["handle_message", "serve"]
