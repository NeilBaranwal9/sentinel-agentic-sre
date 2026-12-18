import React, { useState } from "react";
import { FilePlus2, Flame } from "lucide-react";
import type {
  ChaosStatusResponse,
  CustomIncidentInput,
  DemoScenarioSpec,
  IncidentDetailResponse,
  IncidentSummary,
  RepoWorkspace,
  StreamEventEnvelope,
} from "../types/api";
import { ChaosControlPanel } from "./ChaosControlPanel";
import { LiveInvestigationView } from "./LiveInvestigationView";
import { NewIncidentTriageForm } from "./NewIncidentTriageForm";
import { TriageReportGate } from "./TriageReportGate";

interface IncidentsTriageTabProps {
  activeRepo: RepoWorkspace | null;
  incidents: IncidentSummary[];
  selectedId: string | null;
  selectedDetail: IncidentDetailResponse | null;
  liveEvents: StreamEventEnvelope[];
  submittingDecision: boolean;
  demoScenarios: DemoScenarioSpec[];
  chaosStatus: ChaosStatusResponse | null;
  busyFault: string | null;
  busyAction: boolean;
  onSelectIncident: (id: string) => void;
  onApprove: (id: string, actor: string, comment: string) => void;
  onReject: (id: string, actor: string, comment: string) => void;
  onAnalyzeCustomIncident: (input: CustomIncidentInput) => Promise<IncidentDetailResponse>;
  onTriggerSample: (scenarioId: string) => Promise<void>;
  onInjectFault: (faultId: string) => void;
  onResetChaos: () => void;
  onToggleTraffic: (enabled: boolean, mode: "normal" | "burst") => void;
}

export const IncidentsTriageTab: React.FC<IncidentsTriageTabProps> = ({
  activeRepo,
  incidents,
  selectedId,
  selectedDetail,
  liveEvents,
  submittingDecision,
  demoScenarios,
  chaosStatus,
  busyFault,
  busyAction,
  onSelectIncident,
  onApprove,
  onReject,
  onAnalyzeCustomIncident,
  onTriggerSample,
  onInjectFault,
  onResetChaos,
  onToggleTraffic,
}) => {
  const [subMode, setSubMode] = useState<"queue" | "chaos">("queue");
  const [showNewForm, setShowNewForm] = useState(incidents.length === 0);

  return (
    <div className="space-y-4">
      <div className="cs-card px-4 py-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setSubMode("queue")}
            className={`h-8 px-3 rounded-md text-xs font-medium transition-colors ${
              subMode === "queue"
                ? "bg-sky-700 text-white"
                : "cs-raised cs-text-secondary hover:cs-text"
            }`}
          >
            Investigation Queue ({incidents.length})
          </button>
          <button
            type="button"
            onClick={() => setSubMode("chaos")}
            className={`h-8 px-3 rounded-md text-xs font-medium inline-flex items-center gap-1.5 transition-colors ${
              subMode === "chaos"
                ? "bg-amber-600 text-white dark:bg-[#ff9900] dark:text-slate-950"
                : "cs-raised cs-text-secondary hover:cs-text"
            }`}
          >
            <Flame className="w-3.5 h-3.5" />
            <span>Chaos Simulator</span>
          </button>
        </div>

        {subMode === "queue" && (
          <button
            type="button"
            onClick={() => setShowNewForm((v) => !v)}
            className="h-8 px-3 rounded-md bg-amber-600 hover:bg-amber-700 dark:bg-[#ff9900] dark:hover:bg-amber-500 text-white dark:text-slate-950 text-xs font-semibold inline-flex items-center gap-1.5"
          >
            <FilePlus2 className="w-3.5 h-3.5" />
            <span>{showNewForm ? "Hide Log Triage Form" : "New Incident / Paste Logs"}</span>
          </button>
        )}
      </div>

      {subMode === "queue" && showNewForm && (
        <NewIncidentTriageForm
          activeRepo={activeRepo}
          onAnalyzeCustomIncident={onAnalyzeCustomIncident}
          onSubmitted={() => setShowNewForm(false)}
        />
      )}

      {subMode === "queue" ? (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          <div className="lg:col-span-5 min-w-0">
            <LiveInvestigationView
              incidents={incidents}
              selectedId={selectedId}
              selectedDetail={selectedDetail}
              liveEvents={liveEvents}
              onSelectIncident={onSelectIncident}
            />
          </div>
          <div className="lg:col-span-7 min-w-0">
            <TriageReportGate
              detail={selectedDetail}
              submittingDecision={submittingDecision}
              onApprove={onApprove}
              onReject={onReject}
            />
          </div>
        </div>
      ) : (
        <div className="space-y-4">
          {demoScenarios.length > 0 && (
            <div className="cs-card px-4 py-3 flex flex-wrap items-center justify-between gap-2 text-xs">
              <span className="cs-text-secondary">Optional Chaos Replay Template:</span>
              <select
                aria-label="Load Sample Scenario"
                defaultValue=""
                disabled={busyAction}
                onChange={(e) => {
                  if (e.target.value) {
                    void onTriggerSample(e.target.value);
                    e.target.value = "";
                    setSubMode("queue");
                  }
                }}
                className="h-8 px-2.5 rounded cs-input text-xs max-w-full w-full sm:w-auto"
              >
                <option value="">Load Sample Template...</option>
                {demoScenarios.map((sc) => (
                  <option key={sc.scenario_id} value={sc.scenario_id}>
                    {sc.title} ({sc.severity})
                  </option>
                ))}
              </select>
            </div>
          )}

          <ChaosControlPanel
            chaosStatus={chaosStatus}
            busyFault={busyFault}
            onInjectFault={onInjectFault}
            onResetAll={onResetChaos}
            onToggleTraffic={onToggleTraffic}
          />
        </div>
      )}
    </div>
  );
};
