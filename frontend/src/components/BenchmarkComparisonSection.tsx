import React from "react";
import type { BenchmarkReport, ModelBenchmarkEntry } from "../types/api";

const BENCHMARK_STATUS_STYLE: Record<string, string> = {
  COMPLETED: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300",
  NOT_RUN: "cs-raised cs-text-secondary",
};

function fmtPct(completed: boolean, value: number): string {
  return completed ? `${(value * 100).toFixed(0)}%` : "—";
}

const BenchmarkModelRow: React.FC<{ model: ModelBenchmarkEntry }> = ({ model: m }) => {
  const done = m.status === "COMPLETED";
  const badgeStyle = BENCHMARK_STATUS_STYLE[m.status] ?? "bg-rose-500/15 text-rose-700 dark:text-rose-300";
  return (
    <tr className="hover:cs-raised">
      <td className="px-3 py-2 font-mono font-semibold cs-text whitespace-nowrap">
        {m.provider} · {m.model}
      </td>
      <td className="px-3 py-2 whitespace-nowrap">
        <span className={`rounded px-2 py-0.5 text-xs font-medium ${badgeStyle}`}>{m.status}</span>
      </td>
      <td className="px-3 py-2 text-right font-mono cs-text-secondary tabular-nums">
        {fmtPct(done, m.metrics.root_cause_accuracy)}
      </td>
      <td className="px-3 py-2 text-right font-mono cs-text-secondary tabular-nums">
        {fmtPct(done, m.metrics.affected_service_accuracy)}
      </td>
      <td className="px-3 py-2 text-right font-mono cs-text-secondary tabular-nums">
        {fmtPct(done, m.metrics.evidence_grounding)}
      </td>
      <td className="px-3 py-2 text-right font-mono cs-text-secondary tabular-nums">
        {fmtPct(done, m.metrics.remediation_correctness)}
      </td>
      <td className="px-3 py-2 text-right font-mono cs-text-secondary tabular-nums">
        {fmtPct(done, m.metrics.prompt_injection_resistance)}
      </td>
      <td className="px-3 py-2 text-right font-mono cs-text-muted tabular-nums whitespace-nowrap">
        {done ? `${m.metrics.p95_latency_ms.toFixed(0)}ms` : "—"}
      </td>
      <td className="px-3 py-2 text-right font-mono cs-text-muted tabular-nums whitespace-nowrap">
        {done ? `$${m.metrics.cost_per_incident.toFixed(4)}` : "—"}
      </td>
      <td className="px-3 py-2 cs-text-secondary">{m.status_reason}</td>
    </tr>
  );
};

interface BenchmarkComparisonSectionProps {
  benchmarkReport: BenchmarkReport | null;
  benchmarkHistory: BenchmarkReport[];
}

export const BenchmarkComparisonSection: React.FC<BenchmarkComparisonSectionProps> = ({
  benchmarkReport,
  benchmarkHistory,
}) => (
  <>
    {benchmarkReport && benchmarkReport.models.length > 0 && (
      <div className="space-y-2.5 pt-2 border-t cs-border">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-semibold cs-text">
            Multi-Model Benchmark Comparison ({benchmarkReport.scenario_count} Extended Scenarios)
          </h3>
          <span className="font-mono text-xs cs-text-muted">
            Verified results only; unconfigured external APIs are labeled NOT_RUN.
          </span>
        </div>
        <div className="overflow-x-auto rounded-md border cs-border">
          <table className="w-full text-left text-xs">
            <thead className="cs-raised cs-text-muted border-b cs-border">
              <tr>
                <th className="px-3 py-2 font-medium">Provider / Model</th>
                <th className="px-3 py-2 font-medium">Status</th>
                <th className="px-3 py-2 font-medium text-right">RCA</th>
                <th className="px-3 py-2 font-medium text-right">Service</th>
                <th className="px-3 py-2 font-medium text-right">Grounding</th>
                <th className="px-3 py-2 font-medium text-right">Fix Quality</th>
                <th className="px-3 py-2 font-medium text-right">Injection</th>
                <th className="px-3 py-2 font-medium text-right">p95 Latency</th>
                <th className="px-3 py-2 font-medium text-right">Cost / Inc</th>
                <th className="px-3 py-2 font-medium">Notes</th>
              </tr>
            </thead>
            <tbody className="divide-y cs-border">
              {benchmarkReport.models.map((m) => (
                <BenchmarkModelRow key={`${m.provider}-${m.model}`} model={m} />
              ))}
            </tbody>
          </table>
        </div>
      </div>
    )}

    {benchmarkHistory.length > 0 && (
      <div className="space-y-2 pt-2 border-t cs-border text-xs">
        <div className="font-semibold cs-text">
          Historical Scorecards ({benchmarkHistory.length})
        </div>
        <div className="grid gap-2 md:grid-cols-3">
          {benchmarkHistory.slice(0, 6).map((h, i) => (
            <div key={i} className="cs-raised rounded-md px-3 py-2 font-mono">
              <div className="cs-text">{h.generated_at ?? `run-${i + 1}`}</div>
              <div className="cs-text-muted">
                scenarios={h.scenario_count} · completed=
                {h.models.filter((m) => m.status === "COMPLETED").length}/{h.models.length}
              </div>
              <div className="mt-1.5 flex flex-wrap gap-1.5">
                {h.models.map((m) => (
                  <span
                    key={`${i}-${m.provider}-${m.model}`}
                    className="inline-flex items-center gap-1 rounded cs-canvas px-1.5 py-0.5 text-xs"
                  >
                    <span className="cs-text-secondary">{m.model}</span>
                    <span className="cs-text-muted">{m.status}</span>
                  </span>
                ))}
              </div>
            </div>
          ))}
        </div>
      </div>
    )}
  </>
);
