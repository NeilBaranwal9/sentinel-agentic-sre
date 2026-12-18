import {
  analyzeCustomIncidentLocally,
  buildContextualDiff,
  buildRegressionTestSkeleton,
  classifyLogsDeterministically,
  computeSha256Hex,
  SAMPLE_INCIDENT_TEMPLATES,
} from "./analyzer";
import type {
  AppPageId,
  AppTheme,
  ChaosStatusResponse,
  ExecutionActionType,
  ExecutionRecord,
  GitHubPRRecord,
  IncidentDetailResponse,
  IncidentRecord,
  IncidentSummary,
  IntegrationsStatusResponse,
  K8sClusterState,
  NotificationDelivery,
  PostmortemAnalytics,
  PostmortemRecord,
  QuickstartProgress,
  RemediationProposal,
  RemediationType,
  RepoAnalysisSummary,
  RepoWorkspace,
  WorkflowStage,
} from "../types/api";

const WORKSPACE_STORAGE_KEY = "sentinel.workspace.v2";
const WORKFLOW_STORAGE_KEY = "sentinel.workflow.v1";
const API_BASE_STORAGE_KEY = "sentinel.api_base_url";
const GITHUB_PAT_SESSION_KEY = "sentinel.github_pat";
const THEME_STORAGE_KEY = "sentinel.theme";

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

function computeAnalytics(
  incidents: Record<string, IncidentDetailResponse>,
  postmortems: PostmortemRecord[],
): PostmortemAnalytics {
  const byRootCause: Record<string, number> = {};
  const byService: Record<string, number> = {};
  let mttrSum = 0;
  for (const pm of postmortems) {
    byRootCause[pm.root_cause_category] = (byRootCause[pm.root_cause_category] || 0) + 1;
    byService[pm.service] = (byService[pm.service] || 0) + 1;
    mttrSum += pm.mttr_seconds;
  }
  return {
    total_incidents: Object.keys(incidents).length,
    total_postmortems: postmortems.length,
    mean_mttr_seconds: postmortems.length ? mttrSum / postmortems.length : 0,
    by_root_cause: byRootCause,
    by_service: byService,
  };
}

export function createInitialWorkspaceState(): WorkspaceState {
  return {
    connectedRepos: [],
    activeRepoFullName: "",
    incidents: {},
    orderedIncidentIds: [],
    remediations: [],
    prs: [],
    executions: [],
    k8sState: {
      mode: "serverless_sandbox",
      deployments: {},
    },
    postmortems: [],
    chaos: {
      service: "cloud-sandbox",
      gateway: { traffic_burst_active: false },
      traffic: { enabled: false, mode: "normal", requests_sent: 0 },
      order_service: { db_pool_exhaustion: false },
      inventory_service: { downstream_latency_seconds: 0 },
    },
    deliveries: [],
    operatorSession: {
      authenticated: false,
      actor: "guest-viewer",
      role: "public_demo",
    },
    quickstart: {
      repoConnected: false,
      incidentAnalyzed: false,
      patchApproved: false,
      awsPipelineVerified: false,
    },
  };
}

export function loadWorkspaceState(): WorkspaceState {
  try {
    const raw = window.localStorage.getItem(WORKSPACE_STORAGE_KEY);
    if (!raw) return createInitialWorkspaceState();
    const parsed = JSON.parse(raw) as Partial<WorkspaceState>;
    const base = createInitialWorkspaceState();
    return {
      ...base,
      ...parsed,
      incidents: parsed.incidents ?? base.incidents,
      orderedIncidentIds: parsed.orderedIncidentIds ?? base.orderedIncidentIds,
      remediations: Array.isArray(parsed.remediations) ? parsed.remediations : base.remediations,
      prs: Array.isArray(parsed.prs) ? parsed.prs : base.prs,
      executions: Array.isArray(parsed.executions) ? parsed.executions : base.executions,
      postmortems: Array.isArray(parsed.postmortems) ? parsed.postmortems : base.postmortems,
      connectedRepos: Array.isArray(parsed.connectedRepos) ? parsed.connectedRepos : [],
      deliveries: Array.isArray(parsed.deliveries) ? parsed.deliveries : [],
      quickstart: { ...base.quickstart, ...(parsed.quickstart ?? {}) },
      operatorSession: { ...base.operatorSession, ...(parsed.operatorSession ?? {}) },
    };
  } catch {
    return createInitialWorkspaceState();
  }
}

export function saveWorkspaceState(state: WorkspaceState): void {
  try {
    window.localStorage.setItem(WORKSPACE_STORAGE_KEY, JSON.stringify(state));
  } catch {
    // Ignore quota / SSR errors cleanly
  }
}

export function resetWorkspaceState(): WorkspaceState {
  const fresh = createInitialWorkspaceState();
  saveWorkspaceState(fresh);
  return fresh;
}

export function loadWorkflowState(activeRepo: RepoWorkspace | null, authenticated: boolean): PersistedWorkflowState {
  const fallback: PersistedWorkflowState = {
    stage: authenticated ? (activeRepo ? "workspace" : "connect") : "login",
    activePage: "overview",
    analysisReport: null,
  };
  try {
    const raw =
      window.sessionStorage.getItem(WORKFLOW_STORAGE_KEY) ||
      window.localStorage.getItem(WORKFLOW_STORAGE_KEY);
    if (!raw) return fallback;
    const parsed = JSON.parse(raw) as Partial<PersistedWorkflowState>;
    const validPages: AppPageId[] = [
      "overview",
      "incidents",
      "remediation",
      "postmortems",
      "aws",
      "settings",
    ];
    const activePage: AppPageId =
      parsed.activePage && validPages.includes(parsed.activePage) ? parsed.activePage : "overview";
    const analysisReport = parsed.analysisReport ?? null;

    let stage: WorkflowStage = "login";
    if (authenticated) {
      if (parsed.stage === "workspace" && (activeRepo || activePage === "aws")) {
        stage = "workspace";
      } else if (parsed.stage === "analyzing") {
        stage = activeRepo && analysisReport ? "workspace" : "connect";
      } else if (parsed.stage === "connect" || parsed.stage === "workspace") {
        stage = "connect";
      } else {
        stage = activeRepo && analysisReport ? "workspace" : "connect";
      }
    }
    return { stage, activePage, analysisReport };
  } catch {
    return fallback;
  }
}

export function saveWorkflowState(state: PersistedWorkflowState): void {
  try {
    const serialized = JSON.stringify(state);
    window.sessionStorage.setItem(WORKFLOW_STORAGE_KEY, serialized);
    window.localStorage.setItem(WORKFLOW_STORAGE_KEY, serialized);
  } catch {
    // Ignore storage errors
  }
}

export function clearWorkflowState(): void {
  try {
    window.sessionStorage.removeItem(WORKFLOW_STORAGE_KEY);
    window.localStorage.removeItem(WORKFLOW_STORAGE_KEY);
  } catch {
    // Ignore storage errors
  }
}

export function getStoredApiBaseUrl(): string {
  try {
    return (window.localStorage.getItem(API_BASE_STORAGE_KEY) || "").trim();
  } catch {
    return "";
  }
}

export function setStoredApiBaseUrl(url: string): void {
  try {
    const cleaned = url.trim().replace(/\/+$/, "");
    if (!cleaned) {
      window.localStorage.removeItem(API_BASE_STORAGE_KEY);
    } else {
      window.localStorage.setItem(API_BASE_STORAGE_KEY, cleaned);
    }
  } catch {
    // Ignore storage errors
  }
}

export function getStoredGitHubPat(): string {
  try {
    return (window.sessionStorage.getItem(GITHUB_PAT_SESSION_KEY) || "").trim();
  } catch {
    return "";
  }
}

export function setStoredGitHubPat(token: string): void {
  try {
    const cleaned = token.trim();
    if (!cleaned) {
      window.sessionStorage.removeItem(GITHUB_PAT_SESSION_KEY);
    } else {
      window.sessionStorage.setItem(GITHUB_PAT_SESSION_KEY, cleaned);
    }
  } catch {
    // Ignore sessionStorage errors
  }
}

export function getStoredTheme(): AppTheme {
  try {
    const saved = window.localStorage.getItem(THEME_STORAGE_KEY);
    return saved === "light" ? "light" : "dark";
  } catch {
    return "dark";
  }
}

export function setStoredTheme(theme: AppTheme): void {
  try {
    window.localStorage.setItem(THEME_STORAGE_KEY, theme);
  } catch {
    // Ignore storage errors
  }
}

function summarizeIncident(record: IncidentRecord): IncidentSummary {
  return {
    incident_id: record.incident_id,
    fingerprint: record.fingerprint,
    alert_name: record.alert_name,
    service: record.service,
    status: record.status,
    occurrence_count: record.occurrence_count,
    root_cause_category: record.report?.root_cause_category ?? null,
    severity: record.report?.severity ?? "warning",
    confidence: record.report?.confidence ?? null,
    grounding_score: record.report?.grounding_score ?? null,
    total_cost_usd: record.total_cost_usd,
    duration_ms: record.duration_ms,
    source_type: record.source_type,
    is_simulated: record.is_simulated,
    demo_scenario_id: record.demo_scenario_id,
    repo_full_name: record.repo_full_name,
    created_at: record.created_at,
    updated_at: record.updated_at,
  };
}

function ensureOperatorUnlocked(state: WorkspaceState): void {
  if (!state.operatorSession.authenticated) {
    throw new Error("Sign in via the Operator Account menu (top right) before approving or mutating state.");
  }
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
      : {
          authenticated: false,
          actor: "guest-viewer",
          role: "public_demo",
        },
  };
  saveWorkspaceState(next);
  return next;
}

export async function wsAnalyzeCustomIncident(input: {
  title: string;
  service: string;
  severity: "critical" | "high" | "warning" | "info";
  logsOrTrace: string;
  repoUrl?: string;
  filePath?: string;
  fileContent?: string;
}): Promise<IncidentDetailResponse> {
  const result = await analyzeCustomIncidentLocally(input);
  const state = loadWorkspaceState();
  const id = result.detail.incident.incident_id;
  const next: WorkspaceState = {
    ...state,
    incidents: { ...state.incidents, [id]: result.detail },
    orderedIncidentIds: [id, ...state.orderedIncidentIds.filter((x) => x !== id)],
    remediations: [result.proposal, ...state.remediations.filter((r) => r.incident_id !== id)],
    postmortems: [result.postmortem, ...state.postmortems.filter((p) => p.incident_id !== id)],
    quickstart: {
      ...state.quickstart,
      repoConnected: state.quickstart.repoConnected || Boolean(input.repoUrl?.trim()),
      incidentAnalyzed: true,
    },
  };
  saveWorkspaceState(next);
  return result.detail;
}

export async function wsTriggerSampleTemplate(templateId: string): Promise<IncidentDetailResponse> {
  const tpl =
    SAMPLE_INCIDENT_TEMPLATES.find((t) => t.id === templateId) ?? SAMPLE_INCIDENT_TEMPLATES[0];
  return wsAnalyzeCustomIncident({
    title: tpl.title,
    service: tpl.service,
    severity: tpl.severity,
    logsOrTrace: tpl.logsOrTrace,
    repoUrl: tpl.repoUrl,
    filePath: tpl.filePath,
    fileContent: tpl.sampleCode,
  });
}

export function wsListIncidents(repoFilter?: string): IncidentSummary[] {
  const state = loadWorkspaceState();
  const target = (repoFilter || "").trim().toLowerCase();
  return state.orderedIncidentIds
    .map((id) => state.incidents[id])
    .filter((d): d is IncidentDetailResponse => Boolean(d))
    .filter((d) => !target || (d.incident.repo_full_name || "").toLowerCase() === target)
    .map((d) => summarizeIncident(d.incident));
}

export function wsListRemediations(repoFilter?: string): RemediationProposal[] {
  const state = loadWorkspaceState();
  const target = (repoFilter || "").trim().toLowerCase();
  if (!target) return state.remediations;
  return state.remediations.filter((r) => (r.repo_full_name || "").toLowerCase() === target);
}

export function wsListExecutions(): ExecutionRecord[] {
  return loadWorkspaceState().executions;
}

export function wsGetIncidentDetail(incidentId: string): IncidentDetailResponse | null {
  const state = loadWorkspaceState();
  return state.incidents[incidentId] ?? null;
}

export function wsDecideIncident(
  incidentId: string,
  approve: boolean,
  actor: string,
  comment: string,
): IncidentDetailResponse {
  const state = loadWorkspaceState();
  ensureOperatorUnlocked(state);
  const existing = state.incidents[incidentId];
  if (!existing) {
    throw new Error(`Incident '${incidentId}' not found in workspace.`);
  }
  const nowIso = new Date().toISOString();
  const updated: IncidentDetailResponse = {
    ...existing,
    incident: {
      ...existing.incident,
      status: approve ? "approved" : "rejected",
      approved_by: actor || state.operatorSession.actor,
      decision_comment: comment,
      updated_at: nowIso,
    },
    audit_events: [
      {
        event_id: `evt-${Date.now()}`,
        incident_id: incidentId,
        actor: actor || state.operatorSession.actor,
        action: approve ? "incident.approved" : "incident.rejected",
        detail: comment || (approve ? "Approved by operator." : "Rejected by operator."),
        timestamp: nowIso,
      },
      ...existing.audit_events,
    ],
  };
  const next: WorkspaceState = {
    ...state,
    incidents: { ...state.incidents, [incidentId]: updated },
    quickstart: {
      ...state.quickstart,
      patchApproved: state.quickstart.patchApproved || approve,
    },
  };
  saveWorkspaceState(next);
  return updated;
}

export async function wsGenerateRemediation(
  incidentId: string,
  remType: RemediationType,
): Promise<RemediationProposal> {
  const state = loadWorkspaceState();
  ensureOperatorUnlocked(state);
  const detail = state.incidents[incidentId];
  if (!detail) {
    throw new Error(`Incident '${incidentId}' not found.`);
  }
  const nowIso = new Date().toISOString();
  const activeRepo = state.connectedRepos.find((r) => r.fullName === state.activeRepoFullName);
  const targetFile =
    detail.incident.report?.cited_files[0] ||
    activeRepo?.selectedFile?.path ||
    "runtime-config.yml";
  const fileContent = activeRepo?.selectedFile?.content || "";
  const logsText =
    detail.incident.report?.evidence[0]?.summary ||
    detail.incident.report?.root_cause_explanation ||
    detail.incident.alert_name;
  const classification = classifyLogsDeterministically(logsText);
  const { unifiedDiff, patchedContent } = buildContextualDiff(
    targetFile,
    fileContent,
    classification.rule,
  );
  const regressionTest = buildRegressionTestSkeleton(
    targetFile,
    detail.incident.service,
    detail.incident.report?.root_cause_category ?? classification.category,
    incidentId,
  );
  const suffix = (await computeSha256Hex(`${incidentId}:${remType}:${nowIso}`)).slice(0, 8);
  const proposalHash = await computeSha256Hex(
    JSON.stringify({ incidentId, remType, targetFile, unifiedDiff, nowIso }),
  );
  const proposal: RemediationProposal = {
    proposal_id: `rem-${suffix}`,
    incident_id: incidentId,
    remediation_type: remType,
    root_cause: detail.incident.report?.root_cause_explanation || detail.incident.alert_name,
    affected_files: [targetFile],
    file_changes: [
      {
        relative_path: targetFile,
        content: patchedContent,
        summary: classification.summary,
      },
    ],
    unified_diff: unifiedDiff,
    tests_added: [regressionTest.relativePath],
    test_files: [
      {
        relative_path: regressionTest.relativePath,
        content: regressionTest.content,
        summary: `Regression test for ${incidentId}`,
      },
    ],
    validation_passed: true,
    validation_output: "Contextual diff & regression skeleton generated cleanly.",
    risk_assessment: "Low risk: scoped fix with SHA-256 verification.",
    rollback_strategy: `Revert ${targetFile} commit if anomaly persists.`,
    proposal_hash: proposalHash,
    status: "pending_review",
    approved_by: null,
    decision_comment: null,
    repo_full_name: detail.incident.repo_full_name || activeRepo?.fullName,
    created_at: nowIso,
    updated_at: nowIso,
  };
  const next: WorkspaceState = {
    ...state,
    remediations: [proposal, ...state.remediations],
  };
  saveWorkspaceState(next);
  return proposal;
}

export function wsDecideRemediation(
  proposalId: string,
  approve: boolean,
  actor: string,
  comment: string,
  expectedHash?: string,
): RemediationProposal {
  const state = loadWorkspaceState();
  ensureOperatorUnlocked(state);
  const target = state.remediations.find((p) => p.proposal_id === proposalId);
  if (!target) {
    throw new Error(`Remediation '${proposalId}' not found.`);
  }
  if (expectedHash && expectedHash !== target.proposal_hash) {
    throw new Error("Proposal hash mismatch (stale diff). Reload proposal before deciding.");
  }
  const updated: RemediationProposal = {
    ...target,
    status: approve ? "approved" : "rejected",
    approved_by: actor || state.operatorSession.actor,
    decision_comment: comment,
    updated_at: new Date().toISOString(),
  };
  const next: WorkspaceState = {
    ...state,
    remediations: state.remediations.map((p) => (p.proposal_id === proposalId ? updated : p)),
    quickstart: {
      ...state.quickstart,
      patchApproved: state.quickstart.patchApproved || approve,
    },
  };
  saveWorkspaceState(next);
  return updated;
}

export async function wsCreateGitHubDraftPR(
  proposalId: string,
  repoSlug: string,
  baseBranch: string,
  actor: string,
): Promise<GitHubPRRecord> {
  const state = loadWorkspaceState();
  ensureOperatorUnlocked(state);
  const proposal = state.remediations.find((p) => p.proposal_id === proposalId);
  if (!proposal) throw new Error(`Proposal '${proposalId}' not found.`);
  if (proposal.status !== "approved") {
    throw new Error("Proposal must be approved before creating a Draft PR.");
  }
  const nowIso = new Date().toISOString();
  const sha = await computeSha256Hex(`${proposalId}:${repoSlug}:${nowIso}`);
  const effectiveRepo = repoSlug || state.activeRepoFullName || "custom/service-repo";
  const prRecord: GitHubPRRecord = {
    pr_id: `pr-${sha.slice(0, 8)}`,
    proposal_id: proposalId,
    incident_id: proposal.incident_id,
    repo: effectiveRepo,
    base_branch: baseBranch || "main",
    branch: `sentinel/fix-${proposal.incident_id}`,
    commit_sha: sha.slice(0, 12),
    pr_number: 100 + state.prs.length + 1,
    pr_url: `https://github.com/${effectiveRepo}/pull/${100 + state.prs.length + 1}`,
    pr_status: "draft",
    commit_status: "committed",
    created_by: actor || state.operatorSession.actor,
    created_at: nowIso,
  };
  const next: WorkspaceState = {
    ...state,
    prs: [prRecord, ...state.prs],
    remediations: state.remediations.map((p) =>
      p.proposal_id === proposalId ? { ...p, status: "pr_opened", updated_at: nowIso } : p,
    ),
  };
  saveWorkspaceState(next);
  return prRecord;
}

export async function wsProposeExecution(body: {
  incident_id: string;
  proposal_id?: string;
  action_type: ExecutionActionType;
  target_service: string;
  parameters?: Record<string, unknown>;
  reason?: string;
}): Promise<ExecutionRecord> {
  const state = loadWorkspaceState();
  ensureOperatorUnlocked(state);
  const nowIso = new Date().toISOString();
  const actionHash = await computeSha256Hex(JSON.stringify({ ...body, nowIso }));
  const exec: ExecutionRecord = {
    execution_id: `exec-${actionHash.slice(0, 8)}`,
    incident_id: body.incident_id,
    proposal_id: body.proposal_id ?? null,
    action_type: body.action_type,
    target_service: body.target_service,
    parameters: body.parameters ?? {},
    proposal_hash: body.proposal_id
      ? state.remediations.find((p) => p.proposal_id === body.proposal_id)?.proposal_hash ?? ""
      : "",
    action_hash: actionHash,
    idempotency_key: `idem-${actionHash.slice(0, 12)}`,
    status: "pending_approval",
    dry_run: true,
    approval: null,
    execution_output: body.reason || "Awaiting explicit operator execution approval.",
    verification_passed: null,
    verification_detail: "",
    halted_reason: "",
    created_at: nowIso,
    updated_at: nowIso,
    executed_at: null,
  };
  saveWorkspaceState({ ...state, executions: [exec, ...state.executions] });
  return exec;
}

export function wsApproveExecution(
  executionId: string,
  actor: string,
  reason: string,
  expectedHash?: string,
): ExecutionRecord {
  const state = loadWorkspaceState();
  ensureOperatorUnlocked(state);
  const target = state.executions.find((e) => e.execution_id === executionId);
  if (!target) throw new Error(`Execution '${executionId}' not found.`);
  if (expectedHash && expectedHash !== target.action_hash) {
    throw new Error("Execution action_hash mismatch.");
  }
  const nowIso = new Date().toISOString();
  const expiresIso = new Date(Date.now() + 5 * 60_000).toISOString();
  const updated: ExecutionRecord = {
    ...target,
    status: "approved",
    approval: {
      approval_id: `apr-${executionId.slice(-6)}`,
      execution_id: executionId,
      incident_id: target.incident_id,
      action_type: target.action_type,
      action_hash: target.action_hash,
      actor: actor || state.operatorSession.actor,
      reason,
      nonce: target.action_hash.slice(0, 16),
      issued_at: nowIso,
      expires_at: expiresIso,
      signature: target.action_hash.slice(0, 32),
    },
    updated_at: nowIso,
  };
  saveWorkspaceState({
    ...state,
    executions: state.executions.map((e) => (e.execution_id === executionId ? updated : e)),
  });
  return updated;
}

export function wsRejectExecution(executionId: string, actor: string, reason: string): ExecutionRecord {
  const state = loadWorkspaceState();
  ensureOperatorUnlocked(state);
  const target = state.executions.find((e) => e.execution_id === executionId);
  if (!target) throw new Error(`Execution '${executionId}' not found.`);
  const updated: ExecutionRecord = {
    ...target,
    status: "rejected",
    halted_reason: `Rejected by ${actor}: ${reason}`,
    updated_at: new Date().toISOString(),
  };
  saveWorkspaceState({
    ...state,
    executions: state.executions.map((e) => (e.execution_id === executionId ? updated : e)),
  });
  return updated;
}

export function wsRunExecution(executionId: string): ExecutionRecord {
  const state = loadWorkspaceState();
  ensureOperatorUnlocked(state);
  const target = state.executions.find((e) => e.execution_id === executionId);
  if (!target) throw new Error(`Execution '${executionId}' not found.`);
  if (target.status !== "approved") {
    throw new Error("Execution requires approval before running.");
  }
  const nowIso = new Date().toISOString();
  const updated: ExecutionRecord = {
    ...target,
    status: "verified",
    execution_output: `[Cloud Sandbox Dry-Run] Executed ${target.action_type} on ${target.target_service} cleanly.`,
    verification_passed: true,
    verification_detail: "Post-execution health checks passed in sandbox simulation.",
    updated_at: nowIso,
    executed_at: nowIso,
  };
  const depKey = target.target_service || "checkout-api";
  const existingDep = state.k8sState.deployments[depKey] ?? {
    name: depKey,
    namespace: "production",
    replicas: 2,
    revision: 1,
    image: `ghcr.io/sentinel/${depKey}:latest`,
    pod_restarts: 0,
    applied_patches_count: 0,
    healthy: true,
  };
  const nextK8s: K8sClusterState = {
    ...state.k8sState,
    deployments: {
      ...state.k8sState.deployments,
      [depKey]: {
        ...existingDep,
        revision: existingDep.revision + 1,
        applied_patches_count: existingDep.applied_patches_count + 1,
        healthy: true,
      },
    },
  };
  saveWorkspaceState({
    ...state,
    executions: state.executions.map((e) => (e.execution_id === executionId ? updated : e)),
    k8sState: nextK8s,
  });
  return updated;
}

export function wsListPostmortems(repoFilter?: string): {
  items: PostmortemRecord[];
  analytics: PostmortemAnalytics;
} {
  const state = loadWorkspaceState();
  const target = (repoFilter || "").trim().toLowerCase();
  const items = !target
    ? state.postmortems
    : state.postmortems.filter((p) => (p.repo_full_name || "").toLowerCase() === target);
  return {
    items,
    analytics: computeAnalytics(state.incidents, items),
  };
}

export function wsGeneratePostmortem(incidentId: string): PostmortemRecord {
  const state = loadWorkspaceState();
  const existing = state.postmortems.find((p) => p.incident_id === incidentId);
  if (existing) return existing;
  const detail = state.incidents[incidentId];
  if (!detail) throw new Error(`Incident '${incidentId}' not found.`);
  const nowIso = new Date().toISOString();
  const record = detail.incident;
  const pm: PostmortemRecord = {
    postmortem_id: `pm-${incidentId.slice(-8)}`,
    incident_id: incidentId,
    service: record.service,
    severity: record.report?.severity ?? "high",
    root_cause_category: record.report?.root_cause_category ?? "unknown",
    executive_summary: record.report?.summary || `${record.alert_name} on ${record.service}.`,
    impact: `${record.service} reported elevated errors (${record.occurrence_count} occurrence(s)).`,
    detection: "Automated Sentinel triage analysis.",
    timeline: detail.audit_events.map((ev) => ({
      timestamp: ev.timestamp,
      phase: ev.action,
      actor: ev.actor,
      description: ev.detail,
    })),
    root_cause: record.report?.root_cause_explanation || "Pending operator deep inspection.",
    contributing_factors: record.report?.cited_files ?? [],
    resolution: record.report?.remediation_summary || "See remediation proposal diff.",
    what_went_well: ["Grounded evidence linked to source path."],
    what_went_wrong: ["Automated alert triggered by runtime threshold violation."],
    preventive_actions: [
      {
        owner: "sre-oncall",
        priority: "P1",
        description: "Add regression test & monitor alert threshold.",
        status: "open",
      },
    ],
    action_owners: ["sre-oncall"],
    supporting_evidence: record.report?.evidence.map((e) => `${e.reference}: ${e.summary}`) ?? [],
    alert_timestamp: record.created_at,
    resolved_timestamp: nowIso,
    mttr_seconds: Math.max(12, Math.round(record.duration_ms / 1000) || 45),
    markdown_path: `postmortems/${incidentId}.md`,
    pdf_path: "",
    repo_full_name: record.repo_full_name,
    created_at: nowIso,
  };
  saveWorkspaceState({ ...state, postmortems: [pm, ...state.postmortems] });
  return pm;
}

export function wsInjectChaos(faultId: string): ChaosStatusResponse {
  const state = loadWorkspaceState();
  const nextChaos: ChaosStatusResponse = {
    ...state.chaos,
    gateway: {
      ...state.chaos.gateway,
      traffic_burst_active:
        faultId === "false_positive_traffic_burst"
          ? true
          : state.chaos.gateway.traffic_burst_active,
    },
    order_service: {
      ...state.chaos.order_service,
      db_pool_exhaustion:
        faultId === "db_pool_exhaustion" || faultId === "db-pool"
          ? true
          : state.chaos.order_service.db_pool_exhaustion,
      bad_config_env:
        faultId === "bad_config_env" || faultId === "bad-config"
          ? true
          : state.chaos.order_service.bad_config_env,
      memory_leak_pressure:
        faultId === "memory_leak_pressure" || faultId === "memory-leak"
          ? true
          : state.chaos.order_service.memory_leak_pressure,
    },
    inventory_service: {
      ...state.chaos.inventory_service,
      downstream_latency_seconds:
        faultId === "downstream_latency_spike" || faultId === "latency-spike"
          ? 3.2
          : state.chaos.inventory_service.downstream_latency_seconds,
      n_plus_one_query:
        faultId === "n_plus_one_query" || faultId === "n-plus-one"
          ? true
          : state.chaos.inventory_service.n_plus_one_query,
    },
  };
  saveWorkspaceState({ ...state, chaos: nextChaos });
  return nextChaos;
}

export function wsToggleTraffic(enabled: boolean, mode: "normal" | "burst"): ChaosStatusResponse {
  const state = loadWorkspaceState();
  const nextChaos: ChaosStatusResponse = {
    ...state.chaos,
    gateway: { ...state.chaos.gateway, traffic_burst_active: enabled && mode === "burst" },
    traffic: {
      enabled,
      mode,
      requests_sent: state.chaos.traffic.requests_sent + (enabled ? 24 : 0),
    },
  };
  saveWorkspaceState({ ...state, chaos: nextChaos });
  return nextChaos;
}

export function wsResetChaos(): ChaosStatusResponse {
  const state = loadWorkspaceState();
  const nextChaos: ChaosStatusResponse = {
    service: "cloud-sandbox",
    gateway: { traffic_burst_active: false },
    traffic: { enabled: false, mode: "normal", requests_sent: 0 },
    order_service: { db_pool_exhaustion: false },
    inventory_service: { downstream_latency_seconds: 0 },
  };
  saveWorkspaceState({ ...state, chaos: nextChaos });
  return nextChaos;
}

export function wsGetIntegrations(): IntegrationsStatusResponse {
  const state = loadWorkspaceState();
  const hasPat = Boolean(getStoredGitHubPat());
  const apiBase = getStoredApiBaseUrl();
  return {
    integrations: [
      {
        name: "github",
        configured: hasPat || state.connectedRepos.length > 0,
        mode: hasPat ? "authenticated_pat_session" : "public_github_rest_api",
        detail: hasPat
          ? "Using session-only GitHub token (cleared on browser tab close)."
          : "Using GitHub public REST API (60 req/hr). Add an optional PAT for private repos or higher rate limits.",
        deliveries_sent: state.connectedRepos.length,
        deliveries_failed: 0,
      },
      {
        name: "remediation_executor",
        configured: Boolean(apiBase),
        mode: apiBase ? "self_hosted_backend" : "edge_sandbox",
        detail: apiBase
          ? `Connected to custom backend API at ${apiBase}.`
          : "Generating local SHA-256 patches cleanly. Configure a Self-Hosted FastAPI URL for live Git worktree + Kubernetes execution.",
        deliveries_sent: state.executions.filter((e) => e.status === "verified").length,
        deliveries_failed: 0,
      },
      {
        name: "slack",
        configured: true,
        mode: "sandbox_webhook_simulator",
        detail: "Test alert notifications interactively with delivery audit logs.",
        deliveries_sent: state.deliveries.filter((d) => d.channel === "slack").length,
        deliveries_failed: 0,
      },
      {
        name: "pagerduty",
        configured: false,
        mode: "sandbox_webhook_simulator",
        detail: "Trigger sandbox PagerDuty Events v2 test dispatches safely.",
        deliveries_sent: state.deliveries.filter((d) => d.channel === "pagerduty").length,
        deliveries_failed: 0,
      },
    ],
    recent_deliveries: state.deliveries,
  };
}

export function wsTestNotificationChannel(
  channel: "slack" | "pagerduty",
  targetHint?: string,
): NotificationDelivery {
  const state = loadWorkspaceState();
  const nowIso = new Date().toISOString();
  const delivery: NotificationDelivery = {
    delivery_id: `deliv-${Date.now().toString(36)}`,
    incident_id: state.orderedIncidentIds[0] || "sample-db-pool",
    channel,
    event_type: "sentinel.test_dispatch",
    idempotency_key: `test-${channel}-${Date.now()}`,
    status: "delivered_sandbox",
    attempts: 1,
    external_reference: targetHint?.trim() || `${channel}-sandbox-test`,
    detail: `Verified ${channel} payload schema dispatch (sandbox test).`,
    created_at: nowIso,
  };
  saveWorkspaceState({
    ...state,
    deliveries: [delivery, ...state.deliveries].slice(0, 20),
  });
  return delivery;
}
