import React, { useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  Cloud,
  Code2,
  FileSearch,
  FolderGit2,
  GitBranch,
  Loader2,
  ShieldCheck,
  Sparkles,
  Star,
} from "lucide-react";
import type {
  AppPageId,
  AWSStatusResponse,
  IncidentSummary,
  RemediationProposal,
  RepoAnalysisSummary,
  RepoFinding,
  RepoWorkspace,
} from "../types/api";

interface OverviewQuickstartPageProps {
  activeRepo: RepoWorkspace | null;
  analysisSummary: RepoAnalysisSummary | null;
  incidents: IncidentSummary[];
  remediations: RemediationProposal[];
  awsStatus: AWSStatusResponse | null;
  backendReachable: boolean;
  onInspectFile: (path: string) => Promise<void>;
  onInvestigateFinding: (finding: RepoFinding) => Promise<void>;
  onTriageSelectedFile: (filePath: string, fileContent: string) => Promise<void>;
  onSwitchRepo: () => void;
  onNavigate: (page: AppPageId) => void;
}

export const OverviewQuickstartPage: React.FC<OverviewQuickstartPageProps> = ({
  activeRepo,
  analysisSummary,
  incidents,
  remediations,
  awsStatus,
  backendReachable,
  onInspectFile,
  onInvestigateFinding,
  onTriageSelectedFile,
  onSwitchRepo,
  onNavigate,
}) => {
  const [fileFilter, setFileFilter] = useState("");
  const [busyFile, setBusyFile] = useState<string | null>(null);
  const [busyFindingId, setBusyFindingId] = useState<string | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);

  const awsLive = Boolean(awsStatus?.actual_aws_deployed);

  if (!activeRepo || !analysisSummary) {
    return (
      <div className="space-y-6">
        <div className="cs-card p-6 sm:p-8 text-center max-w-2xl mx-auto space-y-4">
          <h2 className="text-lg font-semibold cs-text inline-flex items-center justify-center gap-2">
            <FolderGit2 className="w-5 h-5 text-sky-600 dark:text-sky-400 shrink-0" />
            <span>No GitHub repository attached yet</span>
          </h2>
          <p className="text-sm cs-text-muted">
            You entered directly into Cloud Platform view. Connect any GitHub repository anytime to index source files, detect reliability hotspots, and generate SHA-256 remediation diffs.
          </p>
          <div className="flex flex-wrap items-center justify-center gap-3 pt-2">
            <button
              type="button"
              onClick={onSwitchRepo}
              className="h-9 px-4 rounded-md bg-amber-600 hover:bg-amber-700 dark:bg-[#ff9900] dark:hover:bg-amber-500 text-white dark:text-slate-950 text-xs font-semibold inline-flex items-center gap-2"
            >
              <FolderGit2 className="w-4 h-4" />
              <span>Connect a GitHub Repository</span>
            </button>
            <button
              type="button"
              onClick={() => onNavigate("aws")}
              className="h-9 px-4 rounded-md border cs-border cs-raised hover:cs-text cs-text-secondary text-xs font-medium inline-flex items-center gap-2"
            >
              <Cloud className="w-4 h-4 text-sky-500" />
              <span>Open Live AWS Stack</span>
            </button>
          </div>
        </div>
      </div>
    );
  }

  const filteredFiles = activeRepo.files
    .filter((f) => !fileFilter.trim() || f.path.toLowerCase().includes(fileFilter.toLowerCase()))
    .slice(0, 80);

  const handleSelectFile = async (path: string) => {
    setBusyFile(path);
    setFileError(null);
    try {
      await onInspectFile(path);
    } catch (err) {
      setFileError(err instanceof Error ? err.message : `Failed loading ${path}`);
    } finally {
      setBusyFile(null);
    }
  };

  const handleFindingClick = async (finding: RepoFinding) => {
    setBusyFindingId(finding.id);
    setFileError(null);
    try {
      await onInvestigateFinding(finding);
    } finally {
      setBusyFindingId(null);
    }
  };

  return (
    <div className="space-y-6">
      {/* Top 4 repo-scoped KPI cards */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <div className="cs-card p-4">
          <div className="text-xs cs-text-muted">Indexed Repository Files</div>
          <div className="mt-1 text-2xl font-semibold tabular-nums cs-text">
            {analysisSummary.totalFiles}
          </div>
          <div className="mt-1 text-xs cs-text-secondary font-mono truncate">
            {analysisSummary.primaryLanguage} · {analysisSummary.defaultBranch}
          </div>
        </div>
        <div className="cs-card p-4">
          <div className="text-xs cs-text-muted">Code &amp; Automation Breakdown</div>
          <div className="mt-1 text-lg sm:text-xl font-semibold tabular-nums cs-text">
            {analysisSummary.counts.sourceFiles} src · {analysisSummary.counts.testFiles} tests
          </div>
          <div className="mt-1 text-xs cs-text-secondary">
            {analysisSummary.counts.ciFiles} CI · {analysisSummary.counts.infraFiles} infra/docker
          </div>
        </div>
        <div className="cs-card p-4">
          <div className="text-xs cs-text-muted">Scoped Incidents</div>
          <div className="mt-1 text-2xl font-semibold tabular-nums cs-text">{incidents.length}</div>
          <div className="mt-1 text-xs cs-text-secondary">
            {remediations.length} remediation patch(es)
          </div>
        </div>
        <div className="cs-card p-4">
          <div className="text-xs cs-text-muted">Runtime &amp; Stars</div>
          <div className="mt-1 text-base font-semibold cs-text truncate flex items-center gap-1.5">
            {awsLive ? "LIVE AWS · us-east-1" : backendReachable ? "Local FastAPI" : "Cloud Sandbox"}
          </div>
          <div className="mt-1 text-xs cs-text-secondary font-mono flex items-center gap-2">
            <span className="inline-flex items-center gap-1">
              <Star className="w-3 h-3 text-amber-500" />
              {activeRepo.stars}
            </span>
            <span className="inline-flex items-center gap-1 truncate">
              <GitBranch className="w-3 h-3" />
              {activeRepo.defaultBranch}
            </span>
          </div>
        </div>
      </div>

      {/* Stack Signals + Reliability Findings */}
      <section className="cs-card p-5 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 pb-3 border-b cs-border">
          <div>
            <h2 className="text-sm font-semibold cs-text flex flex-wrap items-center gap-1.5">
              <ShieldCheck className="w-4 h-4 text-emerald-600 dark:text-emerald-400 shrink-0" />
              <span>Detected Stack &amp; Reliability Observations</span>
              <span className="font-mono text-sky-600 dark:text-sky-400 break-all">
                · {activeRepo.fullName}
              </span>
            </h2>
            {activeRepo.description && (
              <p className="text-xs cs-text-muted mt-0.5">{activeRepo.description}</p>
            )}
          </div>
          <div className="flex flex-wrap gap-1.5">
            {analysisSummary.stackSignals.map((sig) => (
              <span
                key={sig}
                className="px-2 py-0.5 rounded text-xs font-mono cs-raised border cs-border cs-text-secondary"
              >
                {sig}
              </span>
            ))}
          </div>
        </div>

        <div className="divide-y cs-border border-t cs-border">
          {analysisSummary.findings.map((finding) => {
            const isCrit = finding.severity === "critical" || finding.severity === "high";
            return (
              <div
                key={finding.id}
                className="p-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3"
              >
                <div className="min-w-0 space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span
                      className={`inline-flex items-center gap-1 px-2 py-0.5 rounded text-xs font-semibold ${
                        isCrit
                          ? "bg-amber-500/15 text-amber-700 dark:text-amber-300"
                          : "bg-sky-500/15 text-sky-700 dark:text-sky-300"
                      }`}
                    >
                      <AlertTriangle className="w-3 h-3" />
                      {finding.severity.toUpperCase()}
                    </span>
                    <span className="text-sm font-semibold cs-text">{finding.title}</span>
                  </div>
                  <p className="text-xs cs-text-secondary">{finding.description}</p>
                  <div className="text-xs font-mono cs-text-muted">Target: {finding.filePath}</div>
                </div>

                <button
                  type="button"
                  disabled={busyFindingId === finding.id}
                  onClick={() => void handleFindingClick(finding)}
                  className="h-8 px-3 rounded-md bg-sky-700 hover:bg-sky-800 text-white text-xs font-semibold inline-flex items-center gap-1.5 shrink-0 disabled:opacity-60"
                >
                  {busyFindingId === finding.id ? (
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  ) : (
                    <Sparkles className="w-3.5 h-3.5" />
                  )}
                  <span>Investigate &amp; Patch</span>
                  <ArrowRight className="w-3.5 h-3.5" />
                </button>
              </div>
            );
          })}
        </div>
      </section>

      {/* Live Scanned Files Browser & Inspector */}
      <section className="cs-card p-5 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold cs-text flex items-center gap-2">
              <FileSearch className="w-4 h-4 text-sky-500" />
              Scanned Repository Browser
            </h2>
            <p className="text-xs cs-text-muted mt-0.5">
              Click any indexed file below to fetch its live source from GitHub API and create a targeted remediation patch.
            </p>
          </div>
          {analysisSummary.entryPoints.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5 text-xs">
              <span className="cs-text-muted">Entry points:</span>
              {analysisSummary.entryPoints.slice(0, 3).map((ep) => (
                <button
                  key={ep}
                  type="button"
                  onClick={() => void handleSelectFile(ep)}
                  className="px-2 py-0.5 rounded cs-raised border cs-border font-mono cs-text-secondary hover:cs-text"
                >
                  {ep}
                </button>
              ))}
            </div>
          )}
        </div>

        {fileError && (
          <div className="rounded-md border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-700 dark:text-rose-200">
            {fileError}
          </div>
        )}

        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 pt-3 border-t cs-border">
          <div className="lg:col-span-5 space-y-2 min-w-0 lg:border-r lg:pr-4 cs-border">
            <input
              type="text"
              value={fileFilter}
              onChange={(e) => setFileFilter(e.target.value)}
              placeholder="Filter repository files (e.g. .py, .ts, Dockerfile)..."
              aria-label="Filter repository files"
              className="w-full h-8 px-2.5 rounded cs-input text-xs font-mono"
            />
            <div className="max-h-72 overflow-y-auto divide-y cs-border">
              {filteredFiles.length === 0 ? (
                <div className="px-3 py-4 text-xs cs-text-muted text-center">
                  No indexed files match your filter.
                </div>
              ) : (
                filteredFiles.map((f) => (
                  <button
                    key={f.path}
                    type="button"
                    onClick={() => void handleSelectFile(f.path)}
                    className={`w-full px-2.5 py-1.5 text-left text-xs font-mono flex items-center justify-between gap-2 hover:cs-raised ${
                      activeRepo.selectedFile?.path === f.path
                        ? "bg-sky-500/15 text-sky-700 dark:text-sky-300 font-semibold"
                        : "cs-text-secondary"
                    }`}
                  >
                    <span className="truncate">{f.path}</span>
                    {busyFile === f.path ? (
                      <Loader2 className="w-3 h-3 animate-spin shrink-0" />
                    ) : (
                      <span className="cs-text-muted shrink-0">{f.size}B</span>
                    )}
                  </button>
                ))
              )}
            </div>
          </div>

          <div className="lg:col-span-7 space-y-2 min-w-0">
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <span className="font-semibold cs-text flex items-center gap-1.5 min-w-0 truncate">
                <Code2 className="w-3.5 h-3.5 text-sky-500 shrink-0" />
                <span className="truncate font-mono">
                  {activeRepo.selectedFile
                    ? activeRepo.selectedFile.path
                    : "Select any file on the left to inspect source"}
                </span>
              </span>
              {activeRepo.selectedFile && (
                <button
                  type="button"
                  onClick={() =>
                    void onTriageSelectedFile(
                      activeRepo.selectedFile!.path,
                      activeRepo.selectedFile!.content,
                    )
                  }
                  className="h-7 px-2.5 rounded bg-amber-600 hover:bg-amber-700 dark:bg-[#ff9900] dark:hover:bg-amber-500 text-white dark:text-slate-950 font-semibold text-xs inline-flex items-center gap-1 shrink-0"
                >
                  <span>Triage This File</span>
                  <ArrowRight className="w-3 h-3" />
                </button>
              )}
            </div>

            <pre className="h-72 overflow-auto p-3 text-xs font-mono cs-text-secondary leading-relaxed">
              {activeRepo.selectedFile
                ? activeRepo.selectedFile.content
                : "// Click any indexed file in the repository tree to preview live file contents from GitHub API."}
            </pre>
          </div>
        </div>
      </section>
    </div>
  );
};
