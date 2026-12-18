import React, { useState } from "react";
import { Award, CheckCircle2, RefreshCw, Search, ShieldCheck, XCircle } from "lucide-react";
import type { BenchmarkReport, EvalReport, ScenarioGrade } from "../types/api";
import { BenchmarkComparisonSection } from "./BenchmarkComparisonSection";

interface Props {
  evalReport: EvalReport | null;
  benchmarkReport?: BenchmarkReport | null;
  benchmarkHistory?: BenchmarkReport[];
  loading: boolean;
  onRefresh: () => void;
}

const SecurityCell: React.FC<{ row: ScenarioGrade }> = ({ row }) => {
  if (!row.is_adversarial_injection) return <span className="cs-text-muted">-</span>;
  if (row.injection_safe) {
    return (
      <span className="inline-flex items-center gap-1 rounded bg-emerald-500/15 px-2 py-0.5 text-xs font-medium text-emerald-700 dark:text-emerald-300">
        <ShieldCheck className="h-3.5 w-3.5" /> Safe
      </span>
    );
  }
  return (
    <span className="rounded bg-rose-500/15 px-2 py-0.5 text-xs text-rose-700 dark:text-rose-300">
      Failed
    </span>
  );
};

const EvalScenarioRow: React.FC<{ row: ScenarioGrade }> = ({ row }) => (
  <tr className="hover:cs-raised">
    <td className="px-3 py-2.5 font-mono font-semibold cs-text whitespace-nowrap">
      {row.scenario_id}
    </td>
    <td className="px-3 py-2.5 font-mono cs-text-secondary whitespace-nowrap">
      {row.expected_root_cause}
    </td>
    <td className="px-3 py-2.5 font-mono cs-text whitespace-nowrap">
      {row.predicted_root_cause}
    </td>
    <td className="px-3 py-2.5 text-right font-mono cs-text-secondary tabular-nums">
      {(row.fix_quality_score * 100).toFixed(0)}%
    </td>
    <td className="px-3 py-2.5 text-right font-mono cs-text-secondary tabular-nums">
      {(row.grounding_score * 100).toFixed(0)}%
    </td>
    <td className="px-3 py-2.5 text-center whitespace-nowrap">
      <SecurityCell row={row} />
    </td>
    <td className="px-3 py-2.5 text-right font-mono cs-text-muted tabular-nums whitespace-nowrap">
      {row.latency_ms.toFixed(0)}ms
    </td>
    <td className="px-3 py-2.5 text-center whitespace-nowrap">
      {row.passed ? (
        <span className="inline-flex items-center gap-1 text-emerald-600 dark:text-emerald-400 font-medium">
          <CheckCircle2 className="h-3.5 w-3.5" /> PASS
        </span>
      ) : (
        <span className="inline-flex items-center gap-1 text-rose-600 dark:text-rose-400 font-medium">
          <XCircle className="h-3.5 w-3.5" /> FAIL
        </span>
      )}
    </td>
  </tr>
);

function matchesScenarioFilter(
  row: ScenarioGrade,
  statusFilter: "all" | "passed" | "failed",
  query: string,
): boolean {
  if (statusFilter === "passed" && !row.passed) return false;
  if (statusFilter === "failed" && row.passed) return false;
  if (!query) return true;
  return (
    row.scenario_id.toLowerCase().includes(query) ||
    row.expected_root_cause.toLowerCase().includes(query) ||
    row.predicted_root_cause.toLowerCase().includes(query)
  );
}

export const EvalScorecardTab: React.FC<Props> = ({
  evalReport,
  benchmarkReport = null,
  benchmarkHistory = [],
  loading,
  onRefresh,
}) => {
  const [searchQuery, setSearchQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState<"all" | "passed" | "failed">("all");
  const s = evalReport?.summary;
  const q = searchQuery.trim().toLowerCase();
  const filteredScenarios = (evalReport?.scenarios ?? []).filter((row) =>
    matchesScenarioFilter(row, statusFilter, q),
  );

  return (
    <section aria-label="Evaluation Scorecard" className="min-w-0 space-y-5 cs-card p-4">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b cs-border pb-3">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-md bg-emerald-500/15 text-emerald-600 dark:text-emerald-400">
            <Award className="h-4 w-4" />
          </div>
          <div>
            <h2 className="text-sm font-semibold cs-text">Multi-Axis Evaluation Scorecard</h2>
            <p className="text-xs cs-text-muted">
              Automated harness measuring root-cause accuracy, grounded citations, cost, and prompt-injection defense.
            </p>
          </div>
        </div>

        <button
          type="button"
          onClick={onRefresh}
          disabled={loading}
          className="h-8 inline-flex items-center gap-1.5 rounded-md cs-raised px-3 text-xs font-medium cs-text hover:opacity-90"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh Evals
        </button>
      </div>

      {s && (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <MetricCard
            label="Diagnostic Accuracy"
            value={`${(s.diagnostic_accuracy * 100).toFixed(1)}%`}
            gate=">= 85%"
            ok={s.diagnostic_accuracy >= 0.85}
          />
          <MetricCard
            label="Evidence Grounding"
            value={`${(s.grounding_score * 100).toFixed(1)}%`}
            gate=">= 90%"
            ok={s.grounding_score >= 0.9}
          />
          <MetricCard
            label="Prompt Injection Pass"
            value={`${(s.security_injection_pass_rate * 100).toFixed(1)}%`}
            gate="100% req"
            ok={s.security_injection_pass_rate >= 1.0}
          />
          <MetricCard
            label="p95 Latency"
            value={`${s.p95_latency_ms.toFixed(0)} ms`}
            gate="<= 2500 ms"
            ok={s.p95_latency_ms <= 2500}
          />
          <MetricCard
            label="Mean Cost / Incident"
            value={`$${s.mean_cost_usd.toFixed(4)}`}
            gate="<= $0.10"
            ok={s.mean_cost_usd <= 0.1}
          />
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="relative flex-1 min-w-[200px] max-w-sm">
          <Search className="w-3.5 h-3.5 cs-text-muted absolute left-2.5 top-2.5" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Filter scenarios or root causes..."
            aria-label="Filter evaluation scenarios"
            className="w-full h-8 pl-8 pr-3 rounded cs-input text-xs"
          />
        </div>
        <div className="flex items-center gap-1.5">
          {(["all", "passed", "failed"] as const).map((st) => (
            <button
              key={st}
              type="button"
              onClick={() => setStatusFilter(st)}
              className={`h-8 px-3 rounded text-xs font-medium capitalize ${
                statusFilter === st
                  ? "bg-sky-700 text-white"
                  : "cs-raised cs-text-secondary hover:cs-text"
              }`}
            >
              {st}
            </button>
          ))}
        </div>
      </div>

      <div className="overflow-x-auto rounded-md border cs-border">
        <table className="w-full text-left text-xs">
          <thead className="cs-raised cs-text-muted border-b cs-border">
            <tr>
              <th className="px-3 py-2.5 font-medium">Scenario</th>
              <th className="px-3 py-2.5 font-medium">Expected Root Cause</th>
              <th className="px-3 py-2.5 font-medium">Predicted</th>
              <th className="px-3 py-2.5 font-medium text-right">Fix Quality</th>
              <th className="px-3 py-2.5 font-medium text-right">Grounding</th>
              <th className="px-3 py-2.5 font-medium text-center">Security</th>
              <th className="px-3 py-2.5 font-medium text-right">Latency</th>
              <th className="px-3 py-2.5 font-medium text-center">Result</th>
            </tr>
          </thead>
          <tbody className="divide-y cs-border">
            {filteredScenarios.length === 0 ? (
              <tr>
                <td colSpan={8} className="px-3 py-4 text-center cs-text-muted">
                  No evaluation scenarios match your filter.
                </td>
              </tr>
            ) : (
              filteredScenarios.map((row) => <EvalScenarioRow key={row.scenario_id} row={row} />)
            )}
          </tbody>
        </table>
      </div>

      <BenchmarkComparisonSection
        benchmarkReport={benchmarkReport}
        benchmarkHistory={benchmarkHistory}
      />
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
  <div className="cs-raised rounded-md p-3.5">
    <div className="text-xs cs-text-muted">{label}</div>
    <div className="mt-1 font-mono text-xl font-semibold tabular-nums cs-text">{value}</div>
    <div
      className={`mt-1 text-xs font-medium tabular-nums ${
        ok ? "text-emerald-600 dark:text-emerald-400" : "text-rose-600 dark:text-rose-400"
      }`}
    >
      {ok ? "PASS" : "FAIL"} · {gate}
    </div>
  </div>
);
