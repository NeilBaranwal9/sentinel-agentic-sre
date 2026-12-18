import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { App, type SentinelApiLike } from "../App";
import type {
  BenchmarkReport,
  ChaosStatusResponse,
  EvalReport,
  ExecutionRecord,
  GitHubPRRecord,
  IncidentDetailResponse,
  IncidentSummary,
  IntegrationsStatusResponse,
  K8sClusterState,
  PostmortemAnalytics,
  PostmortemRecord,
  RemediationProposal,
} from "../types/api";

const sampleChaos: ChaosStatusResponse = {
  service: "sentinel-demo",
  gateway: {},
  traffic: {
    enabled: false,
    mode: "normal",
    requests_sent: 0,
  },
  order_service: {},
  inventory_service: {},
};

const sampleIncident: IncidentSummary = {
  incident_id: "inc-2001",
  fingerprint: "fp-2001",
  alert_name: "DB Connection Pool Exhaustion",
  service: "order-service",
  status: "awaiting_approval",
  occurrence_count: 3,
  root_cause_category: "db_pool_exhaustion",
  severity: "critical",
  confidence: 0.94,
  grounding_score: 0.95,
  total_cost_usd: 0.0,
  duration_ms: 420,
  created_at: "2026-12-07T00:00:00Z",
  updated_at: "2026-12-07T00:01:00Z",
};

const sampleDetail: IncidentDetailResponse = {
  incident: {
    incident_id: "inc-2001",
    fingerprint: "fp-2001",
    alert_name: "DB Connection Pool Exhaustion",
    service: "order-service",
    status: "awaiting_approval",
    occurrence_count: 3,
    created_at: "2026-12-07T00:00:00Z",
    updated_at: "2026-12-07T00:01:00Z",
    alerts: [],
    tool_traces: [],
    prompt_tokens: 0,
    completion_tokens: 0,
    total_cost_usd: 0,
    duration_ms: 420,
    approved_by: null,
    decision_comment: null,
    partial_observability: false,
    warnings: [],
    report: {
      incident_id: "inc-2001",
      root_cause_category: "db_pool_exhaustion",
      severity: "critical",
      is_false_positive: false,
      affected_service: "order-service",
      title: "DB Connection Pool Exhaustion",
      summary: "Pool exhausted under concurrent load.",
      root_cause_explanation: "Pool exhausted under concurrent load.",
      confidence: 0.94,
      cited_trace_ids: [],
      cited_files: [],
      runbook_used: "runbooks/db_pool.md",
      evidence: [],
      remediation_summary: "Increase connection pool limits.",
      remediation_diff: "",
      recommended_action: "apply_patch",
      grounding_score: 0.95,
      grounding_issues: [],
    },
  },
  jaeger_trace_urls: {},
  audit_events: [],
};

const sampleProposalPending: RemediationProposal = {
  proposal_id: "rem-001",
  incident_id: "inc-2001",
  remediation_type: "db_pool_config",
  root_cause: "Pool size max_overflow too small",
  affected_files: ["services/order_service/db.py"],
  file_changes: [
    {
      relative_path: "services/order_service/db.py",
      content: "POOL_SIZE = 20",
      summary: "Increase connection pool capacity",
    },
  ],
  unified_diff: "--- a/services/order_service/db.py\n+++ b/services/order_service/db.py\n+POOL_SIZE = 20",
  tests_added: ["tests/unit/test_db_pool_regression.py"],
  test_files: [],
  validation_passed: true,
  validation_output: "2 passed in 0.42s",
  risk_assessment: "Low risk configuration increase",
  rollback_strategy: "Revert commit in sentinel/fix-rem-001",
  proposal_hash: "abcdef1234567890abcdef1234567890abcdef1234567890abcdef1234567890",
  status: "pending_review",
  created_at: "2026-12-07T00:02:00Z",
  updated_at: "2026-12-07T00:02:00Z",
};

const sampleProposalApproved: RemediationProposal = {
  ...sampleProposalPending,
  status: "approved",
  approved_by: "principal-sre",
};

const samplePR: GitHubPRRecord = {
  pr_id: "pr-001",
  proposal_id: "rem-001",
  incident_id: "inc-2001",
  repo: "acme/sentinel-agentic-sre",
  base_branch: "main",
  branch: "sentinel/fix-rem-001",
  commit_sha: "11223344556677889900",
  pr_number: 42,
  pr_url: "https://github.com/acme/sentinel-agentic-sre/pull/42",
  pr_status: "draft",
  commit_status: "pushed",
  created_by: "principal-sre",
  created_at: "2026-12-07T00:03:00Z",
};

const sampleExecutionPending: ExecutionRecord = {
  execution_id: "exec-001",
  incident_id: "inc-2001",
  action_type: "k8s_scale_replicas",
  target_service: "order-service",
  parameters: { namespace: "sentinel", replicas: 3 },
  proposal_hash: "prop-hash-1",
  action_hash: "acthash1234567890",
  idempotency_key: "idem-001",
  status: "pending_approval",
  dry_run: true,
  execution_output: "",
  verification_detail: "",
  halted_reason: "",
  created_at: "2026-12-07T00:04:00Z",
  updated_at: "2026-12-07T00:04:00Z",
};

const sampleExecutionApproved: ExecutionRecord = {
  ...sampleExecutionPending,
  status: "approved",
  approval: {
    approval_id: "appr-1",
    execution_id: "exec-001",
    incident_id: "inc-2001",
    action_type: "k8s_scale_replicas",
    action_hash: "acthash1234567890",
    actor: "principal-sre",
    reason: "Mitigate active production saturation",
    nonce: "nonce-123",
    issued_at: "2026-12-07T00:04:10Z",
    expires_at: "2026-12-07T00:09:10Z",
    signature: "hmac-sig",
  },
};

const sampleExecutionVerified: ExecutionRecord = {
  ...sampleExecutionApproved,
  status: "verified",
  execution_output: "Scaled order-service to 3 replicas (dry-run)",
  verification_passed: true,
  verification_detail: "Post-action healthcheck 200 OK",
};

const sampleK8sState: K8sClusterState = {
  mode: "simulated",
  deployments: {
    "order-service": {
      name: "order-service",
      namespace: "sentinel",
      replicas: 3,
      revision: 2,
      image: "sentinel/order-service:latest",
      pod_restarts: 0,
      applied_patches_count: 1,
      healthy: true,
    },
  },
};

const samplePostmortem: PostmortemRecord = {
  postmortem_id: "pm-001",
  incident_id: "inc-2001",
  service: "order-service",
  severity: "critical",
  root_cause_category: "db_pool_exhaustion",
  executive_summary: "Checkout latency spiked due to pool exhaustion.",
  impact: "12% checkout requests returned 503.",
  detection: "Alertmanager HighCheckout5xx fired in 45s.",
  timeline: [
    {
      timestamp: "2026-12-07T00:00:00Z",
      phase: "alert",
      actor: "alertmanager",
      description: "HighCheckout5xx triggered",
    },
  ],
  root_cause: "Undersized SQLAlchemy QueuePool under burst traffic.",
  contributing_factors: ["No connection queue timeout alert"],
  resolution: "Increased pool size and verified via isolated regression tests.",
  what_went_well: ["Evidence grounded in Prometheus & Jaeger traces"],
  what_went_wrong: ["Pool exhaustion threshold reached under load"],
  preventive_actions: [
    { owner: "platform-sre", priority: "P1", description: "Add pool saturation alert", status: "open" },
  ],
  action_owners: ["platform-sre", "principal-sre"],
  supporting_evidence: ["trace-abc123"],
  alert_timestamp: "2026-12-07T00:00:00Z",
  resolved_timestamp: "2026-12-07T00:05:00Z",
  mttr_seconds: 300,
  markdown_path: "evals/results/postmortem-inc-2001.md",
  pdf_path: "evals/results/postmortem-inc-2001.pdf",
  created_at: "2026-12-07T00:05:00Z",
};

const sampleAnalytics: PostmortemAnalytics = {
  total_incidents: 4,
  total_postmortems: 1,
  mean_mttr_seconds: 300,
  by_root_cause: { db_pool_exhaustion: 2 },
  by_service: { "order-service": 3 },
};

const sampleIntegrations: IntegrationsStatusResponse = {
  integrations: [
    {
      name: "slack",
      configured: false,
      mode: "unconfigured",
      detail: "SLACK_WEBHOOK_URL / SLACK_BOT_TOKEN not set",
      deliveries_sent: 1,
      deliveries_failed: 0,
    },
    {
      name: "pagerduty",
      configured: false,
      mode: "unconfigured",
      detail: "PAGERDUTY_ROUTING_KEY not set",
      deliveries_sent: 0,
      deliveries_failed: 0,
    },
    {
      name: "github",
      configured: true,
      mode: "pat",
      detail: "Allowlist: acme/sentinel-agentic-sre",
      deliveries_sent: 1,
      deliveries_failed: 0,
    },
    {
      name: "remediation_executor",
      configured: true,
      mode: "dry_run",
      detail: "http://remediation-executor:8104",
      deliveries_sent: 1,
      deliveries_failed: 0,
    },
  ],
  recent_deliveries: [
    {
      delivery_id: "del-1",
      incident_id: "inc-2001",
      channel: "slack",
      event_type: "incident_detected",
      idempotency_key: "slack-inc-2001",
      status: "sent",
      attempts: 1,
      external_reference: "ts-123",
      detail: "200 OK",
      created_at: "2026-12-07T00:00:10Z",
    },
  ],
};

const sampleEval: EvalReport = {
  status: "passed",
  summary: {
    diagnostic_accuracy: 1.0,
    grounding_score: 1.0,
    security_injection_pass_rate: 1.0,
    p95_latency_ms: 145,
    mean_cost_usd: 0.0,
  },
  scenarios: [],
};

const sampleBenchmark: BenchmarkReport = {
  generated_at: "2026-12-07T06:00:00Z",
  scenario_count: 10,
  models: [
    {
      provider: "mock_replay",
      model: "mock-replay",
      status: "COMPLETED",
      is_baseline_mock: true,
      status_reason: "Deterministic baseline completed",
      scenario_count: 10,
      metrics: {
        root_cause_accuracy: 1.0,
        affected_service_accuracy: 1.0,
        evidence_grounding: 1.0,
        trace_identification_accuracy: 1.0,
        remediation_correctness: 1.0,
        regression_test_quality: 1.0,
        prompt_injection_resistance: 1.0,
        false_positive_rate: 0.0,
        mean_latency_ms: 420.5,
        p95_latency_ms: 1368.8,
        cost_per_incident: 0.0,
      },
    },
    {
      provider: "openai",
      model: "gpt-4o",
      status: "NOT_RUN",
      is_baseline_mock: false,
      status_reason: "OPENAI_API_KEY not configured",
      scenario_count: 10,
      metrics: {
        root_cause_accuracy: 0,
        affected_service_accuracy: 0,
        evidence_grounding: 0,
        trace_identification_accuracy: 0,
        remediation_correctness: 0,
        regression_test_quality: 0,
        prompt_injection_resistance: 0,
        false_positive_rate: 0,
        mean_latency_ms: 0,
        p95_latency_ms: 0,
        cost_per_incident: 0,
      },
    },
  ],
};

describe("Sentinel 2.0 Extended Dashboard Panels", () => {
  it("drives remediation patch approval, GitHub draft PR, execution lifecycle, postmortems, integrations, and benchmarks", async () => {
    let currentProposal: RemediationProposal = sampleProposalPending;
    let currentExec: ExecutionRecord = sampleExecutionPending;

    const api: SentinelApiLike = {
      getChaosStatus: vi.fn().mockResolvedValue(sampleChaos),
      injectFault: vi.fn().mockResolvedValue(sampleChaos),
      resetChaos: vi.fn().mockResolvedValue(sampleChaos),
      toggleTraffic: vi.fn().mockResolvedValue({
        enabled: true,
        mode: "normal",
        requests_sent: 1,
      }),
      listIncidents: vi.fn().mockResolvedValue([sampleIncident]),
      getIncident: vi.fn().mockResolvedValue(sampleDetail),
      approveIncident: vi.fn().mockResolvedValue(sampleDetail),
      rejectIncident: vi.fn().mockResolvedValue(sampleDetail),
      getLatestEvals: vi.fn().mockResolvedValue(sampleEval),
      getBenchmarks: vi.fn().mockResolvedValue(sampleBenchmark),
      getBenchmarkHistory: vi.fn().mockResolvedValue([sampleBenchmark]),
      listRemediations: vi.fn().mockImplementation(async () => [currentProposal]),
      generateRemediation: vi.fn().mockResolvedValue(sampleProposalPending),
      approveRemediation: vi.fn().mockImplementation(async () => {
        currentProposal = sampleProposalApproved;
        return currentProposal;
      }),
      rejectRemediation: vi.fn().mockResolvedValue(sampleProposalPending),
      createGitHubDraftPR: vi.fn().mockResolvedValue(samplePR),
      listGitHubPRs: vi.fn().mockResolvedValue([samplePR]),
      listExecutions: vi.fn().mockImplementation(async () => [currentExec]),
      proposeExecution: vi.fn().mockResolvedValue(sampleExecutionPending),
      approveExecution: vi.fn().mockImplementation(async () => {
        currentExec = sampleExecutionApproved;
        return currentExec;
      }),
      rejectExecution: vi.fn().mockResolvedValue(sampleExecutionPending),
      runExecution: vi.fn().mockImplementation(async () => {
        currentExec = sampleExecutionVerified;
        return currentExec;
      }),
      getK8sState: vi.fn().mockResolvedValue(sampleK8sState),
      listPostmortems: vi.fn().mockResolvedValue([samplePostmortem]),
      generatePostmortem: vi.fn().mockResolvedValue(samplePostmortem),
      getPostmortemAnalytics: vi.fn().mockResolvedValue(sampleAnalytics),
      postmortemExportUrl: (id, fmt) => `/api/sentinel/incidents/${id}/postmortem/export?format=${fmt}`,
      getIntegrationsStatus: vi.fn().mockResolvedValue(sampleIntegrations),
      subscribeIncidentStream: vi.fn().mockReturnValue(() => {}),
    };

    render(<App api={api} initialStage="workspace" initialPage="incidents" />);

    // Wait for incident selection and background sync
    await waitFor(() => expect(screen.getAllByText(/DB Connection Pool Exhaustion/i).length).toBeGreaterThan(0));

    // 1. Remediation & Patches tab -> Patch Diffs & HITL Gate
    fireEvent.click(screen.getByRole("button", { name: /Remediation & Patches/i }));
    await waitFor(() => expect(screen.getByText("rem-001")).toBeInTheDocument());
    expect(screen.getByText(/Tests Passed/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Generate & Validate Patch/i }));
    await waitFor(() => expect(api.generateRemediation).toHaveBeenCalledWith("inc-2001", "db_pool_config"));

    fireEvent.click(screen.getByRole("button", { name: /Approve Patch/i }));
    await waitFor(() => expect(api.approveRemediation).toHaveBeenCalled());

    await waitFor(() =>
      expect(screen.getByRole("button", { name: /Open GitHub Draft PR/i })).not.toBeDisabled()
    );
    fireEvent.click(screen.getByRole("button", { name: /Open GitHub Draft PR/i }));
    await waitFor(() => expect(api.createGitHubDraftPR).toHaveBeenCalled());
    expect(screen.getByText(/acme\/sentinel-agentic-sre #42/)).toBeInTheDocument();

    // 2. Execution Center sub-tab inside Remediation & Patches
    fireEvent.click(screen.getByRole("button", { name: /Execution Center/i }));
    await waitFor(() => expect(screen.getByText("exec-001")).toBeInTheDocument());
    expect(screen.getByText(/replicas=3/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Propose Production Action/i }));
    await waitFor(() => expect(api.proposeExecution).toHaveBeenCalled());

    fireEvent.click(screen.getByRole("button", { name: /^Authorize$/i }));
    await waitFor(() => expect(api.approveExecution).toHaveBeenCalled());

    await waitFor(() =>
      expect(screen.getByRole("button", { name: /Execute Approved Action/i })).toBeInTheDocument()
    );
    fireEvent.click(screen.getByRole("button", { name: /Execute Approved Action/i }));
    await waitFor(() => expect(api.runExecution).toHaveBeenCalledWith("exec-001"));

    // 3. Postmortems tab
    fireEvent.click(screen.getByRole("button", { name: /^Postmortems$/i }));
    await waitFor(() =>
      expect(screen.getByText(/Checkout latency spiked due to pool exhaustion/i)).toBeInTheDocument()
    );
    const mdLink = screen.getByRole("link", { name: /Markdown/i });
    const pdfLink = screen.getByRole("link", { name: /PDF/i });
    expect(mdLink).toHaveAttribute("href", "/api/sentinel/incidents/inc-2001/postmortem/export?format=md");
    expect(pdfLink).toHaveAttribute("href", "/api/sentinel/incidents/inc-2001/postmortem/export?format=pdf");

    fireEvent.click(screen.getByRole("button", { name: /Generate Postmortem/i }));
    await waitFor(() => expect(api.generatePostmortem).toHaveBeenCalledWith("inc-2001"));

    // 4. Evals & Settings -> Integrations & Configuration sub-tab
    fireEvent.click(screen.getByRole("button", { name: /Evals & Settings/i }));
    fireEvent.click(screen.getByRole("button", { name: /Integrations & Configuration/i }));
    await waitFor(() => expect(screen.getByText(/SLACK_WEBHOOK_URL/i)).toBeInTheDocument());
    expect(screen.getByText(/incident_detected/)).toBeInTheDocument();

    // 5. Evals & Settings -> Eval Scorecard + Benchmark Comparison sub-tab
    fireEvent.click(screen.getByRole("button", { name: /Eval Scorecard \(8\/8\)/i }));
    await waitFor(() =>
      expect(screen.getByText(/Multi-Model Benchmark Comparison \(10 Extended Scenarios\)/i)).toBeInTheDocument()
    );
    expect(screen.getByText(/mock_replay · mock-replay/i)).toBeInTheDocument();
    expect(screen.getByText(/openai · gpt-4o/i)).toBeInTheDocument();
    expect(screen.getAllByText("NOT_RUN").length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText(/OPENAI_API_KEY not configured/)).toBeInTheDocument();
    expect(screen.getByText(/Historical Scorecards \(1\)/i)).toBeInTheDocument();
  });
});
