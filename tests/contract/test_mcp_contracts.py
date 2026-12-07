from __future__ import annotations

from pathlib import Path

import httpx
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

from mcp_servers.otel_mcp.server import create_app as create_otel_app
from mcp_servers.prometheus_mcp.server import create_app as create_prom_app
from mcp_servers.repo_mcp.server import create_app as create_repo_app

_MUTATING_WORDS = ("write", "edit", "apply", "exec", "restart", "delete", "mutate", "patch")


async def test_mcp_server_health_and_tool_contracts(repo_root: Path) -> None:
    expected_contracts = {
        "mcp-prometheus": (
            create_prom_app(prometheus_url="http://prometheus:9090"),
            {
                "query_instant": {"promql"},
                "query_range": {"promql"},
                "get_firing_alerts": set(),
                "get_service_health_summary": {"service"},
            },
        ),
        "mcp-otel": (
            create_otel_app(jaeger_url="http://jaeger:16686"),
            {
                "search_traces": {"service"},
                "get_trace_details": {"trace_id"},
                "count_db_spans": {"trace_id"},
            },
        ),
        "mcp-repo": (
            create_repo_app(repo_root=repo_root),
            {
                "get_recent_commits": set(),
                "read_source_file": {"relative_path"},
                "search_runbooks": {"query"},
                "search_code": {"pattern"},
            },
        ),
    }

    for svc_name, (app, tool_spec) in expected_contracts.items():
        async with app.router.lifespan_context(app):
            http_client = httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://testserver",
            )
            async with http_client:
                health = await http_client.get("/health")
                assert health.status_code == 200
                assert health.json() == {"status": "ok", "service": svc_name}

                async with (
                    streamable_http_client("http://testserver/mcp", http_client=http_client) as (
                        read_stream,
                        write_stream,
                        _,
                    ),
                    ClientSession(read_stream, write_stream) as session,
                ):
                    await session.initialize()
                    listed = await session.list_tools()
                    discovered = {tool.name: tool for tool in listed.tools}
                    assert set(discovered.keys()) == set(tool_spec.keys())

                    for tool_name, required_params in tool_spec.items():
                        assert not any(bad in tool_name.lower() for bad in _MUTATING_WORDS)
                        schema = discovered[tool_name].inputSchema
                        assert set(schema.get("required", [])) == required_params


async def test_mcp_invalid_arguments_return_mcp_tool_errors(repo_root: Path) -> None:
    otel_app = create_otel_app(jaeger_url="http://jaeger:16686")
    async with otel_app.router.lifespan_context(otel_app):
        http_client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=otel_app),
            base_url="http://testserver",
        )
        async with (
            http_client,
            streamable_http_client("http://testserver/mcp", http_client=http_client) as (
                read_stream,
                write_stream,
                _,
            ),
            ClientSession(read_stream, write_stream) as session,
        ):
            await session.initialize()
            bad_trace = await session.call_tool("get_trace_details", {"trace_id": "not-hex!"})
            assert bad_trace.isError is True

            bad_svc = await session.call_tool("search_traces", {"service": "bad service!"})
            assert bad_svc.isError is True
