import { useCallback } from "react";
import type { SentinelApiLike } from "../App";
import { getEffectiveApiBaseUrl, probeBackendHealth, sentinelApi } from "../api/client";
import { clearWorkflowState, setStoredGitHubPat, wsSetOperatorSession } from "../lib/workspaceStore";
import type {
  AppPageId,
  AuthSessionStatus,
  CustomIncidentInput,
  IncidentDetailResponse,
  RepoAnalysisSummary,
  RepoFinding,
  RepoWorkspace,
  WorkflowStage,
} from "../types/api";
import type { FlashMessageState } from "./useWorkspaceTelemetry";

export interface WorkspaceControllerLike {
  selectedId: string | null;
  setSelectedId: (id: string | null) => void;
  setSelectedDetail: (detail: IncidentDetailResponse | null) => void;
  setAuthStatus: (status: AuthSessionStatus | null) => void;
  setBackendReachable: (v: boolean) => void;
  setFlashMessage: (msg: FlashMessageState | null) => void;
  refreshAll: (preserveDetail?: boolean) => Promise<void>;
  loadSentinel2Data: (incidentId: string | null) => Promise<void>;
}

export interface AuthRepoActionsArgs {
  api: SentinelApiLike;
  isCustomInjectedApi: boolean;
  stage: WorkflowStage;
  activeRepo: RepoWorkspace | null;
  ws: WorkspaceControllerLike;
  setStage: (s: WorkflowStage) => void;
  setActivePage: (p: AppPageId) => void;
  setActiveRepo: (r: RepoWorkspace | null) => void;
  setAnalysisSummary: (s: RepoAnalysisSummary | null) => void;
  setConnectError: (err: string | null) => void;
  setCommandOpen: (open: boolean) => void;
  setHelpDrawerOpen: (open: boolean) => void;
  setMobileSidebarOpen: (open: boolean) => void;
}

function buildFallbackAuthStatus(actor: string, isGuest: boolean): AuthSessionStatus {
  const next = wsSetOperatorSession(true, actor);
  return {
    authenticated: next.operatorSession.authenticated,
    role: isGuest ? "public_demo" : next.operatorSession.role,
    actor: next.operatorSession.actor,
    demo_mode: true,
    auth_enforced: false,
    operator_login_enabled: true,
    environment: "cloudflare-serverless",
  };
}

async function executeStageSignIn(
  args: Pick<AuthRepoActionsArgs, "api" | "isCustomInjectedApi" | "ws" | "setConnectError" | "setStage">,
  actor: string,
  token: string,
  isGuest: boolean,
): Promise<void> {
  const cleanedToken = token.trim();
  const cleanedActor = isGuest ? "guest-demo" : actor.trim() || "sre-operator";
  const looksLikeGitHubPat = /^(gh[pou]_|github_pat_)/.test(cleanedToken);
  if (cleanedToken && looksLikeGitHubPat) setStoredGitHubPat(cleanedToken);

  const canTryRemote =
    !args.isCustomInjectedApi && getEffectiveApiBaseUrl() && cleanedToken && !looksLikeGitHubPat;
  if (canTryRemote && args.api.loginOperator) {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      args.ws.setAuthStatus(await args.api.loginOperator(cleanedToken, cleanedActor));
      args.ws.setBackendReachable(true);
      args.setConnectError(null);
      args.setStage("connect");
      return;
    }
  }

  const nextStatus =
    args.api.loginOperator && args.isCustomInjectedApi
      ? await args.api.loginOperator(cleanedToken, cleanedActor)
      : buildFallbackAuthStatus(cleanedActor, isGuest);
  args.ws.setAuthStatus(nextStatus);
  args.setConnectError(null);
  args.setStage("connect");
}

async function executeLogout(
  args: Pick<
    AuthRepoActionsArgs,
    "api" | "ws" | "setCommandOpen" | "setHelpDrawerOpen" | "setMobileSidebarOpen" | "setStage"
  >,
): Promise<void> {
  if (args.api.logoutOperator) {
    await args.api.logoutOperator().catch(() => ({ status: "logged_out" }));
  } else {
    wsSetOperatorSession(false);
  }
  setStoredGitHubPat("");
  clearWorkflowState();
  args.ws.setAuthStatus(null);
  args.setCommandOpen(false);
  args.setHelpDrawerOpen(false);
  args.setMobileSidebarOpen(false);
  args.ws.setFlashMessage(null);
  args.setStage("login");
}

async function executeAnalyzeCustomIncident(
  api: SentinelApiLike,
  stage: WorkflowStage,
  ws: WorkspaceControllerLike,
  input: CustomIncidentInput,
): Promise<IncidentDetailResponse> {
  const detail = await (api.analyzeCustomIncident ?? sentinelApi.analyzeCustomIncident)(input);
  ws.setSelectedId(detail.incident.incident_id);
  ws.setSelectedDetail(detail);
  if (stage === "workspace") {
    await ws.refreshAll();
    await ws.loadSentinel2Data(detail.incident.incident_id);
  }
  ws.setFlashMessage({
    kind: "success",
    text: `Generated RCA & SHA-256 remediation diff for ${detail.incident.incident_id}.`,
  });
  return detail;
}

async function resolveFindingFileContent(
  activeRepo: RepoWorkspace,
  finding: RepoFinding,
  inspectRepo: (repoUrl: string, filePath?: string) => Promise<RepoWorkspace>,
  setActiveRepo: (r: RepoWorkspace | null) => void,
): Promise<string | undefined> {
  if (activeRepo.selectedFile?.path === finding.filePath) {
    return activeRepo.selectedFile.content;
  }
  if (!activeRepo.files.some((f) => f.path === finding.filePath)) {
    return undefined;
  }
  const updated = await inspectRepo(activeRepo.fullName, finding.filePath).catch(() => null);
  if (!updated) return undefined;
  setActiveRepo(updated);
  return updated.selectedFile?.content;
}

export function useAuthAndRepoActions(args: AuthRepoActionsArgs) {
  const {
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
  } = args;

  const handleStageSignIn = useCallback(
    (actor: string, token: string, isGuest: boolean) =>
      executeStageSignIn({ api, isCustomInjectedApi, ws, setConnectError, setStage }, actor, token, isGuest),
    [api, isCustomInjectedApi, setConnectError, setStage, ws],
  );

  const handleLogout = useCallback(
    () => executeLogout({ api, ws, setCommandOpen, setHelpDrawerOpen, setMobileSidebarOpen, setStage }),
    [api, setCommandOpen, setHelpDrawerOpen, setMobileSidebarOpen, setStage, ws],
  );

  const handleInspectRepo = useCallback(
    async (repoUrl: string, filePath?: string) =>
      (api.inspectGitHubRepo ?? sentinelApi.inspectGitHubRepo)(repoUrl, filePath),
    [api],
  );

  const handleAnalyzeCustomIncident = useCallback(
    (input: CustomIncidentInput) => executeAnalyzeCustomIncident(api, stage, ws, input),
    [api, stage, ws],
  );

  const handleAnalysisComplete = useCallback(
    (repoWs: RepoWorkspace, summary: RepoAnalysisSummary, triageDetail: IncidentDetailResponse | null) => {
      setActiveRepo(repoWs);
      setAnalysisSummary(summary);
      ws.setSelectedId(triageDetail?.incident.incident_id ?? null);
      ws.setSelectedDetail(triageDetail ?? null);
      setActivePage("overview");
      setStage("workspace");
    },
    [setActivePage, setActiveRepo, setAnalysisSummary, setStage, ws],
  );

  const onInspectFile = useCallback(
    async (filePath: string) => {
      if (activeRepo) setActiveRepo(await handleInspectRepo(activeRepo.fullName, filePath));
    },
    [activeRepo, handleInspectRepo, setActiveRepo],
  );

  const onInvestigateFinding = useCallback(
    async (finding: RepoFinding) => {
      if (!activeRepo) return;
      const fileContent = await resolveFindingFileContent(
        activeRepo,
        finding,
        handleInspectRepo,
        setActiveRepo,
      );
      await handleAnalyzeCustomIncident({
        title: finding.title,
        service: activeRepo.name,
        severity: finding.severity,
        logsOrTrace: `${finding.title}\n${finding.description}\nTarget: ${finding.filePath}`,
        repoUrl: activeRepo.htmlUrl,
        filePath: finding.filePath,
        fileContent,
      });
      setActivePage("remediation");
    },
    [activeRepo, handleAnalyzeCustomIncident, handleInspectRepo, setActivePage, setActiveRepo],
  );

  const onTriageSelectedFile = useCallback(
    async (filePath: string, fileContent?: string) => {
      if (!activeRepo) return;
      await handleAnalyzeCustomIncident({
        title: `Reliability review on ${filePath}`,
        service: activeRepo.name,
        severity: "warning",
        logsOrTrace: `Targeted source audit requested for ${filePath} in ${activeRepo.fullName}.`,
        repoUrl: activeRepo.htmlUrl,
        filePath,
        fileContent,
      });
      setActivePage("remediation");
    },
    [activeRepo, handleAnalyzeCustomIncident, setActivePage],
  );

  return {
    handleStageSignIn,
    handleLogout,
    handleInspectRepo,
    handleAnalyzeCustomIncident,
    handleAnalysisComplete,
    onInspectFile,
    onInvestigateFinding,
    onTriageSelectedFile,
  };
}
