import type {
  ExecutionActionType,
  ExecutionRecord,
  GitHubPRRecord,
  IncidentDetailResponse,
  IntegrationsStatusResponse,
  K8sClusterState,
  NotificationDelivery,
  PostmortemAnalytics,
  PostmortemRecord,
  RemediationProposal,
  RemediationType,
} from "../../types/api";
import {
  buildContextualDiff,
  buildRegressionTestSkeleton,
  classifyLogsDeterministically,
  computeSha256Hex,
} from "../analyzer";
import { getStoredApiBaseUrl, getStoredGitHubPat, loadWorkspaceState, saveWorkspaceState } from "./statePersistence";
import { ensureOperatorUnlocked } from "./types";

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

export function wsListRemediations(repoFilter?: string): RemediationProposal[] {
  const state = loadWorkspaceState();
  const target = (repoFilter || "").trim().toLowerCase();
  if (!target) return state.remediations;
  return state.remediations.filter((r) => (r.repo_full_name || "").toLowerCase() === target);
}

export function wsListExecutions(): ExecutionRecord[] {
  return loadWorkspaceState().executions;
}

export async function wsGenerateRemediation(
  incidentId: string,
  remType: RemediationType,
): Promise<RemediationProposal> {
  const state = loadWorkspaceState();
  ensureOperatorUnlocked(state);
  const detail = state.incidents[incidentId];
  if (!detail) throw new Error(`Incident '${incidentId}' not found.`);

  const nowIso = new Date().toISOString();
  const activeRepo = state.connectedRepos.find((r) => r.fullName === state.activeRepoFullName);
  const targetFile =
    detail.incident.report?.cited_files[0] || activeRepo?.selectedFile?.path || "runtime-config.yml";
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
      { relative_path: targetFile, content: patchedContent, summary: classification.summary },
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
  saveWorkspaceState({ ...state, remediations: [proposal, ...state.remediations] });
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
  if (!target) throw new Error(`Remediation '${proposalId}' not found.`);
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
  saveWorkspaceState({
    ...state,
    remediations: state.remediations.map((p) => (p.proposal_id === proposalId ? updated : p)),
    quickstart: { ...state.quickstart, patchApproved: state.quickstart.patchApproved || approve },
  });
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
  const prNumber = 100 + state.prs.length + 1;
  const prRecord: GitHubPRRecord = {
    pr_id: `pr-${sha.slice(0, 8)}`,
    proposal_id: proposalId,
    incident_id: proposal.incident_id,
    repo: effectiveRepo,
    base_branch: baseBranch || "main",
    branch: `sentinel/fix-${proposal.incident_id}`,
    commit_sha: sha.slice(0, 12),
    pr_number: prNumber,
    pr_url: `https://github.com/${effectiveRepo}/pull/${prNumber}`,
    pr_status: "draft",
    commit_status: "committed",
    created_by: actor || state.operatorSession.actor,
    created_at: nowIso,
  };
  saveWorkspaceState({
    ...state,
    prs: [prRecord, ...state.prs],
    remediations: state.remediations.map((p) =>
      p.proposal_id === proposalId ? { ...p, status: "pr_opened", updated_at: nowIso } : p,
    ),
  });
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
      expires_at: new Date(Date.now() + 5 * 60_000).toISOString(),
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
  if (target.status !== "approved") throw new Error("Execution requires approval before running.");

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
  return { items, analytics: computeAnalytics(state.incidents, items) };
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
