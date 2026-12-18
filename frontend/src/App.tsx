import React, { useCallback, useEffect, useRef, useState } from "react";
import { AlertCircle, CheckCircle2, Info, Sparkles, X } from "lucide-react";
import {
  getEffectiveApiBaseUrl,
  isAwsLiveMode,
  probeBackendHealth,
  configureBackendApiUrl,
  sentinelApi,
} from "./api/client";
import { AwsArchitectureTab } from "./components/AwsArchitectureTab";
import { ChaosControlPanel } from "./components/ChaosControlPanel";
import { EvalScorecardTab } from "./components/EvalScorecardTab";
import { ExecutionCenterTab } from "./components/ExecutionCenterTab";
import { IntegrationsTab } from "./components/IntegrationsTab";
import { LiveInvestigationView } from "./components/LiveInvestigationView";
import { OverviewQuickstartPage } from "./components/OverviewQuickstartPage";
import { PostmortemCenterTab } from "./components/PostmortemCenterTab";
import { RemediationCenterTab } from "./components/RemediationCenterTab";
import { RepoLogAnalyzerPage } from "./components/RepoLogAnalyzerPage";
import { CommandPalette } from "./components/shell/CommandPalette";
import { HelpDrawer } from "./components/shell/HelpDrawer";
import { buildNavItems } from "./components/shell/navigation";
import { SidebarNav } from "./components/shell/SidebarNav";
import { TopUtilityBar } from "./components/shell/TopUtilityBar";
import { TriageReportGate } from "./components/TriageReportGate";
import { getStoredTheme, loadWorkspaceState, setStoredTheme } from "./lib/workspaceStore";
import type {
  AppPageId,
  AppTheme,
  ApprovalDecisionRequest,
  AuthSessionStatus,
  AWSCloudWatchResponse,
  AWSDynamoDBResponse,
  AWSIAMResponse,
  AWSLambdaStatusResponse,
  AWSS3ObjectsResponse,
  AWSSNSStatusResponse,
  AWSSQSStatusResponse,
  AWSStatusResponse,
  BenchmarkReport,
  ChaosStatusResponse,
  CustomIncidentInput,
  DemoScenarioSpec,
  EvalReport,
  ExecutionActionType,
  ExecutionRecord,
  GitHubPRRecord,
  IncidentDetailResponse,
  IncidentSummary,
  IntegrationsStatusResponse,
  K8sClusterState,
  PostmortemAnalytics,
  PostmortemRecord,
  QuickstartProgress,
  RemediationProposal,
  RemediationType,
  RepoWorkspace,
  StreamEventEnvelope,
} from "./types/api";

export interface SentinelApiLike {
  getAuthSession?: () => Promise<AuthSessionStatus>;
  loginOperator?: (token: string, actor?: string) => Promise<AuthSessionStatus>;
  logoutOperator?: () => Promise<{ status: string }>;
  getDemoScenarios?: () => Promise<DemoScenarioSpec[]>;
  triggerDemoScenario?: (scenarioId: string) => Promise<{
    status: string;
    scenario_id: string;
    incident_id: string;
    detail: IncidentDetailResponse;
  }>;
  generateDemoPostmortem?: (incidentId: string) => Promise<PostmortemRecord>;
  inspectGitHubRepo?: (repoUrl: string, filePath?: string) => Promise<RepoWorkspace>;
  analyzeCustomIncident?: (input: CustomIncidentInput) => Promise<IncidentDetailResponse>;
  getChaosStatus: () => Promise<ChaosStatusResponse>;
  injectFault: (faultId: string) => Promise<Record<string, unknown>>;
  resetChaos: () => Promise<Record<string, unknown>>;
  toggleTraffic: (enabled: boolean, mode: "normal" | "burst") => Promise<Record<string, unknown>>;
  listIncidents: (limit?: number) => Promise<IncidentSummary[]>;
  getIncident: (incidentId: string) => Promise<IncidentDetailResponse>;
  approveIncident: (
    incidentId: string,
    decision: ApprovalDecisionRequest,
  ) => Promise<IncidentDetailResponse>;
  rejectIncident: (
    incidentId: string,
    decision: ApprovalDecisionRequest,
  ) => Promise<IncidentDetailResponse>;
  getLatestEvals: () => Promise<EvalReport>;
  getBenchmarks?: () => Promise<BenchmarkReport>;
  getBenchmarkHistory?: () => Promise<BenchmarkReport[]>;
  listRemediations?: (incidentId?: string) => Promise<RemediationProposal[]>;
  generateRemediation?: (
    incidentId: string,
    remediationType?: RemediationType,
  ) => Promise<RemediationProposal>;
  approveRemediation?: (
    proposalId: string,
    body: { actor: string; comment: string; expected_proposal_hash?: string },
  ) => Promise<RemediationProposal>;
  rejectRemediation?: (
    proposalId: string,
    body: { actor: string; comment: string; expected_proposal_hash?: string },
  ) => Promise<RemediationProposal>;
  createGitHubDraftPR?: (
    proposalId: string,
    body: { repo?: string; base_branch?: string; actor?: string },
  ) => Promise<GitHubPRRecord>;
  listGitHubPRs?: (incidentId?: string) => Promise<GitHubPRRecord[]>;
  listExecutions?: (incidentId?: string) => Promise<ExecutionRecord[]>;
  proposeExecution?: (body: {
    incident_id: string;
    proposal_id?: string;
    action_type: ExecutionActionType;
    target_service: string;
    parameters?: Record<string, unknown>;
    reason?: string;
  }) => Promise<ExecutionRecord>;
  approveExecution?: (
    executionId: string,
    body: { actor: string; reason: string; expected_action_hash?: string; ttl_seconds?: number },
  ) => Promise<ExecutionRecord>;
  rejectExecution?: (
    executionId: string,
    body: { actor: string; reason: string },
  ) => Promise<ExecutionRecord>;
  runExecution?: (executionId: string) => Promise<ExecutionRecord>;
  getK8sState?: () => Promise<K8sClusterState>;
  listPostmortems?: () => Promise<PostmortemRecord[]>;
  generatePostmortem?: (incidentId: string) => Promise<PostmortemRecord>;
  getPostmortemAnalytics?: () => Promise<PostmortemAnalytics>;
  postmortemExportUrl?: (incidentId: string, format: "md" | "pdf") => string;
  downloadPostmortemClient?: (pm: PostmortemRecord, format: "md" | "json") => void;
  getIntegrationsStatus?: () => Promise<IntegrationsStatusResponse>;
  testNotificationChannel?: (
    channel: "slack" | "pagerduty",
    targetHint?: string,
  ) => Promise<unknown>;
  resetSandboxWorkspace?: () => void;
  getAwsStatus?: () => Promise<AWSStatusResponse>;
  runAwsPipeline?: (scenarioId: string) => Promise<import("./types/api").AWSPipelineRunResponse>;
  getAwsS3Objects?: (prefix?: string) => Promise<AWSS3ObjectsResponse>;
  getAwsS3Object?: (key: string) => Promise<{ key: string; content: string; content_type: string }>;
  getAwsSqsStatus?: () => Promise<AWSSQSStatusResponse>;
  simulateAwsDlq?: () => Promise<import("./types/api").AWSDlqSimResponse>;
  getAwsSnsStatus?: () => Promise<AWSSNSStatusResponse>;
  getAwsLambdaStatus?: () => Promise<AWSLambdaStatusResponse>;
  invokeAwsLambda?: (
    scenarioId: string,
    forceError?: boolean,
  ) => Promise<import("./types/api").AWSLambdaInvokeResponse>;
  getAwsDynamoDb?: (service?: string) => Promise<AWSDynamoDBResponse>;
  getAwsIamPolicies?: () => Promise<AWSIAMResponse>;
  getAwsCloudWatch?: () => Promise<AWSCloudWatchResponse>;
  subscribeIncidentStream: (
    incidentId: string,
    onEvent: (event: StreamEventEnvelope) => void,
    onError?: (err: Event) => void,
  ) => () => void;
}

interface AppProps {
  api?: SentinelApiLike;
}

export const App: React.FC<AppProps> = ({ api = sentinelApi }) => {
  const isCustomInjectedApi = api !== sentinelApi;

  const [theme, setTheme] = useState<AppTheme>(getStoredTheme);
  const [activePage, setActivePage] = useState<AppPageId>("overview");
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);
  const [helpDrawerOpen, setHelpDrawerOpen] = useState(false);
  const [commandOpen, setCommandOpen] = useState(false);

  const [backendReachable, setBackendReachable] = useState<boolean>(isCustomInjectedApi);
  const [apiBaseUrl, setApiBaseUrl] = useState<string>(getEffectiveApiBaseUrl);

  const [authStatus, setAuthStatus] = useState<AuthSessionStatus | null>(null);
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

  const [awsStatus, setAwsStatus] = useState<AWSStatusResponse | null>(null);
  const [awsS3Data, setAwsS3Data] = useState<AWSS3ObjectsResponse | null>(null);
  const [awsSqsData, setAwsSqsData] = useState<AWSSQSStatusResponse | null>(null);
  const [awsSnsData, setAwsSnsData] = useState<AWSSNSStatusResponse | null>(null);
  const [awsLambdaData, setAwsLambdaData] = useState<AWSLambdaStatusResponse | null>(null);
  const [awsDdbData, setAwsDdbData] = useState<AWSDynamoDBResponse | null>(null);
  const [awsIamData, setAwsIamData] = useState<AWSIAMResponse | null>(null);
  const [awsCwData, setAwsCwData] = useState<AWSCloudWatchResponse | null>(null);
  const [awsError, setAwsError] = useState<string | null>(null);
  const [loadingAws, setLoadingAws] = useState(false);

  const [connectedRepos, setConnectedRepos] = useState<RepoWorkspace[]>(
    () => loadWorkspaceState().connectedRepos,
  );
  const [quickstart, setQuickstart] = useState<QuickstartProgress>(
    () => loadWorkspaceState().quickstart,
  );

  const [busyFault, setBusyFault] = useState<string | null>(null);
  const [submittingDecision, setSubmittingDecision] = useState(false);
  const [busySentinel2, setBusySentinel2] = useState(false);
  const [loadingEvals, setLoadingEvals] = useState(false);
  const [loadingIntegrations, setLoadingIntegrations] = useState(false);

  const [flashMessage, setFlashMessage] = useState<{
    kind: "error" | "success" | "info";
    text: string;
  } | null>(null);

  const awsLoadInFlightRef = useRef(false);

  const syncLocalWorkspaceSignals = useCallback(() => {
    const ws = loadWorkspaceState();
    setConnectedRepos(ws.connectedRepos);
    setQuickstart(ws.quickstart);
  }, []);

  useEffect(() => {
    const root = document.documentElement;
    if (theme === "dark") {
      root.classList.add("dark");
    } else {
      root.classList.remove("dark");
    }
    setStoredTheme(theme);
  }, [theme]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCommandOpen((open) => !open);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const loadIncidentDetail = useCallback(
    async (incidentId: string) => {
      try {
        const detail = await api.getIncident(incidentId);
        setSelectedDetail(detail);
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
        const [remList, prList, execList, k8s, pms, pma] = await Promise.all([
          api.listRemediations
            ? api.listRemediations(incidentId ?? undefined).catch(() => [])
            : Promise.resolve([]),
          api.listGitHubPRs
            ? api.listGitHubPRs(incidentId ?? undefined).catch(() => [])
            : Promise.resolve([]),
          api.listExecutions
            ? api.listExecutions(incidentId ?? undefined).catch(() => [])
            : Promise.resolve([]),
          api.getK8sState ? api.getK8sState().catch(() => null) : Promise.resolve(null),
          api.listPostmortems ? api.listPostmortems().catch(() => []) : Promise.resolve([]),
          api.getPostmortemAnalytics
            ? api.getPostmortemAnalytics().catch(() => null)
            : Promise.resolve(null),
        ]);
        setRemediations(remList);
        setPrs(prList);
        setExecutions(execList);
        if (k8s) setK8sState(k8s);
        setPostmortems(pms);
        if (pma) setPmAnalytics(pma);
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
      const data = await api.getIntegrationsStatus();
      setIntegrationsData(data);
    } finally {
      setLoadingIntegrations(false);
    }
  }, [api]);

  const loadAwsStatusOnly = useCallback(async () => {
    if (!api.getAwsStatus) return;
    try {
      const status = await api.getAwsStatus();
      setAwsStatus(status);
      setAwsError(null);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed checking AWS infrastructure status";
      setAwsStatus(null);
      setAwsError(msg);
    }
  }, [api]);

  // Max-2-concurrency batching prevents 429 Lambda throttling on 10-concurrency AWS quota
  const loadAwsData = useCallback(async () => {
    if (!api.getAwsStatus || awsLoadInFlightRef.current) return;
    awsLoadInFlightRef.current = true;
    setLoadingAws(true);
    setAwsError(null);
    try {
      const runSafe = async <T,>(fn?: () => Promise<T>): Promise<T | null> => {
        if (!fn) return null;
        try {
          return await fn();
        } catch (err) {
          setAwsError((prev) => prev ?? (err instanceof Error ? err.message : "AWS request failed"));
          return null;
        }
      };

      const [status, s3] = await Promise.all([
        runSafe(() => api.getAwsStatus!()),
        runSafe(() => (api.getAwsS3Objects ? api.getAwsS3Objects() : Promise.resolve(null))),
      ]);
      const [sqs, sns] = await Promise.all([
        runSafe(() => (api.getAwsSqsStatus ? api.getAwsSqsStatus() : Promise.resolve(null))),
        runSafe(() => (api.getAwsSnsStatus ? api.getAwsSnsStatus() : Promise.resolve(null))),
      ]);
      const [lambdaSt, ddb] = await Promise.all([
        runSafe(() => (api.getAwsLambdaStatus ? api.getAwsLambdaStatus() : Promise.resolve(null))),
        runSafe(() => (api.getAwsDynamoDb ? api.getAwsDynamoDb() : Promise.resolve(null))),
      ]);
      const [iam, cw] = await Promise.all([
        runSafe(() => (api.getAwsIamPolicies ? api.getAwsIamPolicies() : Promise.resolve(null))),
        runSafe(() => (api.getAwsCloudWatch ? api.getAwsCloudWatch() : Promise.resolve(null))),
      ]);

      setAwsStatus(status);
      if (s3) setAwsS3Data(s3);
      if (sqs) setAwsSqsData(sqs);
      if (sns) setAwsSnsData(sns);
      if (lambdaSt) setAwsLambdaData(lambdaSt);
      if (ddb) setAwsDdbData(ddb);
      if (iam) setAwsIamData(iam);
      if (cw) setAwsCwData(cw);
    } catch (err) {
      setAwsError(err instanceof Error ? err.message : "Failed loading AWS resources");
    } finally {
      awsLoadInFlightRef.current = false;
      setLoadingAws(false);
    }
  }, [api]);

  const loadDemoAndAuth = useCallback(async () => {
    try {
      if (!isCustomInjectedApi) {
        const probe = await probeBackendHealth();
        setBackendReachable(probe.reachable);
        setApiBaseUrl(probe.baseUrl);
      }
      const [auth, scenarios] = await Promise.all([
        api.getAuthSession ? api.getAuthSession().catch(() => null) : Promise.resolve(null),
        api.getDemoScenarios ? api.getDemoScenarios().catch(() => []) : Promise.resolve([]),
      ]);
      if (auth) setAuthStatus(auth);
      setDemoScenarios(scenarios);
    } catch {
      // ignore offline
    }
  }, [api, isCustomInjectedApi]);

  const refreshAll = useCallback(
    async (preserveDetail = false) => {
      try {
        const [chaos, list] = await Promise.all([api.getChaosStatus(), api.listIncidents(50)]);
        setChaosStatus(chaos);
        setIncidents(list);
        if (list.length > 0 && (!selectedId || !list.some((i) => i.incident_id === selectedId))) {
          setSelectedId(list[0].incident_id);
        }
        if (selectedId && !preserveDetail) {
          await Promise.all([loadIncidentDetail(selectedId), loadSentinel2Data(selectedId)]);
        } else {
          await loadSentinel2Data(selectedId ?? list[0]?.incident_id ?? null);
        }
        syncLocalWorkspaceSignals();
      } catch (err) {
        setFlashMessage({
          kind: "error",
          text: err instanceof Error ? err.message : "Failed polling workspace status",
        });
      }
    },
    [api, selectedId, loadIncidentDetail, loadSentinel2Data, syncLocalWorkspaceSignals],
  );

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
      setFlashMessage({
        kind: "error",
        text: err instanceof Error ? err.message : "Failed fetching eval scorecard",
      });
    } finally {
      setLoadingEvals(false);
    }
  }, [api]);

  useEffect(() => {
    void loadDemoAndAuth();
    void refreshAll();
    void loadEvals();
    void loadAwsStatusOnly();
    const timer = window.setInterval(() => {
      if (typeof document !== "undefined" && document.visibilityState === "hidden") return;
      void refreshAll();
    }, 3000);
    return () => window.clearInterval(timer);
  }, [loadDemoAndAuth, refreshAll, loadEvals, loadAwsStatusOnly]);

  useEffect(() => {
    if (activePage !== "aws") return;
    const heartbeat = window.setInterval(() => {
      if (typeof document !== "undefined" && document.visibilityState === "hidden") return;
      void loadAwsStatusOnly();
    }, 90_000);
    return () => window.clearInterval(heartbeat);
  }, [activePage, loadAwsStatusOnly]);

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
        ev.event === "execution_completed" ||
        ev.event === "incident.analyzed"
      ) {
        void loadIncidentDetail(selectedId);
        void refreshAll();
        void loadSentinel2Data(selectedId);
      }
    });
    return unsubscribe;
  }, [api, selectedId, loadIncidentDetail, refreshAll, loadSentinel2Data]);

  const handleSelectPage = (page: AppPageId) => {
    setActivePage(page);
    if (page === "integrations") void loadIntegrations();
    if (page === "aws") void loadAwsData();
  };

  const handleLogin = async (token: string, actor: string) => {
    if (!api.loginOperator) return;
    const session = await api.loginOperator(token, actor);
    setAuthStatus(session);
    setFlashMessage({
      kind: "success",
      text: `Signed in cleanly as ${session.actor}. HITL approvals and controls unlocked.`,
    });
  };

  const handleLogout = async () => {
    if (!api.logoutOperator) return;
    await api.logoutOperator();
    await loadDemoAndAuth();
    setFlashMessage({ kind: "info", text: "Signed out of operator session." });
  };

  const handleInjectFault = async (faultId: string) => {
    setBusyFault(faultId);
    setFlashMessage(null);
    try {
      await api.injectFault(faultId);
      await refreshAll();
      setFlashMessage({ kind: "info", text: `Fault injected: ${faultId}` });
    } catch (err) {
      setFlashMessage({
        kind: "error",
        text: err instanceof Error ? err.message : "Fault injection failed",
      });
    } finally {
      setBusyFault(null);
    }
  };

  const handleResetChaos = async () => {
    setBusyFault("reset");
    setFlashMessage(null);
    try {
      await api.resetChaos();
      await refreshAll();
      setFlashMessage({ kind: "success", text: "All simulated faults reset cleanly." });
    } catch (err) {
      setFlashMessage({ kind: "error", text: err instanceof Error ? err.message : "Reset failed" });
    } finally {
      setBusyFault(null);
    }
  };

  const handleToggleTraffic = async (enabled: boolean, mode: "normal" | "burst") => {
    setBusyFault("traffic");
    setFlashMessage(null);
    try {
      await api.toggleTraffic(enabled, mode);
      await refreshAll();
    } catch (err) {
      setFlashMessage({
        kind: "error",
        text: err instanceof Error ? err.message : "Traffic toggle failed",
      });
    } finally {
      setBusyFault(null);
    }
  };

  const handleApprove = async (incidentId: string, actor: string, comment: string) => {
    setSubmittingDecision(true);
    setFlashMessage(null);
    try {
      const updated = await api.approveIncident(incidentId, { actor, comment });
      setSelectedDetail(updated);
      await refreshAll(true);
      setFlashMessage({ kind: "success", text: `Incident ${incidentId} approved by ${actor}.` });
    } catch (err) {
      setFlashMessage({
        kind: "error",
        text: err instanceof Error ? err.message : "Approve failed",
      });
    } finally {
      setSubmittingDecision(false);
    }
  };

  const handleReject = async (incidentId: string, actor: string, comment: string) => {
    setSubmittingDecision(true);
    setFlashMessage(null);
    try {
      const updated = await api.rejectIncident(incidentId, { actor, comment });
      setSelectedDetail(updated);
      await refreshAll(true);
      setFlashMessage({ kind: "info", text: `Incident ${incidentId} rejected by ${actor}.` });
    } catch (err) {
      setFlashMessage({
        kind: "error",
        text: err instanceof Error ? err.message : "Reject failed",
      });
    } finally {
      setSubmittingDecision(false);
    }
  };

  const withBusyAction = async (label: string, fn: () => Promise<void>) => {
    setBusySentinel2(true);
    setFlashMessage(null);
    try {
      await fn();
      await refreshAll();
      await loadSentinel2Data(selectedId);
    } catch (err) {
      setFlashMessage({
        kind: "error",
        text: err instanceof Error ? err.message : `${label} failed`,
      });
    } finally {
      setBusySentinel2(false);
    }
  };

  const handleInspectRepo = async (repoUrl: string, filePath?: string) => {
    const inspectFn = api.inspectGitHubRepo ?? sentinelApi.inspectGitHubRepo;
    const ws = await inspectFn(repoUrl, filePath);
    syncLocalWorkspaceSignals();
    setFlashMessage({
      kind: "success",
      text: `Loaded GitHub repository ${ws.fullName} (${ws.files.length} indexed files).`,
    });
    return ws;
  };

  const handleAnalyzeCustomIncident = async (input: CustomIncidentInput) => {
    const analyzeFn = api.analyzeCustomIncident ?? sentinelApi.analyzeCustomIncident;
    const detail = await analyzeFn(input);
    setSelectedId(detail.incident.incident_id);
    setSelectedDetail(detail);
    await refreshAll();
    await loadSentinel2Data(detail.incident.incident_id);
    setFlashMessage({
      kind: "success",
      text: `Generated RCA & SHA-256 remediation diff for ${detail.incident.incident_id}.`,
    });
    return detail;
  };

  const handleTriggerSample = async (scenarioId: string) => {
    if (!api.triggerDemoScenario) return;
    setBusySentinel2(true);
    setFlashMessage(null);
    try {
      const res = await api.triggerDemoScenario(scenarioId);
      setSelectedId(res.incident_id);
      setSelectedDetail(res.detail);
      await refreshAll();
      await loadSentinel2Data(res.incident_id);
      setFlashMessage({
        kind: "success",
        text: `Loaded sample incident ${res.incident_id}.`,
      });
    } catch (err) {
      setFlashMessage({
        kind: "error",
        text: err instanceof Error ? err.message : "Failed loading sample template",
      });
    } finally {
      setBusySentinel2(false);
    }
  };

  const selectedIncidentSummary =
    incidents.find((i) => i.incident_id === selectedId) ?? incidents[0] ?? null;

  const awsLiveActive = Boolean(awsStatus?.actual_aws_deployed);
  const navItems = buildNavItems(awsLiveActive);
  const currentNav = navItems.find((n) => n.id === activePage) ?? navItems[0];
  const pendingRemCount = remediations.filter((r) => r.status === "pending_review").length;
  const isServerlessMode = !isCustomInjectedApi && !backendReachable;
  const activeRepo = connectedRepos[0] ?? null;

  return (
    <div className="min-h-screen cs-canvas flex flex-col">
      <TopUtilityBar
        theme={theme}
        onToggleTheme={() => setTheme((prev) => (prev === "dark" ? "light" : "dark"))}
        helpOpen={helpDrawerOpen}
        onToggleHelp={() => setHelpDrawerOpen((v) => !v)}
        onOpenMobileSidebar={() => setMobileSidebarOpen(true)}
        onOpenCommandPalette={() => setCommandOpen(true)}
        authStatus={authStatus}
        awsStatus={awsStatus}
        awsError={awsError}
        awsLiveConfigured={isAwsLiveMode()}
        backendReachable={backendReachable}
        apiBaseUrl={apiBaseUrl}
        onNavigate={handleSelectPage}
        onLogin={handleLogin}
        onLogout={handleLogout}
      />

      <div className="flex flex-1 min-h-0">
        <SidebarNav
          activePage={activePage}
          onSelectPage={handleSelectPage}
          awsLiveActive={awsLiveActive}
          collapsed={sidebarCollapsed}
          onToggleCollapse={() => setSidebarCollapsed((c) => !c)}
          mobileOpen={mobileSidebarOpen}
          onCloseMobile={() => setMobileSidebarOpen(false)}
          incidentCount={incidents.length}
          pendingRemediationCount={pendingRemCount}
        />

        <main className="flex-1 min-w-0">
          <div className="max-w-[1400px] mx-auto px-4 sm:px-6 py-5 space-y-5">
            {/* Single Cloudscape Breadcrumb + Page Header Row */}
            <header className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b cs-border">
              <div className="min-w-0">
                <div className="text-xs cs-text-muted flex items-center gap-1.5">
                  <span>Sentinel</span>
                  <span>/</span>
                  <span className="cs-text-secondary font-medium">{currentNav.label}</span>
                </div>
                <div className="flex items-center gap-2 mt-1">
                  <h1 className="text-xl sm:text-2xl font-semibold cs-text truncate">
                    {currentNav.label}
                  </h1>
                  <button
                    type="button"
                    onClick={() => setHelpDrawerOpen(true)}
                    className="text-xs text-sky-600 dark:text-sky-400 hover:underline font-medium shrink-0"
                  >
                    Info
                  </button>
                </div>
                <p className="text-sm cs-text-muted mt-0.5">{currentNav.shortDesc}</p>
              </div>

              <div className="flex flex-wrap items-center gap-2 shrink-0">
                {activePage !== "analyzer" && (
                  <button
                    type="button"
                    onClick={() => handleSelectPage("analyzer")}
                    className="h-9 px-3.5 rounded-md bg-amber-600 hover:bg-amber-700 dark:bg-[#ff9900] dark:hover:bg-amber-500 text-white dark:text-slate-950 text-xs font-semibold inline-flex items-center gap-1.5"
                  >
                    <Sparkles className="w-3.5 h-3.5" />
                    <span>Analyze Repo &amp; Logs</span>
                  </button>
                )}
              </div>
            </header>

            {/* Single Dismissible Flashbar */}
            {flashMessage && (
              <div
                role="status"
                className={`rounded-md border px-3.5 py-2.5 flex items-center justify-between gap-3 text-xs ${
                  flashMessage.kind === "error"
                    ? "border-rose-500/50 bg-rose-500/12 text-rose-700 dark:text-rose-200"
                    : flashMessage.kind === "success"
                      ? "border-emerald-500/50 bg-emerald-500/12 text-emerald-700 dark:text-emerald-200"
                      : "border-sky-500/50 bg-sky-500/12 text-sky-700 dark:text-sky-200"
                }`}
              >
                <div className="flex items-center gap-2 min-w-0">
                  {flashMessage.kind === "error" ? (
                    <AlertCircle className="w-4 h-4 shrink-0" />
                  ) : flashMessage.kind === "success" ? (
                    <CheckCircle2 className="w-4 h-4 shrink-0" />
                  ) : (
                    <Info className="w-4 h-4 shrink-0" />
                  )}
                  <span className="break-words">{flashMessage.text}</span>
                </div>
                <button
                  type="button"
                  onClick={() => setFlashMessage(null)}
                  aria-label="Dismiss notification"
                  className="p-1 rounded hover:opacity-75 shrink-0"
                >
                  <X className="w-3.5 h-3.5" />
                </button>
              </div>
            )}

            {/* 10 Routed Console Pages */}
            {activePage === "overview" && (
              <OverviewQuickstartPage
                quickstart={quickstart}
                incidents={incidents}
                selectedId={selectedId}
                remediations={remediations}
                evalReport={evalReport}
                awsStatus={awsStatus}
                backendReachable={backendReachable}
                onSelectIncident={(id) => {
                  setSelectedId(id);
                  void loadIncidentDetail(id);
                }}
                onNavigate={handleSelectPage}
              />
            )}

            {activePage === "incidents" && (
              <div className="space-y-4">
                {demoScenarios.length > 0 && (
                  <div className="cs-card px-4 py-3 flex flex-wrap items-center justify-between gap-2 text-xs">
                    <span className="cs-text-secondary">
                      Test incident workflows anytime or connect your own GitHub repo in Repo &amp; Log Analyzer:
                    </span>
                    <div className="flex flex-wrap items-center gap-2">
                      <select
                        aria-label="Load Sample Scenario"
                        defaultValue=""
                        disabled={busySentinel2}
                        onChange={(e) => {
                          if (e.target.value) {
                            void handleTriggerSample(e.target.value);
                            e.target.value = "";
                          }
                        }}
                        className="h-8 px-2.5 rounded cs-input text-xs max-w-full w-full sm:w-auto"
                      >
                        <option value="">Load Sample Template...</option>
                        {demoScenarios.map((sc) => (
                          <option key={sc.scenario_id} value={sc.scenario_id}>
                            {sc.title} ({sc.severity})
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>
                )}

                <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
                  <div className="lg:col-span-5 min-w-0">
                    <LiveInvestigationView
                      incidents={incidents}
                      selectedId={selectedId}
                      selectedDetail={selectedDetail}
                      liveEvents={liveEvents}
                      onSelectIncident={(id) => {
                        setSelectedId(id);
                        void loadIncidentDetail(id);
                      }}
                    />
                  </div>
                  <div className="lg:col-span-7 min-w-0">
                    <TriageReportGate
                      detail={selectedDetail}
                      submittingDecision={submittingDecision}
                      onApprove={(id, actor, comment) => void handleApprove(id, actor, comment)}
                      onReject={(id, actor, comment) => void handleReject(id, actor, comment)}
                    />
                  </div>
                </div>
              </div>
            )}

            {activePage === "analyzer" && (
              <RepoLogAnalyzerPage
                activeRepo={activeRepo}
                connectedRepos={connectedRepos}
                onInspectRepo={handleInspectRepo}
                onAnalyzeIncident={handleAnalyzeCustomIncident}
                onNavigate={handleSelectPage}
              />
            )}

            {activePage === "chaos" && (
              <ChaosControlPanel
                chaosStatus={chaosStatus}
                busyFault={busyFault}
                onInjectFault={(faultId) => void handleInjectFault(faultId)}
                onResetAll={() => void handleResetChaos()}
                onToggleTraffic={(enabled, mode) => void handleToggleTraffic(enabled, mode)}
              />
            )}

            {activePage === "remediation" && (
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
            )}

            {activePage === "execution" && (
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
            )}

            {activePage === "aws" && (
              <AwsArchitectureTab
                awsStatus={awsStatus}
                s3Data={awsS3Data}
                sqsData={awsSqsData}
                snsData={awsSnsData}
                ddbData={awsDdbData}
                iamData={awsIamData}
                cwData={awsCwData}
                lambdaStatusData={awsLambdaData}
                awsError={awsError}
                isStaticMode={isServerlessMode}
                isLiveModeConfigured={isAwsLiveMode()}
                loading={loadingAws}
                onRefresh={() => void loadAwsData()}
                onRunPipeline={async (sid) => {
                  const res = await (api.runAwsPipeline?.(sid) ?? Promise.resolve(null));
                  syncLocalWorkspaceSignals();
                  return res;
                }}
                onSimulateDlq={async () =>
                  await (api.simulateAwsDlq?.() ?? Promise.resolve(null))
                }
                onInvokeLambda={async (sid, forceErr) =>
                  await (api.invokeAwsLambda?.(sid, forceErr) ?? Promise.resolve(null))
                }
                onFetchS3Object={async (key) =>
                  await (api.getAwsS3Object?.(key) ?? Promise.resolve(null))
                }
              />
            )}

            {activePage === "postmortems" && (
              <PostmortemCenterTab
                selectedIncident={selectedIncidentSummary}
                postmortems={postmortems}
                analytics={pmAnalytics}
                busy={busySentinel2}
                serverlessMode={isServerlessMode}
                onDownloadClient={(pm, fmt) =>
                  (api.downloadPostmortemClient ?? sentinelApi.downloadPostmortemClient)(pm, fmt)
                }
                onGenerate={(incidentId) =>
                  void withBusyAction("Generate postmortem", async () => {
                    const inc = incidents.find((i) => i.incident_id === incidentId);
                    if (
                      inc?.is_simulated &&
                      api.generateDemoPostmortem
                    ) {
                      await api.generateDemoPostmortem(incidentId);
                    } else {
                      await api.generatePostmortem?.(incidentId);
                    }
                  })
                }
                exportUrl={(incidentId, fmt) =>
                  api.postmortemExportUrl?.(incidentId, fmt) ??
                  `/api/sentinel/incidents/${incidentId}/postmortem/export?format=${fmt}`
                }
              />
            )}

            {activePage === "evals" && (
              <EvalScorecardTab
                evalReport={evalReport}
                benchmarkReport={benchmarkReport}
                benchmarkHistory={benchmarkHistory}
                loading={loadingEvals}
                onRefresh={() => void loadEvals()}
              />
            )}

            {activePage === "integrations" && (
              <IntegrationsTab
                data={integrationsData}
                loading={loadingIntegrations}
                onRefresh={() => void loadIntegrations()}
                backendReachable={backendReachable}
                onConfigureBackend={async (url) => {
                  const res = await configureBackendApiUrl(url);
                  setBackendReachable(res.reachable);
                  setApiBaseUrl(res.baseUrl);
                  await refreshAll();
                  return res;
                }}
                onTestChannel={async (channel, hint) => {
                  await (api.testNotificationChannel ?? sentinelApi.testNotificationChannel)(
                    channel,
                    hint,
                  );
                  await loadIntegrations();
                }}
                onResetWorkspace={() => {
                  (api.resetSandboxWorkspace ?? sentinelApi.resetSandboxWorkspace)();
                  setSelectedId(null);
                  void refreshAll();
                }}
              />
            )}
          </div>
        </main>

        <HelpDrawer
          open={helpDrawerOpen}
          activePage={activePage}
          onClose={() => setHelpDrawerOpen(false)}
        />
      </div>

      <CommandPalette
        open={commandOpen}
        onClose={() => setCommandOpen(false)}
        awsLiveActive={awsLiveActive}
        incidents={incidents}
        onNavigate={handleSelectPage}
        onSelectIncident={(id) => {
          setSelectedId(id);
          void loadIncidentDetail(id);
        }}
      />
    </div>
  );
};

export default App;
