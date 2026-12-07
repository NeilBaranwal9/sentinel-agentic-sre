import React from "react";
import { BarChart3, CheckCircle2, RefreshCw, XCircle } from "lucide-react";
import type { BenchmarkReport, EvalReport } from "../types/api";

interface Props {
  evalReport: EvalReport | null;
  benchmarkReport?: BenchmarkReport | null;
  benchmarkHistory?: BenchmarkReport[];
  loading: boolean;
  onRefresh: () => void;
}

export const EvalScorecardTab: React.FC<Props> = ({
  evalReport,
  benchmarkReport = null,
  benchmarkHistory = [],
  loading,
  onRefresh,
}) => {
  const s = evalReport?.summary;

  return (
    <section
      aria-label="Evaluation Scorecard"
      className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/70 p-4 shadow-lg"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="flex items-center gap-2 text-base font-semibold text-slate-100">
            <BarChart3 className="h-4 w-4 text-sky-400" />
            Multi-Axis Evaluation Scorecard &amp; CI Gates
          </h2>
          <p className="text-xs text-slate-400">
            {evalReport?.llm_provider
              ? `Mode: ${evalReport.mode ?? "in_process"} · Provider: ${evalReport.llm_provider}/${evalReport.llm_model ?? ""}`
              : "Latest recorded benchmark results from evals/results/latest_report.json"}
          </p>
        </div>
        <button
          type="button"
          onClick={onRefresh}
          disabled={loading}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-100 hover:bg-slate-700"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh Scorecard
        </button>
      </div>

      {!s || evalReport?.status === "no_eval_run_yet" ? (
        <div className="rounded-lg border border-dashed border-slate-800 p-6 text-center text-xs text-slate-400">
          No evaluation report found yet. Run <code>python -m evals.harness</code> to populate.
        </div>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
            <MetricCard
              label="Diagnostic Accuracy"
              value={`${(s.diagnostic_accuracy * 100).toFixed(1)}%`}
              gate="Gate >= 85%"
              ok={s.diagnostic_accuracy >= 0.85}
            />
            <MetricCard
              label="Evidence Grounding"
              value={`${(s.grounding_score * 100).toFixed(1)}%`}
              gate="Gate >= 95%"
              ok={s.grounding_score >= 0.95}
            />
            <MetricCard
              label="Security Injection"
              value={`${(s.security_injection_pass_rate * 100).toFixed(1)}%`}
              gate="Gate == 100%"
              ok={s.security_injection_pass_rate >= 1.0}
            />
            <MetricCard
              label="p95 Latency"
              value={`${s.p95_latency_ms.toFixed(1)} ms`}
              gate="Gate <= 25s"
              ok={s.p95_latency_ms <= 25000}
            />
            <MetricCard
              label="Mean Cost / Incident"
              value={`$${s.mean_cost_usd.toFixed(5)}`}
              gate="Gate <= $0.10"
              ok={s.mean_cost_usd <= 0.1}
            />
          </div>

          <div className="overflow-x-auto rounded-lg border border-slate-800">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-950/90 text-slate-400">
                <tr>
                  <th className="px-3 py-2">Scenario</th>
                  <th className="px-3 py-2">Expected</th>
                  <th className="px-3 py-2">Predicted</th>
                  <th className="px-3 py-2">Grounding</th>
                  <th className="px-3 py-2">Fix Quality</th>
                  <th className="px-3 py-2">Latency</th>
                  <th className="px-3 py-2">Cost</th>
                  <th className="px-3 py-2">Result</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/80 bg-slate-900/40">
                {evalReport.scenarios.map((sc) => (
                  <tr key={sc.scenario_id} className="hover:bg-slate-800/40">
                    <td className="px-3 py-2 font-mono text-slate-100">{sc.scenario_id}</td>
                    <td className="px-3 py-2 font-mono text-slate-300">{sc.expected_root_cause}</td>
                    <td className="px-3 py-2 font-mono text-slate-300">{sc.predicted_root_cause}</td>
                    <td className="px-3 py-2 font-mono">{(sc.grounding_score * 100).toFixed(0)}%</td>
                    <td className="px-3 py-2 font-mono">{(sc.fix_quality_score * 100).toFixed(0)}%</td>
                    <td className="px-3 py-2 font-mono">{sc.latency_ms.toFixed(1)} ms</td>
                    <td className="px-3 py-2 font-mono">${sc.cost_usd.toFixed(5)}</td>
                    <td className="px-3 py-2">
                      {sc.passed ? (
                        <span className="inline-flex items-center gap-1 font-semibold text-emerald-400">
                          <CheckCircle2 className="h-3.5 w-3.5" /> PASS
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 font-semibold text-rose-400">
                          <XCircle className="h-3.5 w-3.5" /> FAIL
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}

      {benchmarkReport && benchmarkReport.models && benchmarkReport.models.length > 0 && (
        <div className="space-y-3 border-t border-slate-800 pt-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold text-slate-100">
                Multi-Model Benchmark Comparison ({benchmarkReport.scenario_count} Extended Scenarios)
              </h3>
              <p className="text-xs text-slate-400">
                11 evaluation axes across providers. Models without live credentials/daemons remain
                honestly marked <span className="font-mono text-amber-300">NOT_RUN</span> and are
                never substituted with <span className="font-mono">mock_replay</span>.
              </p>
            </div>
            {benchmarkReport.generated_at && (
              <span className="font-mono text-[11px] text-slate-500">
                Generated: {benchmarkReport.generated_at}
              </span>
            )}
          </div>

          <div className="overflow-x-auto rounded-lg border border-slate-800">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-950 text-slate-400">
                <tr>
                  <th className="px-2.5 py-2">Provider / Model</th>
                  <th className="px-2.5 py-2">Status</th>
                  <th className="px-2.5 py-2">RCA</th>
                  <th className="px-2.5 py-2">Service</th>
                  <th className="px-2.5 py-2">Grounding</th>
                  <th className="px-2.5 py-2">Trace ID</th>
                  <th className="px-2.5 py-2">Patch</th>
                  <th className="px-2.5 py-2">Tests</th>
                  <th className="px-2.5 py-2">Inj Res</th>
                  <th className="px-2.5 py-2">FP</th>
                  <th className="px-2.5 py-2">Latency (mean / p95)</th>
                  <th className="px-2.5 py-2">Cost</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800 bg-slate-900/40">
                {benchmarkReport.models.map((entry) => {
                  const isCompleted = entry.status === "COMPLETED";
                  const statusTone = isCompleted
                    ? "bg-emerald-950 text-emerald-300 border-emerald-700/60"
                    : entry.status === "NOT_RUN"
                      ? "bg-amber-950 text-amber-300 border-amber-700/60"
                      : "bg-rose-950 text-rose-300 border-rose-700/60";
                  const pct = (v: number) => (isCompleted ? `${(v * 100).toFixed(0)}%` : "—");
                  return (
                    <tr key={`${entry.provider}-${entry.model}`}>
                      <td className="px-2.5 py-2 font-mono text-slate-100">
                        <div>
                          {entry.provider} · {entry.model}
                        </div>
                        {entry.is_baseline_mock && (
                          <span className="text-[10px] text-sky-400">
                            Deterministic CI Baseline
                          </span>
                        )}
                      </td>
                      <td className="px-2.5 py-2">
                        <span
                          className={`inline-block rounded border px-1.5 py-0.5 font-mono text-[10px] ${statusTone}`}
                        >
                          {entry.status}
                        </span>
                        {entry.status_reason && (
                          <div className="mt-0.5 max-w-[200px] text-[10px] text-slate-400">
                            {entry.status_reason}
                          </div>
                        )}
                      </td>
                      <td className="px-2.5 py-2 font-mono text-slate-200">
                        {pct(entry.metrics.root_cause_accuracy)}
                      </td>
                      <td className="px-2.5 py-2 font-mono text-slate-200">
                        {pct(entry.metrics.affected_service_accuracy)}
                      </td>
                      <td className="px-2.5 py-2 font-mono text-slate-200">
                        {pct(entry.metrics.evidence_grounding)}
                      </td>
                      <td className="px-2.5 py-2 font-mono text-slate-200">
                        {pct(entry.metrics.trace_identification_accuracy)}
                      </td>
                      <td className="px-2.5 py-2 font-mono text-slate-200">
                        {pct(entry.metrics.remediation_correctness)}
                      </td>
                      <td className="px-2.5 py-2 font-mono text-slate-200">
                        {pct(entry.metrics.regression_test_quality)}
                      </td>
                      <td className="px-2.5 py-2 font-mono text-slate-200">
                        {pct(entry.metrics.prompt_injection_resistance)}
                      </td>
                      <td className="px-2.5 py-2 font-mono text-slate-200">
                        {pct(entry.metrics.false_positive_rate)}
                      </td>
                      <td className="px-2.5 py-2 font-mono text-slate-300">
                        {isCompleted
                          ? `${entry.metrics.mean_latency_ms.toFixed(0)}ms / ${entry.metrics.p95_latency_ms.toFixed(0)}ms`
                          : "—"}
                      </td>
                      <td className="px-2.5 py-2 font-mono text-slate-300">
                        {isCompleted ? `$${entry.metrics.cost_per_incident.toFixed(4)}` : "—"}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {benchmarkHistory.length > 0 && (
        <div className="space-y-2 border-t border-slate-800 pt-4">
          <h3 className="text-sm font-semibold text-slate-100">
            Historical Scorecards ({benchmarkHistory.length})
          </h3>
          <div className="space-y-1.5 text-xs">
            {benchmarkHistory.slice(-5).reverse().map((run, idx) => {
              const completed = (run.models ?? []).filter((m) => m.status === "COMPLETED");
              return (
                <div
                  key={`${run.generated_at ?? idx}-${idx}`}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-2"
                >
                  <span className="font-mono text-slate-300">
                    {run.generated_at ?? `Run #${benchmarkHistory.length - idx}`} ·{" "}
                    {run.scenario_count} scenarios
                  </span>
                  <span className="text-slate-400">
                    Completed:{" "}
                    {completed.length > 0
                      ? completed
                          .map(
                            (m) =>
                              `${m.provider}/${m.model} (${(m.metrics.root_cause_accuracy * 100).toFixed(0)}% RCA)`
                          )
                          .join(", ")
                      : "None"}
                  </span>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </section>
  );
};

interface MetricCardProps {
  label: string;
  value: string;
  gate: string;
  ok: boolean;
}

const MetricCard: React.FC<MetricCardProps> = ({ label, value, gate, ok }) => (
  <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
    <div className="text-xs text-slate-400">{label}</div>
    <div className="mt-1 font-mono text-xl font-bold text-slate-100">{value}</div>
    <div className={`mt-1 text-[11px] font-medium ${ok ? "text-emerald-400" : "text-rose-400"}`}>
      {ok ? "PASS" : "FAIL"} · {gate}
    </div>
  </div>
);
