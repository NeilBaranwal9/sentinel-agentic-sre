from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse

from sentinel_agent.config import Settings
from sentinel_agent.dedup import AlertDeduplicator, extract_alert_identity
from sentinel_agent.integrations import NotificationService
from sentinel_agent.remediation import RemediationEngine
from sentinel_agent.remediation.worktree import validate_github_repo_url
from sentinel_agent.sanitizer import detect_injection_attempts, sanitize_untrusted_text
from sentinel_agent.schemas import (
    AlertItem,
    AlertmanagerWebhookPayload,
    ApprovalDecisionRequest,
    AuditEvent,
    CustomTriageRequest,
    EvidenceCitation,
    IncidentDetailResponse,
    IncidentRecord,
    IncidentReport,
    IncidentSummary,
    RecommendedAction,
    RemediationDecisionRequest,
    RemediationProposal,
    RemediationRequest,
    RootCauseCategory,
    RunnerFailureWebhookPayload,
)
from sentinel_agent.security import (
    log_structured_audit,
    require_operator,
    resolve_operator_identity,
    verify_webhook_secret_or_hmac,
)
from sentinel_agent.store import EventBroker, IncidentStore


def _build_jaeger_urls(base_url: str, trace_ids: list[str]) -> dict[str, str]:
    clean_base = base_url.rstrip("/")
    return {tid: f"{clean_base}/trace/{tid}" for tid in trace_ids if tid}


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


def _authorize_webhook_or_operator(
    request: Request,
    raw_body: bytes,
    configured_secret: str,
    cfg: Settings,
    error_detail: str,
) -> None:
    is_op, _ = resolve_operator_identity(request, cfg)
    sig_ok = verify_webhook_secret_or_hmac(
        configured_secret=configured_secret,
        signature_header=request.headers.get("X-Sentinel-Signature", ""),
        token_header=request.headers.get("X-Webhook-Secret", ""),
        raw_body=raw_body,
        required=cfg.is_auth_enforced or bool(configured_secret.strip()),
    )
    if not sig_ok and not (cfg.is_auth_enforced and is_op and cfg.operator_auth_token.strip()):
        raise HTTPException(status_code=401, detail=error_detail)


def _validated_repo_url(raw: str | None) -> str:
    cleaned = (raw or "").strip()
    if not cleaned:
        return ""
    try:
        return validate_github_repo_url(cleaned)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _validated_local_repo_path(raw: str | None) -> str:
    cleaned = (raw or "").strip()
    if not cleaned:
        return ""
    resolved = Path(cleaned).expanduser().resolve()
    if not resolved.exists() or not resolved.is_dir():
        raise HTTPException(
            status_code=400,
            detail="Target local repository path does not exist or is not a directory.",
        )
    return str(resolved)


def _validated_rel_file_path(raw: str | None) -> str:
    raw_fp = (raw or "").strip().replace("\\", "/")
    if not raw_fp:
        return ""
    invalid = (
        "\x00" in raw_fp or raw_fp.startswith("/") or ":" in raw_fp or ".." in raw_fp.split("/")
    )
    if invalid:
        raise HTTPException(status_code=400, detail="Invalid relative file_path.")
    return raw_fp


def _validate_custom_targets(
    payload: CustomTriageRequest,
    cfg: Settings,
) -> tuple[str, str]:
    validated_repo_url = _validated_repo_url(payload.repo_url)
    validated_repo_path = _validated_local_repo_path(payload.repo_path)
    clean_file_path = _validated_rel_file_path(payload.file_path)
    repo_label = validated_repo_url or validated_repo_path or str(cfg.effective_repo_root)
    return repo_label, clean_file_path


def _build_custom_triage_record(
    payload: CustomTriageRequest,
    repo_label: str,
    clean_file_path: str,
    sanitized_logs: str,
    warnings: list[str],
) -> tuple[IncidentRecord, RootCauseCategory]:
    category, action, remediation_summary, diff_hint = _classify_custom_logs(
        sanitized_logs, clean_file_path or "runtime-logs"
    )
    incident_id = f"inc-custom-{uuid.uuid4().hex[:8]}"
    cited_target = clean_file_path or "runtime-logs"
    digest_source = f"{payload.service}:{payload.title}:{sanitized_logs[:1000]}"
    fingerprint = f"custom-{hashlib.sha256(digest_source.encode('utf-8')).hexdigest()[:16]}"
    first_line = sanitized_logs.splitlines()[0][:180] if sanitized_logs.splitlines() else "N/A"
    svc = payload.service.strip()
    title = payload.title.strip()

    report = IncidentReport(
        incident_id=incident_id,
        root_cause_category=category,
        severity=payload.severity,
        is_false_positive=False,
        affected_service=svc,
        title=title,
        summary=(
            f"Analyzed custom log payload for '{svc}' against {repo_label}. "
            f"Classified pattern: {category}."
        ),
        root_cause_explanation=(
            f"Matched {category} telemetry signatures inside the submitted logs/trace "
            f"(target: {cited_target}). First diagnostic line: {first_line}"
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
        grounding_issues=[] if clean_file_path else ["Using log-only context (no file attached)."],
    )
    record = IncidentRecord(
        incident_id=incident_id,
        fingerprint=fingerprint,
        alert_name=title,
        service=svc,
        status="awaiting_approval",
        occurrence_count=1,
        alerts=[
            AlertItem(
                status="firing",
                labels={
                    "alertname": title,
                    "service": svc,
                    "severity": payload.severity,
                    "repo": repo_label,
                },
                annotations={"summary": title},
            )
        ],
        tool_traces=[],
        report=report,
        warnings=warnings,
        source_type="alertmanager",
        is_simulated=False,
    )
    return record, category


def _read_json_file_or_default(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


async def _handle_resolved_alerts(
    *,
    fp: str,
    alertname: str,
    dedup: AlertDeduplicator,
    store: IncidentStore,
    notifications: NotificationService,
) -> JSONResponse:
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
        content={"status": "ignored_resolved", "fingerprint": fp, "incident_id": existing_id},
    )


def build_incidents_router(
    *,
    settings: Settings,
    store: IncidentStore,
    broker: EventBroker,
    dedup: AlertDeduplicator,
    remediation_engine: RemediationEngine,
    notifications: NotificationService,
    schedule_investigation: Callable[[str], None],
) -> APIRouter:
    """Create FastAPI router for webhooks, incidents, remediations, and eval reads."""
    cfg = settings
    router = APIRouter()

    async def _finalize_incident_decision(
        incident_id: str,
        decision: ApprovalDecisionRequest,
        request: Request,
        *,
        approved: bool,
    ) -> IncidentDetailResponse:
        op_actor = require_operator(request, cfg)
        try:
            record, _ = store.record_approval_decision(incident_id, decision, approved=approved)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

        broker.publish(
            incident_id,
            "approval_updated",
            {"status": record.status, "actor": decision.actor, "comment": decision.comment},
        )
        label = "approved" if approved else "rejected"
        log_structured_audit(
            event_type=f"incident_{label}",
            actor=op_actor,
            role="operator",
            request=request,
            status_code=200,
            cfg=cfg,
            incident_id=incident_id,
            detail=f"{label.capitalize()} incident by {decision.actor}",
        )
        if approved and notifications.pagerduty_configured:
            await notifications.notify_pagerduty(record, "acknowledge")
        trace_ids = record.report.cited_trace_ids if record.report else []
        return IncidentDetailResponse(
            incident=record,
            jaeger_trace_urls=_build_jaeger_urls(cfg.jaeger_ui_base_url, trace_ids),
            audit_events=store.list_audit_events(incident_id),
        )

    async def _finalize_remediation_decision(
        proposal_id: str,
        decision: RemediationDecisionRequest,
        request: Request,
        *,
        approved: bool,
    ) -> RemediationProposal:
        op_actor = require_operator(request, cfg)
        try:
            updated = store.decide_remediation(proposal_id, decision, approved=approved)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        broker.publish(updated.incident_id, "remediation_updated", updated.model_dump(mode="json"))
        label = "approved" if approved else "rejected"
        log_structured_audit(
            event_type=f"remediation_{label}",
            actor=op_actor,
            role="operator",
            request=request,
            status_code=200,
            cfg=cfg,
            incident_id=updated.incident_id,
            detail=f"{label.capitalize()} proposal {proposal_id}",
        )
        return updated

    @router.post("/webhooks/alertmanager")
    async def ingest_alertmanager(payload: AlertmanagerWebhookPayload, request: Request) -> Any:
        raw_body = await request.body()
        _authorize_webhook_or_operator(
            request,
            raw_body,
            cfg.alertmanager_webhook_secret,
            cfg,
            "Invalid or missing Alertmanager webhook signature.",
        )
        firing = [a for a in payload.alerts if a.status.lower() != "resolved"]
        fp, alertname, service = extract_alert_identity(payload)
        if not firing:
            return await _handle_resolved_alerts(
                fp=fp,
                alertname=alertname,
                dedup=dedup,
                store=store,
                notifications=notifications,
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
        schedule_investigation(active_id)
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

    @router.post("/webhooks/test-failure")
    async def ingest_test_failure(payload: RunnerFailureWebhookPayload, request: Request) -> Any:
        """Ingest a CI or test-runner failure distinctly from Prometheus alerts."""
        raw_body = await request.body()
        _authorize_webhook_or_operator(
            request,
            raw_body,
            cfg.test_failure_webhook_secret,
            cfg,
            "Invalid or missing test-failure webhook signature.",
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
        schedule_investigation(active_id)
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

    @router.get("/incidents", response_model=list[IncidentSummary])
    async def list_incidents(limit: int = Query(default=50, ge=1, le=200)) -> list[IncidentSummary]:
        return store.list_incidents(limit=limit)

    @router.get("/incidents/{incident_id}", response_model=IncidentDetailResponse)
    async def get_incident(incident_id: str) -> IncidentDetailResponse:
        record = store.get_incident(incident_id)
        if record is None:
            raise HTTPException(status_code=404, detail=f"Incident '{incident_id}' not found.")
        trace_ids = record.report.cited_trace_ids if record.report else []
        return IncidentDetailResponse(
            incident=record,
            jaeger_trace_urls=_build_jaeger_urls(cfg.jaeger_ui_base_url, trace_ids),
            audit_events=store.list_audit_events(incident_id),
        )

    @router.get("/incidents/{incident_id}/stream")
    async def stream_incident(incident_id: str) -> StreamingResponse:
        if store.get_incident(incident_id) is None:
            raise HTTPException(status_code=404, detail=f"Incident '{incident_id}' not found.")

        async def event_generator() -> AsyncIterator[str]:
            async for event in broker.subscribe(incident_id, replay_history=True):
                ev_type = event.get("event", "message")
                yield f"event: {ev_type}\ndata: {json.dumps(event, default=str)}\n\n"

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @router.post("/incidents/{incident_id}/approve", response_model=IncidentDetailResponse)
    async def approve_incident(
        incident_id: str,
        decision: ApprovalDecisionRequest,
        request: Request,
    ) -> IncidentDetailResponse:
        return await _finalize_incident_decision(incident_id, decision, request, approved=True)

    @router.post("/incidents/{incident_id}/reject", response_model=IncidentDetailResponse)
    async def reject_incident(
        incident_id: str,
        decision: ApprovalDecisionRequest,
        request: Request,
    ) -> IncidentDetailResponse:
        return await _finalize_incident_decision(incident_id, decision, request, approved=False)

    @router.get("/incidents/{incident_id}/audit", response_model=list[AuditEvent])
    async def get_incident_audit(incident_id: str) -> list[AuditEvent]:
        if store.get_incident(incident_id) is None:
            raise HTTPException(status_code=404, detail=f"Incident '{incident_id}' not found.")
        return store.list_audit_events(incident_id)

    @router.post("/incidents/analyze", response_model=IncidentDetailResponse)
    async def analyze_custom_incident(
        payload: CustomTriageRequest,
        request: Request,
    ) -> IncidentDetailResponse:
        """Analyze user-supplied logs/traces against an optional custom GitHub repo or path."""
        op_actor = require_operator(request, cfg)
        repo_label, clean_file_path = _validate_custom_targets(payload, cfg)
        injection_hits = detect_injection_attempts(payload.logs_or_trace)
        sanitized_logs = sanitize_untrusted_text(payload.logs_or_trace, max_len=16000)
        warnings = (
            [f"Prompt-injection patterns redacted ({len(injection_hits)} match(es))."]
            if injection_hits
            else []
        )
        record, category = _build_custom_triage_record(
            payload, repo_label, clean_file_path, sanitized_logs, warnings
        )
        saved = store.create_incident(record)
        store.append_audit_event(
            incident_id=saved.incident_id,
            actor=op_actor,
            action="incident.analyzed",
            detail=f"Custom triage for {saved.service} ({category}) targeting {repo_label}",
        )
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

    @router.post("/incidents/{incident_id}/remediate", response_model=RemediationProposal)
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
            bad_repo_tokens = ("github", "repository path", "invalid", "must point")
            status_code = 400 if any(tok in msg.lower() for tok in bad_repo_tokens) else 409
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
        broker.publish(incident_id, "remediation_proposed", proposal.model_dump(mode="json"))
        if notifications.slack_configured and proposal.validation_passed:
            await notifications.notify_slack(
                record,
                "remediation_ready",
                proposal=proposal,
                idempotency_suffix=proposal.proposal_id,
            )
        return proposal

    @router.get("/remediations", response_model=list[RemediationProposal])
    async def list_remediations(
        incident_id: str | None = None,
        limit: int = Query(default=50, ge=1, le=200),
    ) -> list[RemediationProposal]:
        return store.list_remediations(incident_id=incident_id, limit=limit)

    @router.get("/incidents/{incident_id}/remediation", response_model=RemediationProposal)
    async def get_incident_remediation(incident_id: str) -> RemediationProposal:
        proposal = store.get_latest_remediation_for_incident(incident_id)
        if proposal is None:
            raise HTTPException(
                status_code=404,
                detail=f"No remediation proposal found for incident '{incident_id}'.",
            )
        return proposal

    @router.post("/remediations/{proposal_id}/approve", response_model=RemediationProposal)
    async def approve_remediation(
        proposal_id: str,
        decision: RemediationDecisionRequest,
        request: Request,
    ) -> RemediationProposal:
        return await _finalize_remediation_decision(proposal_id, decision, request, approved=True)

    @router.post("/remediations/{proposal_id}/reject", response_model=RemediationProposal)
    async def reject_remediation(
        proposal_id: str,
        decision: RemediationDecisionRequest,
        request: Request,
    ) -> RemediationProposal:
        return await _finalize_remediation_decision(proposal_id, decision, request, approved=False)

    @router.get("/evals/benchmarks")
    async def get_benchmark_report() -> dict[str, Any]:
        data = _read_json_file_or_default(
            Path(cfg.benchmark_report_path),
            {"status": "not_run_yet", "scenario_count": 0, "models": []},
        )
        return dict(data) if isinstance(data, dict) else {"status": "invalid_report", "models": []}

    @router.get("/evals/history")
    async def get_benchmark_history() -> list[dict[str, Any]]:
        hist_path = Path(cfg.benchmark_report_path).parent / "benchmark_history.json"
        data = _read_json_file_or_default(hist_path, [])
        return list(data) if isinstance(data, list) else []

    @router.get("/evals/latest")
    async def get_latest_evals() -> dict[str, Any]:
        fallback = {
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
        data = _read_json_file_or_default(Path(cfg.eval_report_path), fallback)
        return dict(data) if isinstance(data, dict) else {"status": "invalid_report"}

    return router
