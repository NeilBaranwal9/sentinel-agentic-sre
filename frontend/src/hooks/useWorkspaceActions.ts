import { useCallback, useState } from "react";
import type { SentinelApiLike } from "../App";
import { getEffectiveApiBaseUrl, probeBackendHealth, sentinelApi } from "../api/client";
import { clearWorkflowState, setStoredGitHubPat, wsSetOperatorSession } from "../lib/workspaceStore";
import type {
  AppPageId,
  CustomIncidentInput,
  IncidentDetailResponse,
  RepoAnalysisSummary,
  RepoFinding,
  RepoWorkspace,
  WorkflowStage,
} from "../types/api";
import type { FlashMessageState } from "./useWorkspaceTelemetry";

interface WorkspaceStateController {
  selectedId: string | null;
  setSelectedId: (id: string | null) => void;
  setSelectedDetail: (detail: IncidentDetailResponse | null) => void;
  setAuthStatus: (status: ReturnType<() => import("../types/api").AuthSessionStatus | null>) => void;
  setBackendReachable: (v: boolean) => void;
  setFlashMessage: (msg: FlashMessageState | null) => void;
  refreshAll: (preserveDetail?: boolean) => Promise<void>;
  loadSentinel2Data: (incidentId: string | null) => Promise<void>;
}

interface UseWorkspaceActionsArgs {
  api: SentinelApiLike;
  isCustomInjectedApi: boolean;
  stage: WorkflowStage;
  activeRepo: RepoWorkspace | null;
  ws: WorkspaceStateController;
  setStage: (s: WorkflowStage) => void;
  setActivePage: (p: AppPageId) => void;
  setActiveRepo: (r: RepoWorkspace | null) => void;
  setAnalysisSummary: (s: RepoAnalysisSummary | null) => void;
  setConnectError: (err: string | null) => void;
  setCommandOpen: (open: boolean) => void;
  setHelpDrawerOpen: (open: boolean) => void;
  setMobileSidebarOpen: (open: boolean) => void;
  setApiBaseUrl: (url: string) => void;
}

export function useWorkspaceActions({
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
}: UseWorkspaceActionsArgs) {
  const [busyFault, setBusyFault] = useState<string | null>(null);
  const [submittingDecision, setSubmittingDecision] = useState(false);
  const [busySentinel2, setBusySentinel2] = useState(false);

  const handleStageSignIn = useCallback(
    async (actor: string, token: string, isGuest: boolean) => {
      const cleanedToken = token.trim();
      const cleanedActor = isGuest ? "guest-demo" : actor.trim() || "sre-operator";
      const looksLikeGitHubPat = /^(gh[pou]_|github_pat_)/.test(cleanedToken);
      if (cleanedToken && looksLikeGitHubPat) setStoredGitHubPat(cleanedToken);

      if (!isCustomInjectedApi && getEffectiveApiBaseUrl() && cleanedToken && !looksLikeGitHubPat) {
        const probe = await probeBackendHealth();
        if (probe.reachable && api.loginOperator) {
          ws.setAuthStatus(await api.loginOperator(cleanedToken, cleanedActor));
          ws.setBackendReachable(true);
          setConnectError(null);
          setStage("connect");
          return;
        }
      }

      if (api.loginOperator && isCustomInjectedApi) {
        ws.setAuthStatus(await api.loginOperator(cleanedToken, cleanedActor));
      } else {
        const next = wsSetOperatorSession(true, cleanedActor);
        ws.setAuthStatus({
          authenticated: next.operatorSession.authenticated,
          role: isGuest ? "public_demo" : next.operatorSession.role,
          actor: next.operatorSession.actor,
          demo_mode: true,
          auth_enforced: false,
          operator_login_enabled: true,
          environment: "cloudflare-serverless",
        });
      }
      setConnectError(null);
      setStage("connect");
    },
    [api, isCustomInjectedApi, setConnectError, setStage, ws],
  );

  const handleLogout = useCallback(async () => {
    if (api.logoutOperator) {
      await api.logoutOperator().catch(() => ({ status: "logged_out" }));
    } else {
      wsSetOperatorSession(false);
    }
    setStoredGitHubPat("");
    clearWorkflowState();
    ws.setAuthStatus(null);
    setCommandOpen(false);
    setHelpDrawerOpen(false);
    setMobileSidebarOpen(false);
    ws.setFlashMessage(null);
    setStage("login");
  }, [api, setCommandOpen, setHelpDrawerOpen, setMobileSidebarOpen, setStage, ws]);

  const handleInspectRepo = useCallback(
    async (repoUrl: string, filePath?: string) =>
      (api.inspectGitHubRepo ?? sentinelApi.inspectGitHubRepo)(repoUrl, filePath),
    [api],
  );

  const handleAnalyzeCustomIncident = useCallback(
    async (input: CustomIncidentInput) => {
      const analyzeFn = api.analyzeCustomIncident ?? sentinelApi.analyzeCustomIncident;
      const detail = await analyzeFn(input);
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
    },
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

  const runGuarded = useCallback(
    async (label: string, fn: () => Promise<void>) => {
      setBusySentinel2(true);
      ws.setFlashMessage(null);
      try {
        await fn();
        await ws.refreshAll();
        await ws.loadSentinel2Data(ws.selectedId);
      } catch (err) {
        ws.setFlashMessage({ kind: "error", text: err instanceof Error ? err.message : `${label} failed` });
      } finally {
        setBusySentinel2(false);
      }
    },
    [ws],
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
      let fileContent =
        activeRepo.selectedFile?.path === finding.filePath ? activeRepo.selectedFile.content : undefined;
      if (!fileContent && activeRepo.files.some((f) => f.path === finding.filePath)) {
        const updated = await handleInspectRepo(activeRepo.fullName, finding.filePath).catch(() => null);
        if (updated) {
          setActiveRepo(updated);
          fileContent = updated.selectedFile?.content;
        }
      }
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

  const decideIncident = useCallback(
    async (approve: boolean, id: string, actor: string, comment: string) => {
      setSubmittingDecision(true);
      try {
        const detail = approve
          ? await api.approveIncident(id, { actor, comment })
          : await api.rejectIncident(id, { actor, comment });
        ws.setSelectedDetail(detail);
        await ws.refreshAll(true);
        ws.setFlashMessage({
          kind: approve ? "success" : "info",
          text: `Incident ${id} ${approve ? "approved" : "rejected"} by ${actor}.`,
        });
      } catch (err) {
        ws.setFlashMessage({
          kind: "error",
          text: err instanceof Error ? err.message : `${approve ? "Approve" : "Reject"} failed`,
        });
      } finally {
        setSubmittingDecision(false);
      }
    },
    [api, ws],
  );

  const onApproveIncident = useCallback(
    (id: string, actor: string, comment: string) => decideIncident(true, id, actor, comment),
    [decideIncident],
  );

  const onRejectIncident = useCallback(
    (id: string, actor: string, comment: string) => decideIncident(false, id, actor, comment),
    [decideIncident],
  );

  const onTriggerSample = useCallback(
    async (sid: string) => {
      if (!api.triggerDemoScenario) return;
      await runGuarded("Load sample template", async () => {
        const res = await api.triggerDemoScenario!(sid);
        ws.setSelectedId(res.incident_id);
        ws.setSelectedDetail(res.detail);
      });
    },
    [api, runGuarded, ws],
  );

  const onInjectFault = useCallback(
    async (faultId: string) => {
      setBusyFault(faultId);
      try {
        await api.injectFault(faultId);
        await ws.refreshAll();
        ws.setFlashMessage({ kind: "info", text: `Fault injected: ${faultId}` });
      } catch (err) {
        ws.setFlashMessage({
          kind: "error",
          text: err instanceof Error ? err.message : "Fault injection failed",
        });
      } finally {
        setBusyFault(null);
      }
    },
    [api, ws],
  );

  const onResetChaos = useCallback(async () => {
    setBusyFault("reset");
    try {
      await api.resetChaos();
      await ws.refreshAll();
      ws.setFlashMessage({ kind: "success", text: "All simulated faults reset cleanly." });
    } finally {
      setBusyFault(null);
    }
  }, [api, ws]);

  const onToggleTraffic = useCallback(
    async (enabled: boolean, mode: "normal" | "burst") => {
      setBusyFault("traffic");
      try {
        await api.toggleTraffic(enabled, mode);
        await ws.refreshAll();
      } finally {
        setBusyFault(null);
      }
    },
    [api, ws],
  );

  const onConfiguredBackend = useCallback(
    async (reachable: boolean, baseUrl: string) => {
      ws.setBackendReachable(reachable);
      setApiBaseUrl(baseUrl);
      await ws.refreshAll();
    },
    [setApiBaseUrl, ws],
  );

  const onResetWorkspace = useCallback(() => {
    (api.resetSandboxWorkspace ?? sentinelApi.resetSandboxWorkspace)();
    ws.setSelectedId(null);
    ws.setSelectedDetail(null);
    void ws.refreshAll();
  }, [api, ws]);

  return {
    busyFault,
    submittingDecision,
    busySentinel2,
    handleStageSignIn,
    handleLogout,
    handleInspectRepo,
    handleAnalyzeCustomIncident,
    handleAnalysisComplete,
    runGuarded,
    onInspectFile,
    onInvestigateFinding,
    onTriageSelectedFile,
    onApproveIncident,
    onRejectIncident,
    onTriggerSample,
    onInjectFault,
    onResetChaos,
    onToggleTraffic,
    onConfiguredBackend,
    onResetWorkspace,
  };
}
