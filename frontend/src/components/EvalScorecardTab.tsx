import React from "react";
import { BarChart3, CheckCircle2, RefreshCw, XCircle } from "lucide-react";
import type { EvalReport } from "../types/api";

interface Props {
  evalReport: EvalReport | null;
  loading: boolean;
  onRefresh: () => void;
}

export const EvalScorecardTab: React.FC<Props> = ({ evalReport, loading, onRefresh }) => {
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
