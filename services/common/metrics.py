from __future__ import annotations

import time
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)

HTTP_REQUESTS_TOTAL = Counter(
    "http_requests_total",
    "Total HTTP requests processed",
    ["service", "method", "path", "status"],
)

HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["service", "method", "path"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
)

DB_POOL_CHECKED_OUT = Gauge(
    "db_pool_checked_out",
    "Currently checked out SQLAlchemy pool connections",
    ["service"],
)

DB_POOL_CAPACITY = Gauge(
    "db_pool_capacity",
    "Configured total SQLAlchemy pool capacity (pool_size + max_overflow)",
    ["service"],
)

MEMORY_LEAK_RETAINED_BYTES = Gauge(
    "memory_leak_retained_bytes",
    "Bytes retained by simulated memory leak buffer",
    ["service"],
)

CHAOS_FAULT_ACTIVE = Gauge(
    "chaos_fault_active",
    "Whether a chaos fault is currently active (1=active, 0=inactive)",
    ["service", "fault"],
)


def install_metrics(app: FastAPI, service_name: str) -> None:
    """Register Prometheus HTTP middleware and /metrics endpoint on a FastAPI app."""

    @app.middleware("http")
    async def prometheus_middleware(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        path = request.url.path
        if path == "/metrics":
            return await call_next(request)

        start = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            return response
        finally:
            elapsed = time.perf_counter() - start
            HTTP_REQUESTS_TOTAL.labels(
                service=service_name,
                method=request.method,
                path=path,
                status=str(status_code),
            ).inc()
            HTTP_REQUEST_DURATION_SECONDS.labels(
                service=service_name,
                method=request.method,
                path=path,
            ).observe(elapsed)

    @app.get("/metrics")
    async def metrics_endpoint() -> Response:
        return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
