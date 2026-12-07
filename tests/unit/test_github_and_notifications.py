from __future__ import annotations

import hashlib
import hmac
import json
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from sentinel_agent.config import Settings
from sentinel_agent.integrations.github_pr import (
    GitHubAppCredentials,
    GitHubPRClient,
)
from sentinel_agent.integrations.notifications import (
    NotificationService,
    map_severity_to_pagerduty,
    verify_pagerduty_signature,
    verify_slack_signature,
)
from sentinel_agent.main import create_app
from sentinel_agent.schemas import (
    EvidenceCitation,
    IncidentRecord,
    IncidentReport,
    RemediationFileChange,
    RemediationProposal,
)
from sentinel_agent.store import IncidentStore


def _sample_incident_and_proposal(
    status: str = "approved",
    validation_passed: bool = True,
) -> tuple[IncidentRecord, RemediationProposal]:
    inc = IncidentRecord(
        incident_id="inc-gh-test",
        fingerprint="fp-gh-1234",
        alert_name="DBPoolExhausted",
        service="order-service",
        status="awaiting_approval",
        report=IncidentReport(
            incident_id="inc-gh-test",
            root_cause_category="db_pool_exhaustion",
            severity="critical",
            affected_service="order-service",
            title="DB pool exhausted on order-service",
            summary="QueuePool saturated.",
            root_cause_explanation="Concurrent checkouts exceeded QueuePool capacity (size=3).",
            confidence=0.95,
            cited_trace_ids=["aaaa1111bbbb2222cccc3333dddd4444"],
            cited_files=["services/order_service/db.py"],
            runbook_used="runbooks/db_pool_exhaustion.md",
            evidence=[
                EvidenceCitation(
                    kind="metric",
                    source="mcp-prometheus",
                    reference="db_pool_checked_out",
                    summary="5.0 / 5 connections in use",
                )
            ],
            remediation_summary="Scale DB pool via env config and enable pool_recycle.",
            remediation_diff=(
                "--- a/services/order_service/db.py\n+++ b/services/order_service/db.py"
            ),
            recommended_action="apply_patch",
        ),
    )
    prop = RemediationProposal(
        proposal_id="rem-abcdef1234",
        incident_id="inc-gh-test",
        remediation_type="db_pool_config",
        root_cause="QueuePool exhausted.",
        affected_files=["services/order_service/db.py"],
        file_changes=[
            RemediationFileChange(
                relative_path="services/order_service/db.py",
                content="# patched pool\nPOOL_SIZE = 10\n",
            )
        ],
        unified_diff="--- a/services/order_service/db.py\n+++ b/services/order_service/db.py\n",
        tests_added=["tests/regressions/test_remediation_inc_gh_test.py"],
        test_files=[
            RemediationFileChange(
                relative_path="tests/regressions/test_remediation_inc_gh_test.py",
                content="def test_pool() -> None:\n    assert True\n",
            )
        ],
        validation_passed=validation_passed,
        validation_output="1 passed in 0.20s",
        risk_assessment="Low risk",
        rollback_strategy="Revert commit",
        proposal_hash="a" * 64,
        status=status,  # type: ignore[arg-type]
        approved_by="alice" if status == "approved" else None,
    )
    return inc, prop


@pytest.mark.unit
async def test_github_draft_pr_creation_with_pat_and_github_app() -> None:
    inc, prop = _sample_incident_and_proposal(status="approved", validation_passed=True)
    calls: list[tuple[str, str, dict[str, Any]]] = []

    def gh_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8")) if request.content else {}
        calls.append((request.method, request.url.path, body))
        path = request.url.path
        if path == "/app/installations/999/access_tokens":
            return httpx.Response(201, json={"token": "ghs_ephemeral_install_tok"})
        if path == "/repos/acme/sentinel/git/ref/heads/main":
            return httpx.Response(200, json={"object": {"sha": "base_commit_sha"}})
        if path == "/repos/acme/sentinel/git/commits/base_commit_sha":
            return httpx.Response(200, json={"tree": {"sha": "base_tree_sha"}})
        if path == "/repos/acme/sentinel/git/blobs":
            return httpx.Response(201, json={"sha": f"blob_{len(calls)}"})
        if path == "/repos/acme/sentinel/git/trees":
            return httpx.Response(201, json={"sha": "new_tree_sha"})
        if path == "/repos/acme/sentinel/git/commits":
            return httpx.Response(201, json={"sha": "new_commit_sha"})
        if path == "/repos/acme/sentinel/git/refs":
            return httpx.Response(201, json={"ref": body.get("ref")})
        if path == "/repos/acme/sentinel/pulls":
            assert body["draft"] is True
            assert body["base"] == "main"
            assert body["head"].startswith("sentinel/fix-inc-gh-test")
            assert "inc-gh-test" in body["body"]
            assert "aaaa1111bbbb2222cccc3333dddd4444" in body["body"]
            return httpx.Response(
                201,
                json={
                    "number": 42,
                    "html_url": "https://github.com/acme/sentinel/pull/42",
                    "draft": True,
                },
            )
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(gh_handler)) as gh_http:
        # 1) Test PAT client
        pat_client = GitHubPRClient(
            token="ghp_test_super_secret_token_value",
            allowed_repos=["acme/sentinel"],
            client=gh_http,
        )
        pr = await pat_client.create_draft_pr(
            incident=inc, proposal=prop, repo="acme/sentinel", actor="alice"
        )
        assert pr.pr_number == 42
        assert pr.pr_status == "draft"
        assert pr.branch.startswith("sentinel/fix-inc-gh-test")
        assert pr.commit_sha == "new_commit_sha"
        assert "ghp_test_super_secret_token_value" not in json.dumps(calls[-1][2])

        # 2) Test GitHub App RS256 JWT -> installation token flow with ephemeral RSA test key
        priv_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem_text = priv_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode("utf-8")

        app_client = GitHubPRClient(
            app_credentials=GitHubAppCredentials(
                app_id="12345",
                private_key=pem_text,
                installation_id="999",
            ),
            allowed_repos=["acme/sentinel"],
            client=gh_http,
        )
        pr2 = await app_client.create_draft_pr(incident=inc, proposal=prop, repo="acme/sentinel")
        assert pr2.pr_number == 42
        assert any(p == "/app/installations/999/access_tokens" for _, p, _ in calls)


@pytest.mark.security
async def test_github_pr_policy_blocks_unapproved_failed_and_unauthorized() -> None:
    inc, unapproved = _sample_incident_and_proposal(status="pending_review", validation_passed=True)
    _, failed_val = _sample_incident_and_proposal(status="approved", validation_passed=False)

    gh = GitHubPRClient(
        token="ghp_secret_1234567890",
        allowed_repos=["acme/sentinel"],
        require_approval_before_pr=True,
    )
    # Disallowed repository blocked
    _, approved = _sample_incident_and_proposal(status="approved", validation_passed=True)
    with pytest.raises(PermissionError, match="allowlist"):
        await gh.create_draft_pr(incident=inc, proposal=approved, repo="evil/other")

    # Unapproved proposal blocked when policy enabled
    with pytest.raises(PermissionError, match="Human approval"):
        await gh.create_draft_pr(incident=inc, proposal=unapproved, repo="acme/sentinel")

    # Failed validation proposal blocked
    with pytest.raises(PermissionError, match="validation tests"):
        await gh.create_draft_pr(incident=inc, proposal=failed_val, repo="acme/sentinel")


@pytest.mark.unit
async def test_slack_and_pagerduty_retry_dedup_and_secret_redaction(tmp_path: Path) -> None:
    assert map_severity_to_pagerduty("critical") == "critical"
    assert map_severity_to_pagerduty("high") == "error"
    assert map_severity_to_pagerduty("warning") == "warning"
    assert map_severity_to_pagerduty("info") == "info"

    inc, prop = _sample_incident_and_proposal()
    settings = Settings(
        sentinel_db_path=str(tmp_path / "notif.db"),
        slack_webhook_url="https://hooks.slack.com/services/T000/B000/SUPERSECRET1234",
        pagerduty_routing_key="pd-routing-secret-999999",
        notification_max_retries=3,
    )
    store = IncidentStore(settings.effective_database_url)
    store.create_incident(inc)
    attempts_by_url: dict[str, int] = {"slack": 0, "pd": 0}

    def notif_handler(request: httpx.Request) -> httpx.Response:
        if "hooks.slack.com" in str(request.url):
            attempts_by_url["slack"] += 1
            if attempts_by_url["slack"] < 3:
                return httpx.Response(503, text="temporary error xoxb-secret-leak")
            return httpx.Response(200, json={"ok": True, "ts": "1700.1"})
        if "pagerduty" in str(request.url):
            attempts_by_url["pd"] += 1
            return httpx.Response(202, json={"status": "success", "dedup_key": "sentinel-fp"})
        return httpx.Response(404)

    try:
        async with httpx.AsyncClient(transport=httpx.MockTransport(notif_handler)) as http_client:
            svc = NotificationService(
                settings, store, client=http_client, retry_base_delay_seconds=0.001
            )
            dlv1 = await svc.notify_slack(inc, "remediation_ready", proposal=prop)
            assert dlv1.status == "sent"
            assert dlv1.attempts == 3

            # Idempotency check: second call with identical key must NOT send again
            dlv1_dup = await svc.notify_slack(inc, "remediation_ready", proposal=prop)
            assert dlv1_dup.delivery_id == dlv1.delivery_id
            assert attempts_by_url["slack"] == 3

            # PagerDuty trigger + dedup key verification
            pd1 = await svc.notify_pagerduty(inc, "trigger")
            assert pd1.status == "sent"
            assert pd1.external_reference == "sentinel-fp"

            # Verify no secrets stored anywhere in deliveries
            for dlv in store.list_deliveries():
                assert "SUPERSECRET1234" not in dlv.detail
                assert "pd-routing-secret-999999" not in dlv.detail

            statuses = svc.get_integration_statuses(
                github_configured=False, github_mode="unconfigured"
            )
            slack_stat = next(s for s in statuses if s.name == "slack")
            assert slack_stat.configured is True
            assert slack_stat.deliveries_sent == 1
    finally:
        store.dispose()


@pytest.mark.security
async def test_slack_and_pagerduty_webhook_signature_verification(tmp_path: Path) -> None:
    now = int(time.time())
    body = b'{"type":"url_verification","challenge":"abc123"}'
    slack_secret = "slack-signing-test-secret"
    good_sig = (
        "v0="
        + hmac.new(
            slack_secret.encode("utf-8"),
            b"v0:" + str(now).encode("ascii") + b":" + body,
            hashlib.sha256,
        ).hexdigest()
    )
    assert verify_slack_signature(
        signing_secret=slack_secret,
        timestamp_header=str(now),
        signature_header=good_sig,
        raw_body=body,
        now_epoch=now,
    )
    # Expired timestamp (>300s) rejected
    assert not verify_slack_signature(
        signing_secret=slack_secret,
        timestamp_header=str(now - 600),
        signature_header=good_sig,
        raw_body=body,
        now_epoch=now,
    )
    # Bad PagerDuty signature rejected
    pd_secret = "pd-webhook-secret"
    pd_body = json.dumps(
        {
            "event": {
                "id": "ev1",
                "event_type": "incident.acknowledged",
                "agent": {"summary": "alice"},
                "data": {"custom_details": {"incident_id": "inc-gh-test"}},
            }
        }
    ).encode("utf-8")
    pd_sig = "v1=" + hmac.new(pd_secret.encode("utf-8"), pd_body, hashlib.sha256).hexdigest()
    assert verify_pagerduty_signature(
        webhook_secret=pd_secret, signature_header=pd_sig, raw_body=pd_body
    )
    assert not verify_pagerduty_signature(
        webhook_secret=pd_secret, signature_header="v1=deadbeef", raw_body=pd_body
    )

    # End-to-end API route verification
    settings = Settings(
        sentinel_db_path=str(tmp_path / "webhook.db"),
        slack_signing_secret=slack_secret,
        pagerduty_webhook_secret=pd_secret,
    )
    app = create_app(settings=settings)
    inc, _ = _sample_incident_and_proposal()
    async with app.router.lifespan_context(app):
        app.state.store.create_incident(inc)
        api = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        )
        async with api:
            bad = await api.post("/integrations/slack/events", content=body)
            assert bad.status_code == 401

            good = await api.post(
                "/integrations/slack/events",
                content=body,
                headers={
                    "X-Slack-Request-Timestamp": str(now),
                    "X-Slack-Signature": good_sig,
                },
            )
            assert good.status_code == 200
            assert good.json()["challenge"] == "abc123"

            pd_res = await api.post(
                "/integrations/pagerduty/webhook",
                content=pd_body,
                headers={"X-PagerDuty-Signature": pd_sig},
            )
            assert pd_res.status_code == 200
            events = app.state.store.list_audit_events("inc-gh-test")
            assert any(e.action == "pagerduty_incident.acknowledged" for e in events)
