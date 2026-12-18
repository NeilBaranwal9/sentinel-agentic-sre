import React, { useState } from "react";
import {
  Bell,
  CheckCircle2,
  KeyRound,
  Plug,
  RefreshCw,
  RotateCcw,
  Send,
  Server,
  XCircle,
} from "lucide-react";
import { getStoredApiBaseUrl, getStoredGitHubPat, setStoredGitHubPat } from "../lib/workspaceStore";
import type { IntegrationsStatusResponse } from "../types/api";

interface Props {
  data: IntegrationsStatusResponse | null;
  loading: boolean;
  onRefresh: () => void;
  backendReachable?: boolean;
  onConfigureBackend?: (url: string) => Promise<{ reachable: boolean; baseUrl: string; error?: string }>;
  onTestChannel?: (channel: "slack" | "pagerduty", targetHint?: string) => Promise<void>;
  onResetWorkspace?: () => void;
}

export const IntegrationsTab: React.FC<Props> = ({
  data,
  loading,
  onRefresh,
  backendReachable = false,
  onConfigureBackend,
  onTestChannel,
  onResetWorkspace,
}) => {
  const [backendUrlInput, setBackendUrlInput] = useState(getStoredApiBaseUrl);
  const [backendStatusMsg, setBackendStatusMsg] = useState<string | null>(null);
  const [testingBackend, setTestingBackend] = useState(false);

  const [githubPatInput, setGithubPatInput] = useState(getStoredGitHubPat);
  const [patSavedMsg, setPatSavedMsg] = useState<string | null>(null);

  const [webhookTargetInput, setWebhookTargetInput] = useState("");
  const [webhookBusy, setWebhookBusy] = useState<string | null>(null);
  const [resetMsg, setResetMsg] = useState<string | null>(null);

  const handleSaveBackendUrl = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!onConfigureBackend) return;
    setTestingBackend(true);
    setBackendStatusMsg(null);
    try {
      const res = await onConfigureBackend(backendUrlInput);
      setBackendStatusMsg(
        res.baseUrl
          ? res.reachable
            ? `Connected cleanly to ${res.baseUrl}`
            : `Saved ${res.baseUrl}, but /health did not return HTTP 200 JSON (${res.error || "offline"}). Falling back safely to Cloud Sandbox.`
          : "Cleared custom backend URL — running in Serverless Cloud Mode.",
      );
      onRefresh();
    } finally {
      setTestingBackend(false);
    }
  };

  const handleSavePat = (e: React.FormEvent) => {
    e.preventDefault();
    setStoredGitHubPat(githubPatInput);
    setPatSavedMsg(
      githubPatInput.trim()
        ? "GitHub token stored strictly in browser sessionStorage for this tab."
        : "Cleared session GitHub token.",
    );
    onRefresh();
  };

  const handleDispatchTest = async (channel: "slack" | "pagerduty") => {
    if (!onTestChannel) return;
    setWebhookBusy(channel);
    try {
      await onTestChannel(channel, webhookTargetInput);
    } finally {
      setWebhookBusy(null);
    }
  };

  return (
    <div className="space-y-5">
      {onConfigureBackend && (
        <section aria-label="Runtime Configuration" className="cs-card p-4 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="flex items-center gap-2 text-sm font-semibold cs-text">
                <Server className="h-4 w-4 text-sky-500" />
                Runtime Backend &amp; GitHub Token Settings
              </h2>
              <p className="text-xs cs-text-muted mt-0.5">
                Connect a self-hosted Sentinel FastAPI server for full Git worktree + MCP execution, or stay in zero-cost Serverless Cloud Mode.
              </p>
            </div>
            <span
              className={`rounded px-2.5 py-1 text-xs font-medium ${
                backendReachable
                  ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"
                  : "bg-sky-500/15 text-sky-700 dark:text-sky-300"
              }`}
            >
              {backendReachable ? "Full Self-Hosted Local Mode" : "Serverless Cloud Mode"}
            </span>
          </div>

          <div className="grid gap-4 md:grid-cols-2">
            <form onSubmit={(e) => void handleSaveBackendUrl(e)} className="cs-raised rounded-md p-3.5 space-y-2.5">
              <label htmlFor="settings-backend-url" className="block text-xs font-semibold cs-text">
                Self-Hosted FastAPI URL (optional)
              </label>
              <div className="flex gap-2">
                <input
                  id="settings-backend-url"
                  type="url"
                  value={backendUrlInput}
                  onChange={(e) => setBackendUrlInput(e.target.value)}
                  placeholder="http://127.0.0.1:8000"
                  className="flex-1 h-8 px-2.5 rounded cs-input text-xs font-mono min-w-0"
                />
                <button
                  type="submit"
                  disabled={testingBackend}
                  className="h-8 px-3 rounded bg-sky-700 hover:bg-sky-800 text-white text-xs font-semibold disabled:opacity-50 shrink-0"
                >
                  {testingBackend ? "Testing..." : "Test & Connect"}
                </button>
              </div>
              {backendStatusMsg && (
                <p className="text-xs cs-text-secondary">{backendStatusMsg}</p>
              )}
            </form>

            <form onSubmit={handleSavePat} className="cs-raised rounded-md p-3.5 space-y-2.5">
              <label htmlFor="settings-github-pat" className="flex items-center gap-1.5 text-xs font-semibold cs-text">
                <KeyRound className="w-3.5 h-3.5 text-amber-500 dark:text-[#ff9900]" />
                Optional GitHub PAT (sessionStorage only)
              </label>
              <div className="flex gap-2">
                <input
                  id="settings-github-pat"
                  type="password"
                  value={githubPatInput}
                  onChange={(e) => setGithubPatInput(e.target.value)}
                  placeholder="ghp_... (optional, raises limit to 5000/hr)"
                  className="flex-1 h-8 px-2.5 rounded cs-input text-xs font-mono min-w-0"
                />
                <button
                  type="submit"
                  className="h-8 px-3 rounded cs-canvas hover:opacity-90 text-xs font-semibold cs-text shrink-0"
                >
                  Save Session Key
                </button>
              </div>
              {patSavedMsg && <p className="text-xs cs-text-secondary">{patSavedMsg}</p>}
            </form>
          </div>
        </section>
      )}

      <section aria-label="External Integrations Status" className="cs-card p-4 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="flex items-center gap-2 text-base font-semibold cs-text">
              <Plug className="h-4 w-4 text-sky-500" />
              Integrations &amp; Delivery Audit (Slack · PagerDuty · GitHub · Executor)
            </h2>
            <p className="text-xs cs-text-muted mt-0.5">
              Reflects live runtime credential readiness without ever exposing secrets to the browser or LLM context.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={onRefresh}
              disabled={loading}
              className="h-8 inline-flex items-center gap-1.5 rounded-md cs-raised px-3 text-xs font-medium cs-text hover:opacity-90"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              Refresh Status
            </button>
            {onResetWorkspace && (
              <button
                type="button"
                onClick={() => {
                  onResetWorkspace();
                  setResetMsg("Workspace localStorage state reset cleanly.");
                }}
                className="h-8 inline-flex items-center gap-1.5 rounded-md cs-raised px-3 text-xs font-medium text-rose-600 dark:text-rose-300 hover:opacity-90"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                Reset Workspace State
              </button>
            )}
          </div>
        </div>

        {resetMsg && (
          <div className="rounded bg-emerald-500/10 px-3 py-2 text-xs text-emerald-700 dark:text-emerald-300">
            {resetMsg}
          </div>
        )}

        <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-4">
          {(data?.integrations ?? []).map((item) => (
            <div key={item.name} className="cs-raised rounded-md p-3 text-xs space-y-1.5">
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold capitalize cs-text">
                  {item.name.replace(/_/g, " ")}
                </span>
                {item.configured ? (
                  <span className="inline-flex items-center gap-1 rounded bg-emerald-500/15 px-2 py-0.5 text-xs font-medium text-emerald-700 dark:text-emerald-300 shrink-0">
                    <CheckCircle2 className="h-3.5 w-3.5" /> Ready
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 rounded cs-canvas px-2 py-0.5 text-xs cs-text-muted truncate">
                    <XCircle className="h-3.5 w-3.5 shrink-0" /> {item.mode}
                  </span>
                )}
              </div>
              <p className="cs-text-secondary break-words">{item.detail}</p>
              <div className="font-mono text-xs cs-text-muted tabular-nums">
                sent: {item.deliveries_sent} · failed: {item.deliveries_failed}
              </div>
            </div>
          ))}
        </div>

        {onTestChannel && (
          <div className="cs-raised rounded-md p-3 flex flex-wrap items-center gap-2 text-xs">
            <span className="font-semibold cs-text">Test Webhook Dispatch:</span>
            <input
              type="text"
              value={webhookTargetInput}
              onChange={(e) => setWebhookTargetInput(e.target.value)}
              placeholder="#sre-alerts or service routing hint"
              aria-label="Webhook test channel target"
              className="h-8 px-2.5 rounded cs-input text-xs flex-1 min-w-[160px]"
            />
            <button
              type="button"
              disabled={webhookBusy !== null}
              onClick={() => void handleDispatchTest("slack")}
              className="h-8 px-3 rounded cs-canvas hover:opacity-90 cs-text font-medium inline-flex items-center gap-1.5"
            >
              <Send className="w-3.5 h-3.5" />
              Test Slack
            </button>
            <button
              type="button"
              disabled={webhookBusy !== null}
              onClick={() => void handleDispatchTest("pagerduty")}
              className="h-8 px-3 rounded cs-canvas hover:opacity-90 cs-text font-medium inline-flex items-center gap-1.5"
            >
              <Send className="w-3.5 h-3.5" />
              Test PagerDuty
            </button>
          </div>
        )}

        <div>
          <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold cs-text">
            <Bell className="h-3.5 w-3.5 text-amber-500 dark:text-[#ff9900]" />
            Recent Notification Deliveries (Idempotent &amp; Audited)
          </div>
          <div className="overflow-x-auto rounded-md border cs-border">
            <table className="w-full text-left text-xs">
              <thead className="cs-raised cs-text-muted border-b cs-border">
                <tr>
                  <th className="px-3 py-2">Delivery ID</th>
                  <th className="px-3 py-2">Channel</th>
                  <th className="px-3 py-2">Event</th>
                  <th className="px-3 py-2">Incident</th>
                  <th className="px-3 py-2">Status</th>
                  <th className="px-3 py-2">Detail</th>
                </tr>
              </thead>
              <tbody className="divide-y cs-border">
                {(data?.recent_deliveries ?? []).length === 0 ? (
                  <tr>
                    <td colSpan={6} className="px-3 py-4 text-center cs-text-muted">
                      No outbound Slack or PagerDuty deliveries recorded yet.
                    </td>
                  </tr>
                ) : (
                  (data?.recent_deliveries ?? []).map((d) => (
                    <tr key={d.delivery_id}>
                      <td className="px-3 py-2 font-mono cs-text">{d.delivery_id}</td>
                      <td className="px-3 py-2 capitalize cs-text-secondary">{d.channel}</td>
                      <td className="px-3 py-2 cs-text-secondary">{d.event_type}</td>
                      <td className="px-3 py-2 font-mono cs-text-secondary">{d.incident_id}</td>
                      <td className="px-3 py-2 cs-text">{d.status}</td>
                      <td className="px-3 py-2 cs-text-muted">{d.detail}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      </section>
    </div>
  );
};
