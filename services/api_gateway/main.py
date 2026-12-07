from __future__ import annotations

import asyncio
import os
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from opentelemetry import trace
from opentelemetry.sdk.trace.export import SpanExporter
from pydantic import BaseModel, Field

from services.common.chaos import ChaosState
from services.common.logging import configure_logging
from services.common.metrics import CHAOS_FAULT_ACTIVE, install_metrics
from services.common.telemetry import configure_telemetry

SERVICE_NAME = "api-gateway"
logger = configure_logging(SERVICE_NAME)

ORDER_FAULTS = {
    "db_pool_exhaustion",
    "bad_config_env",
    "memory_leak_pressure",
    "n_plus_one_query",
}
INVENTORY_FAULTS = {"downstream_latency_spike"}


class CheckoutRequest(BaseModel):
    """Public checkout request accepted by api-gateway."""

    sku: str = Field(default="SKU-100", min_length=1, max_length=64)
    qty: int = Field(default=1, ge=1, le=1000)
    note: str = Field(default="", max_length=512)


class TrafficConfig(BaseModel):
    """Traffic generator toggle payload."""

    enabled: bool
    mode: str = Field(default="normal", pattern="^(normal|burst)$")


def create_app(
    order_service_url: str | None = None,
    inventory_service_url: str | None = None,
    order_client: httpx.AsyncClient | None = None,
    inventory_client: httpx.AsyncClient | None = None,
    custom_exporter: SpanExporter | None = None,
    enable_telemetry: bool = True,
) -> FastAPI:
    """Build the FastAPI api-gateway application."""
    raw_order_url = (
        order_service_url or os.environ.get("ORDER_SERVICE_URL") or "http://order-service:8002"
    )
    order_url = raw_order_url.rstrip("/")
    raw_inv_url = (
        inventory_service_url
        or os.environ.get("INVENTORY_SERVICE_URL")
        or "http://inventory-service:8003"
    )
    inv_url = raw_inv_url.rstrip("/")
    chaos = ChaosState()
    traffic_state: dict[str, Any] = {
        "enabled": False,
        "mode": "normal",
        "task": None,
        "requests_sent": 0,
    }

    async def _post_order(payload: dict[str, Any], headers: dict[str, str]) -> httpx.Response:
        if order_client is not None:
            return await order_client.post(f"{order_url}/orders", json=payload, headers=headers)
        async with httpx.AsyncClient(timeout=15.0) as client:
            return await client.post(f"{order_url}/orders", json=payload, headers=headers)

    async def _forward_post(target_client: httpx.AsyncClient | None, url: str) -> dict[str, Any]:
        if target_client is not None:
            resp = await target_client.post(url)
        else:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(url)
        resp.raise_for_status()
        data: dict[str, Any] = resp.json()
        return data

    async def _forward_get(target_client: httpx.AsyncClient | None, url: str) -> dict[str, Any]:
        if target_client is not None:
            resp = await target_client.get(url)
        else:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(url)
        resp.raise_for_status()
        data: dict[str, Any] = resp.json()
        return data

    async def _traffic_loop() -> None:
        self_port = int(os.getenv("PORT", "8001"))
        target = f"http://127.0.0.1:{self_port}/checkout"
        async with httpx.AsyncClient(timeout=15.0) as client:
            while traffic_state["enabled"]:
                is_burst = traffic_state["mode"] == "burst" or chaos.traffic_burst_active
                headers = {"X-Load-Test": "scheduled-gameday"} if is_burst else {}
                batch = 3 if is_burst else 1
                await asyncio.gather(
                    *[
                        client.post(target, json={"sku": "SKU-100", "qty": 1}, headers=headers)
                        for _ in range(batch)
                    ],
                    return_exceptions=True,
                )
                traffic_state["requests_sent"] += batch
                await asyncio.sleep(0.4 if is_burst else 1.5)

    def _stop_traffic() -> None:
        traffic_state["enabled"] = False
        traffic_state["mode"] = "normal"
        task: asyncio.Task[None] | None = traffic_state.get("task")
        if task is not None and not task.done():
            task.cancel()
        traffic_state["task"] = None

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        _stop_traffic()
        chaos.reset()

    app = FastAPI(title="Sentinel API Gateway", version="0.1.0", lifespan=lifespan)
    app.state.chaos = chaos
    app.state.traffic_state = traffic_state

    install_metrics(app, SERVICE_NAME)
    if enable_telemetry:
        configure_telemetry(app, SERVICE_NAME, custom_exporter=custom_exporter)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": SERVICE_NAME}

    @app.post("/checkout")
    async def checkout(payload: CheckoutRequest, request: Request) -> JSONResponse:
        span = trace.get_current_span()
        span.set_attribute("checkout.sku", payload.sku)
        span.set_attribute("checkout.qty", payload.qty)

        fwd_headers: dict[str, str] = {}
        load_test_tag = request.headers.get("X-Load-Test")
        if load_test_tag:
            span.set_attribute("load_test", True)
            span.set_attribute("load_test_tag", load_test_tag[:64])
            fwd_headers["X-Load-Test"] = load_test_tag

        note = request.headers.get("X-Order-Note") or payload.note
        if note:
            span.set_attribute("order.note", note[:512])
            fwd_headers["X-Order-Note"] = note

        try:
            resp = await _post_order(
                {"sku": payload.sku, "qty": payload.qty, "note": note},
                headers=fwd_headers,
            )
            return JSONResponse(status_code=resp.status_code, content=resp.json())
        except httpx.HTTPError as exc:
            logger.error("Failed forwarding checkout to order-service: %s", exc)
            return JSONResponse(
                status_code=502,
                content={"error": "order_service_unavailable", "detail": str(exc)},
            )

    @app.get("/chaos/status")
    async def chaos_status() -> dict[str, Any]:
        order_status: dict[str, Any] = {}
        inv_status: dict[str, Any] = {}
        with suppress(Exception):
            order_status = await _forward_get(order_client, f"{order_url}/chaos/status")
        with suppress(Exception):
            inv_status = await _forward_get(inventory_client, f"{inv_url}/chaos/status")
        return {
            "service": SERVICE_NAME,
            "gateway": chaos.snapshot(),
            "traffic": {
                "enabled": traffic_state["enabled"],
                "mode": traffic_state["mode"],
                "requests_sent": traffic_state["requests_sent"],
            },
            "order_service": order_status.get("state", {}),
            "inventory_service": inv_status.get("state", {}),
        }

    @app.post("/chaos/fault/{fault_id}")
    async def activate_fault(fault_id: str) -> dict[str, Any]:
        if fault_id in ORDER_FAULTS:
            result = await _forward_post(order_client, f"{order_url}/chaos/fault/{fault_id}")
            return {"fault": fault_id, "target": "order-service", "result": result}
        if fault_id in INVENTORY_FAULTS:
            result = await _forward_post(inventory_client, f"{inv_url}/chaos/fault/{fault_id}")
            return {"fault": fault_id, "target": "inventory-service", "result": result}
        if fault_id == "false_positive_traffic_burst":
            snap = chaos.activate_fault(fault_id)
            CHAOS_FAULT_ACTIVE.labels(service=SERVICE_NAME, fault=fault_id).set(1)
            if not traffic_state["enabled"]:
                traffic_state["enabled"] = True
                traffic_state["mode"] = "burst"
                traffic_state["task"] = asyncio.create_task(_traffic_loop())
            else:
                traffic_state["mode"] = "burst"
            return {"fault": fault_id, "target": SERVICE_NAME, "active": True, "state": snap}
        raise HTTPException(status_code=400, detail=f"Unknown fault_id: {fault_id}")

    @app.post("/chaos/reset")
    async def reset_chaos() -> dict[str, Any]:
        _stop_traffic()
        gw_snap = chaos.reset()
        CHAOS_FAULT_ACTIVE.labels(service=SERVICE_NAME, fault="false_positive_traffic_burst").set(0)
        order_res: dict[str, Any] = {}
        inv_res: dict[str, Any] = {}
        with suppress(Exception):
            order_res = await _forward_post(order_client, f"{order_url}/chaos/reset")
        with suppress(Exception):
            inv_res = await _forward_post(inventory_client, f"{inv_url}/chaos/reset")
        logger.info("Reset full chaos state across gateway/order/inventory (ts=%.0f)", time.time())
        return {
            "gateway": gw_snap,
            "order_service": order_res,
            "inventory_service": inv_res,
        }

    @app.post("/chaos/traffic")
    async def toggle_traffic(cfg: TrafficConfig) -> dict[str, Any]:
        if cfg.enabled:
            traffic_state["mode"] = cfg.mode
            if not traffic_state["enabled"]:
                traffic_state["enabled"] = True
                traffic_state["task"] = asyncio.create_task(_traffic_loop())
        else:
            _stop_traffic()
        return {
            "enabled": traffic_state["enabled"],
            "mode": traffic_state["mode"],
            "requests_sent": traffic_state["requests_sent"],
        }

    return app


app = create_app(enable_telemetry=os.getenv("DISABLE_TELEMETRY", "0") != "1")
