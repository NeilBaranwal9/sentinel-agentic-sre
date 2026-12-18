import React, { useState } from "react";
import {
  CheckCircle2,
  Code2,
  FileText,
  FolderGit2,
  Loader2,
  Sparkles,
  Upload,
} from "lucide-react";
import { SAMPLE_INCIDENT_TEMPLATES } from "../lib/analyzer";
import type {
  AppPageId,
  CustomIncidentInput,
  IncidentDetailResponse,
  RepoWorkspace,
  SeverityLevel,
} from "../types/api";

interface RepoLogAnalyzerPageProps {
  activeRepo: RepoWorkspace | null;
  connectedRepos: RepoWorkspace[];
  onInspectRepo: (repoUrl: string, filePath?: string) => Promise<RepoWorkspace>;
  onAnalyzeIncident: (input: CustomIncidentInput) => Promise<IncidentDetailResponse>;
  onNavigate: (page: AppPageId) => void;
}

export const RepoLogAnalyzerPage: React.FC<RepoLogAnalyzerPageProps> = ({
  activeRepo,
  connectedRepos,
  onInspectRepo,
  onAnalyzeIncident,
  onNavigate,
}) => {
  const [repoInput, setRepoInput] = useState(
    activeRepo?.htmlUrl || "https://github.com/NeilBaranwal9/sentinel-agentic-sre",
  );
  const [repoBusy, setRepoBusy] = useState(false);
  const [repoErr, setRepoErr] = useState<string | null>(null);
  const [fileFilter, setFileFilter] = useState("");
  const [fileBusy, setFileBusy] = useState<string | null>(null);

  const [title, setTitle] = useState("");
  const [service, setService] = useState("");
  const [severity, setSeverity] = useState<SeverityLevel>("critical");
  const [targetFilePath, setTargetFilePath] = useState(activeRepo?.selectedFile?.path || "");
  const [logsOrTrace, setLogsOrTrace] = useState("");
  const [analyzeBusy, setAnalyzeBusy] = useState(false);
  const [analyzeErr, setAnalyzeErr] = useState<string | null>(null);
  const [resultDetail, setResultDetail] = useState<IncidentDetailResponse | null>(null);

  const handleLoadRepo = async (e?: React.FormEvent, overrideUrl?: string) => {
    if (e) e.preventDefault();
    const target = String(overrideUrl ?? repoInput ?? "").trim();
    if (!target) return;
    setRepoBusy(true);
    setRepoErr(null);
    try {
      const ws = await onInspectRepo(target);
      setRepoInput(ws.htmlUrl);
      if (!service) setService(ws.name);
      if (ws.files.length > 0 && !targetFilePath) {
        const preferred =
          ws.files.find((f) => /\.(py|ts|tsx|js|go)$/.test(f.path)) || ws.files[0];
        if (preferred) {
          setFileBusy(preferred.path);
          try {
            const withFile = await onInspectRepo(ws.fullName, preferred.path);
            setTargetFilePath(withFile.selectedFile?.path || preferred.path);
          } finally {
            setFileBusy(null);
          }
        }
      }
    } catch (err) {
      setRepoErr(err instanceof Error ? err.message : "Failed inspecting GitHub repository");
    } finally {
      setRepoBusy(false);
    }
  };

  const handleSelectFile = async (path: string) => {
    if (!activeRepo) return;
    setFileBusy(path);
    setRepoErr(null);
    try {
      const updated = await onInspectRepo(activeRepo.fullName, path);
      setTargetFilePath(updated.selectedFile?.path || path);
    } catch (err) {
      setRepoErr(err instanceof Error ? err.message : `Failed loading ${path}`);
    } finally {
      setFileBusy(null);
    }
  };

  const handleApplyTemplate = (templateId: string) => {
    const tpl = SAMPLE_INCIDENT_TEMPLATES.find((t) => t.id === templateId);
    if (!tpl) return;
    setTitle(tpl.title);
    setService(tpl.service);
    setSeverity(tpl.severity);
    setTargetFilePath(tpl.filePath);
    setLogsOrTrace(tpl.logsOrTrace);
    setRepoInput(tpl.repoUrl);
    setAnalyzeErr(null);
  };

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const text = await file.text();
    setLogsOrTrace(text.slice(0, 16000));
    if (!title) setTitle(`Uploaded failure in ${file.name}`);
    if (!service) setService(activeRepo?.name || "uploaded-service");
  };

  const handleSubmitAnalysis = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim() || !service.trim() || !logsOrTrace.trim()) {
      setAnalyzeErr("Provide Incident Title, Service Name, and Logs / Stack Trace.");
      return;
    }
    setAnalyzeBusy(true);
    setAnalyzeErr(null);
    try {
      const fileContent =
        activeRepo?.selectedFile?.path === targetFilePath
          ? activeRepo.selectedFile.content
          : undefined;
      const detail = await onAnalyzeIncident({
        title: title.trim(),
        service: service.trim(),
        severity,
        logsOrTrace: logsOrTrace.trim(),
        repoUrl: activeRepo?.htmlUrl || (repoInput || "").trim() || undefined,
        filePath: targetFilePath.trim() || undefined,
        fileContent,
      });
      setResultDetail(detail);
    } catch (err) {
      setAnalyzeErr(err instanceof Error ? err.message : "Failed analyzing incident payload");
    } finally {
      setAnalyzeBusy(false);
    }
  };

  const filteredFiles = (activeRepo?.files ?? [])
    .filter((f) => !fileFilter.trim() || f.path.toLowerCase().includes(fileFilter.toLowerCase()))
    .slice(0, 60);

  return (
    <div className="space-y-6">
      <section className="cs-card p-4 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold cs-text flex items-center gap-2">
              <FolderGit2 className="w-4 h-4 text-amber-500 dark:text-[#ff9900]" />
              1. Connect Any GitHub Repository
            </h2>
            <p className="text-xs cs-text-muted mt-0.5">
              Fetches live branch files via GitHub API so patches target your actual source code.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            <span className="cs-text-muted">Quick examples:</span>
            {["NeilBaranwal9/sentinel-agentic-sre", "tiangolo/fastapi", "pallets/flask"].map((slug) => (
              <button
                key={slug}
                type="button"
                onClick={() => {
                  const url = `https://github.com/${slug}`;
                  setRepoInput(url);
                  void handleLoadRepo(undefined, url);
                }}
                className="px-2 py-1 rounded cs-raised cs-text-secondary hover:cs-text font-mono"
              >
                {slug}
              </button>
            ))}
          </div>
        </div>

        <form onSubmit={(e) => void handleLoadRepo(e)} className="flex flex-col sm:flex-row gap-2">
          <input
            type="text"
            aria-label="GitHub repository URL"
            value={repoInput}
            onChange={(e) => setRepoInput(e.target.value)}
            placeholder="https://github.com/owner/repo or owner/repo"
            className="flex-1 h-9 px-3 rounded-md cs-input text-sm font-mono min-w-0"
          />
          <button
            type="submit"
            disabled={repoBusy}
            className="h-9 px-4 rounded-md bg-sky-600 hover:bg-sky-700 text-white text-xs font-semibold inline-flex items-center justify-center gap-2 disabled:opacity-60 shrink-0"
          >
            {repoBusy ? <Loader2 className="w-4 h-4 animate-spin" /> : <FolderGit2 className="w-4 h-4" />}
            <span>{repoBusy ? "Loading..." : "Load Repository"}</span>
          </button>
        </form>

        {connectedRepos.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="cs-text-muted">Recent:</span>
            {connectedRepos.map((repo) => (
              <button
                key={repo.fullName}
                type="button"
                onClick={() => void handleLoadRepo(undefined, repo.htmlUrl)}
                className={`px-2 py-1 rounded font-mono ${
                  activeRepo?.fullName === repo.fullName
                    ? "bg-amber-500/15 text-amber-600 dark:text-[#ff9900]"
                    : "cs-raised cs-text-secondary"
                }`}
              >
                {repo.fullName} ({repo.defaultBranch})
              </button>
            ))}
          </div>
        )}

        {repoErr && (
          <div className="rounded-md bg-rose-500/10 px-3 py-2 text-xs text-rose-600 dark:text-rose-300">
            {repoErr}
          </div>
        )}

        {activeRepo && (
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 pt-3 border-t cs-border">
            <div className="lg:col-span-5 space-y-2 min-w-0">
              <div className="flex items-center justify-between text-xs gap-2">
                <span className="font-mono font-semibold cs-text truncate">{activeRepo.fullName}</span>
                <span className="cs-text-muted font-mono shrink-0">
                  {activeRepo.language} · ★ {activeRepo.stars}
                </span>
              </div>
              <input
                type="text"
                value={fileFilter}
                onChange={(e) => setFileFilter(e.target.value)}
                placeholder="Filter files (e.g. .py, .ts, config)..."
                aria-label="Filter repository files"
                className="w-full h-8 px-2.5 rounded cs-input text-xs font-mono"
              />
              <div className="max-h-56 overflow-y-auto divide-y cs-border cs-canvas rounded">
                {filteredFiles.map((f) => (
                  <button
                    key={f.path}
                    type="button"
                    onClick={() => void handleSelectFile(f.path)}
                    className={`w-full px-2.5 py-1.5 text-left text-xs font-mono flex items-center justify-between gap-2 hover:cs-raised ${
                      activeRepo.selectedFile?.path === f.path
                        ? "bg-sky-500/15 text-sky-600 dark:text-sky-300 font-semibold"
                        : "cs-text-secondary"
                    }`}
                  >
                    <span className="truncate">{f.path}</span>
                    {fileBusy === f.path ? (
                      <Loader2 className="w-3 h-3 animate-spin shrink-0" />
                    ) : (
                      <span className="cs-text-muted shrink-0">{f.size}B</span>
                    )}
                  </button>
                ))}
              </div>
            </div>

            <div className="lg:col-span-7 space-y-2 min-w-0">
              <div className="flex items-center justify-between text-xs gap-2">
                <span className="font-semibold cs-text flex items-center gap-1.5 truncate">
                  <Code2 className="w-3.5 h-3.5 text-sky-500 shrink-0" />
                  <span className="truncate">
                    {activeRepo.selectedFile ? activeRepo.selectedFile.path : "Select any file on the left to inspect"}
                  </span>
                </span>
                {activeRepo.selectedFile && (
                  <span className="font-mono cs-text-muted shrink-0">{activeRepo.selectedFile.size} bytes</span>
                )}
              </div>
              <pre className="h-64 overflow-auto rounded cs-canvas p-3 text-xs font-mono cs-text-secondary leading-relaxed">
                {activeRepo.selectedFile
                  ? activeRepo.selectedFile.content
                  : "// Click a file in the repository tree to inspect source code and attach it to your analysis."}
              </pre>
            </div>
          </div>
        )}
      </section>

      <section className="cs-card p-4 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold cs-text flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-sky-500" />
              2. Analyze Custom Incident Logs &amp; Generate Patch
            </h2>
            <p className="text-xs cs-text-muted mt-0.5">
              Paste your application stack trace, JSON alert, or upload a log file.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="Load sample template"
              defaultValue=""
              onChange={(e) => {
                if (e.target.value) handleApplyTemplate(e.target.value);
              }}
              className="h-8 px-2.5 rounded-md cs-input text-xs max-w-full"
            >
              <option value="">Load Sample Template...</option>
              {SAMPLE_INCIDENT_TEMPLATES.map((tpl) => (
                <option key={tpl.id} value={tpl.id}>
                  {tpl.label}
                </option>
              ))}
            </select>
            <label className="h-8 px-2.5 rounded-md cs-raised hover:cs-text cs-text-secondary text-xs font-medium inline-flex items-center gap-1.5 cursor-pointer">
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

        {analyzeErr && (
          <div className="rounded-md bg-rose-500/10 px-3 py-2 text-xs text-rose-600 dark:text-rose-300">
            {analyzeErr}
          </div>
        )}

        <form onSubmit={(e) => void handleSubmitAnalysis(e)} className="space-y-3">
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
            <div>
              <label htmlFor="analyzer-title" className="block text-xs font-medium cs-text-secondary mb-1">
                Incident Title
              </label>
              <input
                id="analyzer-title"
                type="text"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="Checkout DB timeout spike"
                className="w-full h-9 px-3 rounded-md cs-input text-sm"
              />
            </div>
            <div>
              <label htmlFor="analyzer-service" className="block text-xs font-medium cs-text-secondary mb-1">
                Service Name
              </label>
              <input
                id="analyzer-service"
                type="text"
                value={service}
                onChange={(e) => setService(e.target.value)}
                placeholder="checkout-api"
                className="w-full h-9 px-3 rounded-md cs-input text-sm font-mono"
              />
            </div>
            <div>
              <label htmlFor="analyzer-severity" className="block text-xs font-medium cs-text-secondary mb-1">
                Severity
              </label>
              <select
                id="analyzer-severity"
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
              <label htmlFor="analyzer-file" className="block text-xs font-medium cs-text-secondary mb-1">
                Target File Path
              </label>
              <input
                id="analyzer-file"
                type="text"
                value={targetFilePath}
                onChange={(e) => setTargetFilePath(e.target.value)}
                placeholder="app/db/session.py"
                className="w-full h-9 px-3 rounded-md cs-input text-sm font-mono"
              />
            </div>
          </div>

          <div>
            <label htmlFor="analyzer-logs" className="block text-xs font-medium cs-text-secondary mb-1">
              Error Logs / Stack Trace / Prometheus or OpenTelemetry Alert JSON
            </label>
            <textarea
              id="analyzer-logs"
              rows={6}
              value={logsOrTrace}
              onChange={(e) => setLogsOrTrace(e.target.value)}
              placeholder="Paste exception traceback, HTTP 5xx/429 logs, or OOMKilled events..."
              className="w-full p-3 rounded-md cs-input text-xs font-mono leading-relaxed"
            />
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs cs-text-muted">
              Computes grounded RCA, unified diff, and SHA-256 proposal hash cleanly.
            </span>
            <button
              type="submit"
              disabled={analyzeBusy}
              className="h-9 px-4 rounded-md bg-amber-600 hover:bg-amber-700 dark:bg-[#ff9900] dark:hover:bg-amber-500 text-white dark:text-slate-950 text-xs font-semibold inline-flex items-center gap-2 disabled:opacity-60"
            >
              {analyzeBusy ? <Loader2 className="w-4 h-4 animate-spin" /> : <FileText className="w-4 h-4" />}
              <span>{analyzeBusy ? "Analyzing..." : "Analyze Logs & Generate Patch"}</span>
            </button>
          </div>
        </form>

        {resultDetail && resultDetail.incident.report && (
          <div className="rounded-md bg-emerald-500/10 p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-sm font-semibold cs-text">
                <CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0" />
                <span className="break-words">
                  Created Incident {resultDetail.incident.incident_id} ·{" "}
                  {resultDetail.incident.report.root_cause_category}
                </span>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => onNavigate("incidents")}
                  className="h-8 px-3 rounded cs-card text-xs font-medium cs-text hover:cs-raised"
                >
                  Open Incident Command
                </button>
                <button
                  type="button"
                  onClick={() => onNavigate("remediation")}
                  className="h-8 px-3 rounded bg-sky-600 hover:bg-sky-700 text-white text-xs font-semibold"
                >
                  Review Patch &amp; SHA-256
                </button>
              </div>
            </div>
            <p className="text-xs cs-text-secondary">
              {resultDetail.incident.report.root_cause_explanation}
            </p>
            <pre className="p-3 rounded cs-canvas text-xs font-mono overflow-x-auto cs-text">
              {resultDetail.incident.report.remediation_diff}
            </pre>
          </div>
        )}
      </section>
    </div>
  );
};
