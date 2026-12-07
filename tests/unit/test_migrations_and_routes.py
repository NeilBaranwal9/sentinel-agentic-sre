from __future__ import annotations

import hashlib
import hmac
import json
import time
from pathlib import Path

import httpx
import pytest
import sqlalchemy

from remediation_executor.service import create_executor_app
from sentinel_agent.config import Settings
from sentinel_agent.main import create_app
from sentinel_agent.migrations import apply_migrations
from sentinel_agent.migrations import main as migrations_main
from sentinel_agent.schemas import IncidentRecord


def _seed_incident(app: object, incident_id: str = "inc-route-1") -> None:
    store = app.state.store  # type: ignore[attr-defined]
    store.create_incident(
        IncidentRecord(
            incident_id=incident_id,
            fingerprint=f"fp-{incident_id}",
            alert_name="DBPoolExhausted",
            service="order-service",
            status="awaiting_approval",
        )
    )


def test_migrations_apply_idempotently(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_file = tmp_path / "migrated.db"
    engine = sqlalchemy.create_engine(f"sqlite:///{db_file}")
    try:
        first = apply_migrations(engine)
        assert len(first) == 2
        second = apply_migrations(engine)
        assert second == []
    finally:
        engine.dispose()

    cli_db = tmp_path / "cli_migrated.db"
    monkeypatch.setenv("SENTINEL_DB_PATH", str(cli_db))
    monkeypatch.delenv("SENTINEL_DATABASE_URL", raising=False)
    assert migrations_main() == 0
    assert cli_db.exists()


async def test_execution_routes_and_k8s_simulator_end_to_end(tmp_path: Path) -> None:
    db_path = str(tmp_path / "exec_routes.db")
    secret = "route-test-shared-secret"
    executor_app = create_executor_app(
        shared_secret=secret,
        allowed_repos=["acme/sentinel"],
        default_dry_run=False,
    )
    settings = Settings(
        sentinel_db_path=db_path,
        executor_shared_secret=secret,
        executor_dry_run=False,
        github_allowed_repos="acme/sentinel",
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=executor_app),
        base_url="http://remediation-executor:8104",
    ) as exec_client:
        app = create_app(settings=settings, executor_client=exec_client)
        _seed_incident(app, "inc-exec-route")

        async with app.router.lifespan_context(app):
            api = httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://testserver",
            )
            async with api:
                # 1. Propose and verify idempotent duplicate key
                body = {
                    "incident_id": "inc-exec-route",
                    "action_type": "k8s_scale_replicas",
                    "target_service": "order-service",
                    "parameters": {"namespace": "sentinel", "replicas": 4},
                    "reason": "Handle checkout surge",
                    "idempotency_key": "idem-scale-4",
                }
                r1 = await api.post("/execution/propose", json=body)
                assert r1.status_code == 200
                exec_id = r1.json()["execution_id"]
                action_hash = r1.json()["action_hash"]

                r_dup = await api.post("/execution/propose", json=body)
                assert r_dup.status_code == 200
                assert r_dup.json()["execution_id"] == exec_id

                # 2. Approve & Execute cleanly through simulated Kubernetes cluster
                appr = await api.post(
                    f"/execution/{exec_id}/approve",
                    json={
                        "actor": "principal-sre",
                        "reason": "Confirmed saturation",
                        "expected_action_hash": action_hash,
                    },
                )
                assert appr.status_code == 200
                assert appr.json()["status"] == "approved"

                run = await api.post(f"/execution/{exec_id}/execute")
                assert run.status_code == 200
                assert run.json()["status"] == "verified"
                assert "4 replicas" in run.json()["execution_output"]

                # 3. Inspect state & audit listings
                state = (await api.get("/execution/k8s/state")).json()
                assert state["deployments"]["sentinel/order-service"]["replicas"] == 4
                listed = (await api.get("/executions?incident_id=inc-exec-route")).json()
                assert len(listed) == 1
                fetched = await api.get(f"/executions/{exec_id}")
                assert fetched.status_code == 200
                audits = (await api.get(f"/executions/{exec_id}/audit")).json()
                assert len(audits) >= 3

                # 4. Reject flow
                p_rej = (
                    await api.post(
                        "/execution/propose",
                        json={
                            "incident_id": "inc-exec-route",
                            "action_type": "revert_app_change",
                            "target_service": "order-service",
                            "parameters": {"commit_sha": "HEAD~1"},
                            "reason": "Optional rollback",
                        },
                    )
                ).json()
                rej = await api.post(
                    f"/execution/{p_rej['execution_id']}/reject",
                    json={"actor": "principal-sre", "reason": "Not needed"},
                )
                assert rej.status_code == 200
                assert rej.json()["status"] == "rejected"

                # 5. Post-action verification failure triggers auto-halt on subsequent execute
                executor_app.state.k8s.simulator.deployments[
                    "sentinel/order-service"
                ].fail_health_check = True
                p_fail = (
                    await api.post(
                        "/execution/propose",
                        json={
                            "incident_id": "inc-exec-route",
                            "action_type": "k8s_pod_restart",
                            "target_service": "order-service",
                            "parameters": {"namespace": "sentinel"},
                            "reason": "Restart degraded pods",
                        },
                    )
                ).json()
                await api.post(
                    f"/execution/{p_fail['execution_id']}/approve",
                    json={"actor": "principal-sre", "reason": "Try restart"},
                )
                fail_run = await api.post(f"/execution/{p_fail['execution_id']}/execute")
                assert fail_run.status_code == 200
                assert fail_run.json()["status"] == "verification_failed"

                p_next = (
                    await api.post(
                        "/execution/propose",
                        json={
                            "incident_id": "inc-exec-route",
                            "action_type": "k8s_deployment_rollback",
                            "target_service": "order-service",
                            "parameters": {"namespace": "sentinel", "revision": 2},
                            "reason": "Subsequent rollback",
                        },
                    )
                ).json()
                await api.post(
                    f"/execution/{p_next['execution_id']}/approve",
                    json={"actor": "principal-sre", "reason": "Try rollback"},
                )
                halted = await api.post(f"/execution/{p_next['execution_id']}/execute")
                assert halted.status_code == 409
                assert "halted" in halted.json()["detail"].lower()


async def test_integrations_status_and_webhook_routes(tmp_path: Path) -> None:
    db_path = str(tmp_path / "integ_routes.db")
    settings = Settings(
        sentinel_db_path=db_path,
        slack_signing_secret="slack-test-secret",
        pagerduty_webhook_secret="pd-test-secret",
    )
    app = create_app(settings=settings)
    _seed_incident(app, "inc-integ-route")

    async with app.router.lifespan_context(app):
        api = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        )
        async with api:
            st = await api.get("/integrations/status")
            assert st.status_code == 200
            names = {item["name"] for item in st.json()["integrations"]}
            assert names == {"slack", "pagerduty", "github", "remediation_executor"}

            # Slack bad signature -> 401
            bad_slack = await api.post("/integrations/slack/events", json={"type": "event"})
            assert bad_slack.status_code == 401

            # Slack valid url_verification challenge & incident callback
            ts = str(int(time.time()))
            chal_body = json.dumps({"type": "url_verification", "challenge": "ch-123"}).encode()
            chal_sig = (
                "v0="
                + hmac.new(
                    b"slack-test-secret",
                    b"v0:" + ts.encode() + b":" + chal_body,
                    hashlib.sha256,
                ).hexdigest()
            )
            ok_chal = await api.post(
                "/integrations/slack/events",
                content=chal_body,
                headers={
                    "X-Slack-Request-Timestamp": ts,
                    "X-Slack-Signature": chal_sig,
                    "Content-Type": "application/json",
                },
            )
            assert ok_chal.status_code == 200
            assert ok_chal.json()["challenge"] == "ch-123"

            ev_body = json.dumps({"type": "ack", "incident_id": "inc-integ-route"}).encode()
            ev_sig = (
                "v0="
                + hmac.new(
                    b"slack-test-secret",
                    b"v0:" + ts.encode() + b":" + ev_body,
                    hashlib.sha256,
                ).hexdigest()
            )
            ok_ev = await api.post(
                "/integrations/slack/events",
                content=ev_body,
                headers={
                    "X-Slack-Request-Timestamp": ts,
                    "X-Slack-Signature": ev_sig,
                    "Content-Type": "application/json",
                },
            )
            assert ok_ev.status_code == 200

            # PagerDuty bad signature -> 401, valid -> synced
            bad_pd = await api.post("/integrations/pagerduty/webhook", json={"event": {}})
            assert bad_pd.status_code == 401

            pd_payload = {
                "event": {
                    "id": "pd-ev-1",
                    "event_type": "incident.acknowledged",
                    "agent": {"summary": "alice-oncall"},
                    "data": {"custom_details": {"incident_id": "inc-integ-route"}},
                }
            }
            pd_raw = json.dumps(pd_payload).encode()
            pd_sig = "v1=" + hmac.new(b"pd-test-secret", pd_raw, hashlib.sha256).hexdigest()
            ok_pd = await api.post(
                "/integrations/pagerduty/webhook",
                content=pd_raw,
                headers={"X-PagerDuty-Signature": pd_sig, "Content-Type": "application/json"},
            )
            assert ok_pd.status_code == 200
            assert ok_pd.json()["status"] == "synced"

            deliveries = (
                await api.get("/integrations/deliveries?incident_id=inc-integ-route")
            ).json()
            assert {d["channel"] for d in deliveries} == {"slack", "pagerduty"}
