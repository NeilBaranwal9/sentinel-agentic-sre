import { STATIC_BENCHMARK_REPORT, STATIC_EVAL_REPORT } from "../data/staticDemo";
import {
  downloadTextFile,
  formatPostmortemMarkdown,
  SAMPLE_INCIDENT_TEMPLATES,
} from "../lib/analyzer";
import {
  loadWorkspaceState,
  resetWorkspaceState,
  wsAnalyzeCustomIncident,
  wsApproveExecution,
  wsCreateGitHubDraftPR,
  wsDecideIncident,
  wsDecideRemediation,
  wsGeneratePostmortem,
  wsGenerateRemediation,
  wsGetIncidentDetail,
  wsGetIntegrations,
  wsInjectChaos,
  wsListExecutions,
  wsListIncidents,
  wsListPostmortems,
  wsListRemediations,
  wsProposeExecution,
  wsRejectExecution,
  wsResetChaos,
  wsRunExecution,
  wsSetOperatorSession,
  wsTestNotificationChannel,
  wsToggleTraffic,
  wsTriggerSampleTemplate,
} from "../lib/workspaceStore";
import type {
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
  NotificationDelivery,
  PostmortemAnalytics,
  PostmortemRecord,
  RemediationProposal,
  RemediationType,
  StreamEventEnvelope,
} from "../types/api";
import {
  callBackendOrFallback,
  getEffectiveApiBaseUrl,
  isStaticDemoActive,
  probeBackendHealth,
  requestBackendJson,
  resolveApiUrl,
} from "./backendTransport";

function buildLocalAuthStatus(actor: string, authenticated: boolean, role: "operator" | "public_demo"): AuthSessionStatus {
  return {
    authenticated,
    role,
    actor,
    demo_mode: true,
    auth_enforced: false,
    operator_login_enabled: true,
    environment: "cloudflare-serverless",
  };
}

const STREAM_EVENT_NAMES = [
  "investigation_started",
  "tool_call_completed",
  "report_completed",
  "investigation_failed",
  "approval_updated",
  "remediation_proposed",
  "remediation_updated",
  "github_pr_created",
  "execution_proposed",
  "execution_updated",
  "execution_completed",
  "incident.analyzed",
];

export const opsApi = {
  getAuthSession(): Promise<AuthSessionStatus> {
    return callBackendOrFallback("/api/sentinel/auth/session", () => {
      const s = loadWorkspaceState().operatorSession;
      return buildLocalAuthStatus(s.actor, s.authenticated, s.role);
    });
  },

  loginOperator(token: string, actor = "sre-operator"): Promise<AuthSessionStatus> {
    return callBackendOrFallback(
      "/api/sentinel/auth/login",
      () => {
        const next = wsSetOperatorSession(true, actor || "sandbox-operator");
        return buildLocalAuthStatus(
          next.operatorSession.actor,
          next.operatorSession.authenticated,
          next.operatorSession.role,
        );
      },
      { method: "POST", body: JSON.stringify({ token, actor }) },
    );
  },

  logoutOperator(): Promise<{ status: string }> {
    return callBackendOrFallback(
      "/api/sentinel/auth/logout",
      () => {
        wsSetOperatorSession(false);
        return { status: "logged_out" };
      },
      { method: "POST" },
    );
  },

  analyzeCustomIncident(input: CustomIncidentInput): Promise<IncidentDetailResponse> {
    return callBackendOrFallback(
      "/api/sentinel/incidents/analyze",
      () => wsAnalyzeCustomIncident(input),
      {
        method: "POST",
        body: JSON.stringify({
          title: input.title,
          service: input.service,
          severity: input.severity,
          logs_or_trace: input.logsOrTrace,
          repo_url: input.repoUrl || null,
          file_path: input.filePath || null,
        }),
      },
    );
  },

  getDemoScenarios(): Promise<DemoScenarioSpec[]> {
    return callBackendOrFallback("/api/sentinel/demo/scenarios", () =>
      SAMPLE_INCIDENT_TEMPLATES.map((tpl) => ({
        scenario_id: tpl.id,
        title: tpl.title,
        service: tpl.service,
        severity: tpl.severity,
        root_cause_category: tpl.rootCauseCategory,
        source_type: tpl.filePath.endsWith(".ts") ? "test_runner" : "alertmanager",
        description: `Sample template (${tpl.filePath}) for instant testing.`,
      })),
    );
  },

  triggerDemoScenario(scenarioId: string): Promise<{
    status: string;
    scenario_id: string;
    incident_id: string;
    detail: IncidentDetailResponse;
  }> {
    return callBackendOrFallback(
      `/api/sentinel/demo/incidents/${scenarioId}/trigger`,
      async () => {
        const detail = await wsTriggerSampleTemplate(scenarioId);
        return {
          status: "ok",
          scenario_id: scenarioId,
          incident_id: detail.incident.incident_id,
          detail,
        };
      },
      { method: "POST" },
    );
  },

  generateDemoPostmortem(incidentId: string): Promise<PostmortemRecord> {
    return callBackendOrFallback(
      `/api/sentinel/demo/incidents/${incidentId}/postmortem`,
      () => wsGeneratePostmortem(incidentId),
      { method: "POST" },
    );
  },

  getChaosStatus(): Promise<ChaosStatusResponse> {
    return callBackendOrFallback("/api/gateway/chaos/status", () => loadWorkspaceState().chaos);
  },

  injectFault(faultId: string): Promise<Record<string, unknown>> {
    return callBackendOrFallback(
      `/api/gateway/chaos/fault/${faultId}`,
      () => ({ status: "injected", fault_id: faultId, chaos: wsInjectChaos(faultId) }),
      { method: "POST" },
    );
  },

  resetChaos(): Promise<Record<string, unknown>> {
    return callBackendOrFallback(
      "/api/gateway/chaos/reset",
      () => ({ status: "reset", chaos: wsResetChaos() }),
      { method: "POST" },
    );
  },

  toggleTraffic(enabled: boolean, mode: "normal" | "burst"): Promise<Record<string, unknown>> {
    return callBackendOrFallback(
      `/api/gateway/chaos/traffic?enabled=${enabled}&mode=${mode}`,
      () => ({ status: "updated", chaos: wsToggleTraffic(enabled, mode) }),
      { method: "POST" },
    );
  },

  listIncidents(limit = 50): Promise<IncidentSummary[]> {
    return callBackendOrFallback(`/api/sentinel/incidents?limit=${limit}`, () =>
      wsListIncidents(loadWorkspaceState().activeRepoFullName).slice(0, limit),
    );
  },

  getIncident(incidentId: string): Promise<IncidentDetailResponse> {
    return callBackendOrFallback(`/api/sentinel/incidents/${incidentId}`, () => {
      const found = wsGetIncidentDetail(incidentId);
      if (found) return found;
      const fallback = wsListIncidents(loadWorkspaceState().activeRepoFullName)[0];
      if (fallback) {
        const detail = wsGetIncidentDetail(fallback.incident_id);
        if (detail) return detail;
      }
      throw new Error(`Incident '${incidentId}' not found in current repository workspace.`);
    });
  },

  approveIncident(incidentId: string, decision: ApprovalDecisionRequest): Promise<IncidentDetailResponse> {
    return callBackendOrFallback(
      `/api/sentinel/incidents/${incidentId}/approve`,
      () => wsDecideIncident(incidentId, true, decision.actor, decision.comment),
      { method: "POST", body: JSON.stringify(decision) },
    );
  },

  rejectIncident(incidentId: string, decision: ApprovalDecisionRequest): Promise<IncidentDetailResponse> {
    return callBackendOrFallback(
      `/api/sentinel/incidents/${incidentId}/reject`,
      () => wsDecideIncident(incidentId, false, decision.actor, decision.comment),
      { method: "POST", body: JSON.stringify(decision) },
    );
  },

  getLatestEvals(): Promise<EvalReport> {
    return callBackendOrFallback("/api/sentinel/evals/latest", () => structuredClone(STATIC_EVAL_REPORT));
  },

  getBenchmarks(): Promise<BenchmarkReport> {
    return callBackendOrFallback("/api/sentinel/evals/benchmarks", () =>
      structuredClone(STATIC_BENCHMARK_REPORT),
    );
  },

  getBenchmarkHistory(): Promise<BenchmarkReport[]> {
    return callBackendOrFallback("/api/sentinel/evals/history", () => [
      structuredClone(STATIC_BENCHMARK_REPORT),
    ]);
  },

  listRemediations(incidentId?: string): Promise<RemediationProposal[]> {
    const qs = incidentId ? `?incident_id=${encodeURIComponent(incidentId)}` : "";
    return callBackendOrFallback(`/api/sentinel/remediations${qs}`, () => {
      const all = wsListRemediations(loadWorkspaceState().activeRepoFullName);
      return incidentId ? all.filter((r) => r.incident_id === incidentId) : all;
    });
  },

  generateRemediation(
    incidentId: string,
    remediationType?: RemediationType,
    repoOptions?: { repo_url?: string; repo_path?: string },
  ): Promise<RemediationProposal> {
    return callBackendOrFallback(
      `/api/sentinel/incidents/${incidentId}/remediate`,
      () => wsGenerateRemediation(incidentId, remediationType ?? "python_source"),
      {
        method: "POST",
        body: JSON.stringify({
          ...(remediationType ? { remediation_type: remediationType } : {}),
          ...(repoOptions ?? {}),
        }),
      },
    );
  },

  approveRemediation(
    proposalId: string,
    body: { actor: string; comment: string; expected_proposal_hash?: string },
  ): Promise<RemediationProposal> {
    return callBackendOrFallback(
      `/api/sentinel/remediations/${proposalId}/approve`,
      () => wsDecideRemediation(proposalId, true, body.actor, body.comment, body.expected_proposal_hash),
      { method: "POST", body: JSON.stringify(body) },
    );
  },

  rejectRemediation(
    proposalId: string,
    body: { actor: string; comment: string; expected_proposal_hash?: string },
  ): Promise<RemediationProposal> {
    return callBackendOrFallback(
      `/api/sentinel/remediations/${proposalId}/reject`,
      () => wsDecideRemediation(proposalId, false, body.actor, body.comment, body.expected_proposal_hash),
      { method: "POST", body: JSON.stringify(body) },
    );
  },

  createGitHubDraftPR(
    proposalId: string,
    body: { repo?: string; base_branch?: string; actor?: string },
  ): Promise<GitHubPRRecord> {
    return callBackendOrFallback(
      `/api/sentinel/remediations/${proposalId}/github-pr`,
      () => wsCreateGitHubDraftPR(proposalId, body.repo || "", body.base_branch || "main", body.actor || "sre-operator"),
      { method: "POST", body: JSON.stringify(body) },
    );
  },

  listGitHubPRs(incidentId?: string): Promise<GitHubPRRecord[]> {
    const qs = incidentId ? `?incident_id=${encodeURIComponent(incidentId)}` : "";
    return callBackendOrFallback(`/api/sentinel/github-prs${qs}`, () => {
      const prs = loadWorkspaceState().prs;
      return incidentId ? prs.filter((p) => p.incident_id === incidentId) : prs;
    });
  },

  listExecutions(incidentId?: string): Promise<ExecutionRecord[]> {
    const qs = incidentId ? `?incident_id=${encodeURIComponent(incidentId)}` : "";
    return callBackendOrFallback(`/api/sentinel/executions${qs}`, () => {
      const all = wsListExecutions();
      return incidentId ? all.filter((e) => e.incident_id === incidentId) : all;
    });
  },

  proposeExecution(body: {
    incident_id: string;
    proposal_id?: string;
    action_type: ExecutionActionType;
    target_service: string;
    parameters?: Record<string, unknown>;
    reason?: string;
  }): Promise<ExecutionRecord> {
    return callBackendOrFallback("/api/sentinel/executions", () => wsProposeExecution(body), {
      method: "POST",
      body: JSON.stringify(body),
    });
  },

  approveExecution(
    executionId: string,
    body: { actor: string; reason: string; expected_action_hash?: string; ttl_seconds?: number },
  ): Promise<ExecutionRecord> {
    return callBackendOrFallback(
      `/api/sentinel/executions/${executionId}/approve`,
      () => wsApproveExecution(executionId, body.actor, body.reason, body.expected_action_hash),
      { method: "POST", body: JSON.stringify(body) },
    );
  },

  rejectExecution(
    executionId: string,
    body: { actor: string; reason: string },
  ): Promise<ExecutionRecord> {
    return callBackendOrFallback(
      `/api/sentinel/executions/${executionId}/reject`,
      () => wsRejectExecution(executionId, body.actor, body.reason),
      { method: "POST", body: JSON.stringify(body) },
    );
  },

  runExecution(executionId: string): Promise<ExecutionRecord> {
    return callBackendOrFallback(
      `/api/sentinel/executions/${executionId}/execute`,
      () => wsRunExecution(executionId),
      { method: "POST" },
    );
  },

  getK8sState(): Promise<K8sClusterState> {
    return callBackendOrFallback("/api/sentinel/executions/k8s/state", () => loadWorkspaceState().k8sState);
  },

  listPostmortems(): Promise<PostmortemRecord[]> {
    return callBackendOrFallback(
      "/api/sentinel/postmortems",
      () => wsListPostmortems(loadWorkspaceState().activeRepoFullName).items,
    );
  },

  generatePostmortem(incidentId: string): Promise<PostmortemRecord> {
    return callBackendOrFallback(
      `/api/sentinel/incidents/${incidentId}/postmortem`,
      () => wsGeneratePostmortem(incidentId),
      { method: "POST" },
    );
  },

  getPostmortemAnalytics(): Promise<PostmortemAnalytics> {
    return callBackendOrFallback(
      "/api/sentinel/postmortems/analytics",
      () => wsListPostmortems(loadWorkspaceState().activeRepoFullName).analytics,
    );
  },

  postmortemExportUrl(incidentId: string, format: "md" | "pdf"): string {
    return resolveApiUrl(
      `/api/sentinel/incidents/${incidentId}/postmortem/export?format=${format}`,
      getEffectiveApiBaseUrl(),
    );
  },

  downloadPostmortemClient(pm: PostmortemRecord, format: "md" | "json"): void {
    if (format === "md") {
      downloadTextFile(`postmortem-${pm.incident_id}.md`, formatPostmortemMarkdown(pm), "text/markdown;charset=utf-8");
      return;
    }
    downloadTextFile(`postmortem-${pm.incident_id}.json`, JSON.stringify(pm, null, 2), "application/json;charset=utf-8");
  },

  getIntegrationsStatus(): Promise<IntegrationsStatusResponse> {
    return callBackendOrFallback("/api/sentinel/integrations/status", () => wsGetIntegrations());
  },

  async testNotificationChannel(
    channel: "slack" | "pagerduty",
    targetHint?: string,
  ): Promise<NotificationDelivery> {
    const probe = await probeBackendHealth();
    if (probe.reachable) {
      return requestBackendJson<NotificationDelivery>(
        `/api/sentinel/integrations/${channel}/test`,
        probe.baseUrl,
        { method: "POST", body: JSON.stringify({ target: targetHint || "" }) },
      ).catch(() => wsTestNotificationChannel(channel, targetHint));
    }
    return wsTestNotificationChannel(channel, targetHint);
  },

  resetSandboxWorkspace(): void {
    resetWorkspaceState();
  },

  subscribeIncidentStream(
    incidentId: string,
    onEvent: (event: StreamEventEnvelope) => void,
    onError?: (err: Event) => void,
  ): () => void {
    if (isStaticDemoActive()) return () => undefined;
    const url = resolveApiUrl(`/api/sentinel/incidents/${incidentId}/stream`, getEffectiveApiBaseUrl());
    const source = new EventSource(url, { withCredentials: true });
    for (const evt of STREAM_EVENT_NAMES) {
      source.addEventListener(evt, (raw) => {
        try {
          onEvent(JSON.parse((raw as MessageEvent<string>).data) as StreamEventEnvelope);
        } catch {
          // ignore malformed SSE chunk
        }
      });
    }
    source.onerror = (ev) => onError?.(ev);
    return () => source.close();
  },
};
