import React, { useCallback, useEffect, useState } from "react";
import { Cpu, FileText, Plug, ShieldAlert, Sparkles, Wrench } from "lucide-react";
import { sentinelApi } from "./api/client";
import { ChaosControlPanel } from "./components/ChaosControlPanel";
import { EvalScorecardTab } from "./components/EvalScorecardTab";
import { ExecutionCenterTab } from "./components/ExecutionCenterTab";
import { IntegrationsTab } from "./components/IntegrationsTab";
import { LiveInvestigationView } from "./components/LiveInvestigationView";
import { PostmortemCenterTab } from "./components/PostmortemCenterTab";
import { RemediationCenterTab } from "./components/RemediationCenterTab";
import { TriageReportGate } from "./components/TriageReportGate";
import type {
  BenchmarkReport,
  ChaosStatusResponse,
  EvalReport,
  ExecutionRecord,
  GitHubPRRecord,
  IncidentDetailResponse,
  IncidentSummary,
  IntegrationsStatusResponse,
  K8sClusterState,
  PostmortemAnalytics,
  PostmortemRecord,
  RemediationProposal,
  StreamEventEnvelope,
} from "./types/api";

export type SentinelApiLike = Pick<
  typeof sentinelApi,
  | "getChaosStatus"
  | "injectFault"
  | "resetChaos"
  | "toggleTraffic"
  | "listIncidents"
  | "getIncident"
  | "approveIncident"
  | "rejectIncident"
  | "getLatestEvals"
  | "subscribeIncidentStream"
> &
  Partial<typeof sentinelApi>;

export interface AppProps {
  api?: SentinelApiLike;
}

type TabId = "command" | "remediation" | "execution" | "postmortems" | "integrations" | "evals";

export const App: React.FC<AppProps> = ({ api = sentinelApi }) => {
  const [activeTab, setActiveTab] = useState<TabId>("command");
  const [chaosStatus, setChaosStatus] = useState<ChaosStatusResponse | null>(null);
  const [busyFault, setBusyFault] = useState<string | null>(null);
  const [incidents, setIncidents] = useState<IncidentSummary[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [selectedDetail, setSelectedDetail] = useState<IncidentDetailResponse | null>(null);
  const [liveEvents, setLiveEvents] = useState<StreamEventEnvelope[]>([]);
  const [submittingDecision, setSubmittingDecision] = useState(false);
  const [evalReport, setEvalReport] = useState<EvalReport | null>(null);
  const [benchmarkReport, setBenchmarkReport] = useState<BenchmarkReport | null>(null);
  const [benchmarkHistory, setBenchmarkHistory] = useState<BenchmarkReport[]>([]);
  const [loadingEvals, setLoadingEvals] = useState(false);
  const [remediations, setRemediations] = useState<RemediationProposal[]>([]);
  const [prs, setPrs] = useState<GitHubPRRecord[]>([]);
  const [executions, setExecutions] = useState<ExecutionRecord[]>([]);
  const [k8sState, setK8sState] = useState<K8sClusterState | null>(null);
  const [postmortems, setPostmortems] = useState<PostmortemRecord[]>([]);
  const [pmAnalytics, setPmAnalytics] = useState<PostmortemAnalytics | null>(null);
  const [integrationsData, setIntegrationsData] = useState<IntegrationsStatusResponse | null>(null);
  const [loadingIntegrations, setLoadingIntegrations] = useState(false);
  const [busySentinel2, setBusySentinel2] = useState(false);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  const refreshAll = useCallback(async () => {
    try {
      const [chaosRes, incList] = await Promise.allSettled([
        api.getChaosStatus(),
        api.listIncidents(50),
      ]);
      if (chaosRes.status === "fulfilled") {
        setChaosStatus(chaosRes.value);
      }
      if (incList.status === "fulfilled") {
        setIncidents(incList.value);
        setSelectedId((prev) => prev ?? incList.value[0]?.incident_id ?? null);
      }
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Failed refreshing state");
    }
  }, [api]);

  const loadIncidentDetail = useCallback(
    async (incId: string) => {
      try {
        const detail = await api.getIncident(incId);
        setSelectedDetail(detail);
      } catch (err) {
        setErrorBanner(err instanceof Error ? err.message : "Failed loading incident");
      }
    },
    [api]
  );

  const loadSentinel2Data = useCallback(
    async (incidentId?: string | null) => {
      try {
        const [remList, prList, execList, cluster, pms, analytics, integ] = await Promise.all([
          api.listRemediations ? api.listRemediations(incidentId ?? undefined) : Promise.resolve(null),
          api.listGitHubPRs ? api.listGitHubPRs(incidentId ?? undefined) : Promise.resolve(null),
          api.listExecutions ? api.listExecutions(incidentId ?? undefined) : Promise.resolve(null),
          api.getK8sState ? api.getK8sState() : Promise.resolve(null),
          api.listPostmortems ? api.listPostmortems() : Promise.resolve(null),
          api.getPostmortemAnalytics ? api.getPostmortemAnalytics() : Promise.resolve(null),
          api.getIntegrationsStatus ? api.getIntegrationsStatus() : Promise.resolve(null),
        ]);
        if (remList) setRemediations(remList);
        if (prList) setPrs(prList);
        if (execList) setExecutions(execList);
        if (cluster) setK8sState(cluster);
        if (pms) setPostmortems(pms);
        if (analytics) setPmAnalytics(analytics);
        if (integ) setIntegrationsData(integ);
      } catch {
        // Non-blocking background sync for secondary tabs
      }
    },
    [api]
  );

  const loadIntegrations = useCallback(async () => {
    if (!api.getIntegrationsStatus) return;
    setLoadingIntegrations(true);
    try {
      const status = await api.getIntegrationsStatus();
      setIntegrationsData(status);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Failed loading integrations status");
    } finally {
      setLoadingIntegrations(false);
    }
  }, [api]);

  const loadEvals = useCallback(async () => {
    setLoadingEvals(true);
    try {
      const [report, bench, hist] = await Promise.all([
        api.getLatestEvals(),
        api.getBenchmarks ? api.getBenchmarks().catch(() => null) : Promise.resolve(null),
        api.getBenchmarkHistory ? api.getBenchmarkHistory().catch(() => []) : Promise.resolve([]),
      ]);
      setEvalReport(report);
      if (bench) setBenchmarkReport(bench);
      if (Array.isArray(hist)) setBenchmarkHistory(hist);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Failed fetching eval scorecard");
    } finally {
      setLoadingEvals(false);
    }
  }, [api]);

  useEffect(() => {
    void refreshAll();
    void loadEvals();
    void loadSentinel2Data(selectedId);
    const timer = window.setInterval(() => {
      void refreshAll();
    }, 3000);
    return () => window.clearInterval(timer);
  }, [refreshAll, loadEvals, loadSentinel2Data, selectedId]);

  useEffect(() => {
    if (!selectedId) {
      setSelectedDetail(null);
      setLiveEvents([]);
      return;
    }
    setLiveEvents([]);
    void loadIncidentDetail(selectedId);
    void loadSentinel2Data(selectedId);
    const unsubscribe = api.subscribeIncidentStream(selectedId, (ev) => {
      setLiveEvents((prev) => [...prev.slice(-80), ev]);
      if (
        ev.event === "tool_call_completed" ||
        ev.event === "report_completed" ||
        ev.event === "investigation_failed" ||
        ev.event === "approval_updated" ||
        ev.event === "remediation_proposed" ||
        ev.event === "remediation_updated" ||
        ev.event === "github_pr_created" ||
        ev.event === "execution_proposed" ||
        ev.event === "execution_updated" ||
        ev.event === "execution_completed"
      ) {
        void loadIncidentDetail(selectedId);
        void refreshAll();
        void loadSentinel2Data(selectedId);
      }
    });
    return unsubscribe;
  }, [api, selectedId, loadIncidentDetail, refreshAll, loadSentinel2Data]);

  const handleInjectFault = async (faultId: string) => {
    setBusyFault(faultId);
    setErrorBanner(null);
    try {
      await api.injectFault(faultId);
      await refreshAll();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Fault injection failed");
    } finally {
      setBusyFault(null);
    }
  };

  const handleResetAll = async () => {
    setBusyFault("reset");
    setErrorBanner(null);
    try {
      await api.resetChaos();
      await refreshAll();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Reset failed");
    } finally {
      setBusyFault(null);
    }
  };

  const handleToggleTraffic = async (enabled: boolean, mode: "normal" | "burst") => {
    setBusyFault("traffic");
    setErrorBanner(null);
    try {
      await api.toggleTraffic(enabled, mode);
      await refreshAll();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Traffic toggle failed");
    } finally {
      setBusyFault(null);
    }
  };

  const handleApprove = async (incidentId: string, actor: string, comment: string) => {
    setSubmittingDecision(true);
    setErrorBanner(null);
    try {
      const updated = await api.approveIncident(incidentId, { actor, comment });
      setSelectedDetail(updated);
      await refreshAll();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Approve failed");
    } finally {
      setSubmittingDecision(false);
    }
  };

  const handleReject = async (incidentId: string, actor: string, comment: string) => {
    setSubmittingDecision(true);
    setErrorBanner(null);
    try {
      const updated = await api.rejectIncident(incidentId, { actor, comment });
      setSelectedDetail(updated);
      await refreshAll();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Reject failed");
    } finally {
      setSubmittingDecision(false);
    }
  };

  const withBusyAction = async (label: string, fn: () => Promise<void>) => {
    setBusySentinel2(true);
    setErrorBanner(null);
    try {
      await fn();
      await loadSentinel2Data(selectedId);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : `${label} failed`);
    } finally {
      setBusySentinel2(false);
    }
  };

  const selectedIncidentSummary = selectedId
    ? (incidents.find((i) => i.incident_id === selectedId) ?? null)
    : null;

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <header className="border-b border-slate-800 bg-slate-900/90 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-4 py-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-sky-500/20 ring-1 ring-sky-500/40">
              <ShieldAlert className="h-5 w-5 text-sky-400" />
            </div>
            <div>
              <h1 className="flex items-center gap-1.5 text-lg font-bold tracking-tight text-slate-50">
                Sentinel
                <span className="rounded bg-sky-500/20 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-sky-300">
                  SRE Agent
                </span>
              </h1>
              <p className="text-xs text-slate-400">
                Agentic Incident Response · Custom MCP · OpenTelemetry · HITL Approval
              </p>
            </div>
          </div>

          <nav className="flex flex-wrap items-center gap-2" aria-label="Main Tabs">
            <button
              type="button"
              onClick={() => setActiveTab("command")}
              className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                activeTab === "command"
                  ? "bg-sky-600 text-white"
                  : "border border-slate-700 bg-slate-800 text-slate-300 hover:bg-slate-700"
              }`}
            >
              Incident Command &amp; Chaos
            </button>
            <button
              type="button"
              onClick={() => {
                setActiveTab("remediation");
                void loadSentinel2Data(selectedId);
              }}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                activeTab === "remediation"
                  ? "bg-sky-600 text-white"
                  : "border border-slate-700 bg-slate-800 text-slate-300 hover:bg-slate-700"
              }`}
            >
              <Wrench className="h-3.5 w-3.5" />
              Remediation &amp; PRs
            </button>
            <button
              type="button"
              onClick={() => {
                setActiveTab("execution");
                void loadSentinel2Data(selectedId);
              }}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                activeTab === "execution"
                  ? "bg-sky-600 text-white"
                  : "border border-slate-700 bg-slate-800 text-slate-300 hover:bg-slate-700"
              }`}
            >
              <Cpu className="h-3.5 w-3.5" />
              Execution Center
            </button>
            <button
              type="button"
              onClick={() => {
                setActiveTab("postmortems");
                void loadSentinel2Data(selectedId);
              }}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                activeTab === "postmortems"
                  ? "bg-sky-600 text-white"
                  : "border border-slate-700 bg-slate-800 text-slate-300 hover:bg-slate-700"
              }`}
            >
              <FileText className="h-3.5 w-3.5" />
              Postmortems
            </button>
            <button
              type="button"
              onClick={() => {
                setActiveTab("integrations");
                void loadIntegrations();
              }}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                activeTab === "integrations"
                  ? "bg-sky-600 text-white"
                  : "border border-slate-700 bg-slate-800 text-slate-300 hover:bg-slate-700"
              }`}
            >
              <Plug className="h-3.5 w-3.5" />
              Integrations
            </button>
            <button
              type="button"
              onClick={() => {
                setActiveTab("evals");
                void loadEvals();
              }}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                activeTab === "evals"
                  ? "bg-sky-600 text-white"
                  : "border border-slate-700 bg-slate-800 text-slate-300 hover:bg-slate-700"
              }`}
            >
              <Sparkles className="h-3.5 w-3.5" />
              Eval Scorecard
            </button>
          </nav>
        </div>
      </header>

      <main className="mx-auto max-w-7xl space-y-5 px-4 py-5">
        {errorBanner && (
          <div
            role="alert"
            className="flex items-center justify-between rounded-lg border border-rose-500/50 bg-rose-950/50 px-4 py-2 text-xs text-rose-200"
          >
            <span>{errorBanner}</span>
            <button
              type="button"
              onClick={() => setErrorBanner(null)}
              className="ml-4 font-semibold underline"
            >
              Dismiss
            </button>
          </div>
        )}

        {activeTab === "command" ? (
          <>
            <ChaosControlPanel
              chaosStatus={chaosStatus}
              busyFault={busyFault}
              onInjectFault={(fid) => void handleInjectFault(fid)}
              onResetAll={() => void handleResetAll()}
              onToggleTraffic={(en, md) => void handleToggleTraffic(en, md)}
            />
            <LiveInvestigationView
              incidents={incidents}
              selectedId={selectedId}
              selectedDetail={selectedDetail}
              liveEvents={liveEvents}
              onSelectIncident={(id) => setSelectedId(id)}
            />
            <TriageReportGate
              detail={selectedDetail}
              submittingDecision={submittingDecision}
              onApprove={(id, actor, cmt) => void handleApprove(id, actor, cmt)}
              onReject={(id, actor, cmt) => void handleReject(id, actor, cmt)}
            />
          </>
        ) : activeTab === "remediation" ? (
          <RemediationCenterTab
            selectedIncident={selectedIncidentSummary}
            remediations={remediations}
            prs={prs}
            busy={busySentinel2}
            onGenerate={(incidentId, remType) =>
              void withBusyAction("Generate remediation", async () => {
                await api.generateRemediation?.(incidentId, remType);
              })
            }
            onApprove={(proposalId, actor, comment, hash) =>
              void withBusyAction("Approve remediation", async () => {
                await api.approveRemediation?.(proposalId, {
                  actor,
                  comment,
                  expected_proposal_hash: hash,
                });
              })
            }
            onReject={(proposalId, actor, comment, hash) =>
              void withBusyAction("Reject remediation", async () => {
                await api.rejectRemediation?.(proposalId, {
                  actor,
                  comment,
                  expected_proposal_hash: hash,
                });
              })
            }
            onCreatePR={(proposalId, repo, baseBranch, actor) =>
              void withBusyAction("Create GitHub Draft PR", async () => {
                await api.createGitHubDraftPR?.(proposalId, {
                  repo: repo || undefined,
                  base_branch: baseBranch || undefined,
                  actor,
                });
              })
            }
          />
        ) : activeTab === "execution" ? (
          <ExecutionCenterTab
            selectedIncident={selectedIncidentSummary}
            executions={executions}
            k8sState={k8sState}
            busy={busySentinel2}
            onPropose={(body) =>
              void withBusyAction("Propose execution", async () => {
                await api.proposeExecution?.(body);
              })
            }
            onApprove={(executionId, actor, reason, hash) =>
              void withBusyAction("Approve execution", async () => {
                await api.approveExecution?.(executionId, {
                  actor,
                  reason,
                  expected_action_hash: hash,
                });
              })
            }
            onReject={(executionId, actor, reason) =>
              void withBusyAction("Reject execution", async () => {
                await api.rejectExecution?.(executionId, { actor, reason });
              })
            }
            onExecute={(executionId) =>
              void withBusyAction("Execute remediation", async () => {
                await api.runExecution?.(executionId);
              })
            }
          />
        ) : activeTab === "postmortems" ? (
          <PostmortemCenterTab
            selectedIncident={selectedIncidentSummary}
            postmortems={postmortems}
            analytics={pmAnalytics}
            busy={busySentinel2}
            onGenerate={(incidentId) =>
              void withBusyAction("Generate postmortem", async () => {
                await api.generatePostmortem?.(incidentId);
              })
            }
            exportUrl={(incidentId, fmt) =>
              api.postmortemExportUrl?.(incidentId, fmt) ??
              `/api/sentinel/incidents/${incidentId}/postmortem/export?format=${fmt}`
            }
          />
        ) : activeTab === "integrations" ? (
          <IntegrationsTab
            data={integrationsData}
            loading={loadingIntegrations}
            onRefresh={() => void loadIntegrations()}
          />
        ) : (
          <EvalScorecardTab
            evalReport={evalReport}
            benchmarkReport={benchmarkReport}
            benchmarkHistory={benchmarkHistory}
            loading={loadingEvals}
            onRefresh={() => void loadEvals()}
          />
        )}
      </main>
    </div>
  );
};

export default App;
