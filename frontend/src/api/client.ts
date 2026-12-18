import {
  STATIC_AUTH_SESSION,
  STATIC_AWS_STATUS,
  STATIC_BENCHMARK_REPORT,
  STATIC_CHAOS_STATUS,
  STATIC_CLOUDWATCH,
  STATIC_DEMO_SCENARIOS,
  STATIC_DYNAMODB,
  STATIC_EVAL_REPORT,
  STATIC_EXECUTIONS,
  STATIC_IAM,
  STATIC_INCIDENT_DETAILS,
  STATIC_INCIDENTS,
  STATIC_INTEGRATIONS,
  STATIC_K8S_STATE,
  STATIC_PM_ANALYTICS,
  STATIC_POSTMORTEMS,
  STATIC_PRS,
  STATIC_REMEDIATIONS,
  STATIC_S3_OBJECTS,
  STATIC_SNS_STATUS,
  STATIC_SQS_STATUS,
  simulateStaticAwsPipeline,
  simulateStaticLambdaInvoke,
} from "../data/staticDemo";
import type {
  ApprovalDecisionRequest,
  AuthSessionStatus,
  AWSCloudWatchResponse,
  AWSDlqSimResponse,
  AWSDynamoDBResponse,
  AWSIAMResponse,
  AWSLambdaInvokeResponse,
  AWSLambdaStatusResponse,
  AWSPipelineRunResponse,
  AWSS3ObjectsResponse,
  AWSSNSStatusResponse,
  AWSSQSStatusResponse,
  AWSStatusResponse,
  BenchmarkReport,
  ChaosStatusResponse,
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
  StreamEventEnvelope,
} from "../types/api";

const API_BASE = ((import.meta.env.VITE_API_BASE as string | undefined) ?? "").replace(/\/+$/, "");
const AWS_LIVE_ENABLED =
  String(import.meta.env.VITE_AWS_LIVE ?? "").toLowerCase() === "true";
const FORCE_STATIC_DEMO =
  String(import.meta.env.VITE_STATIC_DEMO ?? "").toLowerCase() === "true";
const AWS_API_PREFIX = AWS_LIVE_ENABLED ? "/api/aws" : "/api/sentinel/aws";

let staticFallbackEngaged = FORCE_STATIC_DEMO;

export function isStaticDemoActive(): boolean {
  return staticFallbackEngaged;
}

export function isAwsLiveMode(): boolean {
  return AWS_LIVE_ENABLED;
}

async function requestAwsLiveOrLocal<T>(
  subPath: string,
  fallback: () => T,
  init?: RequestInit
): Promise<T> {
  const path = `${AWS_API_PREFIX}${subPath}`;
  if (AWS_LIVE_ENABLED) {
    // Strictly never fall back to LocalStack or static fixtures in LIVE AWS mode.
    return requestJson<T>(path, init);
  }
  return requestWithStaticFallback<T>(path, fallback, init);
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(`${API_BASE}${url}`, {
    credentials: "include",
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    ...init,
  });
  if (!resp.ok) {
    const text = await resp.text().catch(() => resp.statusText);
    throw new Error(`HTTP ${resp.status}: ${text}`);
  }
  const ctype = resp.headers.get("content-type") ?? "";
  if (ctype.includes("text/html")) {
    throw new Error("HTML SPA fallback received instead of API JSON");
  }
  return (await resp.json()) as T;
}

async function requestWithStaticFallback<T>(
  url: string,
  fallback: () => T,
  init?: RequestInit
): Promise<T> {
  if (FORCE_STATIC_DEMO || (staticFallbackEngaged && !API_BASE)) {
    staticFallbackEngaged = true;
    return fallback();
  }
  try {
    return await requestJson<T>(url, init);
  } catch (err) {
    if (!API_BASE) {
      staticFallbackEngaged = true;
      return fallback();
    }
    throw err;
  }
}

export const sentinelApi = {
  getAuthSession(): Promise<AuthSessionStatus> {
    return requestWithStaticFallback<AuthSessionStatus>(
      "/api/sentinel/auth/session",
      () => STATIC_AUTH_SESSION
    );
  },

  loginOperator(token: string, actor = "sre-operator"): Promise<AuthSessionStatus> {
    return requestJson<AuthSessionStatus>("/api/sentinel/auth/login", {
      method: "POST",
      body: JSON.stringify({ token, actor }),
    });
  },

  logoutOperator(): Promise<{ status: string }> {
    return requestJson<{ status: string }>("/api/sentinel/auth/logout", {
      method: "POST",
    });
  },

  getDemoScenarios(): Promise<DemoScenarioSpec[]> {
    return requestWithStaticFallback<DemoScenarioSpec[]>(
      "/api/sentinel/demo/scenarios",
      () => STATIC_DEMO_SCENARIOS
    );
  },

  triggerDemoScenario(scenarioId: string): Promise<{
    status: string;
    incident_id: string;
    scenario_id: string;
    is_simulated: boolean;
  }> {
    return requestWithStaticFallback(
      `/api/sentinel/demo/incidents/${encodeURIComponent(scenarioId)}/trigger`,
      () => ({
        status: "accepted",
        incident_id:
          scenarioId === "demo-picoblocks-ts" ? "demo-picoblocks-ts" : "demo-db-pool",
        scenario_id: scenarioId,
        is_simulated: true,
      }),
      { method: "POST" }
    );
  },

  generateDemoPostmortem(incidentId: string): Promise<PostmortemRecord> {
    return requestWithStaticFallback<PostmortemRecord>(
      `/api/sentinel/demo/incidents/${encodeURIComponent(incidentId)}/postmortem`,
      () => STATIC_POSTMORTEMS[0],
      { method: "POST" }
    );
  },

  getChaosStatus(): Promise<ChaosStatusResponse> {
    return requestWithStaticFallback<ChaosStatusResponse>(
      "/api/gateway/chaos/status",
      () => STATIC_CHAOS_STATUS
    );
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
    return requestWithStaticFallback<IncidentSummary[]>(
      `/api/sentinel/incidents?limit=${limit}`,
      () => STATIC_INCIDENTS
    );
  },

  getIncident(incidentId: string): Promise<IncidentDetailResponse> {
    return requestWithStaticFallback<IncidentDetailResponse>(
      `/api/sentinel/incidents/${incidentId}`,
      () => STATIC_INCIDENT_DETAILS[incidentId] ?? STATIC_INCIDENT_DETAILS["demo-db-pool"]
    );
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
    return requestWithStaticFallback<EvalReport>(
      "/api/sentinel/evals/latest",
      () => STATIC_EVAL_REPORT
    );
  },

  getBenchmarks(): Promise<BenchmarkReport> {
    return requestWithStaticFallback<BenchmarkReport>(
      "/api/sentinel/evals/benchmarks",
      () => STATIC_BENCHMARK_REPORT
    );
  },

  getBenchmarkHistory(): Promise<BenchmarkReport[]> {
    return requestWithStaticFallback<BenchmarkReport[]>(
      "/api/sentinel/evals/history",
      () => [STATIC_BENCHMARK_REPORT]
    );
  },

  // --- Phase 1 & 2: Remediation & GitHub Draft PRs ---

  listRemediations(incidentId?: string): Promise<RemediationProposal[]> {
    const qs = incidentId ? `?incident_id=${encodeURIComponent(incidentId)}` : "";
    return requestWithStaticFallback<RemediationProposal[]>(
      `/api/sentinel/remediations${qs}`,
      () => STATIC_REMEDIATIONS
    );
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
    return requestWithStaticFallback<GitHubPRRecord[]>(
      `/api/sentinel/github/prs${qs}`,
      () => STATIC_PRS
    );
  },

  // --- Phase 4: Approval-Gated Execution Center ---

  listExecutions(incidentId?: string): Promise<ExecutionRecord[]> {
    const qs = incidentId ? `?incident_id=${encodeURIComponent(incidentId)}` : "";
    return requestWithStaticFallback<ExecutionRecord[]>(
      `/api/sentinel/executions${qs}`,
      () => STATIC_EXECUTIONS
    );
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
    return requestWithStaticFallback<K8sClusterState>(
      "/api/sentinel/execution/k8s/state",
      () => STATIC_K8S_STATE
    );
  },

  // --- Phase 5: Postmortems & Intelligence ---

  listPostmortems(): Promise<PostmortemRecord[]> {
    return requestWithStaticFallback<PostmortemRecord[]>(
      "/api/sentinel/postmortems",
      () => STATIC_POSTMORTEMS
    );
  },

  generatePostmortem(incidentId: string): Promise<PostmortemRecord> {
    return requestJson<PostmortemRecord>(`/api/sentinel/incidents/${incidentId}/postmortem`, {
      method: "POST",
    });
  },

  getPostmortemAnalytics(): Promise<PostmortemAnalytics> {
    return requestWithStaticFallback<PostmortemAnalytics>(
      "/api/sentinel/postmortems/analytics",
      () => STATIC_PM_ANALYTICS
    );
  },

  postmortemExportUrl(incidentId: string, format: "md" | "pdf"): string {
    return `${API_BASE}/api/sentinel/incidents/${incidentId}/postmortem/export?format=${format}`;
  },

  // --- Phase 3: Integrations ---

  getIntegrationsStatus(): Promise<IntegrationsStatusResponse> {
    return requestWithStaticFallback<IntegrationsStatusResponse>(
      "/api/sentinel/integrations/status",
      () => STATIC_INTEGRATIONS
    );
  },

  // --- Live AWS & LocalStack Integration APIs ---

  getAwsStatus(): Promise<AWSStatusResponse> {
    return requestAwsLiveOrLocal<AWSStatusResponse>("/status", () => STATIC_AWS_STATUS);
  },

  runAwsPipeline(scenarioId: string): Promise<AWSPipelineRunResponse> {
    return requestAwsLiveOrLocal<AWSPipelineRunResponse>(
      "/pipeline/run",
      () => simulateStaticAwsPipeline(scenarioId),
      { method: "POST", body: JSON.stringify({ scenario_id: scenarioId }) }
    );
  },

  getAwsS3Objects(prefix = ""): Promise<AWSS3ObjectsResponse> {
    const qs = prefix ? `?prefix=${encodeURIComponent(prefix)}` : "";
    return requestAwsLiveOrLocal<AWSS3ObjectsResponse>(`/s3/objects${qs}`, () => STATIC_S3_OBJECTS);
  },

  getAwsS3Object(key: string): Promise<{ key: string; content: string; content_type: string }> {
    return requestAwsLiveOrLocal(`/s3/object?key=${encodeURIComponent(key)}`, () => ({
      key,
      content_type: "application/json",
      content: JSON.stringify(
        {
          key,
          note: "Static demo snapshot — live AWS or LocalStack stores actual S3 object payloads.",
        },
        null,
        2
      ),
    }));
  },

  getAwsSqsStatus(): Promise<AWSSQSStatusResponse> {
    return requestAwsLiveOrLocal<AWSSQSStatusResponse>("/sqs/status", () => STATIC_SQS_STATUS);
  },

  simulateAwsDlq(): Promise<AWSDlqSimResponse> {
    return requestAwsLiveOrLocal<AWSDlqSimResponse>(
      "/sqs/simulate-dlq",
      () => ({
        mode: "static_demo",
        source_queue: "sentinel-incident-queue-dlq-demo",
        dlq_name: "sentinel-incident-dlq-demo",
        published_message_id: "msg-dlq-static-1",
        delivery_attempts: 2,
        moved_to_dlq: true,
        dlq_message_count: 1,
      }),
      { method: "POST" }
    );
  },

  getAwsSnsStatus(): Promise<AWSSNSStatusResponse> {
    return requestAwsLiveOrLocal<AWSSNSStatusResponse>("/sns/status", () => STATIC_SNS_STATUS);
  },

  getAwsLambdaStatus(): Promise<AWSLambdaStatusResponse> {
    return requestAwsLiveOrLocal<AWSLambdaStatusResponse>("/lambda/status", () => ({
      mode: "static_demo",
      functions: [
        {
          function_name: "sentinel-incident-normalizer",
          function_arn: "arn:aws:lambda:us-east-1:000000000000:function:sentinel-incident-normalizer",
          runtime: "python3.12",
          handler: "lambda_normalizer.handler",
          state: "Active",
          memory_size: 128,
          timeout: 15,
          last_modified: "2026-12-08T00:00:00Z",
          architectures: ["x86_64"],
        },
      ],
    }));
  },

  invokeAwsLambda(scenarioId: string, forceError = false): Promise<AWSLambdaInvokeResponse> {
    return requestAwsLiveOrLocal<AWSLambdaInvokeResponse>(
      "/lambda/invoke",
      () => simulateStaticLambdaInvoke(scenarioId, forceError),
      { method: "POST", body: JSON.stringify({ scenario_id: scenarioId, force_error: forceError }) }
    );
  },

  getAwsDynamoDb(service = ""): Promise<AWSDynamoDBResponse> {
    const qs = service ? `?service=${encodeURIComponent(service)}` : "";
    return requestAwsLiveOrLocal<AWSDynamoDBResponse>(
      `/dynamodb/incidents${qs}`,
      () => STATIC_DYNAMODB
    );
  },

  getAwsIamPolicies(): Promise<AWSIAMResponse> {
    return requestAwsLiveOrLocal<AWSIAMResponse>("/iam/policies", () => STATIC_IAM);
  },

  getAwsCloudWatch(): Promise<AWSCloudWatchResponse> {
    return requestAwsLiveOrLocal<AWSCloudWatchResponse>(
      "/cloudwatch/telemetry",
      () => STATIC_CLOUDWATCH
    );
  },

  subscribeIncidentStream(
    incidentId: string,
    onEvent: (envelope: StreamEventEnvelope) => void,
    onError?: (err: Event) => void
  ): () => void {
    if (FORCE_STATIC_DEMO || staticFallbackEngaged || typeof EventSource === "undefined") {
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
        try {
          const parsed = JSON.parse(messageEvent.data) as StreamEventEnvelope;
          onEvent(parsed);
        } catch {
          // ignore malformed heartbeat chunk
        }
      });
    }
    es.onerror = (ev: Event) => {
      onError?.(ev);
    };
    return () => {
      es.close();
    };
  },
};
