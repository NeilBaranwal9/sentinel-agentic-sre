from __future__ import annotations

import asyncio
import os
import secrets
from typing import Any

import httpx
import pytest

GATEWAY_URL = os.getenv("E2E_GATEWAY_URL", "http://localhost:8001")
SENTINEL_URL = os.getenv("E2E_SENTINEL_URL", "http://localhost:8000")
JAEGER_URL = os.getenv("E2E_JAEGER_URL", "http://localhost:16686")

pytestmark = pytest.mark.e2e


async def test_e2e_db_pool_automatic_alertmanager_pipeline() -> None:
    """Verify Prometheus -> Alertmanager -> Sentinel Agent -> HITL end-to-end automatically."""
    async with httpx.AsyncClient(timeout=20.0) as client:
        await client.post(f"{GATEWAY_URL}/chaos/reset")
        await asyncio.sleep(1.0)

        existing = {
            item["incident_id"] for item in (await client.get(f"{SENTINEL_URL}/incidents")).json()
        }

        resp = await client.post(f"{GATEWAY_URL}/chaos/fault/db_pool_exhaustion")
        assert resp.status_code == 200

        try:
            # Generate sustained pool saturation so Prometheus 5s scrape + 5s for + AM 2s triggers
            for _ in range(3):
                await asyncio.gather(
                    *[
                        client.post(f"{GATEWAY_URL}/checkout", json={"sku": "SKU-100", "qty": 1})
                        for _ in range(7)
                    ],
                    return_exceptions=True,
                )
                await asyncio.sleep(3.0)

            incident_id: str | None = None
            for _ in range(70):
                items = (await client.get(f"{SENTINEL_URL}/incidents")).json()
                for item in items:
                    if item["incident_id"] in existing:
                        continue
                    if item["service"] == "order-service":
                        incident_id = item["incident_id"]
                        break
                if incident_id is not None:
                    break
                await asyncio.sleep(0.5)

            assert incident_id is not None, (
                "Alertmanager did not automatically trigger Sentinel Agent within timeout"
            )

            detail: dict[str, Any] = {}
            for _ in range(60):
                detail = (await client.get(f"{SENTINEL_URL}/incidents/{incident_id}")).json()
                if detail["incident"]["status"] in ("awaiting_approval", "failed"):
                    break
                await asyncio.sleep(0.5)

            inc = detail["incident"]
            assert inc["status"] == "awaiting_approval"
            assert inc["report"]["root_cause_category"] == "db_pool_exhaustion"
            assert inc["report"]["grounding_score"] == 1.0
            assert inc["report"]["cited_trace_ids"]

            # Confirm cited trace exists inside live Jaeger
            first_tid = inc["report"]["cited_trace_ids"][0]
            j_resp = await client.get(f"{JAEGER_URL}/api/traces/{first_tid}")
            assert j_resp.status_code == 200
            assert j_resp.json()["data"]

            # Approve via HITL gate
            approved = await client.post(
                f"{SENTINEL_URL}/incidents/{incident_id}/approve",
                json={"actor": "e2e-sre", "comment": "Verified live DB pool exhaustion"},
            )
            assert approved.status_code == 200
            assert approved.json()["incident"]["status"] == "approved"
        finally:
            await client.post(f"{GATEWAY_URL}/chaos/reset")


@pytest.mark.parametrize(
    ("fault_id", "alertname", "alert_service", "expected_cause", "expected_fp", "expected_action"),
    [
        (
            "db_pool_exhaustion",
            "DBPoolExhausted",
            "order-service",
            "db_pool_exhaustion",
            False,
            "apply_patch",
        ),
        (
            "downstream_latency_spike",
            "HighP95Latency",
            "order-service",
            "downstream_latency_spike",
            False,
            "apply_patch",
        ),
        (
            "bad_config_env",
            "HighErrorRate",
            "order-service",
            "bad_config_env",
            False,
            "rollback_config",
        ),
        (
            "memory_leak_pressure",
            "HighMemoryUsage",
            "order-service",
            "memory_leak_pressure",
            False,
            "apply_patch",
        ),
        (
            "n_plus_one_query",
            "HighP95Latency",
            "order-service",
            "n_plus_one_query",
            False,
            "apply_patch",
        ),
        (
            "false_positive_traffic_burst",
            "HighRequestRate",
            "api-gateway",
            "false_positive_traffic_burst",
            True,
            "no_action_needed",
        ),
    ],
)
async def test_e2e_all_6_fault_scenarios_with_live_telemetry(
    fault_id: str,
    alertname: str,
    alert_service: str,
    expected_cause: str,
    expected_fp: bool,
    expected_action: str,
) -> None:
    """Inject each live fault, capture real telemetry, and verify triage + HITL."""
    async with httpx.AsyncClient(timeout=25.0) as client:
        await client.post(f"{GATEWAY_URL}/chaos/reset")
        await asyncio.sleep(0.5)
        fault_resp = await client.post(f"{GATEWAY_URL}/chaos/fault/{fault_id}")
        assert fault_resp.status_code == 200

        try:
            if fault_id == "db_pool_exhaustion":
                await asyncio.gather(
                    *[
                        client.post(f"{GATEWAY_URL}/checkout", json={"sku": "SKU-100", "qty": 1})
                        for _ in range(7)
                    ],
                    return_exceptions=True,
                )
            elif fault_id == "false_positive_traffic_burst":
                for _ in range(6):
                    await client.post(
                        f"{GATEWAY_URL}/checkout",
                        json={"sku": "SKU-100", "qty": 1},
                        headers={"X-Load-Test": "e2e-synthetic"},
                    )
            else:
                req_count = 4 if fault_id == "memory_leak_pressure" else 3
                for _ in range(req_count):
                    await client.post(
                        f"{GATEWAY_URL}/checkout",
                        json={"sku": "SKU-100", "qty": 1},
                    )

            # Allow OTel collector batch export + Prometheus 5s scrape interval to flush
            await asyncio.sleep(6.0)

            fp = f"e2e-{fault_id}-{secrets.token_hex(4)}"
            webhook = {
                "status": "firing",
                "alerts": [
                    {
                        "status": "firing",
                        "fingerprint": fp,
                        "labels": {
                            "alertname": alertname,
                            "service": alert_service,
                            "severity": "warning" if expected_fp else "critical",
                        },
                        "annotations": {"summary": f"Live E2E fault {fault_id}"},
                    }
                ],
            }
            accepted = await client.post(f"{SENTINEL_URL}/webhooks/alertmanager", json=webhook)
            assert accepted.status_code == 202
            inc_id = accepted.json()["incident_id"]

            detail: dict[str, Any] = {}
            for _ in range(60):
                detail = (await client.get(f"{SENTINEL_URL}/incidents/{inc_id}")).json()
                if detail["incident"]["status"] in (
                    "awaiting_approval",
                    "no_action_required",
                    "failed",
                ):
                    break
                await asyncio.sleep(0.5)

            inc = detail["incident"]
            expected_status = "no_action_required" if expected_fp else "awaiting_approval"
            assert inc["status"] == expected_status
            assert inc["report"]["root_cause_category"] == expected_cause
            assert inc["report"]["is_false_positive"] is expected_fp
            assert inc["report"]["recommended_action"] == expected_action
            assert inc["report"]["grounding_score"] == 1.0
            assert inc["partial_observability"] is False

            if not expected_fp:
                approved = await client.post(
                    f"{SENTINEL_URL}/incidents/{inc_id}/approve",
                    json={"actor": "e2e-sre", "comment": f"Verified {fault_id}"},
                )
                assert approved.status_code == 200
                assert approved.json()["incident"]["status"] == "approved"
        finally:
            await client.post(f"{GATEWAY_URL}/chaos/reset")
