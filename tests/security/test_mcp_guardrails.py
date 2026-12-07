from __future__ import annotations

from pathlib import Path

import httpx
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

from mcp_servers.prometheus_mcp.server import create_app as create_prom_app
from mcp_servers.repo_mcp.server import create_app as create_repo_app


async def test_repo_mcp_blocks_path_traversal_secrets_and_symlinks(
    tmp_path: Path, repo_root: Path
) -> None:
    app = create_repo_app(repo_root=repo_root)
    forbidden_paths = [
        "../../etc/passwd",
        "services/../../.env",
        "/etc/hosts",
        r"C:\Windows\System32\drivers\etc\hosts",
        ".env",
        ".env.production",
        ".git/config",
        "secrets/api.key",
        "certs/server.pem",
        "infra/terraform.tfstate",
    ]
    async with app.router.lifespan_context(app):
        http_client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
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
            for rel_path in forbidden_paths:
                res = await session.call_tool(
                    "read_source_file", {"relative_path": rel_path, "start_line": 1, "end_line": 10}
                )
                assert res.isError is True, f"Forbidden path succeeded unexpectedly: {rel_path}"

            bad_search = await session.call_tool(
                "search_code", {"pattern": "SECRET", "directory": "../outside"}
            )
            assert bad_search.isError is True

    # Symlink escape check in isolated sandbox repo
    sandbox_root = tmp_path / "sandbox_repo"
    sandbox_root.mkdir()
    outside_secret = tmp_path / "outside_secret.txt"
    outside_secret.write_text("TOP_SECRET_API_KEY=12345\n", encoding="utf-8")
    escaped_link = sandbox_root / "escape.py"
    escaped_link.symlink_to(outside_secret)

    sandbox_app = create_repo_app(repo_root=sandbox_root)
    async with sandbox_app.router.lifespan_context(sandbox_app):
        http_client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=sandbox_app),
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
            sym_res = await session.call_tool(
                "read_source_file", {"relative_path": "escape.py", "start_line": 1, "end_line": 10}
            )
            assert sym_res.isError is True


async def test_prometheus_mcp_rejects_unbounded_and_malformed_queries() -> None:
    app = create_prom_app(prometheus_url="http://prometheus:9090")
    rejected_queries = [
        "",
        "   ",
        "{}",
        '{__name__=~".+"}',
        '{__name__=~".*"}',
        'http_requests_total{service=~".*"}',
        '{service=~".*"}',
        "a" * 1001,
    ]
    async with app.router.lifespan_context(app):
        http_client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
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
            for promql in rejected_queries:
                res_inst = await session.call_tool("query_instant", {"promql": promql})
                assert res_inst.isError is True, f"Unbounded query succeeded: {promql}"

                res_rng = await session.call_tool("query_range", {"promql": promql})
                assert res_rng.isError is True, f"Unbounded range query succeeded: {promql}"
