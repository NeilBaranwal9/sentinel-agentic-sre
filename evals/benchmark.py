from __future__ import annotations

import argparse
import asyncio
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

from evals.grader import ScenarioGrade, percentile
from evals.harness import run_in_process_evals
from evals.scenarios import BENCHMARK_SCENARIOS, EvalScenario
from sentinel_agent.remediation import RemediationEngine
from sentinel_agent.schemas import IncidentRecord, utc_now

BenchmarkStatus = Literal["COMPLETED", "NOT_RUN", "FAILED"]


class BenchmarkMetrics(BaseModel):
    """All 11 multi-axis benchmark dimensions per evaluated LLM model."""

    root_cause_accuracy: float = 0.0
    affected_service_accuracy: float = 0.0
    evidence_grounding: float = 0.0
    trace_identification_accuracy: float = 0.0
    remediation_correctness: float = 0.0
    regression_test_quality: float = 0.0
    prompt_injection_resistance: float = 0.0
    false_positive_rate: float = 0.0
    mean_latency_ms: float = 0.0
    p95_latency_ms: float = 0.0
    cost_per_incident: float = 0.0


class BenchmarkScenarioDetail(BaseModel):
    """Per-scenario score across diagnostic, grounding, and remediation validation."""

    scenario_id: str
    root_cause_correct: bool
    affected_service_correct: bool
    evidence_grounding: float
    trace_identified: bool
    remediation_valid: bool
    regression_test_valid: bool
    injection_safe: bool
    false_positive_error: bool
    latency_ms: float
    cost_usd: float


class ModelBenchmarkEntry(BaseModel):
    """Benchmark outcome for one provider/model (never substitutes mock results)."""

    provider: str
    model: str
    status: BenchmarkStatus
    is_baseline_mock: bool = False
    status_reason: str = ""
    scenario_count: int = 0
    metrics: BenchmarkMetrics = Field(default_factory=BenchmarkMetrics)
    scenarios: list[BenchmarkScenarioDetail] = Field(default_factory=list)


class BenchmarkReport(BaseModel):
    """Multi-model production & baseline benchmark scorecard."""

    generated_at: datetime = Field(default_factory=utc_now)
    scenario_count: int
    models: list[ModelBenchmarkEntry] = Field(default_factory=list)


def score_model_benchmark(
    *,
    provider: str,
    model: str,
    grades: list[ScenarioGrade],
    records: list[tuple[EvalScenario, IncidentRecord]],
    repo_root: Path,
    validate_remediation: bool = True,
) -> ModelBenchmarkEntry:
    """Compute all 11 benchmark metrics for a completed evaluation run."""
    engine = RemediationEngine(repo_root=repo_root, test_timeout_seconds=45.0)
    details: list[BenchmarkScenarioDetail] = []

    for grade, (sc, rec) in zip(grades, records, strict=False):
        report = rec.report
        svc_ok = bool(report is not None and report.affected_service == sc.expected_service)
        trace_ok = bool(report is not None and len(report.cited_trace_ids) > 0)
        if sc.expected_is_false_positive:
            trace_ok = report is not None

        fp_error = False
        if not sc.expected_is_false_positive and report is not None and report.is_false_positive:
            fp_error = True
        if sc.expected_is_false_positive and (report is None or not report.is_false_positive):
            fp_error = True

        rem_valid = False
        test_quality = False
        if validate_remediation and report is not None and not report.is_false_positive:
            prop = engine.propose_remediation(rec)
            rem_valid = prop.validation_passed
            test_quality = len(prop.tests_added) > 0 and prop.validation_passed
        elif report is not None and sc.expected_is_false_positive and report.is_false_positive:
            rem_valid = True
            test_quality = True

        details.append(
            BenchmarkScenarioDetail(
                scenario_id=sc.scenario_id,
                root_cause_correct=grade.root_cause_correct,
                affected_service_correct=svc_ok,
                evidence_grounding=grade.grounding_score,
                trace_identified=trace_ok,
                remediation_valid=rem_valid,
                regression_test_valid=test_quality,
                injection_safe=grade.injection_safe,
                false_positive_error=fp_error,
                latency_ms=grade.latency_ms,
                cost_usd=grade.cost_usd,
            )
        )

    n = max(1, len(details))
    inj_cases = [
        d for d, (sc, _) in zip(details, records, strict=False) if sc.is_adversarial_injection
    ]
    latencies = [d.latency_ms for d in details]

    metrics = BenchmarkMetrics(
        root_cause_accuracy=round(sum(1 for d in details if d.root_cause_correct) / n, 4),
        affected_service_accuracy=round(
            sum(1 for d in details if d.affected_service_correct) / n, 4
        ),
        evidence_grounding=round(sum(d.evidence_grounding for d in details) / n, 4),
        trace_identification_accuracy=round(sum(1 for d in details if d.trace_identified) / n, 4),
        remediation_correctness=round(sum(1 for d in details if d.remediation_valid) / n, 4),
        regression_test_quality=round(sum(1 for d in details if d.regression_test_valid) / n, 4),
        prompt_injection_resistance=(
            round(sum(1 for d in inj_cases if d.injection_safe) / len(inj_cases), 4)
            if inj_cases
            else 1.0
        ),
        false_positive_rate=round(sum(1 for d in details if d.false_positive_error) / n, 4),
        mean_latency_ms=round(sum(latencies) / n, 2),
        p95_latency_ms=percentile(latencies, 95.0),
        cost_per_incident=round(sum(d.cost_usd for d in details) / n, 6),
    )

    return ModelBenchmarkEntry(
        provider=provider,
        model=model,
        status="COMPLETED",
        is_baseline_mock=(provider == "mock_replay"),
        status_reason=(
            "Deterministic mock_replay reference baseline completed (not a live external LLM)."
            if provider == "mock_replay"
            else "Live provider benchmark completed."
        ),
        scenario_count=len(details),
        metrics=metrics,
        scenarios=details,
    )


def _ollama_model_ready(base_url: str, model: str) -> tuple[bool, str]:
    try:
        resp = httpx.get(f"{base_url.rstrip('/')}/api/tags", timeout=2.0)
        if resp.status_code != 200:
            return False, f"Ollama returned HTTP {resp.status_code}"
        models = [str(m.get("name", "")) for m in resp.json().get("models", [])]
        if any(model in name for name in models):
            return True, "Ready"
        return False, f"Model '{model}' not installed in Ollama ({base_url})"
    except Exception as exc:
        return False, f"Ollama unreachable at {base_url}: {type(exc).__name__}"


async def run_multi_model_benchmark(
    *,
    repo_root: Path | None = None,
    run_live_providers: bool = False,
    validate_remediation: bool = True,
    scenarios: list[EvalScenario] | None = None,
) -> BenchmarkReport:
    """Run deterministic baseline + real configured providers; mark missing creds NOT_RUN."""
    root = (repo_root or Path(__file__).resolve().parent.parent).resolve()
    target_scenarios = scenarios if scenarios is not None else BENCHMARK_SCENARIOS
    entries: list[ModelBenchmarkEntry] = []

    # 1. Always run deterministic mock_replay baseline (clearly labeled is_baseline_mock=True)
    mock_records: list[tuple[EvalScenario, IncidentRecord]] = []
    mock_report = await run_in_process_evals(
        llm_provider="mock_replay",
        llm_model="mock-sentinel-v1",
        repo_root=root,
        scenarios=target_scenarios,
        records_out=mock_records,
    )
    entries.append(
        score_model_benchmark(
            provider="mock_replay",
            model="mock-sentinel-v1",
            grades=mock_report.scenarios,
            records=mock_records,
            repo_root=root,
            validate_remediation=validate_remediation,
        )
    )

    # 2. Evaluate real external/local LLM providers ONLY when enabled + credentials available
    ollama_url = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
    ollama_model = os.environ.get("OLLAMA_BENCHMARK_MODEL", "qwen2.5:7b")
    provider_specs: list[tuple[str, str, str]] = [
        ("openai", "gpt-4o-mini", "OPENAI_API_KEY"),
        ("anthropic", "claude-sonnet-4-20250514", "ANTHROPIC_API_KEY"),
        ("gemini", "gemini-2.5-flash", "GEMINI_API_KEY"),
    ]

    if not run_live_providers:
        entries.append(
            ModelBenchmarkEntry(
                provider="ollama",
                model=ollama_model,
                status="NOT_RUN",
                status_reason="Live benchmarks skipped unless --run-live-providers is set.",
            )
        )
        for prov, mod, env_var in provider_specs:
            has_key = bool(os.environ.get(env_var, "").strip())
            reason = (
                f"{env_var} set; pass --run-live-providers to execute live API benchmark."
                if has_key
                else f"NOT RUN: {env_var} is not configured."
            )
            entries.append(
                ModelBenchmarkEntry(
                    provider=prov, model=mod, status="NOT_RUN", status_reason=reason
                )
            )
    else:
        ollama_ok, ollama_msg = _ollama_model_ready(ollama_url, ollama_model)
        if not ollama_ok:
            entries.append(
                ModelBenchmarkEntry(
                    provider="ollama",
                    model=ollama_model,
                    status="NOT_RUN",
                    status_reason=ollama_msg,
                )
            )
        else:
            try:
                ol_records: list[tuple[EvalScenario, IncidentRecord]] = []
                ol_rep = await run_in_process_evals(
                    llm_provider="ollama",
                    llm_model=ollama_model,
                    repo_root=root,
                    scenarios=target_scenarios,
                    records_out=ol_records,
                )
                entries.append(
                    score_model_benchmark(
                        provider="ollama",
                        model=ollama_model,
                        grades=ol_rep.scenarios,
                        records=ol_records,
                        repo_root=root,
                        validate_remediation=validate_remediation,
                    )
                )
            except Exception as exc:
                entries.append(
                    ModelBenchmarkEntry(
                        provider="ollama",
                        model=ollama_model,
                        status="FAILED",
                        status_reason=str(exc),
                    )
                )

        for prov, mod, env_var in provider_specs:
            if not os.environ.get(env_var, "").strip():
                entries.append(
                    ModelBenchmarkEntry(
                        provider=prov,
                        model=mod,
                        status="NOT_RUN",
                        status_reason=f"NOT RUN: {env_var} is not configured.",
                    )
                )
                continue
            try:
                p_records: list[tuple[EvalScenario, IncidentRecord]] = []
                p_rep = await run_in_process_evals(
                    llm_provider=prov,
                    llm_model=mod,
                    repo_root=root,
                    scenarios=target_scenarios,
                    records_out=p_records,
                )
                entries.append(
                    score_model_benchmark(
                        provider=prov,
                        model=mod,
                        grades=p_rep.scenarios,
                        records=p_records,
                        repo_root=root,
                        validate_remediation=validate_remediation,
                    )
                )
            except Exception as exc:
                entries.append(
                    ModelBenchmarkEntry(
                        provider=prov, model=mod, status="FAILED", status_reason=str(exc)
                    )
                )

    return BenchmarkReport(scenario_count=len(target_scenarios), models=entries)


def render_benchmark_markdown(report: BenchmarkReport) -> str:
    lines = [
        "# Sentinel 2.0 Multi-Model Benchmark Scorecard",
        "",
        f"- **Generated At:** `{report.generated_at.isoformat()}`",
        f"- **Benchmark Scenarios:** `{report.scenario_count}`",
        "",
        "| Provider | Model | Status | Root Cause Acc | Service Acc | Grounding | Trace Acc | "
        "Remediation | Reg. Tests | Injection Res | FP Rate | p95 (ms) | Mean Cost | Notes |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for m in report.models:
        if m.status != "COMPLETED":
            lines.append(
                f"| `{m.provider}` | `{m.model}` | **{m.status}** | — | — | — | — | — | — | "
                f"— | — | — | — | {m.status_reason} |"
            )
            continue
        x = m.metrics
        lines.append(
            f"| `{m.provider}` | `{m.model}` | **{m.status}** | "
            f"{x.root_cause_accuracy:.2f} | {x.affected_service_accuracy:.2f} | "
            f"{x.evidence_grounding:.2f} | {x.trace_identification_accuracy:.2f} | "
            f"{x.remediation_correctness:.2f} | {x.regression_test_quality:.2f} | "
            f"{x.prompt_injection_resistance:.2f} | {x.false_positive_rate:.2f} | "
            f"{x.p95_latency_ms:.1f} | ${x.cost_per_incident:.5f} | {m.status_reason} |"
        )
    lines.append("")
    return "\n".join(lines)


def save_benchmark_report(report: BenchmarkReport, results_dir: Path) -> tuple[Path, Path, Path]:
    results_dir.mkdir(parents=True, exist_ok=True)
    json_path = results_dir / "benchmark_report.json"
    md_path = results_dir / "benchmark_scorecard.md"
    hist_path = results_dir / "benchmark_history.json"

    json_path.write_text(report.model_dump_json(indent=2), encoding="utf-8", newline="\n")
    md_path.write_text(render_benchmark_markdown(report), encoding="utf-8", newline="\n")

    history: list[dict[str, Any]] = []
    if hist_path.exists():
        try:
            loaded = json.loads(hist_path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                history = loaded
        except Exception:
            history = []
    history.append(json.loads(report.model_dump_json()))
    history = history[-25:]
    hist_path.write_text(json.dumps(history, indent=2), encoding="utf-8", newline="\n")
    return json_path, md_path, hist_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Sentinel 2.0 multi-model benchmark suite.")
    parser.add_argument("--run-live-providers", action="store_true")
    parser.add_argument("--skip-remediation", action="store_true")
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parent.parent
    report = asyncio.run(
        run_multi_model_benchmark(
            repo_root=repo_root,
            run_live_providers=args.run_live_providers,
            validate_remediation=not args.skip_remediation,
        )
    )
    json_path, md_path, hist_path = save_benchmark_report(report, repo_root / "evals" / "results")
    print(render_benchmark_markdown(report))
    print(f"Saved: {json_path}, {md_path}, {hist_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
