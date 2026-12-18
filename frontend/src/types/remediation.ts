import type { RootCauseCategory, SeverityLevel } from "./core";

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
  repo_full_name?: string;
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
  repo_full_name?: string;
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
