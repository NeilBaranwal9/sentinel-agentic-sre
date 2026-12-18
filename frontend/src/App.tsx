import React, { useCallback, useEffect, useState } from "react";
import { getEffectiveApiBaseUrl, sentinelApi } from "./api/client";
import { WorkspaceShellView } from "./components/shell/WorkspaceShellView";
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
  RepoAnalysisSummary,
  RepoWorkspace,
  SentinelApiLike,
  WorkflowStage,
} from "./types/api";

export type { SentinelApiLike } from "./types/api";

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
    if (!initialStage) saveWorkflowState({ stage, activePage, analysisReport: analysisSummary });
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
    return <LoginStage theme={theme} onToggleTheme={toggleTheme} onSignIn={actions.handleStageSignIn} />;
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

  return (
    <WorkspaceShellView
      api={api}
      theme={theme}
      onToggleTheme={toggleTheme}
      activePage={activePage}
      onSelectPage={handleSelectPage}
      activeRepo={activeRepo}
      analysisSummary={analysisSummary}
      ws={ws}
      aws={aws}
      actions={actions}
      apiBaseUrl={apiBaseUrl}
      isCustomInjectedApi={isCustomInjectedApi}
      sidebarCollapsed={sidebarCollapsed}
      onToggleSidebarCollapse={() => setSidebarCollapsed((c) => !c)}
      mobileSidebarOpen={mobileSidebarOpen}
      onOpenMobileSidebar={() => setMobileSidebarOpen(true)}
      onCloseMobileSidebar={() => setMobileSidebarOpen(false)}
      helpDrawerOpen={helpDrawerOpen}
      onToggleHelpDrawer={() => setHelpDrawerOpen((v) => !v)}
      onOpenHelpDrawer={() => setHelpDrawerOpen(true)}
      onCloseHelpDrawer={() => setHelpDrawerOpen(false)}
      commandOpen={commandOpen}
      onOpenCommandPalette={() => setCommandOpen(true)}
      onCloseCommandPalette={() => setCommandOpen(false)}
      onSwitchRepo={() => {
        setConnectError(null);
        setStage("connect");
      }}
    />
  );
};

export default App;
