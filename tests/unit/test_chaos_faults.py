from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from services.api_gateway.main import create_app as create_gateway_app
from services.inventory_service.main import create_app as create_inventory_app
from services.order_service.clients import InventoryClient
from services.order_service.main import create_app as create_order_app


class _StackFixture:
    """In-process wired microservices sharing an in-memory OpenTelemetry span exporter."""

    def __init__(self, tmp_path: Path) -> None:
        self.exporter = InMemorySpanExporter()
        self.inv_app = create_inventory_app(
            database_url=f"sqlite:///{(tmp_path / 'inv.db').as_posix()}",
            custom_exporter=self.exporter,
            enable_telemetry=True,
        )
        self.inv_http = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.inv_app),
            base_url="http://inventory-service:8003",
        )
        self.order_app = create_order_app(
            database_url=f"sqlite:///{(tmp_path / 'orders.db').as_posix()}",
            inventory_client=InventoryClient(
                base_url="http://inventory-service:8003",
                client=self.inv_http,
            ),
            custom_exporter=self.exporter,
            enable_telemetry=True,
            pool_timeout=0.3,
        )
        self.order_http = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.order_app),
            base_url="http://order-service:8002",
        )
        self.gateway_app = create_gateway_app(
            order_service_url="http://order-service:8002",
            inventory_service_url="http://inventory-service:8003",
            order_client=self.order_http,
            inventory_client=self.inv_http,
            custom_exporter=self.exporter,
            enable_telemetry=True,
        )
        self.gateway_http = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.gateway_app),
            base_url="http://api-gateway:8001",
        )

    async def close(self) -> None:
        await self.gateway_http.aclose()
        await self.order_http.aclose()
        await self.inv_http.aclose()
        self.order_app.state.chaos.reset()
        self.inv_app.state.chaos.reset()
        self.order_app.state.engine.dispose()
        self.inv_app.state.engine.dispose()


@pytest.mark.unit
async def test_healthy_checkout_and_trace_propagation(tmp_path: Path) -> None:
    stack = _StackFixture(tmp_path)
    try:
        resp = await stack.gateway_http.post("/checkout", json={"sku": "SKU-100", "qty": 2})
        assert resp.status_code == 201
        body = resp.json()
        assert body["sku"] == "SKU-100"
        assert body["qty"] == 2

        spans = stack.exporter.get_finished_spans()
        assert len(spans) >= 3
        trace_ids = {s.context.trace_id for s in spans if s.context is not None}
        # All spans from one checkout share a single propagated W3C trace_id
        assert len(trace_ids) == 1

        metrics_resp = await stack.gateway_http.get("/metrics")
        assert metrics_resp.status_code == 200
        assert "http_requests_total" in metrics_resp.text
    finally:
        await stack.close()


@pytest.mark.unit
async def test_db_pool_exhaustion_and_reset(tmp_path: Path) -> None:
    stack = _StackFixture(tmp_path)
    try:
        fault_resp = await stack.gateway_http.post("/chaos/fault/db_pool_exhaustion")
        assert fault_resp.status_code == 200
        assert stack.order_app.state.chaos.db_pool_exhaustion is True
        assert len(stack.order_app.state.chaos.held_connections) == 5

        stack.exporter.clear()
        resp = await stack.gateway_http.post("/checkout", json={"sku": "SKU-100", "qty": 1})
        assert resp.status_code == 500
        assert resp.json()["error"] == "db_pool_exhaustion"

        spans = stack.exporter.get_finished_spans()
        exc_names = [
            ev.attributes.get("exception.type", "")
            for s in spans
            for ev in s.events
            if ev.name == "exception" and ev.attributes
        ]
        assert any("TimeoutError" in str(name) for name in exc_names)

        reset_resp = await stack.gateway_http.post("/chaos/reset")
        assert reset_resp.status_code == 200
        assert len(stack.order_app.state.chaos.held_connections) == 0

        healthy = await stack.gateway_http.post("/checkout", json={"sku": "SKU-100", "qty": 1})
        assert healthy.status_code == 201
    finally:
        await stack.close()


@pytest.mark.unit
async def test_downstream_latency_spike_and_reset(tmp_path: Path) -> None:
    stack = _StackFixture(tmp_path)
    try:
        fault_resp = await stack.gateway_http.post("/chaos/fault/downstream_latency_spike")
        assert fault_resp.status_code == 200
        assert stack.inv_app.state.chaos.downstream_latency_seconds == 3.5

        # Override delay to 0.25s for fast unit assertion while exercising the exact code path
        stack.inv_app.state.chaos.downstream_latency_seconds = 0.25
        stack.exporter.clear()
        resp = await stack.gateway_http.post("/checkout", json={"sku": "SKU-100", "qty": 1})
        assert resp.status_code == 201

        spans = stack.exporter.get_finished_spans()
        delay_spans = [s for s in spans if s.name == "inventory.downstream_delay"]
        assert len(delay_spans) == 1
        assert delay_spans[0].attributes is not None
        assert delay_spans[0].attributes.get("chaos.fault") == "downstream_latency_spike"

        await stack.gateway_http.post("/chaos/reset")
        assert stack.inv_app.state.chaos.downstream_latency_seconds == 0.0
    finally:
        await stack.close()


@pytest.mark.unit
async def test_bad_config_env_records_pricing_location(tmp_path: Path) -> None:
    stack = _StackFixture(tmp_path)
    try:
        fault_resp = await stack.gateway_http.post("/chaos/fault/bad_config_env")
        assert fault_resp.status_code == 200
        assert stack.order_app.state.chaos.tax_rate_raw == "INVALID_FLOAT"

        stack.exporter.clear()
        resp = await stack.gateway_http.post("/checkout", json={"sku": "SKU-100", "qty": 1})
        assert resp.status_code == 500
        assert resp.json()["error"] == "bad_config"

        spans = stack.exporter.get_finished_spans()
        pricing_attrs = [
            str(s.attributes.get("pricing.filepath", ""))
            for s in spans
            if s.attributes and s.attributes.get("pricing.filepath")
        ]
        assert any("pricing.py" in p for p in pricing_attrs)

        await stack.gateway_http.post("/chaos/reset")
        ok_resp = await stack.gateway_http.post("/checkout", json={"sku": "SKU-100", "qty": 1})
        assert ok_resp.status_code == 201
    finally:
        await stack.close()


@pytest.mark.unit
async def test_memory_leak_pressure_and_reset(tmp_path: Path) -> None:
    stack = _StackFixture(tmp_path)
    try:
        fault_resp = await stack.gateway_http.post("/chaos/fault/memory_leak_pressure")
        assert fault_resp.status_code == 200
        initial_bytes = stack.order_app.state.chaos.retained_bytes()
        assert initial_bytes == 5 * 1024 * 1024

        resp = await stack.gateway_http.post("/checkout", json={"sku": "SKU-100", "qty": 1})
        assert resp.status_code == 201
        assert stack.order_app.state.chaos.retained_bytes() == 10 * 1024 * 1024

        await stack.gateway_http.post("/chaos/reset")
        assert stack.order_app.state.chaos.retained_bytes() == 0
    finally:
        await stack.close()


@pytest.mark.unit
async def test_n_plus_one_query_emits_40_select_spans(tmp_path: Path) -> None:
    stack = _StackFixture(tmp_path)
    try:
        # Warm up DB schema and seed catalog rows before toggling fault
        warmup = await stack.gateway_http.post("/checkout", json={"sku": "SKU-100", "qty": 1})
        assert warmup.status_code == 201

        fault_resp = await stack.gateway_http.post("/chaos/fault/n_plus_one_query")
        assert fault_resp.status_code == 200

        stack.exporter.clear()
        resp = await stack.gateway_http.post("/checkout", json={"sku": "SKU-100", "qty": 1})
        assert resp.status_code == 201

        spans = stack.exporter.get_finished_spans()
        select_spans = [
            s
            for s in spans
            if s.attributes and "SELECT catalog_items" in str(s.attributes.get("db.statement", ""))
        ]
        assert len(select_spans) == 40

        await stack.gateway_http.post("/chaos/reset")
        stack.exporter.clear()
        ok_resp = await stack.gateway_http.post("/checkout", json={"sku": "SKU-100", "qty": 1})
        assert ok_resp.status_code == 201
        healthy_selects = [
            s
            for s in stack.exporter.get_finished_spans()
            if s.attributes and "SELECT catalog_items" in str(s.attributes.get("db.statement", ""))
        ]
        assert len(healthy_selects) == 1
    finally:
        await stack.close()


@pytest.mark.unit
async def test_false_positive_traffic_burst_tags_spans(tmp_path: Path) -> None:
    stack = _StackFixture(tmp_path)
    try:
        stack.exporter.clear()
        resp = await stack.gateway_http.post(
            "/checkout",
            json={"sku": "SKU-100", "qty": 1},
            headers={"X-Load-Test": "scheduled-gameday"},
        )
        assert resp.status_code == 201

        spans = stack.exporter.get_finished_spans()
        tagged: list[Any] = [
            s for s in spans if s.attributes and s.attributes.get("load_test") is True
        ]
        assert len(tagged) >= 1
        assert tagged[0].attributes.get("load_test_tag") == "scheduled-gameday"
    finally:
        await stack.close()
