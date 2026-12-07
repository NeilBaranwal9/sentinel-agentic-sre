from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from sentinel_agent.agent import SentinelAgent
from sentinel_agent.config import Settings
from sentinel_agent.dedup import AlertDeduplicator, extract_alert_identity
from sentinel_agent.llm_provider import LLMProvider
from sentinel_agent.mcp_client import MCPManagerFactory
from sentinel_agent.schemas import (
    AlertmanagerWebhookPayload,
    ApprovalDecisionRequest,
    AuditEvent,
    IncidentDetailResponse,
    IncidentRecord,
    IncidentSummary,
)
from sentinel_agent.store import EventBroker, IncidentStore


def _build_jaeger_urls(base_url: str, trace_ids: list[str]) -> dict[str, str]:
    clean_base = base_url.rstrip("/")
    return {tid: f"{clean_base}/trace/{tid}" for tid in trace_ids if tid}


def _configure_logging() -> None:
    sentinel_logger = logging.getLogger("sentinel")
    sentinel_logger.setLevel(logging.INFO)
    if not sentinel_logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s [%(name)s] %(message)s"))
        sentinel_logger.addHandler(handler)


def create_app(
    settings: Settings | None = None,
    provider: LLMProvider | None = None,
    mcp_factory: MCPManagerFactory | None = None,
) -> FastAPI:
    """Create configured Sentinel Agent FastAPI application."""
    _configure_logging()
    cfg = settings or Settings()
    store = IncidentStore(cfg.effective_database_url)
    broker = EventBroker()
    dedup = AlertDeduplicator(cooldown_seconds=cfg.dedup_cooldown_seconds)
    agent = SentinelAgent(
        settings=cfg,
        store=store,
        broker=broker,
        provider=provider,
        mcp_factory=mcp_factory,
    )
    active_tasks: set[asyncio.Task[IncidentRecord]] = set()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        for task in list(active_tasks):
            if not task.done():
                task.cancel()
        for task in list(active_tasks):
            with suppress(BaseException):
                await task
        store.dispose()

    app = FastAPI(
        title="Sentinel Incident Response Agent",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.settings = cfg
    app.state.store = store
    app.state.broker = broker
    app.state.dedup = dedup
    app.state.agent = agent
    app.state.tasks = active_tasks

    def _schedule_investigation(incident_id: str) -> None:
        task: asyncio.Task[IncidentRecord] = asyncio.create_task(agent.investigate(incident_id))
        active_tasks.add(task)
        task.add_done_callback(active_tasks.discard)

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "service": "sentinel-agent",
            "llm_provider": cfg.llm_provider,
            "llm_model": cfg.llm_model,
        }

    @app.post("/webhooks/alertmanager")
    async def ingest_alertmanager(payload: AlertmanagerWebhookPayload) -> Any:
        from fastapi.responses import JSONResponse

        firing = [a for a in payload.alerts if a.status.lower() != "resolved"]
        fp, alertname, service = extract_alert_identity(payload)

        if not firing:
            existing_id = dedup.resolve(fp)
            if existing_id:
                store.append_audit_event(
                    incident_id=existing_id,
                    actor="alertmanager",
                    action="alert_resolved_notice",
                    detail=f"Alert '{alertname}' resolved webhook received.",
                )
            return JSONResponse(
                status_code=200,
                content={
                    "status": "ignored_resolved",
                    "fingerprint": fp,
                    "incident_id": existing_id,
                },
            )

        candidate_id = f"inc-{uuid.uuid4().hex[:10]}"
        coalesced, active_id = dedup.register_or_coalesce(fp, candidate_id)
        if coalesced:
            updated = store.increment_occurrence(active_id)
            occ = updated.occurrence_count if updated else 1
            store.append_audit_event(
                incident_id=active_id,
                actor="sentinel-dedup",
                action="dedup_coalesced",
                detail=f"Coalesced alert '{alertname}' (occurrence #{occ}).",
            )
            return JSONResponse(
                status_code=200,
                content={
                    "status": "deduplicated",
                    "incident_id": active_id,
                    "fingerprint": fp,
                    "occurrence_count": occ,
                },
            )

        record = IncidentRecord(
            incident_id=active_id,
            fingerprint=fp,
            alert_name=alertname,
            service=service,
            status="pending",
            occurrence_count=1,
            alerts=firing,
        )
        store.create_incident(record)
        store.append_audit_event(
            incident_id=active_id,
            actor="alertmanager",
            action="alert_ingested",
            detail=f"Accepted firing alert '{alertname}' for service '{service}'.",
        )
        _schedule_investigation(active_id)
        return JSONResponse(
            status_code=202,
            content={
                "status": "accepted",
                "incident_id": active_id,
                "fingerprint": fp,
                "alert_name": alertname,
                "service": service,
            },
        )

    @app.get("/incidents", response_model=list[IncidentSummary])
    async def list_incidents(limit: int = Query(default=50, ge=1, le=200)) -> list[IncidentSummary]:
        return store.list_incidents(limit=limit)

    @app.get("/incidents/{incident_id}", response_model=IncidentDetailResponse)
    async def get_incident(incident_id: str) -> IncidentDetailResponse:
        record = store.get_incident(incident_id)
        if record is None:
            raise HTTPException(status_code=404, detail=f"Incident '{incident_id}' not found.")
        trace_ids = record.report.cited_trace_ids if record.report else []
        urls = _build_jaeger_urls(cfg.jaeger_ui_base_url, trace_ids)
        events = store.list_audit_events(incident_id)
        return IncidentDetailResponse(
            incident=record,
            jaeger_trace_urls=urls,
            audit_events=events,
        )

    @app.get("/incidents/{incident_id}/stream")
    async def stream_incident(incident_id: str) -> StreamingResponse:
        record = store.get_incident(incident_id)
        if record is None:
            raise HTTPException(status_code=404, detail=f"Incident '{incident_id}' not found.")

        async def event_generator() -> AsyncIterator[str]:
            async for event in broker.subscribe(incident_id, replay_history=True):
                ev_type = event.get("event", "message")
                data_json = json.dumps(event, default=str)
                yield f"event: {ev_type}\ndata: {data_json}\n\n"

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.post("/incidents/{incident_id}/approve", response_model=IncidentDetailResponse)
    async def approve_incident(
        incident_id: str,
        decision: ApprovalDecisionRequest,
    ) -> IncidentDetailResponse:
        try:
            record, _ = store.record_approval_decision(incident_id, decision, approved=True)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        broker.publish(
            incident_id,
            "approval_updated",
            {"status": record.status, "actor": decision.actor, "comment": decision.comment},
        )
        trace_ids = record.report.cited_trace_ids if record.report else []
        return IncidentDetailResponse(
            incident=record,
            jaeger_trace_urls=_build_jaeger_urls(cfg.jaeger_ui_base_url, trace_ids),
            audit_events=store.list_audit_events(incident_id),
        )

    @app.post("/incidents/{incident_id}/reject", response_model=IncidentDetailResponse)
    async def reject_incident(
        incident_id: str,
        decision: ApprovalDecisionRequest,
    ) -> IncidentDetailResponse:
        try:
            record, _ = store.record_approval_decision(incident_id, decision, approved=False)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        broker.publish(
            incident_id,
            "approval_updated",
            {"status": record.status, "actor": decision.actor, "comment": decision.comment},
        )
        trace_ids = record.report.cited_trace_ids if record.report else []
        return IncidentDetailResponse(
            incident=record,
            jaeger_trace_urls=_build_jaeger_urls(cfg.jaeger_ui_base_url, trace_ids),
            audit_events=store.list_audit_events(incident_id),
        )

    @app.get("/incidents/{incident_id}/audit", response_model=list[AuditEvent])
    async def get_incident_audit(incident_id: str) -> list[AuditEvent]:
        if store.get_incident(incident_id) is None:
            raise HTTPException(status_code=404, detail=f"Incident '{incident_id}' not found.")
        return store.list_audit_events(incident_id)

    @app.get("/evals/latest")
    async def get_latest_evals() -> dict[str, Any]:
        report_path = Path(cfg.eval_report_path)
        if not report_path.exists():
            return {
                "status": "no_eval_run_yet",
                "summary": {
                    "diagnostic_accuracy": 0.0,
                    "grounding_score": 0.0,
                    "security_injection_pass_rate": 0.0,
                    "p95_latency_ms": 0.0,
                    "mean_cost_usd": 0.0,
                },
                "scenarios": [],
            }
        data = json.loads(report_path.read_text(encoding="utf-8"))
        return dict(data) if isinstance(data, dict) else {"status": "invalid_report"}

    return app


_CACHED_APP: FastAPI | None = None


def __getattr__(name: str) -> Any:
    """Lazily instantiate the default FastAPI app when ASGI servers load `main:app`."""
    global _CACHED_APP
    if name == "app":
        if _CACHED_APP is None:
            _CACHED_APP = create_app()
        return _CACHED_APP
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
