from __future__ import annotations

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse


def create_stateless_mcp(name: str, host: str = "0.0.0.0", port: int = 8100) -> FastMCP:
    """Create a FastMCP instance configured for container-safe Streamable HTTP."""
    return FastMCP(
        name=name,
        host=host,
        port=port,
        streamable_http_path="/mcp",
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )


def build_mcp_asgi_app(mcp: FastMCP, service_name: str) -> Starlette:
    """Build the Starlette ASGI app from FastMCP and expose GET /health."""
    app = mcp.streamable_http_app()

    async def health(_request: Request) -> JSONResponse:
        return JSONResponse({"status": "ok", "service": service_name})

    app.add_route("/health", health, methods=["GET"])
    return app
