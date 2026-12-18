import type { AppPageId, AppTheme, RepoWorkspace, WorkflowStage } from "../../types/api";
import {
  API_BASE_STORAGE_KEY,
  GITHUB_PAT_SESSION_KEY,
  type PersistedWorkflowState,
  readStorage,
  THEME_STORAGE_KEY,
  WORKFLOW_STORAGE_KEY,
  WORKSPACE_STORAGE_KEY,
  type WorkspaceState,
  writeStorage,
} from "./types";

export function createInitialWorkspaceState(): WorkspaceState {
  return {
    connectedRepos: [],
    activeRepoFullName: "",
    incidents: {},
    orderedIncidentIds: [],
    remediations: [],
    prs: [],
    executions: [],
    k8sState: { mode: "serverless_sandbox", deployments: {} },
    postmortems: [],
    chaos: {
      service: "cloud-sandbox",
      gateway: { traffic_burst_active: false },
      traffic: { enabled: false, mode: "normal", requests_sent: 0 },
      order_service: { db_pool_exhaustion: false },
      inventory_service: { downstream_latency_seconds: 0 },
    },
    deliveries: [],
    operatorSession: { authenticated: false, actor: "guest-viewer", role: "public_demo" },
    quickstart: {
      repoConnected: false,
      incidentAnalyzed: false,
      patchApproved: false,
      awsPipelineVerified: false,
    },
  };
}

function hydrateWorkspaceState(parsed: Partial<WorkspaceState>): WorkspaceState {
  const base = createInitialWorkspaceState();
  const listOr = <T,>(val: unknown, fallback: T[]): T[] => (Array.isArray(val) ? (val as T[]) : fallback);
  return {
    ...base,
    ...parsed,
    incidents: parsed.incidents ?? base.incidents,
    orderedIncidentIds: parsed.orderedIncidentIds ?? base.orderedIncidentIds,
    remediations: listOr(parsed.remediations, base.remediations),
    prs: listOr(parsed.prs, base.prs),
    executions: listOr(parsed.executions, base.executions),
    postmortems: listOr(parsed.postmortems, base.postmortems),
    connectedRepos: listOr(parsed.connectedRepos, []),
    deliveries: listOr(parsed.deliveries, []),
    quickstart: { ...base.quickstart, ...(parsed.quickstart ?? {}) },
    operatorSession: { ...base.operatorSession, ...(parsed.operatorSession ?? {}) },
  };
}

export function loadWorkspaceState(): WorkspaceState {
  try {
    const raw = readStorage("local", WORKSPACE_STORAGE_KEY);
    if (!raw) return createInitialWorkspaceState();
    return hydrateWorkspaceState(JSON.parse(raw) as Partial<WorkspaceState>);
  } catch {
    return createInitialWorkspaceState();
  }
}

export function saveWorkspaceState(state: WorkspaceState): void {
  writeStorage("local", WORKSPACE_STORAGE_KEY, JSON.stringify(state));
}

export function resetWorkspaceState(): WorkspaceState {
  const fresh = createInitialWorkspaceState();
  saveWorkspaceState(fresh);
  return fresh;
}

const VALID_PAGES: AppPageId[] = [
  "overview",
  "incidents",
  "remediation",
  "postmortems",
  "aws",
  "settings",
];

function resolveWorkflowStage(
  rawStage: WorkflowStage | undefined,
  activeRepo: RepoWorkspace | null,
  activePage: AppPageId,
  hasAnalysis: boolean,
  authenticated: boolean,
): WorkflowStage {
  if (!authenticated) return "login";
  if (rawStage === "workspace" && (activeRepo || activePage === "aws")) return "workspace";
  if (rawStage === "connect") return "connect";
  return activeRepo && hasAnalysis ? "workspace" : "connect";
}

export function loadWorkflowState(
  activeRepo: RepoWorkspace | null,
  authenticated: boolean,
): PersistedWorkflowState {
  const fallback: PersistedWorkflowState = {
    stage: authenticated ? (activeRepo ? "workspace" : "connect") : "login",
    activePage: "overview",
    analysisReport: null,
  };
  try {
    const raw =
      readStorage("session", WORKFLOW_STORAGE_KEY) || readStorage("local", WORKFLOW_STORAGE_KEY);
    if (!raw) return fallback;
    const parsed = JSON.parse(raw) as Partial<PersistedWorkflowState>;
    const activePage: AppPageId =
      parsed.activePage && VALID_PAGES.includes(parsed.activePage) ? parsed.activePage : "overview";
    const analysisReport = parsed.analysisReport ?? null;
    const stage = resolveWorkflowStage(
      parsed.stage,
      activeRepo,
      activePage,
      Boolean(analysisReport),
      authenticated,
    );
    return { stage, activePage, analysisReport };
  } catch {
    return fallback;
  }
}

export function saveWorkflowState(state: PersistedWorkflowState): void {
  const serialized = JSON.stringify(state);
  writeStorage("session", WORKFLOW_STORAGE_KEY, serialized);
  writeStorage("local", WORKFLOW_STORAGE_KEY, serialized);
}

export function clearWorkflowState(): void {
  writeStorage("session", WORKFLOW_STORAGE_KEY, "");
  writeStorage("local", WORKFLOW_STORAGE_KEY, "");
}

export function getStoredApiBaseUrl(): string {
  return readStorage("local", API_BASE_STORAGE_KEY);
}

export function setStoredApiBaseUrl(url: string): void {
  writeStorage("local", API_BASE_STORAGE_KEY, url.trim().replace(/\/+$/, ""));
}

export function getStoredGitHubPat(): string {
  return readStorage("session", GITHUB_PAT_SESSION_KEY);
}

export function setStoredGitHubPat(token: string): void {
  writeStorage("session", GITHUB_PAT_SESSION_KEY, token.trim());
}

export function getStoredTheme(): AppTheme {
  return readStorage("local", THEME_STORAGE_KEY) === "light" ? "light" : "dark";
}

export function setStoredTheme(theme: AppTheme): void {
  writeStorage("local", THEME_STORAGE_KEY, theme);
}

export function wsSaveRepo(repo: RepoWorkspace): WorkspaceState {
  const state = loadWorkspaceState();
  const nextRepos = [
    repo,
    ...state.connectedRepos.filter((r) => r.fullName.toLowerCase() !== repo.fullName.toLowerCase()),
  ].slice(0, 8);
  const next: WorkspaceState = {
    ...state,
    connectedRepos: nextRepos,
    activeRepoFullName: repo.fullName,
    quickstart: { ...state.quickstart, repoConnected: true },
  };
  saveWorkspaceState(next);
  return next;
}

export function wsMarkAwsVerified(): WorkspaceState {
  const state = loadWorkspaceState();
  if (state.quickstart.awsPipelineVerified) return state;
  const next: WorkspaceState = {
    ...state,
    quickstart: { ...state.quickstart, awsPipelineVerified: true },
  };
  saveWorkspaceState(next);
  return next;
}

export function wsSetOperatorSession(authenticated: boolean, actor?: string): WorkspaceState {
  const state = loadWorkspaceState();
  const next: WorkspaceState = {
    ...state,
    operatorSession: authenticated
      ? {
          authenticated: true,
          actor: (actor || "sre-operator").trim() || "sre-operator",
          role: "operator",
        }
      : { authenticated: false, actor: "guest-viewer", role: "public_demo" },
  };
  saveWorkspaceState(next);
  return next;
}
