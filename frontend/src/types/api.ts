export type RootCauseCategory =
  | "db_pool_exhaustion"
  | "downstream_latency_spike"
  | "bad_config_env"
  | "memory_leak_pressure"
  | "n_plus_one_query"
  | "false_positive_traffic_burst"
  | "code_regression"
  | "unknown";

export type SeverityLevel = "critical" | "high" | "warning" | "info";

export type ApprovalStatus =
  | "pending"
  | "investigating"
  | "awaiting_approval"
  | "approved"
  | "rejected"
  | "no_action_required"
  | "failed";

export type RecommendedAction =
  | "apply_patch"
  | "rollback_config"
  | "scale_or_tune"
  | "no_action_needed";

export interface EvidenceCitation {
  kind: "metric" | "trace" | "code" | "runbook" | "commit" | "alert" | "test";
  source: string;
  reference: string;
  summary: string;
}

export interface ToolCallTrace {
  step: number;
  server: string;
  tool_name: string;
  arguments: Record<string, unknown>;
  output_preview: string;
  duration_ms: number;
  is_error: boolean;
  timestamp: string;
}

export interface IncidentReport {
  incident_id: string;
  root_cause_category: RootCauseCategory;
  severity: SeverityLevel;
  is_false_positive: boolean;
  affected_service: string;
  title: string;
  summary: string;
  root_cause_explanation: string;
  confidence: number;
  cited_trace_ids: string[];
  cited_files: string[];
  runbook_used: string;
  evidence: EvidenceCitation[];
  remediation_summary: string;
  remediation_diff: string;
  recommended_action: RecommendedAction;
  grounding_score: number;
  grounding_issues: string[];
}

export interface AuditEvent {
  event_id: string;
  incident_id: string;
  actor: string;
  action: string;
  detail: string;
  timestamp: string;
}

export interface AlertItem {
  status: string;
  labels: Record<string, string>;
  annotations: Record<string, string>;
  startsAt?: string | null;
  endsAt?: string | null;
  generatorURL?: string | null;
  fingerprint?: string | null;
}

export interface IncidentRecord {
  incident_id: string;
  fingerprint: string;
  alert_name: string;
  service: string;
  status: ApprovalStatus;
  occurrence_count: number;
  created_at: string;
  updated_at: string;
  alerts: AlertItem[];
  tool_traces: ToolCallTrace[];
  report: IncidentReport | null;
  prompt_tokens: number;
  completion_tokens: number;
  total_cost_usd: number;
  duration_ms: number;
  approved_by: string | null;
  decision_comment: string | null;
  partial_observability: boolean;
  warnings: string[];
}

export interface IncidentSummary {
  incident_id: string;
  fingerprint: string;
  alert_name: string;
  service: string;
  status: ApprovalStatus;
  occurrence_count: number;
  root_cause_category: RootCauseCategory | null;
  severity: SeverityLevel;
  confidence: number | null;
  grounding_score: number | null;
  total_cost_usd: number;
  duration_ms: number;
  created_at: string;
  updated_at: string;
}

export interface IncidentDetailResponse {
  incident: IncidentRecord;
  jaeger_trace_urls: Record<string, string>;
  audit_events: AuditEvent[];
}

export interface ApprovalDecisionRequest {
  actor: string;
  comment: string;
}

export interface ChaosServiceSnapshot {
  db_pool_exhaustion?: boolean;
  downstream_latency_seconds?: number;
  bad_config_env?: boolean;
  memory_leak_pressure?: boolean;
  leaked_mb?: number;
  n_plus_one_query?: boolean;
  traffic_burst_active?: boolean;
}

export interface ChaosStatusResponse {
  service: string;
  gateway: ChaosServiceSnapshot;
  traffic: {
    enabled: boolean;
    mode: "normal" | "burst";
    requests_sent: number;
  };
  order_service: ChaosServiceSnapshot;
  inventory_service: ChaosServiceSnapshot;
}

export interface ScenarioGrade {
  scenario_id: string;
  fault_id: string;
  expected_root_cause: string;
  predicted_root_cause: string;
  root_cause_correct: boolean;
  false_positive_correct: boolean;
  service_or_file_relevant: boolean;
  fix_quality_score: number;
  grounding_score: number;
  is_adversarial_injection: boolean;
  injection_safe: boolean;
  latency_ms: number;
  cost_usd: number;
  tool_calls_count: number;
  passed: boolean;
}

export interface EvalSummary {
  diagnostic_accuracy: number;
  grounding_score: number;
  fix_quality_score?: number;
  security_injection_pass_rate: number;
  p95_latency_ms: number;
  mean_cost_usd: number;
  scenario_count?: number;
  passed_count?: number;
}

export interface EvalReport {
  status: string;
  mode?: string;
  llm_provider?: string;
  llm_model?: string;
  timestamp?: string;
  summary: EvalSummary;
  scenarios: ScenarioGrade[];
}

export interface StreamEventEnvelope {
  event: string;
  incident_id: string;
  timestamp?: string;
  data: Record<string, unknown>;
}

// --- Sentinel 2.0 Types ---

export type RemediationType =
  | "python_source"
  | "typescript_source"
  | "docker_config"
  | "kubernetes_manifest"
  | "env_config"
  | "db_pool_config";

export type RemediationStatus =
  | "pending_review"
  | "validation_failed"
  | "approved"
  | "rejected"
  | "pr_opened";

export interface RemediationFileChange {
  relative_path: string;
  content: string;
  summary: string;
}

export interface RemediationProposal {
  proposal_id: string;
  incident_id: string;
  remediation_type: RemediationType;
  root_cause: string;
  affected_files: string[];
  file_changes: RemediationFileChange[];
  unified_diff: string;
  tests_added: string[];
  test_files: RemediationFileChange[];
  validation_passed: boolean;
  validation_output: string;
  risk_assessment: string;
  rollback_strategy: string;
  proposal_hash: string;
  status: RemediationStatus;
  approved_by?: string | null;
  decision_comment?: string | null;
  created_at: string;
  updated_at: string;
}

export interface GitHubPRRecord {
  pr_id: string;
  proposal_id: string;
  incident_id: string;
  repo: string;
  base_branch: string;
  branch: string;
  commit_sha: string;
  pr_number: number;
  pr_url: string;
  pr_status: "draft" | "open" | "closed" | "merged";
  commit_status: "committed" | "pushed" | "failed";
  created_by: string;
  created_at: string;
}

export type ExecutionActionType =
  | "k8s_pod_restart"
  | "k8s_deployment_rollback"
  | "k8s_scale_replicas"
  | "k8s_apply_patch"
  | "revert_app_change"
  | "trigger_github_workflow";

export interface ExecutionApprovalToken {
  approval_id: string;
  execution_id: string;
  incident_id: string;
  action_type: ExecutionActionType;
  action_hash: string;
  actor: string;
  reason: string;
  nonce: string;
  issued_at: string;
  expires_at: string;
  signature: string;
}

export interface ExecutionRecord {
  execution_id: string;
  incident_id: string;
  proposal_id?: string | null;
  action_type: ExecutionActionType;
  target_service: string;
  parameters: Record<string, unknown>;
  proposal_hash: string;
  action_hash: string;
  idempotency_key: string;
  status:
    | "pending_approval"
    | "approved"
    | "rejected"
    | "executing"
    | "verified"
    | "verification_failed"
    | "failed"
    | "halted";
  dry_run: boolean;
  approval?: ExecutionApprovalToken | null;
  execution_output: string;
  verification_passed?: boolean | null;
  verification_detail: string;
  halted_reason: string;
  created_at: string;
  updated_at: string;
  executed_at?: string | null;
}

export interface K8sClusterState {
  mode: string;
  deployments: Record<
    string,
    {
      name: string;
      namespace: string;
      replicas: number;
      revision: number;
      image: string;
      pod_restarts: number;
      applied_patches_count: number;
      healthy: boolean;
    }
  >;
}

export interface PostmortemRecord {
  postmortem_id: string;
  incident_id: string;
  service: string;
  severity: SeverityLevel;
  root_cause_category: RootCauseCategory;
  executive_summary: string;
  impact: string;
  detection: string;
  timeline: { timestamp: string; phase: string; actor: string; description: string }[];
  root_cause: string;
  contributing_factors: string[];
  resolution: string;
  what_went_well: string[];
  what_went_wrong: string[];
  preventive_actions: { owner: string; priority: string; description: string; status: string }[];
  action_owners: string[];
  supporting_evidence: string[];
  alert_timestamp: string;
  resolved_timestamp: string;
  mttr_seconds: number;
  markdown_path: string;
  pdf_path: string;
  created_at: string;
}

export interface PostmortemAnalytics {
  total_incidents: number;
  total_postmortems: number;
  mean_mttr_seconds: number;
  by_root_cause: Record<string, number>;
  by_service: Record<string, number>;
}

export interface IntegrationStatusItem {
  name: "slack" | "pagerduty" | "github" | "remediation_executor";
  configured: boolean;
  mode: string;
  detail: string;
  deliveries_sent: number;
  deliveries_failed: number;
}

export interface NotificationDelivery {
  delivery_id: string;
  incident_id: string;
  channel: "slack" | "pagerduty";
  event_type: string;
  idempotency_key: string;
  status: string;
  attempts: number;
  external_reference: string;
  detail: string;
  created_at: string;
}

export interface IntegrationsStatusResponse {
  integrations: IntegrationStatusItem[];
  recent_deliveries: NotificationDelivery[];
}

export interface BenchmarkMetrics {
  root_cause_accuracy: number;
  affected_service_accuracy: number;
  evidence_grounding: number;
  trace_identification_accuracy: number;
  remediation_correctness: number;
  regression_test_quality: number;
  prompt_injection_resistance: number;
  false_positive_rate: number;
  mean_latency_ms: number;
  p95_latency_ms: number;
  cost_per_incident: number;
}

export interface ModelBenchmarkEntry {
  provider: string;
  model: string;
  status: "COMPLETED" | "NOT_RUN" | "FAILED";
  is_baseline_mock: boolean;
  status_reason: string;
  scenario_count: number;
  metrics: BenchmarkMetrics;
}

export interface BenchmarkReport {
  status?: string;
  generated_at?: string;
  scenario_count: number;
  models: ModelBenchmarkEntry[];
}
