from __future__ import annotations

import asyncio
import inspect
import os
import time
import traceback
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from opentelemetry import trace
from opentelemetry.sdk.trace.export import SpanExporter
from opentelemetry.trace import Status, StatusCode
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeoutError

from services.common.chaos import ChaosState
from services.common.logging import configure_logging
from services.common.metrics import (
    CHAOS_FAULT_ACTIVE,
    MEMORY_LEAK_RETAINED_BYTES,
    install_metrics,
)
from services.common.telemetry import configure_telemetry
from services.order_service import pricing
from services.order_service.clients import InventoryClient
from services.order_service.db import (
    TOTAL_POOL_CAPACITY,
    CatalogItem,
    Order,
    create_order_engine,
    init_order_db,
    session_scope,
)

SERVICE_NAME = "order-service"
logger = configure_logging(SERVICE_NAME)
tracer = trace.get_tracer(__name__)


class OrderRequest(BaseModel):
    """Order creation request payload."""

    sku: str = Field(default="SKU-100", min_length=1, max_length=64)
    qty: int = Field(default=1, ge=1, le=1000)
    note: str = Field(default="", max_length=512)


def _record_span_exception(span: trace.Span, exc: Exception) -> None:
    """Attach full exception details and code location to the active OTel span."""
    tb = traceback.extract_tb(exc.__traceback__)
    if tb:
        last_frame = tb[-1]
        span.set_attribute("code.filepath", last_frame.filename)
        span.set_attribute("code.lineno", last_frame.lineno or 0)
        span.set_attribute("code.function", last_frame.name)
    span.record_exception(exc)
    span.set_status(Status(StatusCode.ERROR, f"{type(exc).__name__}: {exc}"))


def create_app(
    database_url: str | None = None,
    inventory_client: InventoryClient | None = None,
    custom_exporter: SpanExporter | None = None,
    enable_telemetry: bool = True,
    pool_timeout: float = 0.8,
) -> FastAPI:
    """Build the FastAPI order-service application."""
    engine = create_order_engine(database_url, pool_timeout=pool_timeout)
    chaos = ChaosState()
    inv_client = inventory_client or InventoryClient()
    state: dict[str, Any] = {"session_factory": None}

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        last_err: Exception | None = None
        for _ in range(15):
            try:
                state["session_factory"] = init_order_db(engine)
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

    app = FastAPI(title="Sentinel Order Service", version="0.1.0", lifespan=lifespan)
    app.state.chaos = chaos
    app.state.engine = engine

    install_metrics(app, SERVICE_NAME)
    if enable_telemetry:
        configure_telemetry(app, SERVICE_NAME, engine=engine, custom_exporter=custom_exporter)

    def _get_session_factory() -> Any:
        if state["session_factory"] is None:
            state["session_factory"] = init_order_db(engine)
        return state["session_factory"]

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": SERVICE_NAME}

    @app.post("/orders")
    async def create_order(payload: OrderRequest, request: Request) -> JSONResponse:
        span = trace.get_current_span()
        span.set_attribute("order.sku", payload.sku)
        span.set_attribute("order.qty", payload.qty)

        load_test_tag = request.headers.get("X-Load-Test")
        if load_test_tag:
            span.set_attribute("load_test", True)
            span.set_attribute("load_test_tag", load_test_tag[:64])

        note = request.headers.get("X-Order-Note") or payload.note
        if note:
            span.set_attribute("order.note", note[:512])

        # Fault: memory leak pressure
        if chaos.memory_leak_pressure:
            retained = chaos.leak_chunk(5)
            MEMORY_LEAK_RETAINED_BYTES.labels(service=SERVICE_NAME).set(retained)
            span.set_attribute("memory_leak_retained_bytes", retained)

        try:
            sf = _get_session_factory()
            with session_scope(sf) as session:
                if chaos.n_plus_one_query:
                    # Fault: 40 individual sequential SELECT queries instead of 1 bulk query
                    catalog_rows: list[CatalogItem] = []
                    for item_id in range(1, 41):
                        row = session.execute(
                            select(CatalogItem).where(CatalogItem.id == item_id)
                        ).scalar_one_or_none()
                        if row is not None:
                            catalog_rows.append(row)
                        await asyncio.sleep(0.015)
                else:
                    # Healthy path: single bulk SELECT
                    catalog_rows = list(
                        session.execute(select(CatalogItem).where(CatalogItem.sku == payload.sku))
                        .scalars()
                        .all()
                    )

                unit_price = catalog_rows[0].unit_price_cents if catalog_rows else 2500
                subtotal_cents = unit_price * payload.qty

                # Fault: bad_config_env raises ValueError inside services/order_service/pricing.py
                try:
                    total_cents = pricing.calculate_total(subtotal_cents, chaos.tax_rate_raw)
                except ValueError as exc:
                    # Ensure pricing file path is captured even if top-level catches it
                    pricing_file = inspect.getsourcefile(pricing.calculate_total) or "pricing.py"
                    span.set_attribute("pricing.filepath", pricing_file)
                    _record_span_exception(span, exc)
                    logger.error("Pricing error in %s: %s", pricing_file, exc)
                    return JSONResponse(
                        status_code=500,
                        content={"error": "bad_config", "detail": str(exc)},
                    )

                reserve_data = await inv_client.reserve(
                    sku=payload.sku,
                    qty=payload.qty,
                    load_test_tag=load_test_tag,
                )

                order = Order(
                    sku=payload.sku,
                    qty=payload.qty,
                    total_cents=total_cents,
                    status="CONFIRMED",
                    note=note[:512],
                )
                session.add(order)
                session.commit()
                session.refresh(order)

                return JSONResponse(
                    status_code=201,
                    content={
                        "order_id": order.id,
                        "sku": order.sku,
                        "qty": order.qty,
                        "total_cents": order.total_cents,
                        "inventory": reserve_data,
                    },
                )
        except SQLAlchemyTimeoutError as exc:
            _record_span_exception(span, exc)
            logger.error("DB pool exhausted in order-service: %s", exc)
            return JSONResponse(
                status_code=500,
                content={"error": "db_pool_exhaustion", "detail": str(exc)},
            )
        except httpx.HTTPError as exc:
            _record_span_exception(span, exc)
            logger.error("Downstream inventory-service error: %s", exc)
            return JSONResponse(
                status_code=502,
                content={"error": "downstream_error", "detail": str(exc)},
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

        if fault_id == "db_pool_exhaustion":
            # Ensure tables are initialized before exhausting the connection pool
            _get_session_factory()
            # Hold all pool connections open until reset
            while len(chaos.held_connections) < TOTAL_POOL_CAPACITY:
                try:
                    conn = engine.connect()
                    chaos.held_connections.append(conn)
                except SQLAlchemyTimeoutError:
                    break
            snap = chaos.snapshot()

        if fault_id == "memory_leak_pressure":
            retained = chaos.leak_chunk(5)
            MEMORY_LEAK_RETAINED_BYTES.labels(service=SERVICE_NAME).set(retained)
            snap = chaos.snapshot()

        CHAOS_FAULT_ACTIVE.labels(service=SERVICE_NAME, fault=fault_id).set(1)
        logger.warning("Activated chaos fault on %s: %s", SERVICE_NAME, fault_id)
        return {"service": SERVICE_NAME, "fault": fault_id, "active": True, "state": snap}

    @app.post("/chaos/reset")
    async def reset_chaos() -> dict[str, Any]:
        snap = chaos.reset()
        MEMORY_LEAK_RETAINED_BYTES.labels(service=SERVICE_NAME).set(0)
        for fault in (
            "db_pool_exhaustion",
            "bad_config_env",
            "memory_leak_pressure",
            "n_plus_one_query",
        ):
            CHAOS_FAULT_ACTIVE.labels(service=SERVICE_NAME, fault=fault).set(0)
        logger.info("Reset chaos state on %s (ts=%.0f)", SERVICE_NAME, time.time())
        return {"service": SERVICE_NAME, "state": snap}

    return app


app = create_app(enable_telemetry=os.getenv("DISABLE_TELEMETRY", "0") != "1")
