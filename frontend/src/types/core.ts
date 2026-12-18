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
  source_type?: "alertmanager" | "test_runner";
  is_simulated?: boolean;
  demo_scenario_id?: string | null;
  repo_full_name?: string;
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
  source_type?: "alertmanager" | "test_runner";
  is_simulated?: boolean;
  demo_scenario_id?: string | null;
  repo_full_name?: string;
  created_at: string;
  updated_at: string;
}

export interface DemoScenarioSpec {
  scenario_id: string;
  title: string;
  service: string;
  severity: SeverityLevel;
  root_cause_category: RootCauseCategory;
  source_type: "alertmanager" | "test_runner";
  description: string;
}

export interface AuthSessionStatus {
  authenticated: boolean;
  role: "operator" | "public_demo";
  actor: string;
  demo_mode: boolean;
  auth_enforced: boolean;
  operator_login_enabled: boolean;
  environment: string;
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
