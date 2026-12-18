import React, { useState } from "react";
import { Loader2, Sparkles, Upload } from "lucide-react";
import { SAMPLE_INCIDENT_TEMPLATES } from "../lib/analyzer";
import type {
  CustomIncidentInput,
  IncidentDetailResponse,
  RepoWorkspace,
  SeverityLevel,
} from "../types/api";

interface NewIncidentTriageFormProps {
  activeRepo: RepoWorkspace | null;
  onAnalyzeCustomIncident: (input: CustomIncidentInput) => Promise<IncidentDetailResponse>;
  onSubmitted: () => void;
}

export const NewIncidentTriageForm: React.FC<NewIncidentTriageFormProps> = ({
  activeRepo,
  onAnalyzeCustomIncident,
  onSubmitted,
}) => {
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
        activeRepo?.selectedFile?.path === targetFile ? activeRepo.selectedFile.content : undefined;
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
      onSubmitted();
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Log triage failed.");
    } finally {
      setFormBusy(false);
    }
  };

  return (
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
  );
};
