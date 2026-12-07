from __future__ import annotations

import os
from pathlib import Path

import httpx
import pytest

from mcp_servers.otel_mcp.server import create_app as create_otel_app
from mcp_servers.prometheus_mcp.server import create_app as create_prom_app
from mcp_servers.repo_mcp.server import create_app as create_repo_app
from sentinel_agent.agent import SentinelAgent
from sentinel_agent.config import Settings
from sentinel_agent.mcp_client import MCPClientManager, MCPServerEndpoint
from sentinel_agent.schemas import AlertItem, IncidentRecord
from sentinel_agent.store import EventBroker, IncidentStore

pytestmark = pytest.mark.e2e


async def test_live_ollama_qwen25_investigates_incident_via_mcp(
    tmp_path: Path, repo_root: Path
) -> None:
    """Verify real local Ollama qwen2.5:7b executes MCP tools & produces grounded report."""
    ollama_url = os.getenv("E2E_OLLAMA_URL", "http://localhost:11434").rstrip("/")
    model = os.getenv("E2E_OLLAMA_MODEL", "qwen2.5:7b")

    # Fail loudly in E2E run if Ollama is not running
    async with httpx.AsyncClient(timeout=5.0) as ping_client:
        tags = await ping_client.get(f"{ollama_url}/api/tags")
        assert tags.status_code == 200, f"Ollama unreachable at {ollama_url}"
        available_models = [m.get("name", "") for m in tags.json().get("models", [])]
        assert any(model in name for name in available_models), (
            f"Model '{model}' not installed in Ollama: {available_models}"
        )

    trace_id = "cafe1111222233334444555566667777"

    def prom_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/alerts":
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": {
                        "alerts": [
                            {
                                "labels": {
                                    "alertname": "DBPoolExhausted",
                                    "service": "order-service",
                                    "severity": "critical",
                                },
                                "annotations": {
                                    "summary": "PostgreSQL QueuePool exhausted on order-service"
                                },
                                "state": "firing",
                            }
                        ]
                    },
                },
            )
        if request.url.path == "/api/v1/query":
            q = request.url.params.get("query", "")
            val = "5.0" if "db_pool_checked_out" in q else "2.5"
            return httpx.Response(
                200,
                json={"status": "success", "data": {"result": [{"metric": {}, "value": [1, val]}]}},
            )
        return httpx.Response(200, json={"status": "success", "data": {"result": []}})

    db_trace = {
        "traceID": trace_id,
        "processes": {"p1": {"serviceName": "order-service"}},
        "spans": [
            {
                "spanID": "sp1",
                "operationName": "POST /orders",
                "startTime": 1000000,
                "duration": 900000,
                "processID": "p1",
                "tags": [
                    {"key": "error", "value": True},
                    {"key": "code.filepath", "value": "services/order_service/db.py"},
                ],
                "references": [],
                "logs": [
                    {
                        "fields": [
                            {"key": "event", "value": "exception"},
                            {"key": "exception.type", "value": "TimeoutError"},
                            {
                                "key": "exception.message",
                                "value": "QueuePool limit of size 3 overflow 2 reached",
                            },
                        ]
                    }
                ],
            }
        ],
    }

    def jaeger_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/traces":
            return httpx.Response(200, json={"data": [db_trace]})
        if request.url.path == f"/api/traces/{trace_id}":
            return httpx.Response(200, json={"data": [db_trace]})
        return httpx.Response(200, json={"data": []})

    settings = Settings(
        llm_provider="ollama",
        llm_model=model,
        ollama_base_url=ollama_url,
        ollama_timeout_seconds=240.0,
        ollama_num_ctx=8192,
        agent_timeout_seconds=420.0,
        agent_max_tool_calls=8,
        sentinel_db_path=str(tmp_path / "live_ollama.db"),
    )
    store = IncidentStore(settings.effective_database_url)
    broker = EventBroker()

    try:
        async with (
            httpx.AsyncClient(transport=httpx.MockTransport(prom_handler)) as prom_http,
            httpx.AsyncClient(transport=httpx.MockTransport(jaeger_handler)) as jaeger_http,
        ):

            def factory() -> MCPClientManager:
                return MCPClientManager(
                    endpoints=[
                        MCPServerEndpoint(
                            name="mcp-prometheus",
                            url="http://testserver/mcp",
                            app=create_prom_app("http://prometheus:9090", client=prom_http),
                        ),
                        MCPServerEndpoint(
                            name="mcp-otel",
                            url="http://testserver/mcp",
                            app=create_otel_app("http://jaeger:16686", client=jaeger_http),
                        ),
                        MCPServerEndpoint(
                            name="mcp-repo",
                            url="http://testserver/mcp",
                            app=create_repo_app(repo_root=repo_root),
                        ),
                    ]
                )

            agent = SentinelAgent(
                settings=settings, store=store, broker=broker, mcp_factory=factory
            )
            store.create_incident(
                IncidentRecord(
                    incident_id="inc-live-ollama",
                    fingerprint="fp-live-ollama",
                    alert_name="DBPoolExhausted",
                    service="order-service",
                    alerts=[
                        AlertItem(
                            labels={"alertname": "DBPoolExhausted", "service": "order-service"}
                        )
                    ],
                )
            )
            record = await agent.investigate("inc-live-ollama")

            assert record.status == "awaiting_approval"
            assert record.report is not None
            assert record.report.root_cause_category == "db_pool_exhaustion"
            assert len(record.tool_traces) >= 1
            assert record.total_cost_usd == 0.0
            assert record.prompt_tokens > 0
    finally:
        store.dispose()
