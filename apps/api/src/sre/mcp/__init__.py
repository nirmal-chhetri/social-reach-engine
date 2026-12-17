"""Model Context Protocol (MCP) server package for Social Reach Engine."""

from sre.mcp.security import (
    McpAuthContext,
    McpAuthorizationError,
    McpSecurityMiddleware,
    build_api_key_service,
    build_transport_security_settings,
    mcp_auth_ctx,
    require_mcp_auth,
)
from sre.mcp.server import McpRuntime, build_mcp_server

__all__ = [
    "McpAuthContext",
    "McpAuthorizationError",
    "McpRuntime",
    "McpSecurityMiddleware",
    "build_api_key_service",
    "build_mcp_server",
    "build_transport_security_settings",
    "mcp_auth_ctx",
    "require_mcp_auth",
]
