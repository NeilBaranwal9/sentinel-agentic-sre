import React, { useEffect, useState } from "react";
import { AlertCircle, ArrowLeft, CheckCircle2, Circle, Loader2 } from "lucide-react";
import { analyzeRepositoryTree, pickBestTargetFileForLogs } from "../../lib/repoAnalysis";
import type {
  AppTheme,
  CustomIncidentInput,
  IncidentDetailResponse,
  RepoAnalysisSummary,
  RepoWorkspace,
} from "../../types/api";
import { MinimalHeader } from "./MinimalHeader";

interface AnalyzingRepoStageProps {
  theme: AppTheme;
  onToggleTheme: () => void;
  actor: string;
  targetRepoUrl: string;
  pastedLogs: string;
  onSignOut: () => void;
  onInspectRepo: (repoUrl: string, filePath?: string) => Promise<RepoWorkspace>;
  onAnalyzeLogs?: (input: CustomIncidentInput) => Promise<IncidentDetailResponse>;
  onSuccess: (
    workspace: RepoWorkspace,
    summary: RepoAnalysisSummary,
    triageDetail: IncidentDetailResponse | null,
  ) => void;
  onBackToConnect: (errorMessage?: string) => void;
}

export const AnalyzingRepoStage: React.FC<AnalyzingRepoStageProps> = ({
  theme,
  onToggleTheme,
  actor,
  targetRepoUrl,
  pastedLogs,
  onSignOut,
  onInspectRepo,
  onAnalyzeLogs,
  onSuccess,
  onBackToConnect,
}) => {
  const [currentStep, setCurrentStep] = useState<number>(1);
  const [discoveredCount, setDiscoveredCount] = useState<number | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;

    const runPipeline = async () => {
      try {
        setCurrentStep(1);
        setDiscoveredCount(null);
        setErrorMsg(null);

        const ws = await onInspectRepo(targetRepoUrl);
        if (cancelled) return;

        setDiscoveredCount(ws.files.length);
        setCurrentStep(2);
        await new Promise((r) => setTimeout(r, 40));
        if (cancelled) return;

        setCurrentStep(3);
        const summary = analyzeRepositoryTree(ws, pastedLogs);
        await new Promise((r) => setTimeout(r, 40));
        if (cancelled) return;

        setCurrentStep(4);
        let detail: IncidentDetailResponse | null = null;
        if (pastedLogs.trim() && onAnalyzeLogs) {
          const targetPath = pickBestTargetFileForLogs(ws.files, pastedLogs);
          let fileContent: string | undefined;
          let enrichedWs = ws;
          if (ws.files.some((f) => f.path === targetPath)) {
            try {
              enrichedWs = await onInspectRepo(ws.fullName, targetPath);
              fileContent = enrichedWs.selectedFile?.content;
            } catch {
              fileContent = undefined;
            }
          }
          if (cancelled) return;
          detail = await onAnalyzeLogs({
            title: `Trace triage in ${ws.name}`,
            service: ws.name,
            severity: "critical",
            logsOrTrace: pastedLogs.trim(),
            repoUrl: ws.htmlUrl,
            filePath: targetPath,
            fileContent,
          });
          summary.logTriageIncidentId = detail.incident.incident_id;
          summary.logTriageCategory = detail.incident.report?.root_cause_category ?? undefined;
          if (!cancelled) {
            onSuccess(enrichedWs, summary, detail);
            return;
          }
        }

        if (!cancelled) {
          onSuccess(ws, summary, null);
        }
      } catch (err) {
        if (!cancelled) {
          setErrorMsg(err instanceof Error ? err.message : "Failed inspecting GitHub repository.");
        }
      }
    };

    void runPipeline();
    return () => {
      cancelled = true;
    };
  }, [targetRepoUrl, pastedLogs, onInspectRepo, onAnalyzeLogs, onSuccess]);

  const steps = [
    { id: 1, label: "Connecting to GitHub API & verifying repository metadata" },
    {
      id: 2,
      label:
        discoveredCount !== null
          ? `Indexing repository file tree (${discoveredCount} files discovered)`
          : "Indexing repository file tree",
    },
    { id: 3, label: "Scanning entry points, configs, Docker/IaC/CI files & reliability hotspots" },
    {
      id: 4,
      label: pastedLogs.trim()
        ? "Generating initial workspace findings & triaging submitted logs"
        : "Generating initial workspace findings",
    },
  ];

  return (
    <div className="min-h-screen cs-canvas flex flex-col">
      <MinimalHeader
        theme={theme}
        onToggleTheme={onToggleTheme}
        actor={actor}
        onSignOut={onSignOut}
      />

      <main className="flex-1 flex items-center justify-center px-4 py-8">
        <div className="w-full max-w-xl cs-card p-6 sm:p-8 space-y-6">
          <div className="space-y-1">
            <div className="text-xs font-medium cs-text-muted">Step 3 · Live Repository Scan</div>
            <h1 className="text-xl font-semibold cs-text flex items-center gap-2">
              {errorMsg ? (
                <AlertCircle className="w-5 h-5 text-rose-500 shrink-0" />
              ) : (
                <Loader2 className="w-5 h-5 text-amber-600 dark:text-[#ff9900] animate-spin shrink-0" />
              )}
              <span className="truncate">
                {errorMsg ? "Repository analysis failed" : `Analyzing ${targetRepoUrl}`}
              </span>
            </h1>
            <p className="text-xs cs-text-muted">
              Inspecting real repository files via `/api/repo/inspect` — no AWS Lambdas invoked on this screen.
            </p>
          </div>

          <ol className="divide-y cs-border border-t border-b cs-border">
            {steps.map((step) => {
              const isDone = !errorMsg && currentStep > step.id;
              const isActive = !errorMsg && currentStep === step.id;
              const isFailed = Boolean(errorMsg) && currentStep === step.id;
              return (
                <li key={step.id} className="px-4 py-3 flex items-center gap-3 text-sm">
                  {isFailed ? (
                    <AlertCircle className="w-4 h-4 text-rose-500 shrink-0" />
                  ) : isDone ? (
                    <CheckCircle2 className="w-4 h-4 text-emerald-600 dark:text-emerald-400 shrink-0" />
                  ) : isActive ? (
                    <Loader2 className="w-4 h-4 text-sky-600 dark:text-sky-400 animate-spin shrink-0" />
                  ) : (
                    <Circle className="w-4 h-4 cs-text-muted shrink-0" />
                  )}
                  <span
                    className={`text-xs sm:text-sm ${
                      isDone || isActive ? "cs-text font-medium" : "cs-text-muted"
                    }`}
                  >
                    {step.label}
                  </span>
                </li>
              );
            })}
          </ol>

          {errorMsg && (
            <div className="space-y-4">
              <div
                role="alert"
                className="rounded-md border border-rose-500/50 bg-rose-500/10 px-4 py-3 text-xs text-rose-700 dark:text-rose-200 space-y-1"
              >
                <div className="font-semibold">Unable to inspect repository</div>
                <div className="break-words">{errorMsg}</div>
                <div className="cs-text-muted pt-1">
                  If this is a private repository or hits GitHub rate limits, sign out and provide a GitHub Personal Access Token on login.
                </div>
              </div>

              <button
                type="button"
                onClick={() => onBackToConnect(errorMsg)}
                className="w-full h-9 px-4 rounded-md bg-sky-600 hover:bg-sky-700 text-white text-sm font-semibold inline-flex items-center justify-center gap-2"
              >
                <ArrowLeft className="w-4 h-4 shrink-0" />
                <span>Try Another Repo</span>
              </button>
            </div>
          )}
        </div>
      </main>
    </div>
  );
};
