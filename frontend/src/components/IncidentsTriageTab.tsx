import React, { useState } from "react";
import { FilePlus2, Flame, Loader2, Sparkles, Upload } from "lucide-react";
import { SAMPLE_INCIDENT_TEMPLATES } from "../lib/analyzer";
import type {
  ChaosStatusResponse,
  CustomIncidentInput,
  DemoScenarioSpec,
  IncidentDetailResponse,
  IncidentSummary,
  RepoWorkspace,
  SeverityLevel,
  StreamEventEnvelope,
} from "../types/api";
import { ChaosControlPanel } from "./ChaosControlPanel";
import { LiveInvestigationView } from "./LiveInvestigationView";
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

  const [title, setTitle] = useState("");
  const [service, setService] = useState(activeRepo?.name || "");
  const [severity, setSeverity] = useState<SeverityLevel>("critical");
  const [targetFile, setTargetFile] = useState(
    activeRepo?.selectedFile?.path || activeRepo?.files[0]?.path || "",
  );
  const [logsOrTrace, setLogsOrTrace] = useState("");
  const [formBusy, setFormBusy] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const text = await file.text();
    setLogsOrTrace(text.slice(0, 16000));
    if (!title) setTitle(`Log failure in ${file.name}`);
    if (!service) setService(activeRepo?.name || "uploaded-service");
  };

  const handleApplyTemplate = (templateId: string) => {
    const tpl = SAMPLE_INCIDENT_TEMPLATES.find((t) => t.id === templateId);
    if (!tpl) return;
    setTitle(tpl.title);
    setService(activeRepo?.name || tpl.service);
    setSeverity(tpl.severity);
    setTargetFile(activeRepo?.files[0]?.path || tpl.filePath);
    setLogsOrTrace(tpl.logsOrTrace);
    setFormError(null);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim() || !service.trim() || !logsOrTrace.trim()) {
      setFormError("Provide Incident Title, Service Name, and Error Logs / Stack Trace.");
      return;
    }
    setFormBusy(true);
    setFormError(null);
    try {
      const fileContent =
        activeRepo?.selectedFile?.path === targetFile
          ? activeRepo.selectedFile.content
          : undefined;
      await onAnalyzeCustomIncident({
        title: title.trim(),
        service: service.trim(),
        severity,
        logsOrTrace: logsOrTrace.trim(),
        repoUrl: activeRepo?.htmlUrl,
        filePath: targetFile.trim() || undefined,
        fileContent,
      });
      setTitle("");
      setLogsOrTrace("");
      setShowNewForm(false);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Log triage failed.");
    } finally {
      setFormBusy(false);
    }
  };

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

        <div className="flex flex-wrap items-center gap-2">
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
      </div>

      {subMode === "queue" && showNewForm && (
        <section aria-label="New Incident & Log Triage Form" className="cs-card p-4 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold cs-text flex items-center gap-2">
                <Sparkles className="w-4 h-4 text-sky-500" />
                Paste Crash Logs / Stack Trace
                {activeRepo && (
                  <span className="font-mono text-xs cs-text-muted">({activeRepo.fullName})</span>
                )}
              </h2>
              <p className="text-xs cs-text-muted mt-0.5">
                Triage tracebacks against your repository files and compute a SHA-256 remediation diff.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <select
                aria-label="Load Sample Log Template"
                defaultValue=""
                onChange={(e) => {
                  if (e.target.value) handleApplyTemplate(e.target.value);
                }}
                className="h-8 px-2.5 rounded cs-input text-xs"
              >
                <option value="">Sample Log Preset...</option>
                {SAMPLE_INCIDENT_TEMPLATES.map((tpl) => (
                  <option key={tpl.id} value={tpl.id}>
                    {tpl.label}
                  </option>
                ))}
              </select>
              <label className="h-8 px-2.5 rounded cs-raised hover:cs-text cs-text-secondary text-xs font-medium inline-flex items-center gap-1.5 cursor-pointer">
                <Upload className="w-3.5 h-3.5" />
                <span>Upload .log/.json</span>
                <input
                  type="file"
                  accept=".log,.txt,.json"
                  onChange={(e) => void handleFileUpload(e)}
                  className="sr-only"
                />
              </label>
            </div>
          </div>

          {formError && (
            <div className="rounded-md bg-rose-500/10 border border-rose-500/40 px-3 py-2 text-xs text-rose-700 dark:text-rose-200">
              {formError}
            </div>
          )}

          <form onSubmit={(e) => void handleSubmit(e)} className="space-y-3">
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
              <div>
                <label htmlFor="triage-title" className="block text-xs font-medium cs-text-secondary mb-1">
                  Incident Title
                </label>
                <input
                  id="triage-title"
                  type="text"
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  placeholder="Checkout QueuePool timeout"
                  className="w-full h-9 px-3 rounded-md cs-input text-sm"
                />
              </div>
              <div>
                <label htmlFor="triage-service" className="block text-xs font-medium cs-text-secondary mb-1">
                  Service Name
                </label>
                <input
                  id="triage-service"
                  type="text"
                  value={service}
                  onChange={(e) => setService(e.target.value)}
                  placeholder={activeRepo?.name || "service-api"}
                  className="w-full h-9 px-3 rounded-md cs-input text-sm font-mono"
                />
              </div>
              <div>
                <label htmlFor="triage-severity" className="block text-xs font-medium cs-text-secondary mb-1">
                  Severity
                </label>
                <select
                  id="triage-severity"
                  value={severity}
                  onChange={(e) => setSeverity(e.target.value as SeverityLevel)}
                  className="w-full h-9 px-3 rounded-md cs-input text-sm"
                >
                  <option value="critical">P1 Critical</option>
                  <option value="high">P2 High</option>
                  <option value="warning">P3 Medium</option>
                  <option value="info">P4 Low</option>
                </select>
              </div>
              <div>
                <label htmlFor="triage-file" className="block text-xs font-medium cs-text-secondary mb-1">
                  Target File Path
                </label>
                <input
                  id="triage-file"
                  type="text"
                  list="repo-indexed-files"
                  value={targetFile}
                  onChange={(e) => setTargetFile(e.target.value)}
                  placeholder="app/main.py"
                  className="w-full h-9 px-3 rounded-md cs-input text-sm font-mono"
                />
                {activeRepo && activeRepo.files.length > 0 && (
                  <datalist id="repo-indexed-files">
                    {activeRepo.files.slice(0, 80).map((f) => (
                      <option key={f.path} value={f.path} />
                    ))}
                  </datalist>
                )}
              </div>
            </div>

            <div>
              <label htmlFor="triage-logs" className="block text-xs font-medium cs-text-secondary mb-1">
                Error Logs / Stack Trace / Alert JSON
              </label>
              <textarea
                id="triage-logs"
                rows={4}
                value={logsOrTrace}
                onChange={(e) => setLogsOrTrace(e.target.value)}
                placeholder="Paste exception traceback, HTTP 429/5xx logs, or OOMKilled events..."
                className="w-full p-3 rounded-md cs-input text-xs font-mono leading-relaxed"
              />
            </div>

            <div className="flex justify-end">
              <button
                type="submit"
                disabled={formBusy}
                className="h-9 px-4 rounded-md bg-sky-700 hover:bg-sky-800 text-white text-xs font-semibold inline-flex items-center gap-2 disabled:opacity-60"
              >
                {formBusy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Sparkles className="w-3.5 h-3.5" />}
                <span>{formBusy ? "Triaging..." : "Analyze Logs & Generate Patch"}</span>
              </button>
            </div>
          </form>
        </section>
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
              <span className="cs-text-secondary">
                Optional Chaos Replay Template:
              </span>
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
