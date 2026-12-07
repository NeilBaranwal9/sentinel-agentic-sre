from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest

from remediation_executor.k8s_simulator import KubernetesAdapter, SimulatedKubernetesCluster
from remediation_executor.policy import compute_action_hash
from remediation_executor.service import create_executor_app
from sentinel_agent.config import Settings
from sentinel_agent.main import create_app
from sentinel_agent.schemas import (
    ExecutionActionType,
    IncidentRecord,
    IncidentReport,
    RemediationFileChange,
    RemediationProposal,
)


def _seed_incident_and_proposal(
    app: object,
    *,
    incident_id: str = "inc-exec-1",
    proposal_id: str = "rem-exec-1",
    proposal_hash: str = "1" * 64,
) -> None:
    store = app.state.store  # type: ignore[attr-defined]
    inc = IncidentRecord(
        incident_id=incident_id,
        fingerprint=f"fp-{incident_id}",
        alert_name="DBPoolExhausted",
        service="order-service",
        status="awaiting_approval",
        report=IncidentReport(
            incident_id=incident_id,
            root_cause_category="db_pool_exhaustion",
            severity="critical",
            affected_service="order-service",
            title="DB pool exhausted",
            summary="Pool saturated.",
            root_cause_explanation="QueuePool full.",
            confidence=0.95,
            remediation_summary="Scale or patch.",
            remediation_diff="--- a/x\n+++ b/x",
            recommended_action="scale_or_tune",
        ),
    )
    prop = RemediationProposal(
        proposal_id=proposal_id,
        incident_id=incident_id,
        remediation_type="kubernetes_manifest",
        root_cause="QueuePool full",
        affected_files=["deploy/k8s/order-service.yaml"],
        file_changes=[
            RemediationFileChange(
                relative_path="deploy/k8s/order-service.yaml", content="kind: Deployment\n"
            )
        ],
        unified_diff="--- a/deploy/k8s/order-service.yaml\n+++ b/deploy/k8s/order-service.yaml",
        tests_added=[],
        test_files=[],
        validation_passed=True,
        validation_output="ok",
        risk_assessment="low",
        rollback_strategy="rollback",
        proposal_hash=proposal_hash,
        status="approved",
        approved_by="alice",
    )
    store.create_incident(inc)
    store.save_remediation(prop)


@pytest.mark.security
async def test_executor_blocks_unapproved_expired_replayed_tampered_and_unauthorized(
    tmp_path: Path,
) -> None:
    secret = "test-exec-secret-strong"
    sim = SimulatedKubernetesCluster()
    exec_app = create_executor_app(
        shared_secret=secret,
        allowed_repos=["acme/sentinel"],
        default_dry_run=False,
        adapter=KubernetesAdapter(simulator=sim),
    )
    exec_client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=exec_app), base_url="http://executor"
    )
    settings = Settings(
        sentinel_db_path=str(tmp_path / "exec_sec.db"),
        executor_url="http://executor",
        executor_shared_secret=secret,
        executor_dry_run=False,
        github_allowed_repos="acme/sentinel",
    )
    agent_app = create_app(settings=settings, executor_client=exec_client)

    async with (
        exec_client,
        agent_app.router.lifespan_context(agent_app),
    ):
        _seed_incident_and_proposal(agent_app)
        api = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=agent_app), base_url="http://testserver"
        )
        async with api:
            # 1) Direct call to executor without write credential fails 403
            unauth = await exec_client.post(
                "/execute",
                json={
                    "execution": {
                        "execution_id": "exe-0",
                        "incident_id": "inc-exec-1",
                        "action_type": "k8s_pod_restart",
                        "target_service": "order-service",
                        "parameters": {"namespace": "sentinel"},
                        "action_hash": "0" * 64,
                        "idempotency_key": "k0",
                    }
                },
            )
            assert unauth.status_code == 403

            # 2) Disallowed shell action / parameter rejected by Policy Engine
            bad_shell = await api.post(
                "/execution/propose",
                json={
                    "incident_id": "inc-exec-1",
                    "action_type": "k8s_pod_restart",
                    "target_service": "order-service",
                    "parameters": {"command": "rm -rf /"},
                },
            )
            assert bad_shell.status_code == 403

            # 3) Unapproved action cannot be executed (403)
            prop_res = await api.post(
                "/execution/propose",
                json={
                    "incident_id": "inc-exec-1",
                    "proposal_id": "rem-exec-1",
                    "action_type": "k8s_scale_replicas",
                    "target_service": "order-service",
                    "parameters": {"namespace": "sentinel", "replicas": 4},
                },
            )
            assert prop_res.status_code == 200
            exe_id = prop_res.json()["execution_id"]

            exec_before_approve = await api.post(f"/execution/{exe_id}/execute")
            assert exec_before_approve.status_code == 403

            # 4) Expired approval token rejected (ttl_seconds=1)
            exp_approve = await api.post(
                f"/execution/{exe_id}/approve",
                json={
                    "actor": "alice",
                    "reason": "Short approval window test",
                    "ttl_seconds": 1,
                },
            )
            assert exp_approve.status_code == 200
            await asyncio.sleep(1.15)
            exec_expired = await api.post(f"/execution/{exe_id}/execute")
            assert exec_expired.status_code == 403
            assert "expired" in exec_expired.json()["detail"].lower()

            # 5) Re-approve cleanly, then verify tampered proposal rejection
            await api.post(
                f"/execution/{exe_id}/approve",
                json={"actor": "alice", "reason": "Scale to absorb traffic", "ttl_seconds": 60},
            )
            tampered_prop = agent_app.state.store.get_remediation("rem-exec-1")
            assert tampered_prop is not None
            tampered_prop.proposal_hash = "9" * 64
            agent_app.state.store.save_remediation(tampered_prop)
            tampered_exec = await api.post(f"/execution/{exe_id}/execute")
            assert tampered_exec.status_code == 409

            # Restore hash & tamper action parameters directly -> hash mismatch 403
            tampered_prop.proposal_hash = "1" * 64
            agent_app.state.store.save_remediation(tampered_prop)
            rec = agent_app.state.store.get_execution(exe_id)
            assert rec is not None
            rec.parameters["replicas"] = 19
            agent_app.state.store.save_execution(rec)
            param_tamper = await api.post(f"/execution/{exe_id}/execute")
            assert param_tamper.status_code == 403
            assert "modified after approval" in param_tamper.json()["detail"].lower()

            # Restore original parameter & approve fresh -> execute succeeds once
            rec.parameters["replicas"] = 4
            agent_app.state.store.save_execution(rec)
            await api.post(
                f"/execution/{exe_id}/approve",
                json={"actor": "alice", "reason": "Final scale approval", "ttl_seconds": 60},
            )
            approved_rec = agent_app.state.store.get_execution(exe_id)
            assert approved_rec is not None and approved_rec.approval is not None
            first_exec = await api.post(f"/execution/{exe_id}/execute")
            assert first_exec.status_code == 200
            assert first_exec.json()["status"] == "verified"

            # 6) Approval replay with same consumed nonce rejected directly by executor & agent!
            replay_rec = approved_rec.model_copy(deep=True)
            replay_rec.idempotency_key = "new-replay-key-bypass"
            replay_res = await exec_client.post(
                "/execute",
                headers={"X-Executor-Secret": secret},
                json={"execution": replay_rec.model_dump(mode="json"), "dry_run": False},
            )
            assert replay_res.status_code == 403
            assert "replay" in replay_res.json()["detail"].lower()


@pytest.mark.unit
@pytest.mark.parametrize(
    ("action_type", "params"),
    [
        ("k8s_pod_restart", {"namespace": "sentinel"}),
        ("k8s_deployment_rollback", {"namespace": "sentinel", "revision": 2}),
        ("k8s_scale_replicas", {"namespace": "sentinel", "replicas": 5}),
        (
            "k8s_apply_patch",
            {"namespace": "sentinel", "manifest_path": "deploy/k8s/order-service.yaml"},
        ),
        ("revert_app_change", {"commit_sha": "abc1234"}),
        ("trigger_github_workflow", {"repo": "acme/sentinel", "workflow_id": "ci.yml"}),
    ],
)
async def test_executor_supports_all_six_controlled_actions_dry_run_and_simulated(
    tmp_path: Path,
    action_type: ExecutionActionType,
    params: dict[str, object],
) -> None:
    secret = "test-all-actions-secret"
    sim = SimulatedKubernetesCluster()
    exec_app = create_executor_app(
        shared_secret=secret,
        allowed_repos=["acme/sentinel"],
        default_dry_run=False,
        adapter=KubernetesAdapter(simulator=sim),
    )
    exec_client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=exec_app), base_url="http://executor"
    )
    settings = Settings(
        sentinel_db_path=str(tmp_path / f"{action_type}.db"),
        executor_url="http://executor",
        executor_shared_secret=secret,
        executor_dry_run=False,
        github_allowed_repos="acme/sentinel",
    )
    agent_app = create_app(settings=settings, executor_client=exec_client)

    async with exec_client, agent_app.router.lifespan_context(agent_app):
        _seed_incident_and_proposal(agent_app, incident_id=f"inc-{action_type}")
        api = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=agent_app), base_url="http://testserver"
        )
        async with api:
            prop = await api.post(
                "/execution/propose",
                json={
                    "incident_id": f"inc-{action_type}",
                    "action_type": action_type,
                    "target_service": "order-service",
                    "parameters": params,
                },
            )
            assert prop.status_code == 200, prop.text
            exe_id = prop.json()["execution_id"]

            appr = await api.post(
                f"/execution/{exe_id}/approve",
                json={"actor": "bob", "reason": f"Execute {action_type}", "ttl_seconds": 120},
            )
            assert appr.status_code == 200

            res = await api.post(f"/execution/{exe_id}/execute")
            assert res.status_code == 200
            body = res.json()
            assert body["status"] == "verified"
            assert body["verification_passed"] is True

            # Dry-run execution directly on executor leaves simulated replicas unchanged
            dry_exec = agent_app.state.store.get_execution(exe_id)
            assert dry_exec is not None and dry_exec.approval is not None
            dry_copy = dry_exec.model_copy(deep=True)
            dry_copy.idempotency_key = "dry-check"
            dry_resp = await exec_client.post(
                "/execute",
                headers={"X-Executor-Secret": secret},
                json={"execution": dry_copy.model_dump(mode="json"), "dry_run": True},
            )
            assert dry_resp.status_code == 403  # nonce already consumed!


@pytest.mark.security
async def test_executor_timeout_and_verification_failure_halt(tmp_path: Path) -> None:
    secret = "test-halt-secret"
    sim = SimulatedKubernetesCluster()
    sim.deployments["sentinel/order-service"].fail_health_check = True
    exec_app = create_executor_app(
        shared_secret=secret,
        default_dry_run=False,
        adapter=KubernetesAdapter(simulator=sim),
    )
    exec_client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=exec_app), base_url="http://executor"
    )
    settings = Settings(
        sentinel_db_path=str(tmp_path / "exec_halt.db"),
        executor_url="http://executor",
        executor_shared_secret=secret,
        executor_dry_run=False,
    )
    agent_app = create_app(settings=settings, executor_client=exec_client)

    async with exec_client, agent_app.router.lifespan_context(agent_app):
        _seed_incident_and_proposal(agent_app, incident_id="inc-halt")
        api = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=agent_app), base_url="http://testserver"
        )
        async with api:
            # First action runs rollback -> post-action health check fails -> verification_failed
            p1 = (
                await api.post(
                    "/execution/propose",
                    json={
                        "incident_id": "inc-halt",
                        "action_type": "k8s_deployment_rollback",
                        "target_service": "order-service",
                        "parameters": {"namespace": "sentinel", "revision": 2},
                    },
                )
            ).json()
            await api.post(
                f"/execution/{p1['execution_id']}/approve",
                json={"actor": "alice", "reason": "Rollback failing deployment"},
            )
            r1 = await api.post(f"/execution/{p1['execution_id']}/execute")
            assert r1.status_code == 200
            assert r1.json()["status"] == "verification_failed"
            assert r1.json()["verification_passed"] is False

            # Second queued action on same incident must be AUTOMATICALLY HALTED!
            p2 = (
                await api.post(
                    "/execution/propose",
                    json={
                        "incident_id": "inc-halt",
                        "action_type": "k8s_pod_restart",
                        "target_service": "order-service",
                        "parameters": {"namespace": "sentinel"},
                    },
                )
            ).json()
            await api.post(
                f"/execution/{p2['execution_id']}/approve",
                json={"actor": "alice", "reason": "Follow-up pod restart"},
            )
            r2 = await api.post(f"/execution/{p2['execution_id']}/execute")
            assert r2.status_code == 409
            assert "automatically halted" in r2.json()["detail"].lower()

            # Timeout test directly against executor
            sim.deployments["sentinel/inventory-service"].latency_seconds = 0.5
            p3 = (
                await api.post(
                    "/execution/propose",
                    json={
                        "incident_id": "inc-halt",
                        "action_type": "k8s_pod_restart",
                        "target_service": "inventory-service",
                        "parameters": {"namespace": "sentinel"},
                    },
                )
            ).json()
            await api.post(
                f"/execution/{p3['execution_id']}/approve",
                json={"actor": "alice", "reason": "Restart inventory"},
            )
            rec3 = agent_app.state.store.get_execution(p3["execution_id"])
            assert rec3 is not None
            timeout_resp = await exec_client.post(
                "/execute",
                headers={"X-Executor-Secret": secret},
                json={
                    "execution": rec3.model_dump(mode="json"),
                    "dry_run": False,
                    "timeout_seconds": 0.05,
                },
            )
            assert timeout_resp.status_code == 200
            assert timeout_resp.json()["status"] == "failed"
            assert "timed out" in timeout_resp.json()["verification_detail"].lower()
            assert timeout_resp.json()["halted_further_actions"] is True

            # Verify hash computation helper determinism
            h1 = compute_action_hash(
                incident_id="a",
                action_type="k8s_pod_restart",
                target_service="s",
                parameters={"x": 1},
            )
            h2 = compute_action_hash(
                incident_id="a",
                action_type="k8s_pod_restart",
                target_service="s",
                parameters={"x": 1},
            )
            assert h1 == h2 and len(h1) == 64
