from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import time
import uuid
from typing import Any

import httpx

from sentinel_agent.config import Settings
from sentinel_agent.sanitizer import redact_secrets
from sentinel_agent.schemas import (
    DeliveryStatus,
    GitHubPRRecord,
    IncidentRecord,
    IntegrationStatusItem,
    NotificationChannel,
    NotificationDelivery,
    RemediationProposal,
    SeverityLevel,
)
from sentinel_agent.security import validate_outbound_url
from sentinel_agent.store import IncidentStore

logger = logging.getLogger("sentinel.notifications")


def map_severity_to_pagerduty(severity: SeverityLevel | str) -> str:
    """Map Sentinel severity levels onto PagerDuty Events API v2 severities."""
    normalized = str(severity).strip().lower()
    mapping = {
        "critical": "critical",
        "high": "error",
        "warning": "warning",
        "info": "info",
    }
    return mapping.get(normalized, "warning")


def verify_slack_signature(
    *,
    signing_secret: str,
    timestamp_header: str,
    signature_header: str,
    raw_body: bytes,
    now_epoch: int | None = None,
    tolerance_seconds: int = 300,
) -> bool:
    """Verify Slack v0 HMAC-SHA256 webhook signature and timestamp anti-replay window."""
    if not signing_secret or not timestamp_header or not signature_header:
        return False
    try:
        ts = int(timestamp_header)
    except ValueError:
        return False
    current = int(time.time()) if now_epoch is None else now_epoch
    if abs(current - ts) > tolerance_seconds:
        return False
    basestring = b"v0:" + str(ts).encode("ascii") + b":" + raw_body
    expected = (
        "v0=" + hmac.new(signing_secret.encode("utf-8"), basestring, hashlib.sha256).hexdigest()
    )
    return hmac.compare_digest(expected, signature_header.strip())


def verify_pagerduty_signature(
    *,
    webhook_secret: str,
    signature_header: str,
    raw_body: bytes,
) -> bool:
    """Verify PagerDuty v1 HMAC-SHA256 webhook signature."""
    if not webhook_secret or not signature_header:
        return False
    expected = (
        "v1=" + hmac.new(webhook_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    )
    candidates = [part.strip() for part in signature_header.split(",") if part.strip()]
    return any(hmac.compare_digest(expected, cand) for cand in candidates)


class NotificationService:
    """Reliable Slack and PagerDuty delivery service with backoff retry and idempotency."""

    def __init__(
        self,
        settings: Settings,
        store: IncidentStore,
        *,
        client: httpx.AsyncClient | None = None,
        retry_base_delay_seconds: float = 0.5,
    ) -> None:
        self._settings = settings
        self._store = store
        self._injected_client = client
        self._base_delay = retry_base_delay_seconds

    @property
    def slack_configured(self) -> bool:
        return bool(self._settings.slack_webhook_url.strip()) or bool(
            self._settings.slack_bot_token.strip()
        )

    @property
    def pagerduty_configured(self) -> bool:
        return bool(self._settings.pagerduty_routing_key.strip())

    async def _post_with_retry(
        self,
        url: str,
        payload: dict[str, Any],
        headers: dict[str, str] | None = None,
    ) -> tuple[bool, int, str, str]:
        attempts = 0
        max_attempts = self._settings.notification_max_retries
        secrets = self._settings.configured_secrets()
        last_err = ""
        ext_ref = ""

        try:
            validate_outbound_url(url, allow_internal_vpc=self._settings.environment != "prod")
        except (ValueError, PermissionError) as exc:
            return False, 0, "", f"Blocked unsafe webhook URL: {exc}"

        async def _send_once(client: httpx.AsyncClient) -> httpx.Response:
            return await client.post(url, json=payload, headers=headers or {})

        for attempt in range(max_attempts):
            attempts = attempt + 1
            try:
                if self._injected_client is not None:
                    resp = await _send_once(self._injected_client)
                else:
                    async with httpx.AsyncClient(timeout=10.0) as client:
                        resp = await _send_once(client)

                if 200 <= resp.status_code < 300:
                    try:
                        body = resp.json()
                        if isinstance(body, dict):
                            ext_ref = str(
                                body.get("dedup_key") or body.get("ts") or body.get("status") or ""
                            )
                    except Exception:
                        ext_ref = f"http_{resp.status_code}"
                    return True, attempts, ext_ref, f"HTTP {resp.status_code}"

                if 400 <= resp.status_code < 500 and resp.status_code != 429:
                    last_err = redact_secrets(
                        f"HTTP {resp.status_code}: {resp.text[:250]}", secrets
                    )
                    return False, attempts, "", last_err

                last_err = redact_secrets(f"HTTP {resp.status_code}: {resp.text[:250]}", secrets)
            except httpx.HTTPError as exc:
                last_err = redact_secrets(f"{type(exc).__name__}: {exc}", secrets)

            if attempt < max_attempts - 1:
                await asyncio.sleep(self._base_delay * (2**attempt))

        return False, attempts, ext_ref, last_err or "Delivery failed after retries"

    async def _record_and_send(
        self,
        *,
        incident_id: str,
        channel: NotificationChannel,
        event_type: str,
        idempotency_key: str,
        configured: bool,
        url: str,
        payload: dict[str, Any],
        headers: dict[str, str] | None = None,
    ) -> NotificationDelivery:
        existing = self._store.get_delivery_by_idempotency_key(idempotency_key)
        if existing is not None and existing.status in ("sent", "skipped_unconfigured"):
            return existing

        if not configured:
            delivery = NotificationDelivery(
                delivery_id=f"dlv-{uuid.uuid4().hex[:10]}",
                incident_id=incident_id,
                channel=channel,
                event_type=event_type,
                idempotency_key=idempotency_key,
                status="skipped_unconfigured",
                attempts=0,
                detail=f"{channel} credentials not configured; skipped live send.",
            )
            return self._store.save_delivery(delivery)

        ok, attempts, ext_ref, detail = await self._post_with_retry(url, payload, headers=headers)
        status: DeliveryStatus = "sent" if ok else "failed"
        safe_detail = redact_secrets(detail, self._settings.configured_secrets())
        if not ok:
            logger.warning(
                "Notification failed (%s/%s, incident=%s): %s",
                channel,
                event_type,
                incident_id,
                safe_detail,
            )

        delivery = NotificationDelivery(
            delivery_id=f"dlv-{uuid.uuid4().hex[:10]}",
            incident_id=incident_id,
            channel=channel,
            event_type=event_type,
            idempotency_key=idempotency_key,
            status=status,
            attempts=attempts,
            external_reference=ext_ref,
            detail=safe_detail,
        )
        return self._store.save_delivery(delivery)

    async def notify_slack(
        self,
        incident: IncidentRecord,
        event_type: str,
        *,
        proposal: RemediationProposal | None = None,
        pr: GitHubPRRecord | None = None,
        idempotency_suffix: str = "",
    ) -> NotificationDelivery:
        """Send structured Slack Block Kit alert/update cleanly with idempotency & retries."""
        report = incident.report
        severity = report.severity if report else "warning"
        root_cause = (
            report.root_cause_category if report else f"Investigating {incident.alert_name}"
        )
        dashboard_url = (
            f"{self._settings.dashboard_base_url.rstrip('/')}?incident={incident.incident_id}"
        )
        ev_text = (
            "; ".join(f"[{e.kind}] {e.reference}" for e in (report.evidence[:3] if report else []))
            or "No citations yet"
        )
        lines = [
            f"*Sentinel Incident* `{incident.incident_id}` ({event_type})",
            (
                f"*Service:* `{incident.service}` | *Severity:* `{severity}` "
                f"| *Status:* `{incident.status}`"
            ),
            f"*Root Cause:* `{root_cause}`",
            f"*Evidence:* {ev_text}",
            f"*Dashboard:* {dashboard_url}",
        ]
        if proposal is not None:
            lines.append(
                f"*Remediation Proposal:* `{proposal.proposal_id}` (`{proposal.remediation_type}`, "
                f"validated={proposal.validation_passed})"
            )
        if pr is not None:
            lines.append(f"*Draft PR:* {pr.pr_url} (`{pr.branch}`)")

        body_text = "\n".join(lines)
        payload: dict[str, Any] = {
            "text": f"[Sentinel] {incident.service} ({severity}) - {event_type}",
            "blocks": [{"type": "section", "text": {"type": "mrkdwn", "text": body_text}}],
        }
        headers: dict[str, str] = {}
        url = self._settings.slack_webhook_url.strip()
        if not url and self._settings.slack_bot_token.strip():
            url = "https://slack.com/api/chat.postMessage"
            payload["channel"] = self._settings.slack_channel
            headers["Authorization"] = f"Bearer {self._settings.slack_bot_token.strip()}"

        suffix = f":{idempotency_suffix}" if idempotency_suffix else ""
        idem_key = f"slack:{incident.incident_id}:{event_type}{suffix}"
        return await self._record_and_send(
            incident_id=incident.incident_id,
            channel="slack",
            event_type=event_type,
            idempotency_key=idem_key,
            configured=self.slack_configured,
            url=url,
            payload=payload,
            headers=headers,
        )

    async def notify_pagerduty(
        self,
        incident: IncidentRecord,
        event_action: str,
        *,
        summary: str | None = None,
        idempotency_suffix: str = "",
    ) -> NotificationDelivery:
        """Send PagerDuty Events API v2 trigger/acknowledge/resolve with fingerprint dedup."""
        report = incident.report
        sev = map_severity_to_pagerduty(report.severity if report else "warning")
        dedup_key = f"sentinel-{incident.fingerprint}"
        event_summary = summary or (
            f"[{incident.service}] {incident.alert_name}: "
            f"{report.root_cause_category if report else incident.status}"
        )
        payload: dict[str, Any] = {
            "routing_key": self._settings.pagerduty_routing_key.strip(),
            "event_action": event_action,
            "dedup_key": dedup_key,
            "payload": {
                "summary": event_summary[:1024],
                "source": incident.service,
                "severity": sev,
                "component": incident.service,
                "group": "sentinel-sre",
                "class": report.root_cause_category if report else incident.alert_name,
                "custom_details": {
                    "incident_id": incident.incident_id,
                    "status": incident.status,
                    "dashboard_url": (
                        f"{self._settings.dashboard_base_url.rstrip('/')}?incident={incident.incident_id}"
                    ),
                },
            },
        }
        suffix = f":{idempotency_suffix}" if idempotency_suffix else ""
        idem_key = f"pd:{incident.incident_id}:{event_action}{suffix}"
        return await self._record_and_send(
            incident_id=incident.incident_id,
            channel="pagerduty",
            event_type=f"pd_{event_action}",
            idempotency_key=idem_key,
            configured=self.pagerduty_configured,
            url=self._settings.pagerduty_events_url,
            payload=payload,
        )

    def get_integration_statuses(
        self, *, github_configured: bool, github_mode: str
    ) -> list[IntegrationStatusItem]:
        """Return safe non-secret connectivity & delivery summaries for the dashboard."""
        deliveries = self._store.list_deliveries(limit=200)

        def _counts(ch: str) -> tuple[int, int]:
            sent = sum(1 for d in deliveries if d.channel == ch and d.status == "sent")
            failed = sum(1 for d in deliveries if d.channel == ch and d.status == "failed")
            return sent, failed

        slack_sent, slack_failed = _counts("slack")
        pd_sent, pd_failed = _counts("pagerduty")

        return [
            IntegrationStatusItem(
                name="slack",
                configured=self.slack_configured,
                mode="webhook_or_bot" if self.slack_configured else "unconfigured",
                detail=(
                    f"Channel {self._settings.slack_channel} active"
                    if self.slack_configured
                    else (
                        "Set SLACK_WEBHOOK_URL or SLACK_BOT_TOKEN to enable "
                        "live Slack notifications."
                    )
                ),
                deliveries_sent=slack_sent,
                deliveries_failed=slack_failed,
            ),
            IntegrationStatusItem(
                name="pagerduty",
                configured=self.pagerduty_configured,
                mode="events_v2" if self.pagerduty_configured else "unconfigured",
                detail=(
                    "Events API v2 integration configured with fingerprint dedup"
                    if self.pagerduty_configured
                    else "Set PAGERDUTY_ROUTING_KEY to enable Events API v2 paging."
                ),
                deliveries_sent=pd_sent,
                deliveries_failed=pd_failed,
            ),
            IntegrationStatusItem(
                name="github",
                configured=github_configured,
                mode=github_mode,
                detail=(
                    f"Authenticated ({github_mode}); Draft PR policy requires approval="
                    f"{self._settings.github_require_approval_before_pr}"
                    if github_configured
                    else "Set GITHUB_TOKEN or GITHUB_APP_* credentials to create Draft PRs."
                ),
            ),
            IntegrationStatusItem(
                name="remediation_executor",
                configured=True,
                mode="dry_run" if self._settings.executor_dry_run else "restricted_live",
                detail=(
                    f"Target executor {self._settings.executor_url} "
                    f"(dry_run={self._settings.executor_dry_run})"
                ),
            ),
        ]
