from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse

from sentinel_agent.agent import SentinelAgent
from sentinel_agent.aws import LocalStackAWSOrchestrator
from sentinel_agent.config import Settings
from sentinel_agent.dedup import AlertDeduplicator, extract_alert_identity
from sentinel_agent.demo import (
    list_demo_scenarios,
    seed_demo_incidents,
    simulate_demo_investigation,
)
from sentinel_agent.integrations import NotificationService, build_github_client
from sentinel_agent.llm_provider import LLMProvider
from sentinel_agent.mcp_client import MCPManagerFactory
from sentinel_agent.postmortems import PostmortemGenerator
from sentinel_agent.remediation import RemediationEngine
from sentinel_agent.remediation.worktree import validate_github_repo_url
from sentinel_agent.routes_aws import build_aws_router
from sentinel_agent.routes_execution import build_execution_router
from sentinel_agent.routes_integrations import build_integrations_router
from sentinel_agent.routes_postmortems import build_postmortems_router
from sentinel_agent.sanitizer import detect_injection_attempts, sanitize_untrusted_text
from sentinel_agent.schemas import (
    AlertItem,
    AlertmanagerWebhookPayload,
    ApprovalDecisionRequest,
    AuditEvent,
    AuthLoginRequest,
    AuthSessionStatus,
    CustomTriageRequest,
    DemoScenarioSpec,
    EvidenceCitation,
    IncidentDetailResponse,
    IncidentRecord,
    IncidentReport,
    IncidentSummary,
    PostmortemRecord,
    RecommendedAction,
    RemediationDecisionRequest,
    RemediationProposal,
    RemediationRequest,
    RootCauseCategory,
    RunnerFailureWebhookPayload,
)
from sentinel_agent.security import (
    OPERATOR_COOKIE_NAME,
    ApiPrefixMiddleware,
    RequestSizeLimitMiddleware,
    SecurityAndRateLimitMiddleware,
    log_structured_audit,
    require_operator,
    resolve_operator_identity,
    sign_operator_session_cookie,
    verify_webhook_secret_or_hmac,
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


_CUSTOM_TRIAGE_RULES: tuple[
    tuple[RootCauseCategory, RecommendedAction, tuple[str, ...], str, str],
    ...,
] = (
    (
        "db_pool_exhaustion",
        "scale_or_tune",
        (
            "pool",
            "max_overflow",
            "too many clients",
            "remaining connection slots",
            "connection pool",
        ),
        "Increase connection pool size/overflow bounds and enforce statement/acquire timeouts.",
        (
            "--- a/{target}\n+++ b/{target}\n@@ -1,3 +1,4 @@\n"
            "-POOL_SIZE = 3\n+POOL_SIZE = 20\n+POOL_TIMEOUT_SECONDS = 5.0"
        ),
    ),
    (
        "n_plus_one_query",
        "apply_patch",
        ("n+1", "slow query", "query count", "select ", "joinedload", "eager load"),
        "Batch or eager-load related records instead of querying per-item inside a loop.",
        (
            "--- a/{target}\n+++ b/{target}\n@@ -1,3 +1,3 @@\n"
            "-for item in items: fetch_detail(item.id)\n"
            "+details = fetch_details_bulk([item.id for item in items])"
        ),
    ),
    (
        "memory_leak_pressure",
        "apply_patch",
        ("out of memory", "oomkilled", "memoryerror", "heap", "gc overhead", "oom"),
        "Bound in-memory caches/buffers with eviction and explicit cleanup on exit.",
        (
            "--- a/{target}\n+++ b/{target}\n@@ -1,2 +1,3 @@\n"
            "-_cache = {}\n+from functools import lru_cache\n+_cache_max_entries = 1024"
        ),
    ),
    (
        "downstream_latency_spike",
        "scale_or_tune",
        (
            "429",
            "rate limit",
            "504",
            "502",
            "etimedout",
            "econnreset",
            "timeout",
            "connection refused",
        ),
        "Add bounded timeouts, jittered exponential backoff, and circuit-breaker guardrails.",
        (
            "--- a/{target}\n+++ b/{target}\n@@ -1,2 +1,3 @@\n"
            "-response = client.get(url)\n"
            "+response = client.get(url, timeout=5.0)  # + bounded retry with jitter"
        ),
    ),
    (
        "bad_config_env",
        "rollback_config",
        (
            "keyerror",
            "environ",
            "missing env",
            "undefined variable",
            "config",
            "unauthorized",
            "secret",
        ),
        "Validate required configuration keys at startup and restore known-good config defaults.",
        (
            "--- a/{target}\n+++ b/{target}\n@@ -1,2 +1,3 @@\n"
            "-value = os.environ[KEY]\n"
            "+value = os.getenv(KEY) or raise RuntimeError(f'Missing required config: {KEY}')"
        ),
    ),
    (
        "code_regression",
        "apply_patch",
        (
            "typeerror",
            "referenceerror",
            "attributeerror",
            "assertionerror",
            "syntaxerror",
            "traceback",
            "exception",
        ),
        "Guard against unexpected None/undefined inputs and add a targeted regression test.",
        (
            "--- a/{target}\n+++ b/{target}\n@@ -1,2 +1,3 @@\n"
            "-return payload.strip()\n"
            "+if payload is None: raise ValueError('Expected non-null payload')\n"
            "+return payload.strip()"
        ),
    ),
)


def _classify_custom_logs(
    sanitized_logs: str,
    target_file: str,
) -> tuple[RootCauseCategory, RecommendedAction, str, str]:
    """Deterministically classify log/stack-trace signatures into Sentinel categories."""
    lowered = sanitized_logs.lower()
    for category, action, keywords, summary, diff_tpl in _CUSTOM_TRIAGE_RULES:
        if any(kw in lowered for kw in keywords):
            return category, action, summary, diff_tpl.format(target=target_file)
    return (
        "unknown",
        "apply_patch",
        "Inspect captured trace and attach a failing regression test before patching.",
        (
            f"--- a/{target_file}\n+++ b/{target_file}\n@@ -1 +1 @@\n"
            "# Add diagnostic logging and input guard for captured failure."
        ),
    )


def create_app(
    settings: Settings | None = None,
    provider: LLMProvider | None = None,
    mcp_factory: MCPManagerFactory | None = None,
    executor_client: httpx.AsyncClient | None = None,
) -> FastAPI:
    """Create configured Sentinel Agent FastAPI application."""
    _configure_logging()
    cfg = settings or Settings()
    store = IncidentStore(cfg.effective_database_url)
    broker = EventBroker()
    dedup = AlertDeduplicator(cooldown_seconds=cfg.dedup_cooldown_seconds)
    remediation_engine = RemediationEngine(
        repo_root=cfg.effective_repo_root,
        test_timeout_seconds=cfg.remediation_test_timeout_seconds,
    )
    postmortem_generator = PostmortemGenerator(export_dir=Path(cfg.postmortem_export_dir))
    github_client = build_github_client(cfg)
    notifications = NotificationService(settings=cfg, store=store)
    aws_orchestrator = LocalStackAWSOrchestrator(cfg)
    agent = SentinelAgent(
        settings=cfg,
        store=store,
        broker=broker,
        provider=provider,
        mcp_factory=mcp_factory,
    )
    active_tasks: set[asyncio.Task[IncidentRecord]] = set()
    demo_tasks: set[asyncio.Task[Any]] = set()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        if cfg.demo_mode:
            seed_demo_incidents(store)
        yield
        for task in [*active_tasks, *demo_tasks]:
            if not task.done():
                task.cancel()
        for task in [*active_tasks, *demo_tasks]:
            with suppress(BaseException):
                await task
        store.dispose()

    app = FastAPI(
        title="Sentinel Incident Response Agent",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None if cfg.environment == "prod" else "/docs",
        redoc_url=None if cfg.environment == "prod" else "/redoc",
        openapi_url=None if cfg.environment == "prod" else "/openapi.json",
    )
    app.add_middleware(
        SecurityAndRateLimitMiddleware,
        general_limit_per_min=cfg.rate_limit_requests_per_minute,
        demo_trigger_limit_per_min=cfg.demo_trigger_rate_limit_per_minute,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.parsed_cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=[
            "Content-Type",
            "Authorization",
            "X-Sentinel-Signature",
            "X-Webhook-Secret",
        ],
    )
    app.add_middleware(ApiPrefixMiddleware, prefix="/api/sentinel")
    app.add_middleware(RequestSizeLimitMiddleware, max_body_bytes=cfg.max_request_body_bytes)
    app.state.settings = cfg
    app.state.store = store
    app.state.broker = broker
    app.state.dedup = dedup
    app.state.agent = agent
    app.state.aws_orchestrator = aws_orchestrator
    app.state.tasks = active_tasks

    def _schedule_investigation(incident_id: str) -> None:
        async def _run_and_notify() -> IncidentRecord:
            rec = await agent.investigate(incident_id)
            if rec.report is not None:
                aws_orchestrator.sync_incident_best_effort(
                    incident_id=rec.incident_id,
                    service=rec.service,
                    alert_name=rec.alert_name,
                    status=rec.status,
                    severity=rec.report.severity,
                    root_cause_category=rec.report.root_cause_category,
                    confidence=rec.report.confidence,
                    mttr_seconds=max(0.0, rec.duration_ms / 1000.0),
                )
            if notifications.slack_configured:
                await notifications.notify_slack(rec, "investigation_completed")
            if (
                notifications.pagerduty_configured
                and rec.report is not None
                and not rec.report.is_false_positive
            ):
                await notifications.notify_pagerduty(rec, "trigger")
            return rec

        task: asyncio.Task[IncidentRecord] = asyncio.create_task(_run_and_notify())
        active_tasks.add(task)
        task.add_done_callback(active_tasks.discard)

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "service": "sentinel-agent",
            "llm_provider": cfg.llm_provider,
            "llm_model": cfg.llm_model,
            "demo_mode": cfg.demo_mode,
        }

    @app.get("/ready")
    async def ready() -> JSONResponse:
        if store.ping():
            return JSONResponse(status_code=200, content={"status": "ready", "database": "ok"})
        return JSONResponse(status_code=503, content={"status": "unavailable", "database": "error"})

    @app.get("/auth/session", response_model=AuthSessionStatus)
    async def get_auth_session(request: Request) -> AuthSessionStatus:
        is_auth, actor = resolve_operator_identity(request, cfg)
        return AuthSessionStatus(
            authenticated=is_auth,
            role="operator" if is_auth else "public_demo",
            actor=actor,
            demo_mode=cfg.demo_mode,
            auth_enforced=cfg.is_auth_enforced,
            operator_login_enabled=bool(cfg.operator_auth_token.strip()),
            environment=cfg.environment,
        )

    @app.post("/auth/login", response_model=AuthSessionStatus)
    async def login_operator(
        payload: AuthLoginRequest,
        request: Request,
        response: Response,
    ) -> AuthSessionStatus:
        expected = cfg.operator_auth_token.strip()
        if not expected:
            raise HTTPException(
                status_code=403,
                detail="Operator login disabled because OPERATOR_AUTH_TOKEN is not configured.",
            )
        if not hmac.compare_digest(payload.token.strip(), expected):
            log_structured_audit(
                event_type="operator_login_failed",
                actor=payload.actor,
                role="public_demo",
                request=request,
                status_code=401,
                cfg=cfg,
                detail="Invalid operator token submitted.",
            )
            raise HTTPException(status_code=401, detail="Invalid operator credentials.")

        cookie_val = sign_operator_session_cookie(actor=payload.actor, cfg=cfg)
        is_https = (
            cfg.cookie_secure
            or request.url.scheme == "https"
            or request.headers.get("x-forwarded-proto", "").lower() == "https"
        )
        response.set_cookie(
            key=OPERATOR_COOKIE_NAME,
            value=cookie_val,
            max_age=cfg.session_ttl_seconds,
            httponly=True,
            samesite="lax",
            secure=is_https,
            path="/",
        )
        log_structured_audit(
            event_type="operator_login_succeeded",
            actor=payload.actor,
            role="operator",
            request=request,
            status_code=200,
            cfg=cfg,
            detail="Issued signed HttpOnly operator session cookie.",
        )
        return AuthSessionStatus(
            authenticated=True,
            role="operator",
            actor=payload.actor,
            demo_mode=cfg.demo_mode,
            auth_enforced=cfg.is_auth_enforced,
            operator_login_enabled=True,
            environment=cfg.environment,
        )

    @app.post("/auth/logout")
    async def logout_operator(request: Request, response: Response) -> dict[str, str]:
        _, actor = resolve_operator_identity(request, cfg)
        response.delete_cookie(key=OPERATOR_COOKIE_NAME, path="/")
        log_structured_audit(
            event_type="operator_logout",
            actor=actor,
            role="public_demo",
            request=request,
            status_code=200,
            cfg=cfg,
            detail="Cleared operator session cookie.",
        )
        return {"status": "logged_out"}

    @app.get("/demo/scenarios", response_model=list[DemoScenarioSpec])
    async def get_demo_scenarios() -> list[DemoScenarioSpec]:
        return list_demo_scenarios()

    @app.post("/demo/incidents/{scenario_id}/trigger")
    async def trigger_demo_incident(scenario_id: str, request: Request) -> Any:
        if not cfg.demo_mode and cfg.environment == "prod":
            raise HTTPException(status_code=403, detail="DEMO_MODE is disabled.")
        try:
            rec = await simulate_demo_investigation(
                scenario_id=scenario_id,
                store=store,
                broker=broker,
                step_delay_seconds=0.25 if cfg.demo_mode else 0.05,
                background_tasks=demo_tasks,
                max_demo_incidents=cfg.max_demo_incidents,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        log_structured_audit(
            event_type="demo_incident_triggered",
            actor="public-demo-visitor",
            role="public_demo",
            request=request,
            status_code=202,
            cfg=cfg,
            incident_id=rec.incident_id,
            detail=f"Triggered predefined demo scenario '{scenario_id}'.",
        )
        return JSONResponse(
            status_code=202,
            content={
                "status": "accepted",
                "incident_id": rec.incident_id,
                "scenario_id": scenario_id,
                "is_simulated": True,
            },
        )

    @app.post("/demo/incidents/{incident_id}/postmortem", response_model=PostmortemRecord)
    async def generate_demo_postmortem(incident_id: str, request: Request) -> PostmortemRecord:
        if not cfg.demo_mode and cfg.environment == "prod":
            raise HTTPException(status_code=403, detail="DEMO_MODE is disabled.")
        incident = store.get_incident(incident_id)
        if incident is None:
            raise HTTPException(status_code=404, detail=f"Incident '{incident_id}' not found.")
        if not incident.is_simulated:
            raise HTTPException(
                status_code=403,
                detail=("Public demo postmortem endpoint only supports simulated demo incidents."),
            )
        pm = postmortem_generator.generate(
            incident=incident,
            audit_events=store.list_audit_events(incident_id),
            remediations=store.list_remediations(incident_id=incident_id),
            prs=store.list_github_prs(incident_id=incident_id),
            executions=[],
        )
        store.save_postmortem(pm)
        log_structured_audit(
            event_type="demo_postmortem_generated",
            actor="public-demo-visitor",
            role="public_demo",
            request=request,
            status_code=200,
            cfg=cfg,
            incident_id=incident_id,
            detail=f"Generated simulated demo postmortem {pm.postmortem_id}.",
        )
        return pm

    @app.post("/webhooks/alertmanager")
    async def ingest_alertmanager(payload: AlertmanagerWebhookPayload, request: Request) -> Any:
        raw_body = await request.body()
        is_op, _ = resolve_operator_identity(request, cfg)
        sig_ok = verify_webhook_secret_or_hmac(
            configured_secret=cfg.alertmanager_webhook_secret,
            signature_header=request.headers.get("X-Sentinel-Signature", ""),
            token_header=request.headers.get("X-Webhook-Secret", ""),
            raw_body=raw_body,
            required=cfg.is_auth_enforced or bool(cfg.alertmanager_webhook_secret.strip()),
        )
        if not sig_ok and not (cfg.is_auth_enforced and is_op and cfg.operator_auth_token.strip()):
            raise HTTPException(
                status_code=401, detail="Invalid or missing Alertmanager webhook signature."
            )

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
                resolved_rec = store.get_incident(existing_id)
                if resolved_rec is not None:
                    if notifications.pagerduty_configured:
                        await notifications.notify_pagerduty(resolved_rec, "resolve")
                    if notifications.slack_configured:
                        await notifications.notify_slack(resolved_rec, "incident_resolved")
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

    @app.post("/webhooks/test-failure")
    async def ingest_test_failure(payload: RunnerFailureWebhookPayload, request: Request) -> Any:
        """Ingest a CI or test-runner failure distinctly from Prometheus alerts."""
        raw_body = await request.body()
        is_op, _ = resolve_operator_identity(request, cfg)
        sig_ok = verify_webhook_secret_or_hmac(
            configured_secret=cfg.test_failure_webhook_secret,
            signature_header=request.headers.get("X-Sentinel-Signature", ""),
            token_header=request.headers.get("X-Webhook-Secret", ""),
            raw_body=raw_body,
            required=cfg.is_auth_enforced or bool(cfg.test_failure_webhook_secret.strip()),
        )
        if not sig_ok and not (cfg.is_auth_enforced and is_op and cfg.operator_auth_token.strip()):
            raise HTTPException(
                status_code=401, detail="Invalid or missing test-failure webhook signature."
            )

        tf = payload.failure
        fp = (payload.fingerprint or "").strip()
        if not fp:
            raw_key = (
                f"test|{payload.service}|{tf.runner}|{tf.test_file}|{tf.test_name}|{tf.commit_sha}"
            )
            fp = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:16]

        alert_name = f"TestFailure:{tf.runner}:{tf.test_file or tf.command}"
        candidate_id = f"inc-{uuid.uuid4().hex[:10]}"
        coalesced, active_id = dedup.register_or_coalesce(fp, candidate_id)
        if coalesced:
            updated = store.increment_occurrence(active_id)
            occ = updated.occurrence_count if updated else 1
            store.append_audit_event(
                incident_id=active_id,
                actor="sentinel-dedup",
                action="dedup_coalesced",
                detail=f"Coalesced test failure '{alert_name}' (occurrence #{occ}).",
            )
            return JSONResponse(
                status_code=200,
                content={
                    "status": "deduplicated",
                    "source_type": "test_runner",
                    "incident_id": active_id,
                    "fingerprint": fp,
                    "occurrence_count": occ,
                },
            )

        record = IncidentRecord(
            incident_id=active_id,
            fingerprint=fp,
            alert_name=alert_name,
            service=payload.service,
            status="pending",
            occurrence_count=1,
            alerts=[],
            source_type="test_runner",
            test_failure=tf,
        )
        store.create_incident(record)
        store.append_audit_event(
            incident_id=active_id,
            actor="test-runner",
            action="test_failure_ingested",
            detail=json.dumps(
                {
                    "source_type": "test_runner",
                    "runner": tf.runner,
                    "command": tf.command,
                    "test_file": tf.test_file,
                    "test_name": tf.test_name,
                    "branch": tf.branch,
                    "commit_sha": tf.commit_sha,
                }
            ),
        )
        _schedule_investigation(active_id)
        return JSONResponse(
            status_code=202,
            content={
                "status": "accepted",
                "source_type": "test_runner",
                "incident_id": active_id,
                "fingerprint": fp,
                "alert_name": alert_name,
                "service": payload.service,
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
        request: Request,
    ) -> IncidentDetailResponse:
        op_actor = require_operator(request, cfg)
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
        log_structured_audit(
            event_type="incident_approved",
            actor=op_actor,
            role="operator",
            request=request,
            status_code=200,
            cfg=cfg,
            incident_id=incident_id,
            detail=f"Approved incident by {decision.actor}",
        )
        if notifications.pagerduty_configured:
            await notifications.notify_pagerduty(record, "acknowledge")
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
        request: Request,
    ) -> IncidentDetailResponse:
        op_actor = require_operator(request, cfg)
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
        log_structured_audit(
            event_type="incident_rejected",
            actor=op_actor,
            role="operator",
            request=request,
            status_code=200,
            cfg=cfg,
            incident_id=incident_id,
            detail=f"Rejected incident by {decision.actor}",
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

    @app.post("/incidents/analyze", response_model=IncidentDetailResponse)
    async def analyze_custom_incident(
        payload: CustomTriageRequest,
        request: Request,
    ) -> IncidentDetailResponse:
        """Analyze user-supplied logs/traces against an optional custom GitHub repo or path."""
        op_actor = require_operator(request, cfg)
        validated_repo_url = ""
        if payload.repo_url and payload.repo_url.strip():
            try:
                validated_repo_url = validate_github_repo_url(payload.repo_url)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

        validated_repo_path = ""
        if payload.repo_path and payload.repo_path.strip():
            resolved = Path(payload.repo_path.strip()).expanduser().resolve()
            if not resolved.exists() or not resolved.is_dir():
                raise HTTPException(
                    status_code=400,
                    detail="Target local repository path does not exist or is not a directory.",
                )
            validated_repo_path = str(resolved)

        clean_file_path = ""
        if payload.file_path and payload.file_path.strip():
            raw_fp = payload.file_path.strip().replace("\\", "/")
            if (
                "\x00" in raw_fp
                or raw_fp.startswith("/")
                or ":" in raw_fp
                or ".." in raw_fp.split("/")
            ):
                raise HTTPException(status_code=400, detail="Invalid relative file_path.")
            clean_file_path = raw_fp

        injection_hits = detect_injection_attempts(payload.logs_or_trace)
        sanitized_logs = sanitize_untrusted_text(payload.logs_or_trace, max_len=16000)
        warnings: list[str] = []
        if injection_hits:
            warnings.append(
                f"Prompt-injection patterns redacted ({len(injection_hits)} match(es))."
            )

        category, action, remediation_summary, diff_hint = _classify_custom_logs(
            sanitized_logs, clean_file_path or "runtime-logs"
        )
        incident_id = f"inc-custom-{uuid.uuid4().hex[:8]}"
        repo_label = validated_repo_url or validated_repo_path or str(cfg.effective_repo_root)
        cited_target = clean_file_path or "runtime-logs"
        digest_source = f"{payload.service}:{payload.title}:{sanitized_logs[:1000]}"
        fingerprint = f"custom-{hashlib.sha256(digest_source.encode('utf-8')).hexdigest()[:16]}"

        report = IncidentReport(
            incident_id=incident_id,
            root_cause_category=category,
            severity=payload.severity,
            is_false_positive=False,
            affected_service=payload.service.strip(),
            title=payload.title.strip(),
            summary=(
                f"Analyzed custom log payload for '{payload.service.strip()}' "
                f"against {repo_label}. Classified pattern: {category}."
            ),
            root_cause_explanation=(
                f"Matched {category} telemetry signatures inside the submitted logs/trace "
                f"(target: {cited_target}). First diagnostic line: "
                f"{sanitized_logs.splitlines()[0][:180] if sanitized_logs.splitlines() else 'N/A'}"
            ),
            confidence=0.84 if category != "unknown" else 0.58,
            cited_trace_ids=[],
            cited_files=[cited_target],
            runbook_used=f"runbook/{category}.md",
            evidence=[
                EvidenceCitation(
                    kind="trace",
                    source="custom_log_payload",
                    reference=cited_target,
                    summary=sanitized_logs[:240],
                )
            ],
            remediation_summary=remediation_summary,
            remediation_diff=diff_hint,
            recommended_action=action,
            grounding_score=0.9 if clean_file_path else 0.78,
            grounding_issues=(
                [] if clean_file_path else ["Using log-only context (no file attached)."]
            ),
        )

        record = IncidentRecord(
            incident_id=incident_id,
            fingerprint=fingerprint,
            alert_name=payload.title.strip(),
            service=payload.service.strip(),
            status="awaiting_approval",
            occurrence_count=1,
            alerts=[
                AlertItem(
                    status="firing",
                    labels={
                        "alertname": payload.title.strip(),
                        "service": payload.service.strip(),
                        "severity": payload.severity,
                        "repo": repo_label,
                    },
                    annotations={"summary": payload.title.strip()},
                )
            ],
            tool_traces=[],
            report=report,
            warnings=warnings,
            source_type="alertmanager",
            is_simulated=False,
        )
        saved = store.create_incident(record)
        store.append_audit_event(
            incident_id=saved.incident_id,
            actor=op_actor,
            action="incident.analyzed",
            detail=f"Custom triage for {saved.service} ({category}) targeting {repo_label}",
        )
        if broker is not None:
            broker.publish(
                saved.incident_id,
                "incident.analyzed",
                {"incident_id": saved.incident_id, "category": category, "service": saved.service},
            )
        return IncidentDetailResponse(
            incident=saved,
            jaeger_trace_urls={},
            audit_events=store.list_audit_events(saved.incident_id),
        )

    @app.post("/incidents/{incident_id}/remediate", response_model=RemediationProposal)
    async def remediate_incident(
        incident_id: str,
        request: Request,
        payload: RemediationRequest | None = None,
    ) -> RemediationProposal:
        op_actor = require_operator(request, cfg)
        record = store.get_incident(incident_id)
        if record is None:
            raise HTTPException(status_code=404, detail=f"Incident '{incident_id}' not found.")
        req = payload or RemediationRequest()
        try:
            proposal = await asyncio.to_thread(
                remediation_engine.propose_remediation,
                record,
                req.remediation_type,
                repo_path=req.repo_path,
                repo_url=req.repo_url,
            )
        except ValueError as exc:
            msg = str(exc)
            lowered = msg.lower()
            bad_repo_tokens = ("github", "repository path", "invalid", "must point")
            status_code = 400 if any(tok in lowered for tok in bad_repo_tokens) else 409
            raise HTTPException(status_code=status_code, detail=msg) from exc

        store.save_remediation(proposal)
        store.append_audit_event(
            incident_id=incident_id,
            actor="remediation-engine",
            action="remediation_proposed",
            detail=json.dumps(
                {
                    "proposal_id": proposal.proposal_id,
                    "remediation_type": proposal.remediation_type,
                    "validation_passed": proposal.validation_passed,
                    "proposal_hash": proposal.proposal_hash,
                }
            ),
        )
        log_structured_audit(
            event_type="remediation_proposed",
            actor=op_actor,
            role="operator",
            request=request,
            status_code=200,
            cfg=cfg,
            incident_id=incident_id,
            detail=f"Proposed {proposal.proposal_id} ({proposal.remediation_type})",
        )
        broker.publish(
            incident_id,
            "remediation_proposed",
            proposal.model_dump(mode="json"),
        )
        if notifications.slack_configured and proposal.validation_passed:
            await notifications.notify_slack(
                record,
                "remediation_ready",
                proposal=proposal,
                idempotency_suffix=proposal.proposal_id,
            )
        return proposal

    @app.get("/remediations", response_model=list[RemediationProposal])
    async def list_remediations(
        incident_id: str | None = None,
        limit: int = Query(default=50, ge=1, le=200),
    ) -> list[RemediationProposal]:
        return store.list_remediations(incident_id=incident_id, limit=limit)

    @app.get("/incidents/{incident_id}/remediation", response_model=RemediationProposal)
    async def get_incident_remediation(incident_id: str) -> RemediationProposal:
        proposal = store.get_latest_remediation_for_incident(incident_id)
        if proposal is None:
            raise HTTPException(
                status_code=404,
                detail=f"No remediation proposal found for incident '{incident_id}'.",
            )
        return proposal

    @app.post("/remediations/{proposal_id}/approve", response_model=RemediationProposal)
    async def approve_remediation(
        proposal_id: str,
        decision: RemediationDecisionRequest,
        request: Request,
    ) -> RemediationProposal:
        op_actor = require_operator(request, cfg)
        try:
            updated = store.decide_remediation(proposal_id, decision, approved=True)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        broker.publish(updated.incident_id, "remediation_updated", updated.model_dump(mode="json"))
        log_structured_audit(
            event_type="remediation_approved",
            actor=op_actor,
            role="operator",
            request=request,
            status_code=200,
            cfg=cfg,
            incident_id=updated.incident_id,
            detail=f"Approved proposal {proposal_id}",
        )
        return updated

    @app.post("/remediations/{proposal_id}/reject", response_model=RemediationProposal)
    async def reject_remediation(
        proposal_id: str,
        decision: RemediationDecisionRequest,
        request: Request,
    ) -> RemediationProposal:
        op_actor = require_operator(request, cfg)
        try:
            updated = store.decide_remediation(proposal_id, decision, approved=False)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        broker.publish(updated.incident_id, "remediation_updated", updated.model_dump(mode="json"))
        log_structured_audit(
            event_type="remediation_rejected",
            actor=op_actor,
            role="operator",
            request=request,
            status_code=200,
            cfg=cfg,
            incident_id=updated.incident_id,
            detail=f"Rejected proposal {proposal_id}",
        )
        return updated

    app.include_router(
        build_integrations_router(
            settings=cfg,
            store=store,
            broker=broker,
            github_client=github_client,
            notifications=notifications,
        )
    )
    app.include_router(
        build_execution_router(
            settings=cfg,
            store=store,
            broker=broker,
            notifications=notifications,
            executor_client=executor_client,
        )
    )
    app.include_router(
        build_postmortems_router(
            settings=cfg,
            store=store,
            generator=postmortem_generator,
        )
    )
    app.include_router(
        build_aws_router(
            settings=cfg,
            aws_orchestrator=aws_orchestrator,
        )
    )

    @app.get("/evals/benchmarks")
    async def get_benchmark_report() -> dict[str, Any]:
        bench_path = Path(cfg.benchmark_report_path)
        if not bench_path.exists():
            return {"status": "not_run_yet", "scenario_count": 0, "models": []}
        data = json.loads(bench_path.read_text(encoding="utf-8"))
        return dict(data) if isinstance(data, dict) else {"status": "invalid_report", "models": []}

    @app.get("/evals/history")
    async def get_benchmark_history() -> list[dict[str, Any]]:
        hist_path = Path(cfg.benchmark_report_path).parent / "benchmark_history.json"
        if not hist_path.exists():
            return []
        data = json.loads(hist_path.read_text(encoding="utf-8"))
        return list(data) if isinstance(data, list) else []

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
