import type {
  AppPageId,
  ChaosStatusResponse,
  ExecutionRecord,
  GitHubPRRecord,
  IncidentDetailResponse,
  K8sClusterState,
  NotificationDelivery,
  PostmortemRecord,
  QuickstartProgress,
  RemediationProposal,
  RepoAnalysisSummary,
  RepoWorkspace,
  WorkflowStage,
} from "../../types/api";

export const WORKSPACE_STORAGE_KEY = "sentinel.workspace.v2";
export const WORKFLOW_STORAGE_KEY = "sentinel.workflow.v1";
export const API_BASE_STORAGE_KEY = "sentinel.api_base_url";
export const GITHUB_PAT_SESSION_KEY = "sentinel.github_pat";
export const THEME_STORAGE_KEY = "sentinel.theme";

export interface WorkspaceOperatorSession {
  authenticated: boolean;
  actor: string;
  role: "operator" | "public_demo";
}

export interface PersistedWorkflowState {
  stage: WorkflowStage;
  activePage: AppPageId;
  analysisReport: RepoAnalysisSummary | null;
}

export interface WorkspaceState {
  connectedRepos: RepoWorkspace[];
  activeRepoFullName: string;
  incidents: Record<string, IncidentDetailResponse>;
  orderedIncidentIds: string[];
  remediations: RemediationProposal[];
  prs: GitHubPRRecord[];
  executions: ExecutionRecord[];
  k8sState: K8sClusterState;
  postmortems: PostmortemRecord[];
  chaos: ChaosStatusResponse;
  deliveries: NotificationDelivery[];
  operatorSession: WorkspaceOperatorSession;
  quickstart: QuickstartProgress;
}

export function ensureOperatorUnlocked(state: WorkspaceState): void {
  if (!state.operatorSession.authenticated) {
    throw new Error(
      "Sign in via the Operator Account menu (top right) before approving or mutating state.",
    );
  }
}

export function readStorage(storage: "local" | "session", key: string): string {
  try {
    const store = storage === "local" ? window.localStorage : window.sessionStorage;
    return (store.getItem(key) || "").trim();
  } catch {
    return "";
  }
}

export function writeStorage(storage: "local" | "session", key: string, value: string): void {
  try {
    const store = storage === "local" ? window.localStorage : window.sessionStorage;
    if (!value) {
      store.removeItem(key);
    } else {
      store.setItem(key, value);
    }
  } catch {
    // Ignore storage quota or SSR errors
  }
}
