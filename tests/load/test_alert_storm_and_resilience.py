from __future__ import annotations

import asyncio
from pathlib import Path

import httpx

from mcp_servers.prometheus_mcp.server import create_app as create_prom_app
from mcp_servers.repo_mcp.server import create_app as create_repo_app
from sentinel_agent.config import Settings
from sentinel_agent.main import create_app
from sentinel_agent.mcp_client import MCPClientManager, MCPServerEndpoint


async def test_alert_storm_deduplicates_20_concurrent_webhooks(
    tmp_path: Path, repo_root: Path
) -> None:
    def prom_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/alerts":
            return httpx.Response(200, json={"status": "success", "data": {"alerts": []}})
        if request.url.path == "/api/v1/query":
            val = "5.0" if "db_pool_checked_out" in request.url.params.get("query", "") else "0.0"
            return httpx.Response(
                200,
                json={"status": "success", "data": {"result": [{"metric": {}, "value": [1, val]}]}},
            )
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(prom_handler)) as prom_client:

        def mcp_factory() -> MCPClientManager:
            return MCPClientManager(
                endpoints=[
                    MCPServerEndpoint(
                        name="mcp-prometheus",
                        url="http://testserver/mcp",
                        app=create_prom_app("http://prometheus:9090", client=prom_client),
                    ),
                    # Simulate mcp-otel completely unreachable during storm
                    MCPServerEndpoint(
                        name="mcp-otel",
                        url="http://127.0.0.1:59999/mcp",
                        app=None,
                    ),
                    MCPServerEndpoint(
                        name="mcp-repo",
                        url="http://testserver/mcp",
                        app=create_repo_app(repo_root=repo_root),
                    ),
                ],
                timeout_seconds=1.0,
            )

        settings = Settings(
            sentinel_db_path=str(tmp_path / "storm.db"),
            dedup_cooldown_seconds=60,
            mcp_tool_timeout_seconds=1.0,
        )
        app = create_app(settings=settings, mcp_factory=mcp_factory)

        async with app.router.lifespan_context(app):
            api = httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://testserver",
            )
            async with api:
                payload = {
                    "status": "firing",
                    "alerts": [
                        {
                            "status": "firing",
                            "fingerprint": "storm-fp-1",
                            "labels": {
                                "alertname": "DBPoolExhausted",
                                "service": "order-service",
                                "severity": "critical",
                            },
                        }
                    ],
                }
                responses = await asyncio.gather(
                    *[api.post("/webhooks/alertmanager", json=payload) for _ in range(20)]
                )
                codes = [r.status_code for r in responses]
                assert codes.count(202) == 1
                assert codes.count(200) == 19

                accepted_body = next(r.json() for r in responses if r.status_code == 202)
                inc_id = accepted_body["incident_id"]

                for _ in range(60):
                    rec = (await api.get(f"/incidents/{inc_id}")).json()["incident"]
                    if rec["status"] in ("awaiting_approval", "failed"):
                        break
                    await asyncio.sleep(0.05)

                listed = (await api.get("/incidents")).json()
                assert len(listed) == 1
                assert listed[0]["occurrence_count"] == 20

                # Partial observability: mcp-otel down, still diagnosed via Prom + Repo
                rec = (await api.get(f"/incidents/{inc_id}")).json()["incident"]
                assert rec["status"] == "awaiting_approval"
                assert rec["partial_observability"] is True
                assert any("mcp-otel" in w for w in rec["warnings"])
                assert rec["report"]["root_cause_category"] == "db_pool_exhaustion"
                assert rec["report"]["grounding_score"] == 1.0


async def test_all_mcp_servers_unreachable_falls_back_gracefully(tmp_path: Path) -> None:
    def broken_factory() -> MCPClientManager:
        return MCPClientManager(
            endpoints=[
                MCPServerEndpoint(name="mcp-prometheus", url="http://127.0.0.1:59997/mcp"),
                MCPServerEndpoint(name="mcp-otel", url="http://127.0.0.1:59998/mcp"),
                MCPServerEndpoint(name="mcp-repo", url="http://127.0.0.1:59999/mcp"),
            ],
            timeout_seconds=1.0,
        )

    settings = Settings(
        sentinel_db_path=str(tmp_path / "all_down.db"),
        mcp_tool_timeout_seconds=1.0,
    )
    app = create_app(settings=settings, mcp_factory=broken_factory)

    async with app.router.lifespan_context(app):
        api = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        )
        async with api:
            resp = await api.post(
                "/webhooks/alertmanager",
                json={
                    "status": "firing",
                    "alerts": [
                        {
                            "status": "firing",
                            "labels": {"alertname": "HighErrorRate", "service": "order-service"},
                        }
                    ],
                },
            )
            assert resp.status_code == 202
            inc_id = resp.json()["incident_id"]

            for _ in range(120):
                rec = (await api.get(f"/incidents/{inc_id}")).json()["incident"]
                if rec["status"] in ("awaiting_approval", "no_action_required", "failed"):
                    break
                await asyncio.sleep(0.05)

            rec = (await api.get(f"/incidents/{inc_id}")).json()["incident"]
            assert rec["status"] == "awaiting_approval"
            assert rec["partial_observability"] is True
            assert len(rec["warnings"]) == 3
            assert rec["report"]["root_cause_category"] == "unknown"
            assert rec["report"]["confidence"] <= 0.5


async def test_multi_incident_concurrency_different_services(
    tmp_path: Path, repo_root: Path
) -> None:
    def prom_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/alerts":
            return httpx.Response(200, json={"status": "success", "data": {"alerts": []}})
        if request.url.path == "/api/v1/query":
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": {"result": [{"metric": {}, "value": [1, "0.0"]}]},
                },
            )
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(prom_handler)) as prom_client:

        def mcp_factory() -> MCPClientManager:
            return MCPClientManager(
                endpoints=[
                    MCPServerEndpoint(
                        name="mcp-prometheus",
                        url="http://testserver/mcp",
                        app=create_prom_app("http://prometheus:9090", client=prom_client),
                    ),
                    MCPServerEndpoint(
                        name="mcp-repo",
                        url="http://testserver/mcp",
                        app=create_repo_app(repo_root),
                    ),
                ],
                timeout_seconds=2.0,
            )

        settings = Settings(
            sentinel_db_path=str(tmp_path / "concurrent_incidents.db"),
            dedup_cooldown_seconds=60,
        )
        app = create_app(settings=settings, mcp_factory=mcp_factory)
        async with app.router.lifespan_context(app):
            api = httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://testserver",
            )
            async with api:
                payloads = [
                    {
                        "status": "firing",
                        "alerts": [
                            {
                                "status": "firing",
                                "labels": {
                                    "alertname": f"ConcurrentAlert{idx}",
                                    "service": svc,
                                },
                            }
                        ],
                    }
                    for idx, svc in enumerate(
                        [
                            "api-gateway",
                            "order-service",
                            "inventory-service",
                            "billing-worker",
                            "checkout-edge",
                            "catalog-api",
                        ]
                    )
                ]
                responses = await asyncio.gather(
                    *[api.post("/webhooks/alertmanager", json=p) for p in payloads]
                )
                assert all(r.status_code == 202 for r in responses)
                incident_ids = [r.json()["incident_id"] for r in responses]
                assert len(set(incident_ids)) == 6

                for inc_id in incident_ids:
                    for _ in range(120):
                        rec = (await api.get(f"/incidents/{inc_id}")).json()["incident"]
                        if rec["status"] in ("awaiting_approval", "no_action_required", "failed"):
                            break
                        await asyncio.sleep(0.05)
                    rec = (await api.get(f"/incidents/{inc_id}")).json()["incident"]
                    assert rec["status"] in ("awaiting_approval", "no_action_required")
