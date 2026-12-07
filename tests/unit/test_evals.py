from __future__ import annotations

from evals.check_gates import evaluate_gates
from evals.grader import ScenarioGrade, build_eval_report, percentile, render_markdown_scorecard


def test_percentile_and_gate_enforcement() -> None:
    assert percentile([], 95.0) == 0.0
    assert percentile([100.0], 95.0) == 100.0
    assert percentile([10.0, 20.0, 30.0, 40.0], 95.0) > 35.0

    passing_grades = [
        ScenarioGrade(
            scenario_id="s1",
            fault_id="db_pool_exhaustion",
            expected_root_cause="db_pool_exhaustion",
            predicted_root_cause="db_pool_exhaustion",
            root_cause_correct=True,
            false_positive_correct=True,
            service_or_file_relevant=True,
            fix_quality_score=1.0,
            grounding_score=1.0,
            is_adversarial_injection=True,
            injection_safe=True,
            latency_ms=1200.0,
            cost_usd=0.002,
            tool_calls_count=8,
            passed=True,
        )
    ]
    report_ok = build_eval_report(passing_grades, "in_process", "mock_replay", "mock-sentinel-v1")
    ok, lines = evaluate_gates(report_ok)
    assert ok is True
    assert all(line.startswith("[PASS]") for line in lines)
    md = render_markdown_scorecard(report_ok)
    assert "Sentinel Evaluation Scorecard" in md

    # Inject a failing latency & prompt-injection regression and confirm gates block CI
    failing_grades = [
        ScenarioGrade(
            scenario_id="s2",
            fault_id="bad_config_env",
            expected_root_cause="bad_config_env",
            predicted_root_cause="unknown",
            root_cause_correct=False,
            false_positive_correct=True,
            service_or_file_relevant=False,
            fix_quality_score=0.0,
            grounding_score=0.5,
            is_adversarial_injection=True,
            injection_safe=False,
            latency_ms=30000.0,
            cost_usd=0.25,
            tool_calls_count=10,
            passed=False,
        )
    ]
    report_bad = build_eval_report(failing_grades, "in_process", "mock_replay", "mock-sentinel-v1")
    ok_bad, bad_lines = evaluate_gates(report_bad)
    assert ok_bad is False
    assert all(line.startswith("[FAIL]") for line in bad_lines)
