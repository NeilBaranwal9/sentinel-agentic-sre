from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx

from mcp_servers.otel_mcp.server import create_app as create_otel_app
from mcp_servers.prometheus_mcp.server import create_app as create_prom_app
from mcp_servers.repo_mcp.server import create_app as create_repo_app
from sentinel_agent.config import Settings
from sentinel_agent.main import create_app
from sentinel_agent.mcp_client import MCPClientManager, MCPServerEndpoint


async def test_alertmanager_webhook_incidents_and_sse_stream(
    tmp_path: Path, repo_root: Path
) -> None:
    trace_id = "aaaa2222333344445555666677779999"
    eval_report = tmp_path / "latest_report.json"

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
                                    "alertname": "HighRequestRate",
                                    "service": "api-gateway",
                                    "severity": "warning",
                                },
                                "annotations": {"summary": "Burst traffic"},
                                "state": "firing",
                            }
                        ]
                    },
                },
            )
        if request.url.path == "/api/v1/query":
            q = request.url.params.get("query", "")
            val = "0.0" if ("status=~" in q or "db_pool" in q or "memory" in q) else "12.0"
            return httpx.Response(
                200,
                json={"status": "success", "data": {"result": [{"metric": {}, "value": [1, val]}]}},
            )
        return httpx.Response(404)

    burst_trace = {
        "traceID": trace_id,
        "processes": {"p1": {"serviceName": "api-gateway"}},
        "spans": [
            {
                "spanID": "s1",
                "operationName": "POST /checkout",
                "startTime": 1000,
                "duration": 20000,
                "processID": "p1",
                "tags": [
                    {"key": "http.status_code", "value": 201},
                    {"key": "load_test", "value": True},
                    {"key": "load_test_tag", "value": "ci-synthetic"},
                ],
                "references": [],
                "logs": [],
            }
        ],
    }

    def jaeger_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/traces":
            return httpx.Response(200, json={"data": [burst_trace]})
        if request.url.path == f"/api/traces/{trace_id}":
            return httpx.Response(200, json={"data": [burst_trace]})
        return httpx.Response(200, json={"data": []})

    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(prom_handler)) as prom_client,
        httpx.AsyncClient(transport=httpx.MockTransport(jaeger_handler)) as jaeger_client,
    ):

        def mcp_factory() -> MCPClientManager:
            return MCPClientManager(
                endpoints=[
                    MCPServerEndpoint(
                        name="mcp-prometheus",
                        url="http://testserver/mcp",
                        app=create_prom_app("http://prometheus:9090", client=prom_client),
                    ),
                    MCPServerEndpoint(
                        name="mcp-otel",
                        url="http://testserver/mcp",
                        app=create_otel_app("http://jaeger:16686", client=jaeger_client),
                    ),
                    MCPServerEndpoint(
                        name="mcp-repo",
                        url="http://testserver/mcp",
                        app=create_repo_app(repo_root=repo_root),
                    ),
                ]
            )

        settings = Settings(
            sentinel_db_path=str(tmp_path / "sentinel_api.db"),
            eval_report_path=str(eval_report),
            jaeger_ui_base_url="http://localhost:16686",
        )
        app = create_app(settings=settings, mcp_factory=mcp_factory)

        async with app.router.lifespan_context(app):
            api = httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://testserver",
            )
            async with api:
                health = await api.get("/health")
                assert health.status_code == 200
                assert health.json()["status"] == "ok"

                # Resolved-only webhook ignored cleanly
                resolved_resp = await api.post(
                    "/webhooks/alertmanager",
                    json={
                        "status": "resolved",
                        "alerts": [{"status": "resolved", "labels": {"alertname": "OldAlert"}}],
                    },
                )
                assert resolved_resp.status_code == 200
                assert resolved_resp.json()["status"] == "ignored_resolved"

                # Firing alert accepted -> 202
                fire_resp = await api.post(
                    "/webhooks/alertmanager",
                    json={
                        "status": "firing",
                        "alerts": [
                            {
                                "status": "firing",
                                "fingerprint": "fp-burst-1",
                                "labels": {
                                    "alertname": "HighRequestRate",
                                    "service": "api-gateway",
                                    "severity": "warning",
                                },
                                "annotations": {"summary": "High healthy request rate"},
                            }
                        ],
                    },
                )
                assert fire_resp.status_code == 202
                inc_id = fire_resp.json()["incident_id"]

                # Wait for background investigation task to complete
                for _ in range(50):
                    detail = await api.get(f"/incidents/{inc_id}")
                    if detail.json()["incident"]["status"] in (
                        "no_action_required",
                        "awaiting_approval",
                        "failed",
                    ):
                        break
                    await asyncio.sleep(0.05)

                detail_json = (await api.get(f"/incidents/{inc_id}")).json()
                inc = detail_json["incident"]
                assert inc["status"] == "no_action_required"
                assert inc["report"]["root_cause_category"] == "false_positive_traffic_burst"
                assert inc["report"]["is_false_positive"] is True
                assert detail_json["jaeger_trace_urls"][trace_id] == (
                    f"http://localhost:16686/trace/{trace_id}"
                )

                # Incident list contract
                listed = await api.get("/incidents")
                assert listed.status_code == 200
                assert listed.json()[0]["incident_id"] == inc_id

                # SSE stream replays historical events including report_completed
                async with api.stream("GET", f"/incidents/{inc_id}/stream") as sse_resp:
                    assert sse_resp.status_code == 200
                    body = (await sse_resp.aread()).decode("utf-8")
                    assert "event: investigation_started" in body
                    assert "event: tool_call_completed" in body
                    assert "event: report_completed" in body

                # Eval latest endpoint handles missing + present report cleanly
                missing_eval = await api.get("/evals/latest")
                assert missing_eval.status_code == 200
                assert missing_eval.json()["status"] == "no_eval_run_yet"

                eval_report.write_text(
                    json.dumps({"status": "ok", "summary": {"diagnostic_accuracy": 1.0}}),
                    encoding="utf-8",
                )
                present_eval = await api.get("/evals/latest")
                assert present_eval.json()["summary"]["diagnostic_accuracy"] == 1.0

                # OpenAPI contract alignment with frontend/src/types/api.ts
                schema = (await api.get("/openapi.json")).json()
                expected_paths = {
                    "/health",
                    "/webhooks/alertmanager",
                    "/incidents",
                    "/incidents/{incident_id}",
                    "/incidents/{incident_id}/stream",
                    "/incidents/{incident_id}/approve",
                    "/incidents/{incident_id}/reject",
                    "/incidents/{incident_id}/audit",
                    "/evals/latest",
                }
                assert expected_paths.issubset(set(schema["paths"].keys()))
                report_props = set(
                    schema["components"]["schemas"]["IncidentReport"]["properties"].keys()
                )
                ts_types = "\n".join(
                    path.read_text(encoding="utf-8")
                    for path in sorted((repo_root / "frontend" / "src" / "types").glob("*.ts"))
                )
                for field_name in report_props:
                    assert field_name in ts_types, (
                        f"Missing IncidentReport field '{field_name}' in frontend TS types"
                    )
