from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from contextlib import AsyncExitStack, suppress
from dataclasses import dataclass, field
from types import TracebackType
from typing import Any

import anyio
import httpx
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from starlette.applications import Starlette

logger = logging.getLogger("sentinel.mcp_client")


@dataclass
class MCPServerEndpoint:
    """Configuration for a single MCP server connection (HTTP URL or ASGI test app)."""

    name: str
    url: str
    app: Starlette | None = None


@dataclass
class MCPToolSpec:
    """Discovered MCP tool definition exposed to the reasoning LLM."""

    server: str
    name: str
    description: str
    input_schema: dict[str, Any] = field(default_factory=dict)


@dataclass
class MCPToolExecutionResult:
    """Result and timing metadata of a single MCP tool execution."""

    server: str
    tool_name: str
    arguments: dict[str, Any]
    content: str
    is_error: bool
    duration_ms: float


class MCPClientManager:
    """Resilient async multi-server MCP client manager with graceful outage degradation."""

    def __init__(
        self,
        endpoints: list[MCPServerEndpoint],
        timeout_seconds: float = 10.0,
    ) -> None:
        self._endpoints = endpoints
        self._timeout = timeout_seconds
        self._stacks: list[AsyncExitStack] = []
        self._sessions: dict[str, ClientSession] = {}
        self._tools: dict[str, MCPToolSpec] = {}
        self.warnings: list[str] = []
        self.partial_observability: bool = False

    async def __aenter__(self) -> MCPClientManager:
        for endpoint in self._endpoints:
            ep_stack = AsyncExitStack()
            await ep_stack.__aenter__()
            try:
                await self._connect_one(endpoint, ep_stack)
                self._stacks.append(ep_stack)
            except BaseException as exc:
                with suppress(BaseException):
                    await ep_stack.aclose()
                if isinstance(exc, KeyboardInterrupt):
                    raise
                self.partial_observability = True
                msg = f"MCP server '{endpoint.name}' unreachable: {type(exc).__name__}: {exc}"
                self.warnings.append(msg)
                logger.warning(msg)
        return self

    async def _connect_one(self, endpoint: MCPServerEndpoint, ep_stack: AsyncExitStack) -> None:
        if endpoint.app is not None:
            await ep_stack.enter_async_context(endpoint.app.router.lifespan_context(endpoint.app))
            http_client = httpx.AsyncClient(
                transport=httpx.ASGITransport(app=endpoint.app),
                base_url="http://testserver",
                timeout=self._timeout,
            )
            await ep_stack.enter_async_context(http_client)
            target_url = "http://testserver/mcp"
        else:
            http_timeout = httpx.Timeout(self._timeout, connect=min(self._timeout, 0.5))
            http_client = httpx.AsyncClient(timeout=http_timeout)
            await ep_stack.enter_async_context(http_client)
            target_url = endpoint.url

        read_stream, write_stream, _ = await ep_stack.enter_async_context(
            streamable_http_client(target_url, http_client=http_client)
        )
        session = await ep_stack.enter_async_context(ClientSession(read_stream, write_stream))
        await session.initialize()
        listed = await session.list_tools()

        self._sessions[endpoint.name] = session
        for tool in listed.tools:
            self._tools[tool.name] = MCPToolSpec(
                server=endpoint.name,
                name=tool.name,
                description=tool.description or "",
                input_schema=dict(tool.inputSchema or {}),
            )

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        for stack in reversed(self._stacks):
            with suppress(BaseException):
                await stack.__aexit__(exc_type, exc_val, exc_tb)
        self._stacks.clear()
        self._sessions.clear()
        self._tools.clear()

    def available_tools(self) -> list[MCPToolSpec]:
        """Return list of discovered tools across reachable MCP servers."""
        return list(self._tools.values())

    def available_tool_names(self) -> set[str]:
        """Return set of reachable tool names."""
        return set(self._tools.keys())

    async def call_tool(
        self,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
    ) -> MCPToolExecutionResult:
        """Execute an MCP tool with strict timeout and structured outage fallback."""
        args = arguments or {}
        started = time.perf_counter()
        spec = self._tools.get(tool_name)
        if spec is None:
            elapsed = (time.perf_counter() - started) * 1000.0
            self.partial_observability = True
            err_payload = json.dumps(
                {
                    "status": "error",
                    "error": "tool_unavailable",
                    "tool_name": tool_name,
                    "detail": "Requested tool is not available from any healthy MCP server.",
                }
            )
            return MCPToolExecutionResult(
                server="unknown",
                tool_name=tool_name,
                arguments=args,
                content=err_payload,
                is_error=True,
                duration_ms=round(elapsed, 2),
            )

        session = self._sessions.get(spec.server)
        if session is None:
            elapsed = (time.perf_counter() - started) * 1000.0
            self.partial_observability = True
            err_payload = json.dumps(
                {
                    "status": "error",
                    "error": "server_disconnected",
                    "server": spec.server,
                    "tool_name": tool_name,
                }
            )
            return MCPToolExecutionResult(
                server=spec.server,
                tool_name=tool_name,
                arguments=args,
                content=err_payload,
                is_error=True,
                duration_ms=round(elapsed, 2),
            )

        try:
            with anyio.fail_after(self._timeout):
                res = await session.call_tool(tool_name, args)
            elapsed = (time.perf_counter() - started) * 1000.0
            text_chunks: list[str] = []
            for block in res.content:
                text = getattr(block, "text", None)
                if text is not None:
                    text_chunks.append(str(text))
                else:
                    text_chunks.append(str(block))
            combined = "\n".join(text_chunks)
            return MCPToolExecutionResult(
                server=spec.server,
                tool_name=tool_name,
                arguments=args,
                content=combined,
                is_error=bool(res.isError),
                duration_ms=round(elapsed, 2),
            )
        except Exception as exc:
            elapsed = (time.perf_counter() - started) * 1000.0
            self.partial_observability = True
            msg = f"MCP call '{spec.server}.{tool_name}' failed: {type(exc).__name__}: {exc}"
            self.warnings.append(msg)
            logger.warning(msg)
            err_payload = json.dumps(
                {
                    "status": "error",
                    "error": "mcp_call_failed",
                    "server": spec.server,
                    "tool_name": tool_name,
                    "detail": str(exc),
                }
            )
            return MCPToolExecutionResult(
                server=spec.server,
                tool_name=tool_name,
                arguments=args,
                content=err_payload,
                is_error=True,
                duration_ms=round(elapsed, 2),
            )


MCPManagerFactory = Callable[[], MCPClientManager]
