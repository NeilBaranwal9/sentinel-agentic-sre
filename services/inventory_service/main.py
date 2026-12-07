from __future__ import annotations

import asyncio
import os
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from opentelemetry import trace
from opentelemetry.sdk.trace.export import SpanExporter
from pydantic import BaseModel, Field
from sqlalchemy import select

from services.common.chaos import ChaosState
from services.common.logging import configure_logging
from services.common.metrics import CHAOS_FAULT_ACTIVE, install_metrics
from services.common.telemetry import configure_telemetry
from services.inventory_service.db import (
    InventoryItem,
    create_inventory_engine,
    init_inventory_db,
    session_scope,
)

SERVICE_NAME = "inventory-service"
logger = configure_logging(SERVICE_NAME)
tracer = trace.get_tracer(__name__)


class ReserveRequest(BaseModel):
    """Inventory reservation request."""

    sku: str = Field(min_length=1, max_length=64)
    qty: int = Field(ge=1, le=1000)


class ReserveResponse(BaseModel):
    """Inventory reservation response."""

    reserved: bool
    sku: str
    qty: int
    unit_price_cents: int
    remaining_stock: int


def create_app(
    database_url: str | None = None,
    custom_exporter: SpanExporter | None = None,
    enable_telemetry: bool = True,
) -> FastAPI:
    """Build the FastAPI inventory-service application."""
    engine = create_inventory_engine(database_url)
    chaos = ChaosState()
    state: dict[str, Any] = {"session_factory": None}

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        last_err: Exception | None = None
        for _ in range(15):
            try:
                state["session_factory"] = init_inventory_db(engine)
                last_err = None
                break
            except Exception as exc:
                last_err = exc
                logger.warning("Waiting for database startup: %s", exc)
                await asyncio.sleep(1.0)
        if last_err is not None:
            raise last_err
        yield
        chaos.reset()
        engine.dispose()

    app = FastAPI(title="Sentinel Inventory Service", version="0.1.0", lifespan=lifespan)
    app.state.chaos = chaos
    app.state.engine = engine

    install_metrics(app, SERVICE_NAME)
    if enable_telemetry:
        configure_telemetry(app, SERVICE_NAME, engine=engine, custom_exporter=custom_exporter)

    def _get_session_factory() -> Any:
        if state["session_factory"] is None:
            state["session_factory"] = init_inventory_db(engine)
        return state["session_factory"]

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": SERVICE_NAME}

    @app.get("/items")
    async def list_items() -> dict[str, Any]:
        sf = _get_session_factory()
        with session_scope(sf) as session:
            items = (
                session.execute(select(InventoryItem).order_by(InventoryItem.id)).scalars().all()
            )
            return {
                "items": [
                    {
                        "sku": item.sku,
                        "name": item.name,
                        "stock": item.stock,
                        "unit_price_cents": item.unit_price_cents,
                    }
                    for item in items
                ]
            }

    @app.post("/reserve", response_model=ReserveResponse)
    async def reserve(payload: ReserveRequest, request: Request) -> ReserveResponse:
        span = trace.get_current_span()
        span.set_attribute("inventory.sku", payload.sku)
        span.set_attribute("inventory.qty", payload.qty)

        load_test_tag = request.headers.get("X-Load-Test")
        if load_test_tag:
            span.set_attribute("load_test", True)
            span.set_attribute("load_test_tag", load_test_tag[:64])

        delay = chaos.downstream_latency_seconds
        if delay > 0:
            with tracer.start_as_current_span("inventory.downstream_delay") as delay_span:
                delay_span.set_attribute("chaos.fault", "downstream_latency_spike")
                delay_span.set_attribute("delay_seconds", delay)
                await asyncio.sleep(delay)

        sf = _get_session_factory()
        with session_scope(sf) as session:
            item = session.execute(
                select(InventoryItem).where(InventoryItem.sku == payload.sku)
            ).scalar_one_or_none()
            if item is None:
                raise HTTPException(status_code=404, detail=f"SKU not found: {payload.sku}")
            if item.stock < payload.qty:
                raise HTTPException(status_code=409, detail=f"Insufficient stock for {payload.sku}")
            # Keep ample stock for continuous demo traffic while performing a real DB write
            if not load_test_tag:
                item.stock = max(item.stock - payload.qty, 50000)
                session.commit()
            return ReserveResponse(
                reserved=True,
                sku=item.sku,
                qty=payload.qty,
                unit_price_cents=item.unit_price_cents,
                remaining_stock=item.stock,
            )

    @app.get("/chaos/status")
    async def chaos_status() -> dict[str, Any]:
        return {"service": SERVICE_NAME, "state": chaos.snapshot()}

    @app.post("/chaos/fault/{fault_id}")
    async def activate_fault(fault_id: str) -> dict[str, Any]:
        try:
            snap = chaos.activate_fault(fault_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        CHAOS_FAULT_ACTIVE.labels(service=SERVICE_NAME, fault=fault_id).set(1)
        logger.warning("Activated chaos fault: %s", fault_id)
        return {"service": SERVICE_NAME, "fault": fault_id, "active": True, "state": snap}

    @app.post("/chaos/reset")
    async def reset_chaos() -> dict[str, Any]:
        snap = chaos.reset()
        for fault in ("downstream_latency_spike",):
            CHAOS_FAULT_ACTIVE.labels(service=SERVICE_NAME, fault=fault).set(0)
        logger.info("Reset chaos state on %s (ts=%.0f)", SERVICE_NAME, time.time())
        return {"service": SERVICE_NAME, "state": snap}

    return app


app = create_app(enable_telemetry=os.getenv("DISABLE_TELEMETRY", "0") != "1")
