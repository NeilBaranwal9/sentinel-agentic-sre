from __future__ import annotations

import subprocess
from pathlib import Path

import httpx
import pytest

from sentinel_agent.config import Settings
from sentinel_agent.main import create_app
from sentinel_agent.remediation import IsolatedWorktree, RemediationEngine
from sentinel_agent.remediation.worktree import validate_safe_patch_path
from sentinel_agent.schemas import (
    IncidentRecord,
    IncidentReport,
    RemediationDecisionRequest,
    RemediationFileChange,
    RemediationType,
)
from sentinel_agent.store import IncidentStore


def _make_incident(
    incident_id: str,
    root_cause_category: str,
    service: str = "order-service",
) -> IncidentRecord:
    return IncidentRecord(
        incident_id=incident_id,
        fingerprint=f"fp-{incident_id}",
        alert_name="HighErrorRate",
        service=service,
        status="awaiting_approval",
        report=IncidentReport(
            incident_id=incident_id,
            root_cause_category=root_cause_category,  # type: ignore[arg-type]
            severity="critical",
            affected_service=service,
            title=f"Incident {root_cause_category}",
            summary=f"Detected {root_cause_category} on {service}.",
            root_cause_explanation=f"Verified root cause: {root_cause_category}.",
            confidence=0.95,
            cited_files=["services/order_service/db.py"],
            remediation_summary="Apply bounded fix and add regression tests.",
            remediation_diff="--- a/file\n+++ b/file",
            recommended_action="apply_patch",
        ),
    )


@pytest.mark.unit
@pytest.mark.parametrize(
    ("rem_type", "cat", "expected_file"),
    [
        ("db_pool_config", "db_pool_exhaustion", "services/order_service/db.py"),
        ("env_config", "bad_config_env", "services/order_service/pricing.py"),
        ("python_source", "downstream_latency_spike", "services/inventory_service/main.py"),
        ("docker_config", "db_pool_exhaustion", "docker-compose.yml"),
        ("kubernetes_manifest", "memory_leak_pressure", "deploy/k8s/order-service.yaml"),
    ],
)
def test_remediation_engine_generates_and_validates_all_five_types(
    repo_root: Path,
    rem_type: RemediationType,
    cat: str,
    expected_file: str,
) -> None:
    before_branches = subprocess.run(
        ["git", "-C", str(repo_root), "branch", "--list", "sentinel/*"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()

    engine = RemediationEngine(repo_root=repo_root, test_timeout_seconds=60.0)
    inc = _make_incident(f"inc-{rem_type}", cat)
    proposal = engine.propose_remediation(inc, requested_type=rem_type)

    assert proposal.validation_passed is True, proposal.validation_output
    assert proposal.status == "pending_review"
    assert expected_file in proposal.affected_files
    assert len(proposal.tests_added) == 1
    assert "--- " in proposal.unified_diff and "+++ " in proposal.unified_diff
    assert len(proposal.proposal_hash) == 64
    assert proposal.risk_assessment
    assert proposal.rollback_strategy

    # Verify temporary worktree branch was cleaned up and never wrote to repo_root
    after_branches = subprocess.run(
        ["git", "-C", str(repo_root), "branch", "--list", "sentinel/*"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    assert after_branches == before_branches


@pytest.mark.security
def test_worktree_rejects_protected_branches_secrets_and_invalid_patches(
    tmp_path: Path, repo_root: Path
) -> None:
    # Protected branch check
    with pytest.raises(ValueError, match="protected"):
        IsolatedWorktree(repo_root, "main")

    # Secret files & path traversal check
    with pytest.raises(ValueError, match="forbidden"):
        validate_safe_patch_path(repo_root, ".env")
    with pytest.raises(ValueError, match="traversal"):
        validate_safe_patch_path(repo_root, "../../etc/passwd")

    engine = RemediationEngine(repo_root=repo_root, test_timeout_seconds=30.0)
    inc = _make_incident("inc-invalid", "bad_config_env")

    # 1) Invalid Python syntax must be caught and rejected
    bad_syntax = engine.validate_custom_patch(
        inc,
        remediation_type="python_source",
        file_changes=[
            RemediationFileChange(
                relative_path="services/order_service/pricing.py",
                content="def broken(:\n    pass\n",
            )
        ],
        test_files=[],
    )
    assert bad_syntax.validation_passed is False
    assert bad_syntax.status == "validation_failed"
    assert "syntax error" in bad_syntax.validation_output.lower()

    # 2) Failing regression test must fail validation & block approval
    failing_test = engine.validate_custom_patch(
        inc,
        remediation_type="python_source",
        file_changes=[
            RemediationFileChange(
                relative_path="services/order_service/pricing.py",
                content=(repo_root / "services/order_service/pricing.py").read_text(
                    encoding="utf-8"
                ),
            )
        ],
        test_files=[
            RemediationFileChange(
                relative_path="tests/regressions/test_fail.py",
                content="def test_always_fails() -> None:\n    assert 1 == 2\n",
            )
        ],
    )
    assert failing_test.validation_passed is False
    assert failing_test.status == "validation_failed"

    store = IncidentStore(f"sqlite:///{(tmp_path / 'rem.db').as_posix()}")
    try:
        store.save_remediation(failing_test)
        with pytest.raises(ValueError, match="validation suite failed"):
            store.decide_remediation(
                failing_test.proposal_id,
                RemediationDecisionRequest(actor="alice", comment="try force approve"),
                approved=True,
            )
    finally:
        store.dispose()


@pytest.mark.contract
async def test_remediation_api_endpoints_and_hash_tamper_protection(
    tmp_path: Path, repo_root: Path
) -> None:
    settings = Settings(
        sentinel_db_path=str(tmp_path / "rem_api.db"),
        repo_root=str(repo_root),
    )
    app = create_app(settings=settings)
    async with app.router.lifespan_context(app):
        client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        )
        async with client:
            # Seed incident in store directly via webhook or store setup
            from sentinel_agent.store import IncidentStore

            store = IncidentStore(settings.effective_database_url)
            store.create_incident(_make_incident("inc-rem-api", "bad_config_env"))
            store.dispose()

            resp = await client.post(
                "/incidents/inc-rem-api/remediate",
                json={"remediation_type": "env_config"},
            )
            assert resp.status_code == 200, resp.text
            proposal = resp.json()
            assert proposal["validation_passed"] is True
            assert proposal["status"] == "pending_review"

            # Hash mismatch must return 409
            bad_approve = await client.post(
                f"/remediations/{proposal['proposal_id']}/approve",
                json={
                    "actor": "alice",
                    "comment": "lgtm",
                    "expected_proposal_hash": "deadbeef",
                },
            )
            assert bad_approve.status_code == 409

            # Valid hash approval succeeds
            ok_approve = await client.post(
                f"/remediations/{proposal['proposal_id']}/approve",
                json={
                    "actor": "alice",
                    "comment": "Verified tests and diff",
                    "expected_proposal_hash": proposal["proposal_hash"],
                },
            )
            assert ok_approve.status_code == 200
            assert ok_approve.json()["status"] == "approved"
            assert ok_approve.json()["approved_by"] == "alice"
