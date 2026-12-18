import React, { useCallback, useEffect, useState } from "react";
import { getEffectiveApiBaseUrl, isAwsLiveMode, sentinelApi } from "./api/client";
import { CommandPalette } from "./components/shell/CommandPalette";
import { HelpDrawer } from "./components/shell/HelpDrawer";
import { buildNavItems } from "./components/shell/navigation";
import { SidebarNav } from "./components/shell/SidebarNav";
import { TopUtilityBar } from "./components/shell/TopUtilityBar";
import { WorkspaceFrameHeader } from "./components/shell/WorkspaceFrameHeader";
import { WorkspaceMainContent } from "./components/shell/WorkspaceMainContent";
import { AnalyzingRepoStage } from "./components/stages/AnalyzingRepoStage";
import { ConnectRepoStage } from "./components/stages/ConnectRepoStage";
import { LoginStage } from "./components/stages/LoginStage";
import { useAwsTelemetry } from "./hooks/useAwsTelemetry";
import { useWorkspaceActions } from "./hooks/useWorkspaceActions";
import { useWorkspaceTelemetry } from "./hooks/useWorkspaceTelemetry";
import {
  getStoredTheme,
  loadWorkflowState,
  loadWorkspaceState,
  saveWorkflowState,
  setStoredTheme,
} from "./lib/workspaceStore";
import type {
  AppPageId,
  AppTheme,
  ApprovalDecisionRequest,
  AuthSessionStatus,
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
  RemediationProposal,
  RemediationType,
  RepoAnalysisSummary,
  RepoWorkspace,
  StreamEventEnvelope,
  WorkflowStage,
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
  getAwsStatus?: () => Promise<import("./types/api").AWSStatusResponse>;
  runAwsPipeline?: (scenarioId: string) => Promise<import("./types/api").AWSPipelineRunResponse>;
  getAwsS3Objects?: (prefix?: string) => Promise<import("./types/api").AWSS3ObjectsResponse>;
  getAwsS3Object?: (key: string) => Promise<{ key: string; content: string; content_type: string }>;
  getAwsSqsStatus?: () => Promise<import("./types/api").AWSSQSStatusResponse>;
  simulateAwsDlq?: () => Promise<import("./types/api").AWSDlqSimResponse>;
  getAwsSnsStatus?: () => Promise<import("./types/api").AWSSNSStatusResponse>;
  getAwsLambdaStatus?: () => Promise<import("./types/api").AWSLambdaStatusResponse>;
  invokeAwsLambda?: (
    scenarioId: string,
    forceError?: boolean,
  ) => Promise<import("./types/api").AWSLambdaInvokeResponse>;
  getAwsDynamoDb?: (service?: string) => Promise<import("./types/api").AWSDynamoDBResponse>;
  getAwsIamPolicies?: () => Promise<import("./types/api").AWSIAMResponse>;
  getAwsCloudWatch?: () => Promise<import("./types/api").AWSCloudWatchResponse>;
  subscribeIncidentStream: (
    incidentId: string,
    onEvent: (event: StreamEventEnvelope) => void,
    onError?: (err: Event) => void,
  ) => () => void;
}

interface AppProps {
  api?: SentinelApiLike;
  initialStage?: WorkflowStage;
  initialPage?: AppPageId;
  initialRepo?: RepoWorkspace | null;
  initialAnalysis?: RepoAnalysisSummary | null;
}

function resolveInitialRepo(initialRepo: RepoWorkspace | null | undefined): RepoWorkspace | null {
  if (initialRepo !== undefined) return initialRepo;
  const ws = loadWorkspaceState();
  return (
    ws.connectedRepos.find((r) => r.fullName === ws.activeRepoFullName) ??
    ws.connectedRepos[0] ??
    null
  );
}

export const App: React.FC<AppProps> = ({
  api = sentinelApi,
  initialStage,
  initialPage,
  initialRepo = undefined,
  initialAnalysis = undefined,
}) => {
  const isCustomInjectedApi = api !== sentinelApi;
  const initialStoredWs = loadWorkspaceState();
  const initialStoredRepo = resolveInitialRepo(initialRepo);
  const initialWorkflow = loadWorkflowState(
    initialStoredRepo,
    initialStoredWs.operatorSession.authenticated,
  );

  const [theme, setTheme] = useState<AppTheme>(getStoredTheme);
  const [stage, setStage] = useState<WorkflowStage>(initialStage ?? initialWorkflow.stage);
  const [activePage, setActivePage] = useState<AppPageId>(
    initialPage ?? initialWorkflow.activePage,
  );
  const [activeRepo, setActiveRepo] = useState<RepoWorkspace | null>(initialStoredRepo);
  const [analysisSummary, setAnalysisSummary] = useState<RepoAnalysisSummary | null>(
    initialAnalysis !== undefined ? initialAnalysis : initialWorkflow.analysisReport,
  );
  const [pendingRepoUrl, setPendingRepoUrl] = useState(
    initialStoredRepo?.htmlUrl || "NeilBaranwal9/sentinel-agentic-sre",
  );
  const [pendingLogs, setPendingLogs] = useState("");
  const [connectError, setConnectError] = useState<string | null>(null);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);
  const [helpDrawerOpen, setHelpDrawerOpen] = useState(false);
  const [commandOpen, setCommandOpen] = useState(false);
  const [apiBaseUrl, setApiBaseUrl] = useState<string>(getEffectiveApiBaseUrl);

  const aws = useAwsTelemetry(api, stage, activePage);
  const syncAwsOnWorkspaceEnter = useCallback(() => {
    void (activePage === "aws" ? aws.loadAwsData() : aws.loadAwsStatusOnly());
  }, [activePage, aws]);

  const ws = useWorkspaceTelemetry(api, stage, isCustomInjectedApi, syncAwsOnWorkspaceEnter);
  const actions = useWorkspaceActions({
    api,
    isCustomInjectedApi,
    stage,
    activeRepo,
    ws,
    setStage,
    setActivePage,
    setActiveRepo,
    setAnalysisSummary,
    setConnectError,
    setCommandOpen,
    setHelpDrawerOpen,
    setMobileSidebarOpen,
    setApiBaseUrl,
  });

  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
    setStoredTheme(theme);
  }, [theme]);

  useEffect(() => {
    if (!initialStage) {
      saveWorkflowState({ stage, activePage, analysisReport: analysisSummary });
    }
  }, [stage, activePage, analysisSummary, initialStage]);

  useEffect(() => {
    if (stage !== "workspace") return;
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCommandOpen((open) => !open);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [stage]);

  const handleSelectPage = (page: AppPageId) => {
    setActivePage(page);
    if (page === "settings") void ws.loadIntegrations();
    if (page === "aws") void aws.loadAwsData();
  };

  const toggleTheme = () => setTheme((prev) => (prev === "dark" ? "light" : "dark"));
  const actorDisplay = ws.authStatus?.actor || "sre-operator";

  if (stage === "login") {
    return (
      <LoginStage theme={theme} onToggleTheme={toggleTheme} onSignIn={actions.handleStageSignIn} />
    );
  }

  if (stage === "connect") {
    return (
      <ConnectRepoStage
        theme={theme}
        onToggleTheme={toggleTheme}
        actor={actorDisplay}
        initialRepoUrl={pendingRepoUrl}
        initialLogs={pendingLogs}
        errorMsg={connectError}
        onSignOut={() => void actions.handleLogout()}
        onAnalyze={(url, logs) => {
          setPendingRepoUrl(url);
          setPendingLogs(logs);
          setConnectError(null);
          setStage("analyzing");
        }}
        onSkipToAws={() => {
          setActiveRepo(null);
          setAnalysisSummary(null);
          setActivePage("aws");
          setStage("workspace");
        }}
      />
    );
  }

  if (stage === "analyzing") {
    return (
      <AnalyzingRepoStage
        theme={theme}
        onToggleTheme={toggleTheme}
        actor={actorDisplay}
        targetRepoUrl={pendingRepoUrl}
        pastedLogs={pendingLogs}
        onSignOut={() => void actions.handleLogout()}
        onInspectRepo={actions.handleInspectRepo}
        onAnalyzeLogs={actions.handleAnalyzeCustomIncident}
        onSuccess={actions.handleAnalysisComplete}
        onBackToConnect={(msg) => {
          setConnectError(msg || null);
          setStage("connect");
        }}
      />
    );
  }

  const selectedIncidentSummary =
    ws.incidents.find((i) => i.incident_id === ws.selectedId) ?? ws.incidents[0] ?? null;
  const awsLiveActive = Boolean(aws.awsStatus?.actual_aws_deployed);
  const navItems = buildNavItems(awsLiveActive);
  const currentNav = navItems.find((n) => n.id === activePage) ?? navItems[0];
  const pendingRemCount = ws.remediations.filter((r) => r.status === "pending_review").length;

  return (
    <div className="min-h-screen cs-canvas flex flex-col">
      <TopUtilityBar
        theme={theme}
        onToggleTheme={toggleTheme}
        helpOpen={helpDrawerOpen}
        onToggleHelp={() => setHelpDrawerOpen((v) => !v)}
        onOpenMobileSidebar={() => setMobileSidebarOpen(true)}
        onOpenCommandPalette={() => setCommandOpen(true)}
        activeRepo={activeRepo}
        onSwitchRepo={() => {
          setConnectError(null);
          setStage("connect");
        }}
        authStatus={ws.authStatus}
        awsStatus={aws.awsStatus}
        awsError={aws.awsError}
        awsLiveConfigured={isAwsLiveMode()}
        backendReachable={ws.backendReachable}
        apiBaseUrl={apiBaseUrl}
        onNavigate={handleSelectPage}
        onLogout={actions.handleLogout}
      />

      <div className="flex flex-1 min-h-0">
        <SidebarNav
          activePage={activePage}
          onSelectPage={handleSelectPage}
          awsLiveActive={awsLiveActive}
          activeRepo={activeRepo}
          collapsed={sidebarCollapsed}
          onToggleCollapse={() => setSidebarCollapsed((c) => !c)}
          mobileOpen={mobileSidebarOpen}
          onCloseMobile={() => setMobileSidebarOpen(false)}
          incidentCount={ws.incidents.length}
          pendingRemediationCount={pendingRemCount}
        />

        <main className="flex-1 min-w-0">
          <div className="max-w-[1400px] mx-auto px-4 sm:px-6 py-5 space-y-5">
            <WorkspaceFrameHeader
              activeRepo={activeRepo}
              activePage={activePage}
              currentNav={currentNav}
              flashMessage={ws.flashMessage}
              onSelectPage={handleSelectPage}
              onOpenHelp={() => setHelpDrawerOpen(true)}
              onDismissFlash={() => ws.setFlashMessage(null)}
            />

            <WorkspaceMainContent
              api={api}
              activePage={activePage}
              activeRepo={activeRepo}
              analysisSummary={analysisSummary}
              incidents={ws.incidents}
              selectedId={ws.selectedId}
              selectedDetail={ws.selectedDetail}
              selectedIncidentSummary={selectedIncidentSummary}
              liveEvents={ws.liveEvents}
              demoScenarios={ws.demoScenarios}
              chaosStatus={ws.chaosStatus}
              remediations={ws.remediations}
              prs={ws.prs}
              executions={ws.executions}
              k8sState={ws.k8sState}
              postmortems={ws.postmortems}
              pmAnalytics={ws.pmAnalytics}
              evalReport={ws.evalReport}
              benchmarkReport={ws.benchmarkReport}
              benchmarkHistory={ws.benchmarkHistory}
              integrationsData={ws.integrationsData}
              aws={aws}
              backendReachable={ws.backendReachable}
              isServerlessMode={!isCustomInjectedApi && !ws.backendReachable}
              busyFault={actions.busyFault}
              submittingDecision={actions.submittingDecision}
              busySentinel2={actions.busySentinel2}
              loadingEvals={ws.loadingEvals}
              loadingIntegrations={ws.loadingIntegrations}
              onSelectPage={handleSelectPage}
              onSelectIncident={(id) => {
                ws.setSelectedId(id);
                void ws.loadIncidentDetail(id);
              }}
              onInspectFile={actions.onInspectFile}
              onInvestigateFinding={actions.onInvestigateFinding}
              onTriageSelectedFile={actions.onTriageSelectedFile}
              onSwitchRepo={() => {
                setConnectError(null);
                setStage("connect");
              }}
              onApproveIncident={actions.onApproveIncident}
              onRejectIncident={actions.onRejectIncident}
              onAnalyzeCustomIncident={actions.handleAnalyzeCustomIncident}
              onTriggerSample={actions.onTriggerSample}
              onInjectFault={actions.onInjectFault}
              onResetChaos={actions.onResetChaos}
              onToggleTraffic={actions.onToggleTraffic}
              withBusyAction={actions.runGuarded}
              onRefreshEvals={() => void ws.loadEvals()}
              onRefreshIntegrations={() => void ws.loadIntegrations()}
              onConfiguredBackend={actions.onConfiguredBackend}
              onResetWorkspace={actions.onResetWorkspace}
            />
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
        incidents={ws.incidents}
        onNavigate={handleSelectPage}
        onSelectIncident={(id) => {
          ws.setSelectedId(id);
          void ws.loadIncidentDetail(id);
        }}
        onSwitchRepo={() => {
          setConnectError(null);
          setStage("connect");
        }}
        onSignOut={() => void actions.handleLogout()}
      />
    </div>
  );
};

export default App;
