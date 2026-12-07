from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor, SpanExporter

_HTTPX_INSTRUMENTED = False
_SQLALCHEMY_INSTRUMENTED = False
_ATTACHED_EXPORTER_IDS: set[int] = set()


def configure_telemetry(
    app: FastAPI,
    service_name: str,
    engine: Any | None = None,
    custom_exporter: SpanExporter | None = None,
) -> TracerProvider:
    """Configure OpenTelemetry tracing, W3C propagation, and FastAPI/HTTPX/SQLA instrumentation."""
    global _HTTPX_INSTRUMENTED, _SQLALCHEMY_INSTRUMENTED

    current = trace.get_tracer_provider()
    if isinstance(current, TracerProvider):
        provider = current
    else:
        resource = Resource.create({"service.name": service_name})
        provider = TracerProvider(resource=resource)
        trace.set_tracer_provider(provider)

    if custom_exporter is not None:
        exp_id = id(custom_exporter)
        if exp_id not in _ATTACHED_EXPORTER_IDS:
            provider.add_span_processor(SimpleSpanProcessor(custom_exporter))
            _ATTACHED_EXPORTER_IDS.add(exp_id)
    else:
        otlp_endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip()
        otlp_key = hash("otlp")
        if otlp_endpoint and otlp_key not in _ATTACHED_EXPORTER_IDS:
            traces_url = f"{otlp_endpoint.rstrip('/')}/v1/traces"
            exporter = OTLPSpanExporter(endpoint=traces_url, timeout=5)
            provider.add_span_processor(BatchSpanProcessor(exporter))
            _ATTACHED_EXPORTER_IDS.add(otlp_key)

    FastAPIInstrumentor.instrument_app(
        app, tracer_provider=provider, excluded_urls="health,metrics"
    )

    if not _HTTPX_INSTRUMENTED:
        HTTPXClientInstrumentor().instrument(tracer_provider=provider)  # type: ignore[no-untyped-call]
        _HTTPX_INSTRUMENTED = True

    if engine is not None and not _SQLALCHEMY_INSTRUMENTED:
        SQLAlchemyInstrumentor().instrument(engine=engine, tracer_provider=provider)  # type: ignore[no-untyped-call]
        _SQLALCHEMY_INSTRUMENTED = True

    return provider
