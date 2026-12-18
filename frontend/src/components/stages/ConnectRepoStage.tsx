import React, { useState } from "react";
import {
  AlertCircle,
  ArrowRight,
  ChevronDown,
  ChevronUp,
  Cloud,
  FolderGit2,
  Upload,
} from "lucide-react";
import type { AppTheme } from "../../types/api";
import { MinimalHeader } from "./MinimalHeader";

interface ConnectRepoStageProps {
  theme: AppTheme;
  onToggleTheme: () => void;
  actor: string;
  initialRepoUrl?: string;
  initialLogs?: string;
  errorMsg?: string | null;
  onSignOut: () => void;
  onAnalyze: (repoUrl: string, logsOrTrace: string) => void;
  onSkipToAws: () => void;
}

const STARTER_REPOS = [
  "NeilBaranwal9/sentinel-agentic-sre",
  "tiangolo/fastapi",
  "octocat/Hello-World",
];

export const ConnectRepoStage: React.FC<ConnectRepoStageProps> = ({
  theme,
  onToggleTheme,
  actor,
  initialRepoUrl = "",
  initialLogs = "",
  errorMsg = null,
  onSignOut,
  onAnalyze,
  onSkipToAws,
}) => {
  const [repoInput, setRepoInput] = useState(initialRepoUrl);
  const [logsInput, setLogsInput] = useState(initialLogs);
  const [logsExpanded, setLogsExpanded] = useState(Boolean(initialLogs.trim()));
  const [localError, setLocalError] = useState<string | null>(errorMsg);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = repoInput.trim();
    if (!cleaned) {
      setLocalError("Enter a GitHub repository URL or owner/repo slug to continue.");
      return;
    }
    setLocalError(null);
    onAnalyze(cleaned, logsInput.trim());
  };

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const text = await file.text();
    setLogsInput(text.slice(0, 16000));
    setLogsExpanded(true);
  };

  return (
    <div className="min-h-screen cs-canvas flex flex-col">
      <MinimalHeader
        theme={theme}
        onToggleTheme={onToggleTheme}
        actor={actor}
        onSignOut={onSignOut}
      />

      <main className="flex-1 flex flex-col items-center justify-center px-4 py-8 gap-5">
        <div className="w-full max-w-2xl cs-card p-6 sm:p-8 space-y-6">
          <div className="space-y-1.5">
            <div className="text-xs font-medium cs-text-muted flex items-center gap-1.5">
              <FolderGit2 className="w-3.5 h-3.5 text-amber-600 dark:text-[#ff9900]" />
              Step 2 · Connect Repository
            </div>
            <h1 className="text-xl sm:text-2xl font-semibold cs-text">
              Which repository should Sentinel analyze?
            </h1>
            <p className="text-sm cs-text-muted">
              Sentinel fetches your live repository tree via GitHub REST API, scans config &amp; reliability hotspots, and opens a scoped triage workspace.
            </p>
          </div>

          {localError && (
            <div
              role="alert"
              className="rounded-md border border-rose-500/50 bg-rose-500/10 px-3.5 py-2.5 flex items-start gap-2 text-xs text-rose-700 dark:text-rose-200"
            >
              <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
              <span className="break-words">{localError}</span>
            </div>
          )}

          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <label htmlFor="connect-repo-input" className="block text-xs font-medium cs-text-secondary mb-1.5">
                GitHub Repository URL or owner/repo slug
              </label>
              <input
                id="connect-repo-input"
                type="text"
                aria-label="GitHub repository URL"
                value={repoInput}
                onChange={(e) => setRepoInput(e.target.value)}
                placeholder="https://github.com/owner/repo or owner/repo"
                className="w-full h-10 px-3 rounded-md cs-input text-sm font-mono"
              />
            </div>

            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span className="cs-text-muted">Quick-try starter repos:</span>
              {STARTER_REPOS.map((slug) => (
                <button
                  key={slug}
                  type="button"
                  onClick={() => {
                    setRepoInput(slug);
                    setLocalError(null);
                  }}
                  className="px-2.5 py-1 rounded-md border cs-border cs-raised hover:border-sky-500/60 cs-text-secondary hover:cs-text font-mono transition-colors"
                >
                  {slug}
                </button>
              ))}
            </div>

            <div className="border-t cs-border pt-3 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <button
                  type="button"
                  onClick={() => setLogsExpanded((v) => !v)}
                  aria-expanded={logsExpanded}
                  className="inline-flex items-center gap-1.5 text-xs font-medium text-sky-600 dark:text-sky-400 hover:underline"
                >
                  {logsExpanded ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
                  <span>Optional: Paste Error Logs / Stack Trace</span>
                </button>

                {logsExpanded && (
                  <label className="h-7 px-2.5 rounded border cs-border cs-raised cs-text-secondary hover:cs-text text-xs font-medium inline-flex items-center gap-1.5 cursor-pointer">
                    <Upload className="w-3 h-3" />
                    <span>Upload .log/.json</span>
                    <input
                      type="file"
                      accept=".log,.txt,.json"
                      onChange={(e) => void handleFileUpload(e)}
                      className="sr-only"
                    />
                  </label>
                )}
              </div>

              {logsExpanded && (
                <div>
                  <textarea
                    id="connect-logs-input"
                    aria-label="Optional error logs or stack trace"
                    rows={5}
                    value={logsInput}
                    onChange={(e) => setLogsInput(e.target.value)}
                    placeholder="Paste an exception traceback, HTTP 429/5xx log, or Prometheus alert JSON to triage immediately against this repo..."
                    className="w-full p-3 rounded-md cs-input text-xs font-mono leading-relaxed"
                  />
                </div>
              )}
            </div>

            <button
              type="submit"
              className="w-full h-10 px-4 rounded-md bg-amber-600 hover:bg-amber-700 dark:bg-[#ff9900] dark:hover:bg-amber-500 text-white dark:text-slate-950 text-sm font-semibold inline-flex items-center justify-center gap-2 transition-colors"
            >
              <span>Analyze Repository</span>
              <ArrowRight className="w-4 h-4 shrink-0" />
            </button>
          </form>
        </div>

        <button
          type="button"
          onClick={onSkipToAws}
          className="text-xs cs-text-muted hover:cs-text inline-flex items-center gap-1.5 hover:underline"
        >
          <Cloud className="w-3.5 h-3.5 text-sky-600 dark:text-sky-400" />
          <span>Skip directly to Live AWS Cloud Stack</span>
        </button>
      </main>
    </div>
  );
};
