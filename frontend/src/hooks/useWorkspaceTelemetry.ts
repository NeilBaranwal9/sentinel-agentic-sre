import { useCallback, useState } from "react";
import type { SentinelApiLike } from "../App";
import {
  fetchDemoAndAuthState,
  fetchSentinel2Snapshot,
  initialAuthFromWorkspace,
  syncEvalReports,
  syncWorkspaceRefresh,
  useIncidentStreamSubscription,
  useWorkspacePollLoop,
} from "./useWorkspaceSync";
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
    (preserveDetail = false) =>
      syncWorkspaceRefresh({
        api,
        selectedId,
        preserveDetail,
        setChaosStatus,
        setIncidents,
        setSelectedId,
        setSelectedDetail,
        setFlashMessage,
        loadIncidentDetail,
        loadSentinel2Data,
      }),
    [api, selectedId, loadIncidentDetail, loadSentinel2Data],
  );

  const loadEvals = useCallback(
    () =>
      syncEvalReports({
        api,
        setLoadingEvals,
        setEvalReport,
        setBenchmarkReport,
        setBenchmarkHistory,
        setFlashMessage,
      }),
    [api],
  );

  useWorkspacePollLoop(stage, loadDemoAndAuth, refreshAll, loadEvals, onSyncAwsOnWorkspaceEnter);
  useIncidentStreamSubscription(stage, api, selectedId, {
    setSelectedDetail,
    setLiveEvents,
    loadIncidentDetail,
    refreshAll,
    loadSentinel2Data,
  });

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
