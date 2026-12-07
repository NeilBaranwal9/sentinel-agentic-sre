import type {
  ApprovalDecisionRequest,
  BenchmarkReport,
  ChaosStatusResponse,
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
  StreamEventEnvelope,
} from "../types/api";

const API_BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? "";

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(`${API_BASE}${url}`, {
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    ...init,
  });
  if (!resp.ok) {
    const text = await resp.text().catch(() => resp.statusText);
    throw new Error(`HTTP ${resp.status}: ${text}`);
  }
  return (await resp.json()) as T;
}

export const sentinelApi = {
  getChaosStatus(): Promise<ChaosStatusResponse> {
    return requestJson<ChaosStatusResponse>("/api/gateway/chaos/status");
  },

  injectFault(faultId: string): Promise<Record<string, unknown>> {
    return requestJson<Record<string, unknown>>(`/api/gateway/chaos/fault/${faultId}`, {
      method: "POST",
    });
  },

  resetChaos(): Promise<Record<string, unknown>> {
    return requestJson<Record<string, unknown>>("/api/gateway/chaos/reset", {
      method: "POST",
    });
  },

  toggleTraffic(enabled: boolean, mode: "normal" | "burst"): Promise<Record<string, unknown>> {
    return requestJson<Record<string, unknown>>("/api/gateway/chaos/traffic", {
      method: "POST",
      body: JSON.stringify({ enabled, mode }),
    });
  },

  listIncidents(limit = 50): Promise<IncidentSummary[]> {
    return requestJson<IncidentSummary[]>(`/api/sentinel/incidents?limit=${limit}`);
  },

  getIncident(incidentId: string): Promise<IncidentDetailResponse> {
    return requestJson<IncidentDetailResponse>(`/api/sentinel/incidents/${incidentId}`);
  },

  approveIncident(
    incidentId: string,
    decision: ApprovalDecisionRequest
  ): Promise<IncidentDetailResponse> {
    return requestJson<IncidentDetailResponse>(`/api/sentinel/incidents/${incidentId}/approve`, {
      method: "POST",
      body: JSON.stringify(decision),
    });
  },

  rejectIncident(
    incidentId: string,
    decision: ApprovalDecisionRequest
  ): Promise<IncidentDetailResponse> {
    return requestJson<IncidentDetailResponse>(`/api/sentinel/incidents/${incidentId}/reject`, {
      method: "POST",
      body: JSON.stringify(decision),
    });
  },

  getLatestEvals(): Promise<EvalReport> {
    return requestJson<EvalReport>("/api/sentinel/evals/latest");
  },

  getBenchmarks(): Promise<BenchmarkReport> {
    return requestJson<BenchmarkReport>("/api/sentinel/evals/benchmarks");
  },

  getBenchmarkHistory(): Promise<BenchmarkReport[]> {
    return requestJson<BenchmarkReport[]>("/api/sentinel/evals/history");
  },

  // --- Phase 1 & 2: Remediation & GitHub Draft PRs ---

  listRemediations(incidentId?: string): Promise<RemediationProposal[]> {
    const qs = incidentId ? `?incident_id=${encodeURIComponent(incidentId)}` : "";
    return requestJson<RemediationProposal[]>(`/api/sentinel/remediations${qs}`);
  },

  generateRemediation(
    incidentId: string,
    remediationType?: RemediationType
  ): Promise<RemediationProposal> {
    return requestJson<RemediationProposal>(`/api/sentinel/incidents/${incidentId}/remediate`, {
      method: "POST",
      body: JSON.stringify(remediationType ? { remediation_type: remediationType } : {}),
    });
  },

  approveRemediation(
    proposalId: string,
    body: { actor: string; comment: string; expected_proposal_hash?: string }
  ): Promise<RemediationProposal> {
    return requestJson<RemediationProposal>(`/api/sentinel/remediations/${proposalId}/approve`, {
      method: "POST",
      body: JSON.stringify(body),
    });
  },

  rejectRemediation(
    proposalId: string,
    body: { actor: string; comment: string; expected_proposal_hash?: string }
  ): Promise<RemediationProposal> {
    return requestJson<RemediationProposal>(`/api/sentinel/remediations/${proposalId}/reject`, {
      method: "POST",
      body: JSON.stringify(body),
    });
  },

  createGitHubDraftPR(
    proposalId: string,
    body: { repo?: string; base_branch?: string; actor?: string }
  ): Promise<GitHubPRRecord> {
    return requestJson<GitHubPRRecord>(`/api/sentinel/remediations/${proposalId}/github-pr`, {
      method: "POST",
      body: JSON.stringify(body),
    });
  },

  listGitHubPRs(incidentId?: string): Promise<GitHubPRRecord[]> {
    const qs = incidentId ? `?incident_id=${encodeURIComponent(incidentId)}` : "";
    return requestJson<GitHubPRRecord[]>(`/api/sentinel/github/prs${qs}`);
  },

  // --- Phase 4: Approval-Gated Execution Center ---

  listExecutions(incidentId?: string): Promise<ExecutionRecord[]> {
    const qs = incidentId ? `?incident_id=${encodeURIComponent(incidentId)}` : "";
    return requestJson<ExecutionRecord[]>(`/api/sentinel/executions${qs}`);
  },

  proposeExecution(body: {
    incident_id: string;
    proposal_id?: string;
    action_type: ExecutionActionType;
    target_service: string;
    parameters: Record<string, unknown>;
    reason?: string;
  }): Promise<ExecutionRecord> {
    return requestJson<ExecutionRecord>("/api/sentinel/execution/propose", {
      method: "POST",
      body: JSON.stringify(body),
    });
  },

  approveExecution(
    executionId: string,
    body: {
      actor: string;
      reason: string;
      expected_action_hash?: string;
      ttl_seconds?: number;
    }
  ): Promise<ExecutionRecord> {
    return requestJson<ExecutionRecord>(`/api/sentinel/execution/${executionId}/approve`, {
      method: "POST",
      body: JSON.stringify(body),
    });
  },

  rejectExecution(
    executionId: string,
    body: { actor: string; reason: string }
  ): Promise<ExecutionRecord> {
    return requestJson<ExecutionRecord>(`/api/sentinel/execution/${executionId}/reject`, {
      method: "POST",
      body: JSON.stringify(body),
    });
  },

  runExecution(executionId: string): Promise<ExecutionRecord> {
    return requestJson<ExecutionRecord>(`/api/sentinel/execution/${executionId}/execute`, {
      method: "POST",
    });
  },

  getK8sState(): Promise<K8sClusterState> {
    return requestJson<K8sClusterState>("/api/sentinel/execution/k8s/state");
  },

  // --- Phase 5: Postmortems & Intelligence ---

  listPostmortems(): Promise<PostmortemRecord[]> {
    return requestJson<PostmortemRecord[]>("/api/sentinel/postmortems");
  },

  generatePostmortem(incidentId: string): Promise<PostmortemRecord> {
    return requestJson<PostmortemRecord>(`/api/sentinel/incidents/${incidentId}/postmortem`, {
      method: "POST",
    });
  },

  getPostmortemAnalytics(): Promise<PostmortemAnalytics> {
    return requestJson<PostmortemAnalytics>("/api/sentinel/postmortems/analytics");
  },

  postmortemExportUrl(incidentId: string, format: "md" | "pdf"): string {
    return `${API_BASE}/api/sentinel/incidents/${incidentId}/postmortem/export?format=${format}`;
  },

  // --- Phase 3: Integrations ---

  getIntegrationsStatus(): Promise<IntegrationsStatusResponse> {
    return requestJson<IntegrationsStatusResponse>("/api/sentinel/integrations/status");
  },

  subscribeIncidentStream(
    incidentId: string,
    onEvent: (envelope: StreamEventEnvelope) => void,
    onError?: (err: Event) => void
  ): () => void {
    if (typeof EventSource === "undefined") {
      return () => {};
    }
    const es = new EventSource(`${API_BASE}/api/sentinel/incidents/${incidentId}/stream`);
    const eventTypes = [
      "investigation_started",
      "tool_call_started",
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
      "heartbeat",
    ];
    for (const evType of eventTypes) {
      es.addEventListener(evType, (msg: Event) => {
        const messageEvent = msg as MessageEvent<string>;
        if (!messageEvent.data) return;
        try {
          const parsed = JSON.parse(messageEvent.data) as StreamEventEnvelope;
          onEvent(parsed);
        } catch {
          // Ignore malformed event payloads safely
        }
      });
    }
    es.onerror = (err: Event) => {
      if (onError) onError(err);
    };
    return () => {
      es.close();
    };
  },
};
