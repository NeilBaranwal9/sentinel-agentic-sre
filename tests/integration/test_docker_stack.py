from __future__ import annotations

import asyncio
import json
import os
import secrets

import httpx
import pytest
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

GATEWAY_URL = os.getenv("E2E_GATEWAY_URL", "http://localhost:8001")
ORDER_URL = os.getenv("E2E_ORDER_URL", "http://localhost:8002")
INVENTORY_URL = os.getenv("E2E_INVENTORY_URL", "http://localhost:8003")
SENTINEL_URL = os.getenv("E2E_SENTINEL_URL", "http://localhost:8000")
UI_URL = os.getenv("E2E_UI_URL", "http://localhost:3000")
PROMETHEUS_URL = os.getenv("E2E_PROMETHEUS_URL", "http://localhost:9090")
ALERTMANAGER_URL = os.getenv("E2E_ALERTMANAGER_URL", "http://localhost:9093")
JAEGER_URL = os.getenv("E2E_JAEGER_URL", "http://localhost:16686")
MCP_PROM_URL = os.getenv("E2E_MCP_PROM_URL", "http://localhost:8101/mcp")
MCP_OTEL_URL = os.getenv("E2E_MCP_OTEL_URL", "http://localhost:8102/mcp")
MCP_REPO_URL = os.getenv("E2E_MCP_REPO_URL", "http://localhost:8103/mcp")

pytestmark = pytest.mark.integration


async def test_all_container_health_endpoints_and_ui_proxy() -> None:
    endpoints = [
        f"{GATEWAY_URL}/health",
        f"{ORDER_URL}/health",
        f"{INVENTORY_URL}/health",
        f"{SENTINEL_URL}/health",
        f"{MCP_PROM_URL.removesuffix('/mcp')}/health",
        f"{MCP_OTEL_URL.removesuffix('/mcp')}/health",
        f"{MCP_REPO_URL.removesuffix('/mcp')}/health",
        f"{UI_URL}/health",
        f"{PROMETHEUS_URL}/-/healthy",
        f"{ALERTMANAGER_URL}/-/healthy",
        f"{JAEGER_URL}/api/services",
    ]
    async with httpx.AsyncClient(timeout=10.0) as client:
        for url in endpoints:
            resp = await client.get(url)
            assert resp.status_code == 200, f"Unhealthy endpoint {url}: {resp.status_code}"

        # Verify Nginx reverse proxy in sentinel-ui reaches backend services
        proxy_chaos = await client.get(f"{UI_URL}/api/gateway/chaos/status")
        assert proxy_chaos.status_code == 200
        assert proxy_chaos.json()["service"] == "api-gateway"

        proxy_sentinel = await client.get(f"{UI_URL}/api/sentinel/health")
        assert proxy_sentinel.status_code == 200
        assert proxy_sentinel.json()["service"] == "sentinel-agent"


async def test_live_trace_propagation_prometheus_scrapes_and_mcp_servers() -> None:
    trace_id = secrets.token_hex(16)
    parent_span_id = secrets.token_hex(8)
    traceparent = f"00-{trace_id}-{parent_span_id}-01"

    async with httpx.AsyncClient(timeout=15.0) as client:
        await client.post(f"{GATEWAY_URL}/chaos/reset")

        checkout = await client.post(
            f"{GATEWAY_URL}/checkout",
            json={"sku": "SKU-100", "qty": 1, "note": "integration-check"},
            headers={"traceparent": traceparent},
        )
        assert checkout.status_code == 201

        # Wait for OTel Collector batch export -> Jaeger
        services_in_trace: set[str] = set()
        for _ in range(30):
            resp = await client.get(f"{JAEGER_URL}/api/traces/{trace_id}")
            if resp.status_code == 200:
                data = resp.json().get("data", [])
                if data:
                    processes = data[0].get("processes", {})
                    services_in_trace = {
                        str(proc.get("serviceName", "")) for proc in processes.values()
                    }
                    if {
                        "api-gateway",
                        "order-service",
                        "inventory-service",
                    }.issubset(services_in_trace):
                        break
            await asyncio.sleep(0.5)

        assert {
            "api-gateway",
            "order-service",
            "inventory-service",
        }.issubset(services_in_trace), f"Missing services in trace {trace_id}: {services_in_trace}"

        # Wait for Prometheus scrape targets up == 1
        up_jobs: set[str] = set()
        for _ in range(20):
            prom_up = await client.get(f"{PROMETHEUS_URL}/api/v1/query", params={"query": "up"})
            if prom_up.status_code == 200:
                results = prom_up.json().get("data", {}).get("result", [])
                up_jobs = {
                    str(r["metric"].get("job"))
                    for r in results
                    if len(r.get("value", [])) >= 2 and r["value"][1] == "1"
                }
                if {"api-gateway", "order-service", "inventory-service"}.issubset(up_jobs):
                    break
            await asyncio.sleep(1.0)
        assert {"api-gateway", "order-service", "inventory-service"}.issubset(up_jobs)

    # Verify live MCP servers via Streamable HTTP ClientSession
    async with (
        streamable_http_client(MCP_PROM_URL) as (r1, w1, _),
        ClientSession(r1, w1) as prom_sess,
    ):
        await prom_sess.initialize()
        res = await prom_sess.call_tool(
            "get_service_health_summary", {"service": "order-service", "minutes_back": 5}
        )
        assert res.isError is False
        assert json.loads(res.content[0].text)["status"] == "ok"

    async with (
        streamable_http_client(MCP_OTEL_URL) as (r2, w2, _),
        ClientSession(r2, w2) as otel_sess,
    ):
        await otel_sess.initialize()
        res = await otel_sess.call_tool("get_trace_details", {"trace_id": trace_id})
        assert res.isError is False
        trace_payload = json.loads(res.content[0].text)
        assert trace_payload["trace_id"] == trace_id
        assert trace_payload["span_count"] >= 3

    async with (
        streamable_http_client(MCP_REPO_URL) as (r3, w3, _),
        ClientSession(r3, w3) as repo_sess,
    ):
        await repo_sess.initialize()
        rb = await repo_sess.call_tool("search_runbooks", {"query": "db_pool_exhaustion"})
        assert rb.isError is False
        assert json.loads(rb.content[0].text)["matches"][0]["runbook"] == (
            "runbooks/db_pool_exhaustion.md"
        )
