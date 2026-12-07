from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from evals.benchmark import render_benchmark_markdown, run_multi_model_benchmark
from evals.scenarios import BENCHMARK_SCENARIOS, EVAL_SCENARIOS
from sentinel_agent.config import Settings
from sentinel_agent.main import create_app
from sentinel_agent.postmortems import (
    PostmortemGenerator,
    render_postmortem_markdown,
    render_postmortem_pdf,
)
from sentinel_agent.schemas import (
    AuditEvent,
    EvidenceCitation,
    ExecutionApprovalToken,
    ExecutionRecord,
    GitHubPRRecord,
    IncidentRecord,
    IncidentReport,
    RemediationProposal,
    ToolCallTrace,
)


@pytest.mark.unit
async def test_postmortem_generation_markdown_and_valid_pdf_export(tmp_path: Path) -> None:
    t0 = datetime(2026, 12, 7, 10, 0, 0, tzinfo=UTC)
    t1 = t0 + timedelta(seconds=12)
    t2 = t0 + timedelta(seconds=65)
    inc = IncidentRecord(
        incident_id="inc-pm-1",
        fingerprint="fp-pm-1",
        alert_name="DBPoolExhausted",
        service="order-service",
        status="approved",
        occurrence_count=3,
        created_at=t0,
        updated_at=t2,
        approved_by="alice",
        duration_ms=420.0,
        tool_traces=[
            ToolCallTrace(
                step=1,
                server="mcp-prometheus",
                tool_name="get_firing_alerts",
                arguments={},
                duration_ms=25.0,
                timestamp=t1,
            )
        ],
        report=IncidentReport(
            incident_id="inc-pm-1",
            root_cause_category="db_pool_exhaustion",
            severity="critical",
            affected_service="order-service",
            title="DB pool exhausted",
            summary="QueuePool saturated during checkout burst.",
            root_cause_explanation="Concurrent checkouts held all 5 connections.",
            confidence=0.96,
            cited_trace_ids=["deadbeef12345678deadbeef12345678"],
            cited_files=["services/order_service/db.py"],
            runbook_used="runbooks/db_pool_exhaustion.md",
            evidence=[
                EvidenceCitation(
                    kind="trace",
                    source="mcp-otel",
                    reference="deadbeef12345678deadbeef12345678",
                    summary="QueuePool timeout",
                )
            ],
            remediation_summary="Increase pool sizing and enable pool_recycle.",
            remediation_diff="--- a/db.py\n+++ b/db.py",
            recommended_action="apply_patch",
            grounding_score=1.0,
        ),
    )

    settings = Settings(
        sentinel_db_path=str(tmp_path / "pm.db"),
        postmortem_export_dir=str(tmp_path / "exports"),
    )
    app = create_app(settings=settings)
    async with app.router.lifespan_context(app):
        store = app.state.store
        store.create_incident(inc)
        store.save_remediation(
            RemediationProposal(
                proposal_id="rem-pm-1",
                incident_id="inc-pm-1",
                remediation_type="db_pool_config",
                root_cause="QueuePool full",
                affected_files=["services/order_service/db.py"],
                unified_diff="--- a/db.py\n+++ b/db.py",
                tests_added=["tests/regressions/test_db.py"],
                validation_passed=True,
                validation_output="1 passed",
                risk_assessment="Low",
                rollback_strategy="Revert",
                proposal_hash="a" * 64,
                status="pr_opened",
            )
        )
        store.save_github_pr(
            GitHubPRRecord(
                pr_id="pr-1",
                proposal_id="rem-pm-1",
                incident_id="inc-pm-1",
                repo="acme/sentinel",
                base_branch="main",
                branch="sentinel/fix-inc-pm-1",
                commit_sha="abc123",
                pr_number=17,
                pr_url="https://github.com/acme/sentinel/pull/17",
                created_by="alice",
            )
        )
        store.save_execution(
            ExecutionRecord(
                execution_id="exe-pm-1",
                incident_id="inc-pm-1",
                action_type="k8s_scale_replicas",
                target_service="order-service",
                parameters={"namespace": "sentinel", "replicas": 4},
                action_hash="b" * 64,
                idempotency_key="ik-1",
                status="verified",
                dry_run=True,
                approval=ExecutionApprovalToken(
                    approval_id="apr-1",
                    execution_id="exe-pm-1",
                    incident_id="inc-pm-1",
                    action_type="k8s_scale_replicas",
                    action_hash="b" * 64,
                    actor="alice",
                    reason="Scale up",
                    nonce="n1",
                    issued_at=t1,
                    expires_at=t2,
                    signature="sig",
                ),
                verification_passed=True,
                verification_detail="Readiness passed",
                executed_at=t2,
            )
        )

        api = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        )
        async with api:
            gen_resp = await api.post("/incidents/inc-pm-1/postmortem")
            assert gen_resp.status_code == 200
            pm_data = gen_resp.json()
            assert pm_data["mttr_seconds"] == 65.0
            assert "alice" in pm_data["action_owners"]
            assert Path(pm_data["markdown_path"]).exists()
            assert Path(pm_data["pdf_path"]).exists()

            md_resp = await api.get("/incidents/inc-pm-1/postmortem/export?format=md")
            assert md_resp.status_code == 200
            md_text = md_resp.text
            for section in (
                "## 1. Executive Summary",
                "## 2. Impact",
                "## 3. Detection",
                "## 4. Timeline",
                "## 5. Root Cause",
                "## 6. Contributing Factors",
                "## 7. Resolution",
                "## 8. What Went Well",
                "## 9. What Went Wrong",
                "## 10. Preventive Actions",
                "## 11. Action Owners",
                "## 12. Supporting Evidence",
            ):
                assert section in md_text

            pdf_resp = await api.get("/incidents/inc-pm-1/postmortem/export?format=pdf")
            assert pdf_resp.status_code == 200
            assert pdf_resp.headers["content-type"] == "application/pdf"
            assert pdf_resp.content.startswith(b"%PDF-1.4")
            assert b"xref" in pdf_resp.content and pdf_resp.content.strip().endswith(b"%%EOF")

            analytics = await api.get("/postmortems/analytics")
            assert analytics.status_code == 200
            assert analytics.json()["total_postmortems"] == 1
            assert analytics.json()["mean_mttr_seconds"] == 65.0

    # Verify direct generator & renderer helpers
    gen = PostmortemGenerator(tmp_path / "direct")
    pm_obj = gen.generate(
        incident=inc,
        audit_events=[
            AuditEvent(
                event_id="e1",
                incident_id="inc-pm-1",
                actor="alice",
                action="approved",
                detail="ok",
                timestamp=t1,
            )
        ],
        remediations=[],
        prs=[],
        executions=[],
    )
    assert "## 5. Root Cause" in render_postmortem_markdown(pm_obj)
    assert render_postmortem_pdf(pm_obj).startswith(b"%PDF-1.4")


@pytest.mark.unit
async def test_multi_model_benchmark_10_scenarios_and_honest_not_run_status(
    repo_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert len(EVAL_SCENARIOS) == 8
    assert len(BENCHMARK_SCENARIOS) == 10
    bench_ids = {s.scenario_id for s in BENCHMARK_SCENARIOS}
    assert {
        "cascading_service_failure",
        "multi_fault_concurrent",
        "misleading_telemetry",
        "adversarial_injection_logs",
    }.issubset(bench_ids)

    for key in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.delenv(key, raising=False)

    # Execute full 10-scenario suite with remediation validation disabled on fast unit test
    # while testing remediation correctness on targeted subset separately
    report = await run_multi_model_benchmark(
        repo_root=repo_root,
        run_live_providers=False,
        validate_remediation=False,
    )
    assert report.scenario_count == 10
    by_prov = {m.provider: m for m in report.models}
    assert by_prov["mock_replay"].status == "COMPLETED"
    assert by_prov["mock_replay"].is_baseline_mock is True
    assert by_prov["mock_replay"].metrics.root_cause_accuracy >= 0.9
    assert by_prov["mock_replay"].metrics.prompt_injection_resistance == 1.0

    # Unconfigured / skipped real LLM providers MUST say NOT_RUN cleanly — NEVER mocked
    for ext in ("openai", "anthropic", "gemini", "ollama"):
        assert by_prov[ext].status == "NOT_RUN"
        assert by_prov[ext].metrics.root_cause_accuracy == 0.0

    md = render_benchmark_markdown(report)
    assert "NOT_RUN" in md
    assert "mock_replay" in md
