import React, { useState } from "react";
import { Award, Settings } from "lucide-react";
import type { BenchmarkReport, EvalReport, IntegrationsStatusResponse } from "../types/api";
import { EvalScorecardTab } from "./EvalScorecardTab";
import { IntegrationsTab } from "./IntegrationsTab";

interface EvalsAndSettingsTabProps {
  evalReport: EvalReport | null;
  benchmarkReport: BenchmarkReport | null;
  benchmarkHistory: BenchmarkReport[];
  loadingEvals: boolean;
  onRefreshEvals: () => void;
  integrationsData: IntegrationsStatusResponse | null;
  loadingIntegrations: boolean;
  backendReachable: boolean;
  onRefreshIntegrations: () => void;
  onConfigureBackend: (url: string) => Promise<{ reachable: boolean; baseUrl: string; error?: string }>;
  onTestChannel: (channel: "slack" | "pagerduty", targetHint?: string) => Promise<void>;
  onResetWorkspace: () => void;
}

export const EvalsAndSettingsTab: React.FC<EvalsAndSettingsTabProps> = ({
  evalReport,
  benchmarkReport,
  benchmarkHistory,
  loadingEvals,
  onRefreshEvals,
  integrationsData,
  loadingIntegrations,
  backendReachable,
  onRefreshIntegrations,
  onConfigureBackend,
  onTestChannel,
  onResetWorkspace,
}) => {
  const [subTab, setSubTab] = useState<"evals" | "integrations">("evals");

  return (
    <div className="space-y-4">
      <div className="cs-card px-4 py-2.5 flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={() => setSubTab("evals")}
          className={`h-8 px-3 rounded-md text-xs font-medium inline-flex items-center gap-1.5 transition-colors ${
            subTab === "evals"
              ? "bg-sky-700 text-white"
              : "cs-raised cs-text-secondary hover:cs-text"
          }`}
        >
          <Award className="w-3.5 h-3.5" />
          <span>Eval Scorecard (8/8)</span>
        </button>

        <button
          type="button"
          onClick={() => {
            setSubTab("integrations");
            onRefreshIntegrations();
          }}
          className={`h-8 px-3 rounded-md text-xs font-medium inline-flex items-center gap-1.5 transition-colors ${
            subTab === "integrations"
              ? "bg-amber-600 text-white dark:bg-[#ff9900] dark:text-slate-950"
              : "cs-raised cs-text-secondary hover:cs-text"
          }`}
        >
          <Settings className="w-3.5 h-3.5" />
          <span>Integrations &amp; Configuration</span>
        </button>
      </div>

      {subTab === "evals" ? (
        <EvalScorecardTab
          evalReport={evalReport}
          benchmarkReport={benchmarkReport}
          benchmarkHistory={benchmarkHistory}
          loading={loadingEvals}
          onRefresh={onRefreshEvals}
        />
      ) : (
        <IntegrationsTab
          data={integrationsData}
          loading={loadingIntegrations}
          onRefresh={onRefreshIntegrations}
          backendReachable={backendReachable}
          onConfigureBackend={onConfigureBackend}
          onTestChannel={onTestChannel}
          onResetWorkspace={onResetWorkspace}
        />
      )}
    </div>
  );
};
