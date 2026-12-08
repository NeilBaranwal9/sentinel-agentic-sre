from __future__ import annotations

import json
import uuid
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException, Query, Request

from remediation_executor.policy import (
    PolicyViolationError,
    compute_action_hash,
    issue_approval_token,
    verify_approval_token,
    verify_execution_policy,
)
from sentinel_agent.config import Settings
from sentinel_agent.integrations.notifications import NotificationService
from sentinel_agent.schemas import (
    ExecutionApprovalRequest,
    ExecutionAuditEvent,
    ExecutionProposalRequest,
    ExecutionRecord,
    utc_now,
)
from sentinel_agent.security import log_structured_audit, require_operator
from sentinel_agent.store import EventBroker, IncidentStore


def build_execution_router(
    *,
    settings: Settings,
    store: IncidentStore,
    broker: EventBroker,
    notifications: NotificationService,
    executor_client: httpx.AsyncClient | None = None,
) -> APIRouter:
    """Create Policy-Gated Execution Center API router delegating to remediation-executor."""
    router = APIRouter()
    allowed_repos = [r.strip() for r in settings.github_allowed_repos.split(",") if r.strip()]

    def _audit_both(
        execution: ExecutionRecord,
        actor: str,
        stage: str,
        detail: str,
    ) -> None:
        store.append_execution_audit(
            execution_id=execution.execution_id,
            incident_id=execution.incident_id,
            actor=actor,
            stage=stage,
            detail=detail,
        )
        store.append_audit_event(
            incident_id=execution.incident_id,
            actor=actor,
            action=f"execution_{stage}",
            detail=json.dumps(
                {
                    "execution_id": execution.execution_id,
                    "action_type": execution.action_type,
                    "detail": detail,
                }
            ),
        )

    @router.post("/execution/propose", response_model=ExecutionRecord)
    async def propose_execution(req: ExecutionProposalRequest, request: Request) -> ExecutionRecord:
        op_actor = require_operator(request, settings)
        incident = store.get_incident(req.incident_id)
        if incident is None:
            raise HTTPException(status_code=404, detail=f"Incident '{req.incident_id}' not found.")

        idem_key = req.idempotency_key or f"exec:{req.incident_id}:{uuid.uuid4().hex[:10]}"
        existing = store.get_execution_by_idempotency_key(idem_key)
        if existing is not None:
            return existing

        proposal_hash = ""
        if req.proposal_id:
            prop = store.get_remediation(req.proposal_id)
            if prop is None:
                raise HTTPException(
                    status_code=404, detail=f"Remediation proposal '{req.proposal_id}' not found."
                )
            proposal_hash = prop.proposal_hash

        action_hash = compute_action_hash(
            incident_id=req.incident_id,
            action_type=req.action_type,
            target_service=req.target_service,
            parameters=req.parameters,
            proposal_hash=proposal_hash,
        )
        rec = ExecutionRecord(
            execution_id=f"exe-{uuid.uuid4().hex[:10]}",
            incident_id=req.incident_id,
            proposal_id=req.proposal_id,
            action_type=req.action_type,
            target_service=req.target_service,
            parameters=req.parameters,
            proposal_hash=proposal_hash,
            action_hash=action_hash,
            idempotency_key=idem_key,
            status="pending_approval",
            dry_run=settings.executor_dry_run,
        )
        try:
            verify_execution_policy(rec, allowed_repos=allowed_repos or None)
        except PolicyViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

        store.save_execution(rec)
        _audit_both(
            rec,
            "sentinel-policy",
            "proposed",
            (
                f"Proposed {rec.action_type} targeting {rec.target_service} "
                f"(action_hash={action_hash})"
            ),
        )
        broker.publish(rec.incident_id, "execution_proposed", rec.model_dump(mode="json"))
        log_structured_audit(
            event_type="execution_proposed",
            actor=op_actor,
            role="operator",
            request=request,
            status_code=200,
            cfg=settings,
            incident_id=rec.incident_id,
            detail=f"Proposed execution {rec.execution_id} ({rec.action_type})",
        )
        return rec

    @router.post("/execution/{execution_id}/approve", response_model=ExecutionRecord)
    async def approve_execution(
        execution_id: str,
        decision: ExecutionApprovalRequest,
        request: Request,
    ) -> ExecutionRecord:
        op_actor = require_operator(request, settings)
        rec = store.get_execution(execution_id)
        if rec is None:
            raise HTTPException(status_code=404, detail=f"Execution '{execution_id}' not found.")
        if rec.status in ("rejected", "verified", "verification_failed", "halted"):
            raise HTTPException(
                status_code=409,
                detail=f"Execution '{execution_id}' cannot be approved from '{rec.status}'.",
            )
        if decision.expected_action_hash and decision.expected_action_hash != rec.action_hash:
            raise HTTPException(
                status_code=409,
                detail="Action hash mismatch: execution parameters were altered before approval.",
            )

        ttl = min(decision.ttl_seconds, settings.executor_approval_ttl_seconds)
        token = issue_approval_token(
            execution=rec,
            actor=decision.actor,
            reason=decision.reason,
            ttl_seconds=ttl,
            shared_secret=settings.executor_shared_secret,
        )
        rec.approval = token
        rec.status = "approved"
        store.save_execution(rec)
        _audit_both(
            rec,
            decision.actor,
            "approved",
            f"Signed approval {token.approval_id} expires={token.expires_at.isoformat()} "
            f"reason={decision.reason}",
        )
        broker.publish(rec.incident_id, "execution_updated", rec.model_dump(mode="json"))
        log_structured_audit(
            event_type="execution_approved",
            actor=op_actor,
            role="operator",
            request=request,
            status_code=200,
            cfg=settings,
            incident_id=rec.incident_id,
            detail=f"Execution {execution_id} approved ({rec.action_type} on {rec.target_service})",
        )
        return rec

    @router.post("/execution/{execution_id}/reject", response_model=ExecutionRecord)
    async def reject_execution(
        execution_id: str,
        decision: ExecutionApprovalRequest,
        request: Request,
    ) -> ExecutionRecord:
        require_operator(request, settings)
        rec = store.get_execution(execution_id)
        if rec is None:
            raise HTTPException(status_code=404, detail=f"Execution '{execution_id}' not found.")
        if rec.status in ("verified", "executing"):
            raise HTTPException(
                status_code=409, detail=f"Execution '{execution_id}' is already {rec.status}."
            )
        rec.status = "rejected"
        store.save_execution(rec)
        _audit_both(rec, decision.actor, "rejected", f"Rejected: {decision.reason}")
        broker.publish(rec.incident_id, "execution_updated", rec.model_dump(mode="json"))
        return rec

    @router.post("/execution/{execution_id}/execute", response_model=ExecutionRecord)
    async def run_approved_execution(execution_id: str, request: Request) -> ExecutionRecord:
        op_actor = require_operator(request, settings)
        rec = store.get_execution(execution_id)
        if rec is None:
            raise HTTPException(status_code=404, detail=f"Execution '{execution_id}' not found.")

        if rec.status in ("verified", "verification_failed", "halted"):
            if rec.status == "verified":
                return rec
            raise HTTPException(
                status_code=409, detail=f"Execution '{execution_id}' is in terminal '{rec.status}'."
            )

        # Auto-stop guard: if an earlier execution on this incident failed verification, halt!
        prior = store.list_executions(incident_id=rec.incident_id, limit=50)
        failed_prior = next((x for x in prior if x.status == "verification_failed"), None)
        if failed_prior is not None and failed_prior.execution_id != rec.execution_id:
            rec.status = "halted"
            rec.halted_reason = (
                f"Automatically halted: prior action {failed_prior.execution_id} failed "
                "post-action verification."
            )
            store.save_execution(rec)
            _audit_both(rec, "policy-engine", "halted", rec.halted_reason)
            raise HTTPException(status_code=409, detail=rec.halted_reason)

        # Verify proposal has not changed after approval
        if rec.proposal_id:
            latest_prop = store.get_remediation(rec.proposal_id)
            if latest_prop is None or latest_prop.proposal_hash != rec.proposal_hash:
                raise HTTPException(
                    status_code=409,
                    detail="Remediation proposal modified after approval; execution blocked.",
                )

        actor = rec.approval.actor if rec.approval else "unknown"
        try:
            verify_execution_policy(rec, allowed_repos=allowed_repos or None)
            verify_approval_token(
                execution=rec,
                token=rec.approval,
                shared_secret=settings.executor_shared_secret,
            )
            assert rec.approval is not None
            if not store.consume_approval_nonce(rec.approval.nonce, rec.execution_id):
                raise PolicyViolationError(
                    f"Approval replay detected for nonce '{rec.approval.nonce}'."
                )
        except PolicyViolationError as exc:
            _audit_both(rec, actor, "policy_blocked", str(exc))
            raise HTTPException(status_code=403, detail=str(exc)) from exc

        rec.status = "executing"
        store.save_execution(rec)
        payload = {
            "execution": rec.model_dump(mode="json"),
            "dry_run": settings.executor_dry_run,
            "timeout_seconds": settings.executor_timeout_seconds,
        }
        headers = {"X-Executor-Secret": settings.executor_shared_secret}
        exec_url = f"{settings.executor_url.rstrip('/')}/execute"

        try:
            if executor_client is not None:
                resp = await executor_client.post(exec_url, json=payload, headers=headers)
            else:
                async with httpx.AsyncClient(
                    timeout=settings.executor_timeout_seconds + 5.0
                ) as client:
                    resp = await client.post(exec_url, json=payload, headers=headers)
            resp.raise_for_status()
            body: dict[str, Any] = resp.json()
        except httpx.HTTPError as exc:
            rec.status = "failed"
            rec.verification_passed = False
            rec.verification_detail = f"Executor transport error: {exc}"
            rec.executed_at = utc_now()
            store.save_execution(rec)
            _audit_both(rec, actor, "failed", rec.verification_detail)
            raise HTTPException(status_code=502, detail=rec.verification_detail) from exc

        rec.dry_run = bool(body.get("dry_run", settings.executor_dry_run))
        rec.execution_output = str(body.get("output", ""))
        rec.verification_passed = bool(body.get("verification_passed", False))
        rec.verification_detail = str(body.get("verification_detail", ""))
        rec.executed_at = utc_now()
        raw_status = str(body.get("status", "failed"))
        if raw_status == "verified":
            rec.status = "verified"
        elif raw_status == "verification_failed":
            rec.status = "verification_failed"
            rec.halted_reason = "Post-action verification failed; halted further remediation."
        else:
            rec.status = "failed"

        store.save_execution(rec)
        _audit_both(
            rec,
            actor,
            rec.status,
            f"output={rec.execution_output} | verification={rec.verification_detail}",
        )
        broker.publish(rec.incident_id, "execution_completed", rec.model_dump(mode="json"))

        inc = store.get_incident(rec.incident_id)
        if inc is not None and rec.status == "verified":
            if notifications.slack_configured:
                await notifications.notify_slack(
                    inc, "incident_resolved", idempotency_suffix=rec.execution_id
                )
            if notifications.pagerduty_configured:
                await notifications.notify_pagerduty(
                    inc, "resolve", idempotency_suffix=rec.execution_id
                )

        log_structured_audit(
            event_type="execution_executed",
            actor=op_actor,
            role="operator",
            request=request,
            status_code=200,
            cfg=settings,
            incident_id=rec.incident_id,
            detail=f"Execution {execution_id} status={rec.status} dry_run={rec.dry_run}",
        )
        return rec

    @router.get("/executions", response_model=list[ExecutionRecord])
    async def list_executions(
        request: Request,
        incident_id: str | None = None,
        limit: int = Query(default=50, ge=1, le=200),
    ) -> list[ExecutionRecord]:
        require_operator(request, settings)
        return store.list_executions(incident_id=incident_id, limit=limit)

    @router.get("/executions/{execution_id}", response_model=ExecutionRecord)
    async def get_execution(execution_id: str, request: Request) -> ExecutionRecord:
        require_operator(request, settings)
        rec = store.get_execution(execution_id)
        if rec is None:
            raise HTTPException(status_code=404, detail=f"Execution '{execution_id}' not found.")
        return rec

    @router.get("/executions/{execution_id}/audit", response_model=list[ExecutionAuditEvent])
    async def get_execution_audit(execution_id: str, request: Request) -> list[ExecutionAuditEvent]:
        require_operator(request, settings)
        if store.get_execution(execution_id) is None:
            raise HTTPException(status_code=404, detail=f"Execution '{execution_id}' not found.")
        return store.list_execution_audit(execution_id)

    @router.get("/execution/k8s/state")
    async def get_executor_k8s_state(request: Request) -> dict[str, Any]:
        require_operator(request, settings)
        url = f"{settings.executor_url.rstrip('/')}/k8s/state"
        try:
            if executor_client is not None:
                resp = await executor_client.get(url)
            else:
                async with httpx.AsyncClient(timeout=5.0) as client:
                    resp = await client.get(url)
            resp.raise_for_status()
            data: dict[str, Any] = resp.json()
            return data
        except httpx.HTTPError as exc:
            return {"mode": "unavailable", "detail": str(exc), "deployments": {}}

    return router
