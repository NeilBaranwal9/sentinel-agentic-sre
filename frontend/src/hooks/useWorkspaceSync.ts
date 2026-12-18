import { useEffect, type Dispatch, type SetStateAction } from "react";
import type { SentinelApiLike } from "../App";
import { probeBackendHealth } from "../api/client";
import { loadWorkspaceState } from "../lib/workspaceStore";
import type {
  AuthSessionStatus,
  BenchmarkReport,
  ChaosStatusResponse,
  DemoScenarioSpec,
  EvalReport,
  ExecutionRecord,
  GitHubPRRecord,
  IncidentDetailResponse,
  IncidentSummary,
  K8sClusterState,
  PostmortemAnalytics,
  PostmortemRecord,
  RemediationProposal,
  StreamEventEnvelope,
  WorkflowStage,
} from "../types/api";
import type { FlashMessageState } from "./useWorkspaceTelemetry";

const STREAM_REFRESH_EVENTS = new Set([
  "tool_call_completed",
  "report_completed",
  "investigation_failed",
  "approval_updated",
  "remediation_proposed",
  "remediation_updated",
  "github_pr_created",
  "execution_proposed",
  "execution_updated",
  "execution_completed",
  "incident.analyzed",
]);

export function initialAuthFromWorkspace(): AuthSessionStatus | null {
  const op = loadWorkspaceState().operatorSession;
  if (!op.authenticated) return null;
  return {
    authenticated: true,
    role: op.role,
    actor: op.actor,
    demo_mode: true,
    auth_enforced: false,
    operator_login_enabled: true,
    environment: "cloudflare-serverless",
  };
}

export function safeResolve<T>(promise: Promise<T> | undefined, fallback: T): Promise<T> {
  return promise ? promise.catch(() => fallback) : Promise.resolve(fallback);
}

export async function fetchSentinel2Snapshot(api: SentinelApiLike, incidentId: string | null) {
  const incFilter = incidentId ?? undefined;
  const [remList, prList, execList, k8s, pms, pma] = await Promise.all([
    safeResolve(api.listRemediations?.(incFilter), [] as RemediationProposal[]),
    safeResolve(api.listGitHubPRs?.(incFilter), [] as GitHubPRRecord[]),
    safeResolve(api.listExecutions?.(incFilter), [] as ExecutionRecord[]),
    safeResolve(api.getK8sState?.(), null as K8sClusterState | null),
    safeResolve(api.listPostmortems?.(), [] as PostmortemRecord[]),
    safeResolve(api.getPostmortemAnalytics?.(), null as PostmortemAnalytics | null),
  ]);
  return { remList, prList, execList, k8s, pms, pma };
}

export async function fetchDemoAndAuthState(api: SentinelApiLike, isCustomInjectedApi: boolean) {
  let reachable: boolean | null = null;
  if (!isCustomInjectedApi) {
    const probe = await probeBackendHealth();
    reachable = probe.reachable;
  }
  const [auth, scenarios] = await Promise.all([
    safeResolve(api.getAuthSession?.(), null as AuthSessionStatus | null),
    safeResolve(api.getDemoScenarios?.(), [] as DemoScenarioSpec[]),
  ]);
  return { reachable, auth, scenarios };
}

export async function syncWorkspaceRefresh(args: {
  api: SentinelApiLike;
  selectedId: string | null;
  preserveDetail: boolean;
  setChaosStatus: (v: ChaosStatusResponse) => void;
  setIncidents: (v: IncidentSummary[]) => void;
  setSelectedId: (v: string | null) => void;
  setSelectedDetail: (v: IncidentDetailResponse | null) => void;
  setFlashMessage: (v: FlashMessageState | null) => void;
  loadIncidentDetail: (id: string) => Promise<void>;
  loadSentinel2Data: (id: string | null) => Promise<void>;
}) {
  const { api, selectedId, preserveDetail } = args;
  try {
    const [chaos, list] = await Promise.all([api.getChaosStatus(), api.listIncidents(50)]);
    args.setChaosStatus(chaos);
    args.setIncidents(list);
    const hasSelected = Boolean(selectedId && list.some((i) => i.incident_id === selectedId));
    if (list.length > 0 && !hasSelected) args.setSelectedId(list[0].incident_id);
    if (list.length === 0) {
      args.setSelectedId(null);
      args.setSelectedDetail(null);
    }
    const activeId = hasSelected ? selectedId : list[0]?.incident_id ?? null;
    if (hasSelected && !preserveDetail && selectedId) {
      await Promise.all([args.loadIncidentDetail(selectedId), args.loadSentinel2Data(selectedId)]);
    } else {
      await args.loadSentinel2Data(activeId);
    }
  } catch (err) {
    args.setFlashMessage({
      kind: "error",
      text: err instanceof Error ? err.message : "Failed polling workspace status",
    });
  }
}

export async function syncEvalReports(args: {
  api: SentinelApiLike;
  setLoadingEvals: (v: boolean) => void;
  setEvalReport: (v: EvalReport | null) => void;
  setBenchmarkReport: (v: BenchmarkReport | null) => void;
  setBenchmarkHistory: (v: BenchmarkReport[]) => void;
  setFlashMessage: (v: FlashMessageState | null) => void;
}) {
  args.setLoadingEvals(true);
  try {
    const [report, bench, hist] = await Promise.all([
      args.api.getLatestEvals(),
      safeResolve(args.api.getBenchmarks?.(), null as BenchmarkReport | null),
      safeResolve(args.api.getBenchmarkHistory?.(), [] as BenchmarkReport[]),
    ]);
    args.setEvalReport(report);
    if (bench) args.setBenchmarkReport(bench);
    args.setBenchmarkHistory(hist);
  } catch (err) {
    args.setFlashMessage({
      kind: "error",
      text: err instanceof Error ? err.message : "Failed fetching eval scorecard",
    });
  } finally {
    args.setLoadingEvals(false);
  }
}

export function useWorkspacePollLoop(
  stage: WorkflowStage,
  loadDemoAndAuth: () => Promise<void>,
  refreshAll: () => Promise<void>,
  loadEvals: () => Promise<void>,
  onSyncAwsOnWorkspaceEnter: () => void,
) {
  // Never call /api/aws/* outside Stage 4 ("workspace")
  useEffect(() => {
    if (stage !== "workspace") return;
    void loadDemoAndAuth();
    void refreshAll();
    void loadEvals();
    onSyncAwsOnWorkspaceEnter();
    const timer = window.setInterval(() => {
      if (typeof document !== "undefined" && document.visibilityState === "hidden") return;
      void refreshAll();
    }, 3000);
    return () => window.clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stage]);
}

export function useIncidentStreamSubscription(
  stage: WorkflowStage,
  api: SentinelApiLike,
  selectedId: string | null,
  handlers: {
    setSelectedDetail: (d: IncidentDetailResponse | null) => void;
    setLiveEvents: Dispatch<SetStateAction<StreamEventEnvelope[]>>;
    loadIncidentDetail: (id: string) => Promise<void>;
    refreshAll: () => Promise<void>;
    loadSentinel2Data: (id: string | null) => Promise<void>;
  },
) {
  const { setSelectedDetail, setLiveEvents, loadIncidentDetail, refreshAll, loadSentinel2Data } =
    handlers;
  useEffect(() => {
    if (stage !== "workspace" || !selectedId) {
      if (!selectedId) {
        setSelectedDetail(null);
        setLiveEvents([]);
      }
      return;
    }
    setLiveEvents([]);
    void loadIncidentDetail(selectedId);
    void loadSentinel2Data(selectedId);
    return api.subscribeIncidentStream(selectedId, (ev) => {
      setLiveEvents((prev) => [...prev.slice(-80), ev]);
      if (STREAM_REFRESH_EVENTS.has(ev.event)) {
        void loadIncidentDetail(selectedId);
        void refreshAll();
        void loadSentinel2Data(selectedId);
      }
    });
  }, [
    stage,
    api,
    selectedId,
    setSelectedDetail,
    setLiveEvents,
    loadIncidentDetail,
    refreshAll,
    loadSentinel2Data,
  ]);
}
