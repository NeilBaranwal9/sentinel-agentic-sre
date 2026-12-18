import { useCallback, useEffect, useState } from "react";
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
  IntegrationsStatusResponse,
  K8sClusterState,
  PostmortemAnalytics,
  PostmortemRecord,
  RemediationProposal,
  StreamEventEnvelope,
  WorkflowStage,
} from "../types/api";

export interface FlashMessageState {
  kind: "error" | "success" | "info";
  text: string;
}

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

function initialAuthFromWorkspace(): AuthSessionStatus | null {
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

function safeResolve<T>(promise: Promise<T> | undefined, fallback: T): Promise<T> {
  return promise ? promise.catch(() => fallback) : Promise.resolve(fallback);
}

async function fetchSentinel2Snapshot(api: SentinelApiLike, incidentId: string | null) {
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

async function fetchDemoAndAuthState(api: SentinelApiLike, isCustomInjectedApi: boolean) {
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

export function useWorkspaceTelemetry(
  api: SentinelApiLike,
  stage: WorkflowStage,
  isCustomInjectedApi: boolean,
  onSyncAwsOnWorkspaceEnter: () => void,
) {
  const [authStatus, setAuthStatus] = useState<AuthSessionStatus | null>(initialAuthFromWorkspace);
  const [backendReachable, setBackendReachable] = useState<boolean>(isCustomInjectedApi);
  const [demoScenarios, setDemoScenarios] = useState<DemoScenarioSpec[]>([]);
  const [chaosStatus, setChaosStatus] = useState<ChaosStatusResponse | null>(null);
  const [incidents, setIncidents] = useState<IncidentSummary[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [selectedDetail, setSelectedDetail] = useState<IncidentDetailResponse | null>(null);
  const [liveEvents, setLiveEvents] = useState<StreamEventEnvelope[]>([]);
  const [evalReport, setEvalReport] = useState<EvalReport | null>(null);
  const [benchmarkReport, setBenchmarkReport] = useState<BenchmarkReport | null>(null);
  const [benchmarkHistory, setBenchmarkHistory] = useState<BenchmarkReport[]>([]);

  const [remediations, setRemediations] = useState<RemediationProposal[]>([]);
  const [prs, setPrs] = useState<GitHubPRRecord[]>([]);
  const [executions, setExecutions] = useState<ExecutionRecord[]>([]);
  const [k8sState, setK8sState] = useState<K8sClusterState | null>(null);
  const [postmortems, setPostmortems] = useState<PostmortemRecord[]>([]);
  const [pmAnalytics, setPmAnalytics] = useState<PostmortemAnalytics | null>(null);
  const [integrationsData, setIntegrationsData] = useState<IntegrationsStatusResponse | null>(null);

  const [loadingEvals, setLoadingEvals] = useState(false);
  const [loadingIntegrations, setLoadingIntegrations] = useState(false);
  const [flashMessage, setFlashMessage] = useState<FlashMessageState | null>(null);

  const loadIncidentDetail = useCallback(
    async (incidentId: string) => {
      try {
        setSelectedDetail(await api.getIncident(incidentId));
      } catch (err) {
        setFlashMessage({
          kind: "error",
          text: err instanceof Error ? err.message : "Failed loading incident details",
        });
      }
    },
    [api],
  );

  const loadSentinel2Data = useCallback(
    async (incidentId: string | null) => {
      try {
        const snap = await fetchSentinel2Snapshot(api, incidentId);
        setRemediations(snap.remList);
        setPrs(snap.prList);
        setExecutions(snap.execList);
        if (snap.k8s) setK8sState(snap.k8s);
        setPostmortems(snap.pms);
        if (snap.pma) setPmAnalytics(snap.pma);
      } catch {
        // Silent background sync fallback
      }
    },
    [api],
  );

  const loadIntegrations = useCallback(async () => {
    if (!api.getIntegrationsStatus) return;
    setLoadingIntegrations(true);
    try {
      setIntegrationsData(await api.getIntegrationsStatus());
    } finally {
      setLoadingIntegrations(false);
    }
  }, [api]);

  const loadDemoAndAuth = useCallback(async () => {
    try {
      const res = await fetchDemoAndAuthState(api, isCustomInjectedApi);
      if (res.reachable !== null) setBackendReachable(res.reachable);
      if (res.auth) setAuthStatus(res.auth);
      setDemoScenarios(res.scenarios);
    } catch {
      // Ignore offline checks
    }
  }, [api, isCustomInjectedApi]);

  const refreshAll = useCallback(
    async (preserveDetail = false) => {
      try {
        const [chaos, list] = await Promise.all([api.getChaosStatus(), api.listIncidents(50)]);
        setChaosStatus(chaos);
        setIncidents(list);
        const hasSelected = Boolean(selectedId && list.some((i) => i.incident_id === selectedId));
        if (list.length > 0 && !hasSelected) setSelectedId(list[0].incident_id);
        if (list.length === 0) {
          setSelectedId(null);
          setSelectedDetail(null);
        }
        const activeId = hasSelected ? selectedId : list[0]?.incident_id ?? null;
        if (hasSelected && !preserveDetail && selectedId) {
          await Promise.all([loadIncidentDetail(selectedId), loadSentinel2Data(selectedId)]);
        } else {
          await loadSentinel2Data(activeId);
        }
      } catch (err) {
        setFlashMessage({
          kind: "error",
          text: err instanceof Error ? err.message : "Failed polling workspace status",
        });
      }
    },
    [api, selectedId, loadIncidentDetail, loadSentinel2Data],
  );

  const loadEvals = useCallback(async () => {
    setLoadingEvals(true);
    try {
      const [report, bench, hist] = await Promise.all([
        api.getLatestEvals(),
        safeResolve(api.getBenchmarks?.(), null as BenchmarkReport | null),
        safeResolve(api.getBenchmarkHistory?.(), [] as BenchmarkReport[]),
      ]);
      setEvalReport(report);
      if (bench) setBenchmarkReport(bench);
      setBenchmarkHistory(hist);
    } catch (err) {
      setFlashMessage({
        kind: "error",
        text: err instanceof Error ? err.message : "Failed fetching eval scorecard",
      });
    } finally {
      setLoadingEvals(false);
    }
  }, [api]);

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
  }, [stage, api, selectedId, loadIncidentDetail, refreshAll, loadSentinel2Data]);

  return {
    authStatus,
    setAuthStatus,
    backendReachable,
    setBackendReachable,
    demoScenarios,
    chaosStatus,
    incidents,
    selectedId,
    setSelectedId,
    selectedDetail,
    setSelectedDetail,
    liveEvents,
    evalReport,
    benchmarkReport,
    benchmarkHistory,
    remediations,
    prs,
    executions,
    k8sState,
    postmortems,
    pmAnalytics,
    integrationsData,
    loadingEvals,
    loadingIntegrations,
    flashMessage,
    setFlashMessage,
    loadIncidentDetail,
    loadSentinel2Data,
    loadIntegrations,
    loadDemoAndAuth,
    refreshAll,
    loadEvals,
  };
}
