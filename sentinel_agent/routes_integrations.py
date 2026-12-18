from __future__ import annotations

import json
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from sentinel_agent.config import Settings
from sentinel_agent.integrations.github_pr import GitHubPRClient
from sentinel_agent.integrations.notifications import (
    NotificationService,
    verify_pagerduty_signature,
    verify_slack_signature,
)
from sentinel_agent.schemas import (
    CreateDraftPRRequest,
    GitHubPRRecord,
    IntegrationsStatusResponse,
    NotificationDelivery,
)
from sentinel_agent.security import log_structured_audit, require_operator
from sentinel_agent.store import EventBroker, IncidentStore


def _resolve_pr_target_repo(req: CreateDraftPRRequest, settings: Settings) -> str:
    allowed_list = [r.strip() for r in settings.github_allowed_repos.split(",") if r.strip()]
    target_repo = (req.repo or (allowed_list[0] if allowed_list else "")).strip()
    if not target_repo:
        raise HTTPException(
            status_code=400,
            detail="Repository slug is required (pass 'repo' or configure GITHUB_ALLOWED_REPOS).",
        )
    return target_repo


def _record_pr_persistence(
    *,
    store: IncidentStore,
    broker: EventBroker,
    settings: Settings,
    request: Request,
    op_actor: str,
    proposal: Any,
    incident: Any,
    pr: GitHubPRRecord,
    actor: str,
) -> None:
    proposal.status = "pr_opened"
    store.save_remediation(proposal)
    store.save_github_pr(pr)
    store.append_audit_event(
        incident_id=incident.incident_id,
        actor=actor,
        action="github_draft_pr_created",
        detail=json.dumps(
            {
                "proposal_id": proposal.proposal_id,
                "pr_number": pr.pr_number,
                "pr_url": pr.pr_url,
                "branch": pr.branch,
                "commit_sha": pr.commit_sha,
            }
        ),
    )
    log_structured_audit(
        event_type="github_draft_pr_created",
        actor=op_actor,
        role="operator",
        request=request,
        status_code=200,
        cfg=settings,
        incident_id=incident.incident_id,
        detail=f"Opened draft PR #{pr.pr_number} on {pr.repo} ({pr.branch})",
    )
    broker.publish(incident.incident_id, "github_pr_created", pr.model_dump(mode="json"))


def _record_pagerduty_event(
    store: IncidentStore,
    incident_id: str,
    actor: str,
    event_type: str,
    event_id: Any,
) -> None:
    if not incident_id or store.get_incident(incident_id) is None:
        return
    store.append_audit_event(
        incident_id=incident_id,
        actor=actor,
        action=f"pagerduty_{event_type}",
        detail=json.dumps({"event_type": event_type, "source": "pagerduty_webhook"}),
    )
    store.save_delivery(
        NotificationDelivery(
            delivery_id=f"dlv-{uuid.uuid4().hex[:10]}",
            incident_id=incident_id,
            channel="pagerduty",
            event_type=event_type,
            idempotency_key=f"pd-in:{event_id or uuid.uuid4().hex[:12]}",
            status="received",
            attempts=1,
            detail=f"Synced PagerDuty event {event_type}",
        )
    )


def build_integrations_router(
    *,
    settings: Settings,
    store: IncidentStore,
    broker: EventBroker,
    github_client: GitHubPRClient,
    notifications: NotificationService,
) -> APIRouter:
    """Create FastAPI router for GitHub Draft PR, Slack, and PagerDuty integrations."""
    router = APIRouter()

    @router.post("/remediations/{proposal_id}/github-pr", response_model=GitHubPRRecord)
    async def create_github_draft_pr(
        proposal_id: str,
        request: Request,
        payload: CreateDraftPRRequest | None = None,
    ) -> GitHubPRRecord:
        op_actor = require_operator(request, settings)
        proposal = store.get_remediation(proposal_id)
        if proposal is None:
            raise HTTPException(
                status_code=404, detail=f"Remediation proposal '{proposal_id}' not found."
            )
        incident = store.get_incident(proposal.incident_id)
        if incident is None:
            raise HTTPException(
                status_code=404, detail=f"Incident '{proposal.incident_id}' not found."
            )

        req = payload or CreateDraftPRRequest()
        target_repo = _resolve_pr_target_repo(req, settings)
        try:
            pr = await github_client.create_draft_pr(
                incident=incident,
                proposal=proposal,
                repo=target_repo,
                base_branch=req.base_branch,
                head_branch=req.head_branch,
                actor=req.actor,
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

        _record_pr_persistence(
            store=store,
            broker=broker,
            settings=settings,
            request=request,
            op_actor=op_actor,
            proposal=proposal,
            incident=incident,
            pr=pr,
            actor=req.actor,
        )
        if notifications.slack_configured:
            await notifications.notify_slack(
                incident, "pr_opened", proposal=proposal, pr=pr, idempotency_suffix=pr.pr_id
            )
        return pr

    @router.get("/github/prs", response_model=list[GitHubPRRecord])
    async def list_github_prs(
        incident_id: str | None = None,
        limit: int = Query(default=50, ge=1, le=200),
    ) -> list[GitHubPRRecord]:
        return store.list_github_prs(incident_id=incident_id, limit=limit)

    @router.get("/integrations/status", response_model=IntegrationsStatusResponse)
    async def integrations_status() -> IntegrationsStatusResponse:
        items = notifications.get_integration_statuses(
            github_configured=github_client.is_configured,
            github_mode=github_client.auth_mode,
        )
        return IntegrationsStatusResponse(
            integrations=items,
            recent_deliveries=store.list_deliveries(limit=30),
        )

    @router.get("/integrations/deliveries", response_model=list[NotificationDelivery])
    async def list_deliveries(
        request: Request,
        incident_id: str | None = None,
        limit: int = Query(default=50, ge=1, le=200),
    ) -> list[NotificationDelivery]:
        require_operator(request, settings)
        return store.list_deliveries(incident_id=incident_id, limit=limit)

    @router.post("/integrations/slack/events")
    async def receive_slack_event(request: Request) -> dict[str, Any]:
        raw_body = await request.body()
        ts = request.headers.get("X-Slack-Request-Timestamp", "")
        sig = request.headers.get("X-Slack-Signature", "")
        if not verify_slack_signature(
            signing_secret=settings.slack_signing_secret,
            timestamp_header=ts,
            signature_header=sig,
            raw_body=raw_body,
        ):
            raise HTTPException(status_code=401, detail="Invalid or expired Slack signature.")

        data = json.loads(raw_body.decode("utf-8"))
        if data.get("type") == "url_verification":
            return {"challenge": str(data.get("challenge", ""))}

        inc_id = str(data.get("incident_id") or "")
        if inc_id and store.get_incident(inc_id) is not None:
            store.save_delivery(
                NotificationDelivery(
                    delivery_id=f"dlv-{uuid.uuid4().hex[:10]}",
                    incident_id=inc_id,
                    channel="slack",
                    event_type="slack_webhook_event",
                    idempotency_key=f"slack-in:{uuid.uuid4().hex[:12]}",
                    status="received",
                    attempts=1,
                    detail=f"Verified Slack webhook event: {data.get('type', 'callback')}",
                )
            )
        return {"ok": True}

    @router.post("/integrations/pagerduty/webhook")
    async def receive_pagerduty_webhook(request: Request) -> dict[str, Any]:
        raw_body = await request.body()
        sig = request.headers.get("X-PagerDuty-Signature", "")
        if not verify_pagerduty_signature(
            webhook_secret=settings.pagerduty_webhook_secret,
            signature_header=sig,
            raw_body=raw_body,
        ):
            raise HTTPException(status_code=401, detail="Invalid PagerDuty signature.")

        payload = json.loads(raw_body.decode("utf-8"))
        event = payload.get("event", {}) if isinstance(payload, dict) else {}
        event_type = str(event.get("event_type") or "incident.updated")
        custom = event.get("data", {}).get("custom_details", {})
        incident_id = str(custom.get("incident_id") or "")
        actor = str(event.get("agent", {}).get("summary") or "pagerduty-webhook")
        _record_pagerduty_event(store, incident_id, actor, event_type, event.get("id"))
        return {"status": "synced", "event_type": event_type, "incident_id": incident_id}

    return router
