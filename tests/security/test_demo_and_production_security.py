from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
from pathlib import Path

import httpx
import pytest

from sentinel_agent.config import Settings
from sentinel_agent.main import create_app
from sentinel_agent.schemas import ApprovalDecisionRequest, IncidentRecord
from sentinel_agent.security import validate_outbound_url
from sentinel_agent.store import IncidentStore


@pytest.mark.security
async def test_demo_mode_public_capabilities_and_operator_fail_closed(
    tmp_path: Path, repo_root: Path
) -> None:
    db_path = tmp_path / "demo_public.db"
    settings = Settings(
        environment="prod",
        demo_mode=True,
        operator_auth_token="",  # Intentionally unset -> operator login & routes must fail closed
        sentinel_db_path=str(db_path),
        repo_root=str(repo_root),
        eval_report_path=str(repo_root / "evals" / "results" / "latest_report.json"),
        benchmark_report_path=str(repo_root / "evals" / "results" / "benchmark_report.json"),
        demo_trigger_rate_limit_per_minute=20,
    )
    app = create_app(settings=settings)
    async with app.router.lifespan_context(app):
        # Also insert one non-simulated incident to confirm demo postmortem rejects real incidents
        store = IncidentStore(settings.effective_database_url)
        store.create_incident(
            IncidentRecord(
                incident_id="inc-real-only",
                fingerprint="fp-real",
                alert_name="RealAlert",
                service="order-service",
                status="awaiting_approval",
                is_simulated=False,
            )
        )
        store.dispose()

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            assert (await client.get("/health")).status_code == 200
            assert (await client.get("/ready")).status_code == 200

            sess = (await client.get("/api/sentinel/auth/session")).json()
            assert sess["demo_mode"] is True
            assert sess["authenticated"] is False
            assert sess["role"] == "public_demo"
            assert sess["operator_login_enabled"] is False

            # Seeded demo incidents + scenarios + evals visible publicly via /api/sentinel prefix
            incidents = (await client.get("/api/sentinel/incidents")).json()
            assert any(i["incident_id"] == "demo-seed-picoblocks-ts" for i in incidents)
            assert len((await client.get("/demo/scenarios")).json()) == 3
            assert (await client.get("/evals/latest")).status_code == 200
            assert (await client.get("/evals/benchmarks")).status_code == 200

            # Trigger predefined simulated scenario -> streams SSE + saves remediation preview
            trig = await client.post("/api/sentinel/demo/incidents/demo-picoblocks-ts/trigger")
            assert trig.status_code == 202, trig.text
            sim_id = trig.json()["incident_id"]
            assert trig.json()["is_simulated"] is True

            # Wait briefly for simulation completion
            for _ in range(40):
                det = (await client.get(f"/api/sentinel/incidents/{sim_id}")).json()
                if det["incident"]["status"] == "awaiting_approval":
                    break
                await asyncio.sleep(0.05)
            assert det["incident"]["report"]["root_cause_category"] == "code_regression"
            prop = (await client.get(f"/incidents/{sim_id}/remediation")).json()
            assert prop["validation_passed"] is True
            assert "Pin.IN" in prop["unified_diff"]

            # Public visitor can generate postmortem on simulated demo incident ONLY
            demo_pm = await client.post(f"/demo/incidents/{sim_id}/postmortem")
            assert demo_pm.status_code == 200
            assert (
                await client.post("/demo/incidents/inc-real-only/postmortem")
            ).status_code == 403
            assert (
                await client.post("/demo/incidents/unknown-scenario/trigger")
            ).status_code == 404

            # All mutating/operator/executor endpoints fail closed with 403 when token unset
            for method, path, body in (
                ("POST", f"/incidents/{sim_id}/approve", {"actor": "anon", "comment": "x"}),
                ("POST", f"/incidents/{sim_id}/reject", {"actor": "anon", "comment": "x"}),
                ("POST", f"/incidents/{sim_id}/remediate", {}),
                ("POST", f"/remediations/{prop['proposal_id']}/approve", {"actor": "anon"}),
                ("POST", f"/remediations/{prop['proposal_id']}/github-pr", {}),
                (
                    "POST",
                    "/execution/propose",
                    {
                        "incident_id": sim_id,
                        "action_type": "k8s_pod_restart",
                        "target_service": "order-service",
                    },
                ),
                ("GET", "/executions", None),
                ("GET", "/execution/k8s/state", None),
                ("GET", "/integrations/deliveries", None),
                ("POST", f"/incidents/{sim_id}/postmortem", None),
            ):
                r = await client.request(method, path, json=body)
                assert r.status_code == 403, f"Expected 403 on {method} {path}, got {r.status_code}"

            # Unauthenticated webhook ingestion rejected cleanly
            assert (
                await client.post("/webhooks/alertmanager", json={"alerts": []})
            ).status_code == 401
            assert (
                await client.post(
                    "/webhooks/test-failure",
                    json={"service": "picoblocks", "failure": {"runner": "vitest"}},
                )
            ).status_code == 401


@pytest.mark.security
async def test_operator_cookie_auth_webhook_hmac_rate_limit_and_size_limit(
    tmp_path: Path, repo_root: Path
) -> None:
    op_secret = "op-super-secret-token-for-tests-123456"
    am_secret = "am-webhook-hmac-secret-987654"
    settings = Settings(
        environment="prod",
        demo_mode=True,
        operator_auth_token=op_secret,
        session_signing_secret="session-hmac-key-abcdef123456",
        alertmanager_webhook_secret=am_secret,
        cors_allowed_origins="https://sentinel.example.org",
        max_request_body_bytes=4096,
        demo_trigger_rate_limit_per_minute=2,
        sentinel_db_path=str(tmp_path / "op_auth.db"),
        repo_root=str(repo_root),
    )
    app = create_app(settings=settings)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client,
    ):
        # 1) Reject unauthenticated operator calls with 401
        assert (await client.get("/executions")).status_code == 401
        assert (
            await client.post("/auth/login", json={"token": "wrong-token", "actor": "attacker"})
        ).status_code == 401

        # 2) Valid login issues HttpOnly signed session cookie
        login = await client.post(
            "/auth/login",
            json={"token": op_secret, "actor": "neil-sre"},
        )
        assert login.status_code == 200
        assert login.json()["authenticated"] is True
        set_cookie = login.headers.get("set-cookie", "").lower()
        assert "httponly" in set_cookie
        assert "samesite=lax" in set_cookie

        # Authenticated operator can access operator endpoints
        assert (await client.get("/executions")).status_code == 200
        assert (await client.get("/integrations/deliveries")).status_code == 200

        # Approving seeded demo incident works with operator cookie
        dec = ApprovalDecisionRequest(actor="neil-sre", comment="Verified")
        app_resp = await client.post("/incidents/demo-seed-db-pool/approve", json=dec.model_dump())
        assert app_resp.status_code == 200
        assert app_resp.json()["incident"]["status"] == "approved"

        # Logout clears cookie and denies subsequent protected call
        assert (await client.post("/auth/logout")).status_code == 200
        assert (await client.get("/executions")).status_code == 401

        # 3) Alertmanager webhook HMAC verification
        wh_payload = json.dumps({"status": "resolved", "alerts": []}).encode("utf-8")
        bad_sig = await client.post(
            "/webhooks/alertmanager",
            content=wh_payload,
            headers={"Content-Type": "application/json", "X-Sentinel-Signature": "sha256=bad"},
        )
        assert bad_sig.status_code == 401
        good_sig_hex = hmac.new(am_secret.encode("utf-8"), wh_payload, hashlib.sha256).hexdigest()
        good_sig = await client.post(
            "/webhooks/alertmanager",
            content=wh_payload,
            headers={
                "Content-Type": "application/json",
                "X-Sentinel-Signature": f"sha256={good_sig_hex}",
            },
        )
        assert good_sig.status_code == 200

        # 4) Request body size cap returns 413
        oversized = await client.post(
            "/auth/login",
            content=b"{" + b"a" * 5000 + b"}",
            headers={"Content-Type": "application/json"},
        )
        assert oversized.status_code == 413

        # 5) Rate limiting returns 429 on demo burst
        r1 = await client.post("/demo/incidents/demo-db-pool/trigger")
        r2 = await client.post("/demo/incidents/demo-db-pool/trigger")
        r3 = await client.post("/demo/incidents/demo-db-pool/trigger")
        assert r1.status_code == 202 and r2.status_code == 202
        assert r3.status_code == 429
        assert "Retry-After" in r3.headers

        # 6) CORS restricts unauthorized origin
        preflight_bad = await client.options(
            "/incidents",
            headers={
                "Origin": "https://evil.example.com",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert "access-control-allow-origin" not in {
            k.lower(): v for k, v in preflight_bad.headers.items()
        }
        preflight_ok = await client.options(
            "/incidents",
            headers={
                "Origin": "https://sentinel.example.org",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert (
            preflight_ok.headers.get("access-control-allow-origin")
            == "https://sentinel.example.org"
        )

        # Ensure configured secrets never appear in public endpoints or logs
        pub_text = json.dumps(
            [
                (await client.get("/health")).json(),
                (await client.get("/auth/session")).json(),
                (await client.get("/integrations/status")).json(),
            ]
        )
        assert op_secret not in pub_text
        assert am_secret not in pub_text


@pytest.mark.security
def test_ssrf_outbound_url_validator_blocks_metadata_and_bad_schemes() -> None:
    assert validate_outbound_url("https://hooks.slack.com/services/T/B/X", allow_internal_vpc=False)
    for bad in (
        "http://169.254.169.254/latest/meta-data/",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://10.0.0.5:8080/internal",
        "file:///etc/passwd",
        "gopher://127.0.0.1:6379/_INFO",
    ):
        with pytest.raises((ValueError, PermissionError)):
            validate_outbound_url(bad, allow_internal_vpc=False)
