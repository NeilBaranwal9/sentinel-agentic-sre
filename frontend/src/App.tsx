import React, { useCallback, useEffect, useRef, useState } from "react";
import { Cloud, Cpu, FileText, Lock, LogOut, Play, Plug, ShieldAlert, Sparkles, Unlock, Wrench } from "lucide-react";
import { isAwsLiveMode, isStaticDemoActive, sentinelApi } from "./api/client";
import { AwsArchitectureTab } from "./components/AwsArchitectureTab";
import { ChaosControlPanel } from "./components/ChaosControlPanel";
import { EvalScorecardTab } from "./components/EvalScorecardTab";
import { ExecutionCenterTab } from "./components/ExecutionCenterTab";
import { IntegrationsTab } from "./components/IntegrationsTab";
import { LiveInvestigationView } from "./components/LiveInvestigationView";
import { PostmortemCenterTab } from "./components/PostmortemCenterTab";
import { RemediationCenterTab } from "./components/RemediationCenterTab";
import { TriageReportGate } from "./components/TriageReportGate";
import type {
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

type TabId = "command" | "aws" | "remediation" | "execution" | "postmortems" | "integrations" | "evals";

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
  const [authSession, setAuthSession] = useState<AuthSessionStatus | null>(null);
  const [demoScenarios, setDemoScenarios] = useState<DemoScenarioSpec[]>([]);
  const [showLoginModal, setShowLoginModal] = useState(false);
  const [loginToken, setLoginToken] = useState("");
  const [loginActor, setLoginActor] = useState("sre-operator");
  const [busyDemoId, setBusyDemoId] = useState<string | null>(null);
  const [awsStatus, setAwsStatus] = useState<AWSStatusResponse | null>(null);
  const [awsS3, setAwsS3] = useState<AWSS3ObjectsResponse | null>(null);
  const [awsSqs, setAwsSqs] = useState<AWSSQSStatusResponse | null>(null);
  const [awsSns, setAwsSns] = useState<AWSSNSStatusResponse | null>(null);
  const [awsDdb, setAwsDdb] = useState<AWSDynamoDBResponse | null>(null);
  const [awsIam, setAwsIam] = useState<AWSIAMResponse | null>(null);
  const [awsCw, setAwsCw] = useState<AWSCloudWatchResponse | null>(null);
  const [awsLambdaStatus, setAwsLambdaStatus] = useState<AWSLambdaStatusResponse | null>(null);
  const [awsError, setAwsError] = useState<string | null>(null);
  const [loadingAws, setLoadingAws] = useState(false);
  const awsLoadInFlightRef = useRef(false);

  const loadAwsStatusOnly = useCallback(async () => {
    if (!api.getAwsStatus) return;
    try {
      const st = await api.getAwsStatus();
      setAwsStatus(st);
      if (st.provider === "aws" && st.healthy === false) {
        setAwsError(st.localstack_error ?? "Live AWS status check reported unhealthy.");
      } else {
        setAwsError(null);
      }
    } catch (err) {
      setAwsError(err instanceof Error ? err.message : "Failed querying AWS status.");
    }
  }, [api]);

  const loadAwsData = useCallback(async () => {
    if (!api.getAwsStatus || awsLoadInFlightRef.current) return;
    awsLoadInFlightRef.current = true;
    setLoadingAws(true);
    setAwsError(null);
    try {
      // Cap concurrent AWS Lambda calls to max 2 in-flight to respect account concurrency limits.
      try {
        const st = await api.getAwsStatus();
        setAwsStatus(st);
        if (st.provider === "aws" && st.healthy === false) {
          setAwsError(st.localstack_error ?? "Live AWS status check reported unhealthy.");
        }
      } catch (err) {
        setAwsStatus(null);
        setAwsError(err instanceof Error ? err.message : "Failed querying AWS status.");
      }

      const [s3Res, sqsRes] = await Promise.allSettled([
        api.getAwsS3Objects ? api.getAwsS3Objects() : Promise.resolve(null),
        api.getAwsSqsStatus ? api.getAwsSqsStatus() : Promise.resolve(null),
      ]);
      if (s3Res.status === "fulfilled" && s3Res.value) setAwsS3(s3Res.value);
      if (sqsRes.status === "fulfilled" && sqsRes.value) setAwsSqs(sqsRes.value);

      const [snsRes, ddbRes] = await Promise.allSettled([
        api.getAwsSnsStatus ? api.getAwsSnsStatus() : Promise.resolve(null),
        api.getAwsDynamoDb ? api.getAwsDynamoDb() : Promise.resolve(null),
      ]);
      if (snsRes.status === "fulfilled" && snsRes.value) setAwsSns(snsRes.value);
      if (ddbRes.status === "fulfilled" && ddbRes.value) setAwsDdb(ddbRes.value);

      const [iamRes, cwRes] = await Promise.allSettled([
        api.getAwsIamPolicies ? api.getAwsIamPolicies() : Promise.resolve(null),
        api.getAwsCloudWatch ? api.getAwsCloudWatch() : Promise.resolve(null),
      ]);
      if (iamRes.status === "fulfilled" && iamRes.value) setAwsIam(iamRes.value);
      if (cwRes.status === "fulfilled" && cwRes.value) setAwsCw(cwRes.value);

      if (api.getAwsLambdaStatus) {
        try {
          const lamVal = await api.getAwsLambdaStatus();
          if (lamVal) setAwsLambdaStatus(lamVal);
        } catch {
          // Non-fatal secondary status
        }
      }
    } finally {
      awsLoadInFlightRef.current = false;
      setLoadingAws(false);
    }
  }, [api]);

  const loadDemoAndAuth = useCallback(async () => {
    try {
      const [sessRes, scenRes] = await Promise.allSettled([
        api.getAuthSession ? api.getAuthSession() : Promise.resolve(null),
        api.getDemoScenarios ? api.getDemoScenarios() : Promise.resolve([]),
      ]);
      if (sessRes.status === "fulfilled" && sessRes.value) {
        setAuthSession(sessRes.value);
      }
      if (scenRes.status === "fulfilled" && Array.isArray(scenRes.value)) {
        setDemoScenarios(scenRes.value);
      }
    } catch {
      // Optional in standalone unit mocks
    }
  }, [api]);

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
    if (activeTab !== "aws") return;
    const heartbeat = window.setInterval(() => {
      if (typeof document !== "undefined" && document.visibilityState === "hidden") return;
      void loadAwsStatusOnly();
    }, 90_000);
    return () => window.clearInterval(heartbeat);
  }, [activeTab, loadAwsStatusOnly]);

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

  const handleTriggerDemo = async (scenarioId: string) => {
    if (!api.triggerDemoScenario) return;
    setBusyDemoId(scenarioId);
    setErrorBanner(null);
    try {
      const res = await api.triggerDemoScenario(scenarioId);
      await refreshAll();
      setSelectedId(res.incident_id);
      await loadIncidentDetail(res.incident_id);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Failed triggering demo scenario");
    } finally {
      setBusyDemoId(null);
    }
  };

  const handleOperatorLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!api.loginOperator || !loginToken.trim()) return;
    setErrorBanner(null);
    try {
      const sess = await api.loginOperator(loginToken.trim(), loginActor.trim() || "sre-operator");
      setAuthSession(sess);
      setLoginToken("");
      setShowLoginModal(false);
      await loadSentinel2Data(selectedId);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Operator sign-in failed");
    }
  };

  const handleOperatorLogout = async () => {
    if (!api.logoutOperator) return;
    await api.logoutOperator().catch(() => undefined);
    await loadDemoAndAuth();
  };

  const isDemoPublic = Boolean(authSession?.demo_mode);
  const isOperator = !authSession?.auth_enforced || Boolean(authSession?.authenticated);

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
                {isDemoPublic && (
                  <span className="rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-amber-300 ring-1 ring-amber-500/40">
                    Public Demo Mode
                  </span>
                )}
              </h1>
              <p className="text-xs text-slate-400">
                Agentic Incident Response · Custom MCP · OpenTelemetry · HITL Approval
              </p>
            </div>
          </div>

          <nav className="flex flex-wrap items-center gap-2" aria-label="Main Tabs">
            {authSession?.auth_enforced && (
              isOperator ? (
                <button
                  type="button"
                  onClick={() => void handleOperatorLogout()}
                  className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/40 bg-emerald-950/50 px-2.5 py-1.5 text-xs font-semibold text-emerald-300 hover:bg-emerald-900/60"
                >
                  <Unlock className="h-3.5 w-3.5" />
                  Operator ({authSession.actor})
                  <LogOut className="ml-1 h-3 w-3" />
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => setShowLoginModal(true)}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-600 bg-slate-800 px-2.5 py-1.5 text-xs font-semibold text-slate-200 hover:bg-slate-700"
                >
                  <Lock className="h-3.5 w-3.5 text-amber-400" />
                  Operator Sign-In
                </button>
              )
            )}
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
                setActiveTab("aws");
                void loadAwsData();
              }}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                activeTab === "aws"
                  ? "bg-sky-600 text-white"
                  : "border border-slate-700 bg-slate-800 text-slate-300 hover:bg-slate-700"
              }`}
            >
              <Cloud className="h-3.5 w-3.5" />
              {!awsError &&
              awsStatus?.provider === "aws" &&
              awsStatus?.emulator === false &&
              awsStatus?.healthy
                ? "Live AWS Cloud"
                : "AWS & LocalStack"}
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
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-800 bg-slate-900/70 px-4 py-2 text-[11px]">
          <div className="flex flex-wrap items-center gap-2">
            {!awsError &&
            awsStatus?.provider === "aws" &&
            awsStatus?.emulator === false &&
            awsStatus?.healthy ? (
              <>
                <span className="rounded bg-emerald-500/20 px-2 py-0.5 font-bold uppercase text-emerald-300 ring-1 ring-emerald-500/40">
                  LIVE AWS
                </span>
                <span className="rounded bg-sky-500/20 px-2 py-0.5 font-bold uppercase text-sky-300 ring-1 ring-sky-500/30">
                  {awsStatus.iac_badge}
                </span>
              </>
            ) : (
              <>
                <span className="rounded bg-indigo-500/20 px-2 py-0.5 font-bold uppercase text-indigo-300 ring-1 ring-indigo-500/30">
                  {isAwsLiveMode() || awsError
                    ? "LIVE AWS — UNAVAILABLE"
                    : awsStatus?.is_static_snapshot || isStaticDemoActive()
                    ? "STATIC DEMO"
                    : "LOCALSTACK"}
                </span>
                <span className="rounded bg-amber-500/20 px-2 py-0.5 font-bold uppercase text-amber-300 ring-1 ring-amber-500/30">
                  {awsStatus?.environment_badge ?? "LOCAL AWS EMULATION — NO AWS RESOURCES DEPLOYED"}
                </span>
                <span className="rounded bg-sky-500/20 px-2 py-0.5 font-bold uppercase text-sky-300 ring-1 ring-sky-500/30">
                  {awsStatus?.iac_badge ?? "TERRAFORM — DEPLOYMENT CONFIGURATION VALIDATED"}
                </span>
              </>
            )}
          </div>
          {!awsError && awsStatus?.provider === "aws" && awsStatus?.healthy ? (
            <span className="text-emerald-300">
              Live Region: {awsStatus.region ?? "us-east-1"} · Account:{" "}
              {awsStatus.masked_account_id ?? "****"}
            </span>
          ) : (
            isStaticDemoActive() &&
            !isAwsLiveMode() && (
              <span className="text-slate-400">
                Cloudflare Pages Static Mode (No live backend attached · Zero AWS spend)
              </span>
            )
          )}
        </div>

        {isDemoPublic && (
          <div className="rounded-xl border border-amber-500/30 bg-amber-950/30 px-4 py-2.5 text-xs text-amber-100">
            <span className="font-semibold text-amber-300">Interactive Public Portfolio Demo:</span>{" "}
            Visitors can browse seeded incidents, simulate predefined workflows, inspect grounded RCA &amp;
            proposed diffs, generate demo postmortems, and inspect benchmarks.{" "}
            {isOperator
              ? "Operator session active — authenticated HITL actions unlocked."
              : "Real remediation execution, approvals, draft PRs, and environment secrets remain locked to authenticated operators."}
          </div>
        )}

        {showLoginModal && (
          <form
            onSubmit={(e) => void handleOperatorLogin(e)}
            className="flex flex-wrap items-end gap-3 rounded-xl border border-slate-700 bg-slate-900 p-4 text-xs"
          >
            <div>
              <label className="mb-1 block text-slate-400">Operator Actor</label>
              <input
                type="text"
                value={loginActor}
                onChange={(e) => setLoginActor(e.target.value)}
                className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
              />
            </div>
            <div className="min-w-[240px] flex-1">
              <label className="mb-1 block text-slate-400">Operator Token</label>
              <input
                type="password"
                value={loginToken}
                onChange={(e) => setLoginToken(e.target.value)}
                placeholder="Enter OPERATOR_AUTH_TOKEN"
                className="w-full rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
              />
            </div>
            <button
              type="submit"
              className="rounded-lg bg-sky-600 px-3 py-1.5 font-semibold text-white hover:bg-sky-500"
            >
              Sign In
            </button>
            <button
              type="button"
              onClick={() => setShowLoginModal(false)}
              className="rounded-lg border border-slate-700 px-3 py-1.5 text-slate-300 hover:bg-slate-800"
            >
              Cancel
            </button>
          </form>
        )}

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
            {isDemoPublic && demoScenarios.length > 0 ? (
              <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
                <div className="mb-3 flex items-center justify-between">
                  <div>
                    <h2 className="text-sm font-semibold text-slate-100">
                      Simulated Demo Incident Launcher
                    </h2>
                    <p className="text-xs text-slate-400">
                      Trigger deterministic portfolio scenarios (zero paid LLM spend, zero live infra mutation).
                    </p>
                  </div>
                </div>
                <div className="grid gap-3 md:grid-cols-3">
                  {demoScenarios.map((scen) => (
                    <div
                      key={scen.scenario_id}
                      className="flex flex-col justify-between rounded-lg border border-slate-800 bg-slate-950/70 p-3"
                    >
                      <div>
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-semibold text-sky-300">{scen.service}</span>
                          <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] uppercase text-slate-300">
                            {scen.severity}
                          </span>
                        </div>
                        <p className="mt-1 text-xs font-medium text-slate-100">{scen.title}</p>
                        <p className="mt-1 text-[11px] text-slate-400">{scen.description}</p>
                      </div>
                      <button
                        type="button"
                        disabled={busyDemoId !== null}
                        onClick={() => void handleTriggerDemo(scen.scenario_id)}
                        className="mt-3 inline-flex items-center justify-center gap-1.5 rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
                      >
                        <Play className="h-3.5 w-3.5" />
                        {busyDemoId === scen.scenario_id ? "Simulating..." : "Simulate Incident"}
                      </button>
                    </div>
                  ))}
                </div>
              </section>
            ) : (
              <ChaosControlPanel
                chaosStatus={chaosStatus}
                busyFault={busyFault}
                onInjectFault={(fid) => void handleInjectFault(fid)}
                onResetAll={() => void handleResetAll()}
                onToggleTraffic={(en, md) => void handleToggleTraffic(en, md)}
              />
            )}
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
        ) : activeTab === "aws" ? (
          <AwsArchitectureTab
            awsStatus={awsStatus}
            s3Data={awsS3}
            sqsData={awsSqs}
            snsData={awsSns}
            ddbData={awsDdb}
            iamData={awsIam}
            cwData={awsCw}
            lambdaStatusData={awsLambdaStatus}
            awsError={awsError}
            isStaticMode={isStaticDemoActive()}
            isLiveModeConfigured={isAwsLiveMode()}
            loading={loadingAws}
            onRefresh={() => void loadAwsData()}
            onRunPipeline={async (sid) => (api.runAwsPipeline ? await api.runAwsPipeline(sid) : null)}
            onSimulateDlq={async () => (api.simulateAwsDlq ? await api.simulateAwsDlq() : null)}
            onInvokeLambda={async (sid, forceErr) =>
              api.invokeAwsLambda ? await api.invokeAwsLambda(sid, forceErr) : null
            }
            onFetchS3Object={async (key) =>
              api.getAwsS3Object ? await api.getAwsS3Object(key) : null
            }
          />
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
                const inc = incidents.find((i) => i.incident_id === incidentId);
                if (isDemoPublic && (inc?.is_simulated || incidentId.startsWith("demo-")) && api.generateDemoPostmortem) {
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
