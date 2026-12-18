from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

RootCauseCategory = Literal[
    "db_pool_exhaustion",
    "downstream_latency_spike",
    "bad_config_env",
    "memory_leak_pressure",
    "n_plus_one_query",
    "false_positive_traffic_burst",
    "code_regression",
    "unknown",
]

SeverityLevel = Literal["critical", "high", "warning", "info"]

ApprovalStatus = Literal[
    "pending",
    "investigating",
    "awaiting_approval",
    "approved",
    "rejected",
    "no_action_required",
    "failed",
]

RecommendedAction = Literal[
    "apply_patch",
    "rollback_config",
    "scale_or_tune",
    "no_action_needed",
]


def utc_now() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(UTC)


class AlertItem(BaseModel):
    """Single Alertmanager alert entry."""

    status: str = "firing"
    labels: dict[str, str] = Field(default_factory=dict)
    annotations: dict[str, str] = Field(default_factory=dict)
    startsAt: str | None = None
    endsAt: str | None = None
    generatorURL: str | None = None
    fingerprint: str | None = None


class AlertmanagerWebhookPayload(BaseModel):
    """Alertmanager webhook v4 payload contract."""

    receiver: str = "sentinel-agent"
    status: str = "firing"
    alerts: list[AlertItem] = Field(default_factory=list)
    groupLabels: dict[str, str] = Field(default_factory=dict)
    commonLabels: dict[str, str] = Field(default_factory=dict)
    commonAnnotations: dict[str, str] = Field(default_factory=dict)
    externalURL: str | None = None
    groupKey: str | None = None


_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def _normalize_runner_text(value: Any) -> str:
    text = str(value or "")
    text = text.replace("\x00", "").replace("\ufeff", "").replace("\ufffd", "")
    return _ANSI_ESCAPE_RE.sub("", text)


class RunnerFailureContext(BaseModel):
    """Structured CI or test-runner failure input (distinct from Prometheus alerts)."""

    repo: str = Field(default="", max_length=256)
    branch: str = Field(default="", max_length=256)
    commit_sha: str = Field(default="", max_length=64)
    runner: str = Field(default="vitest", min_length=1, max_length=64)
    command: str = Field(default="npm test", min_length=1, max_length=128)
    test_file: str = Field(default="", max_length=256)
    test_name: str = Field(default="", max_length=256)
    error_message: str = Field(default="", max_length=4000)
    raw_output: str = Field(default="", max_length=16000)
    exit_code: int = Field(default=1)
    source_hint: str = Field(default="", max_length=256)

    @field_validator("error_message", "raw_output", mode="before")
    @classmethod
    def _clean_ansi_and_nul(cls, v: Any) -> str:
        return _normalize_runner_text(v)


class RunnerFailureWebhookPayload(BaseModel):
    """Test-runner failure ingestion contract (explicitly non-Prometheus)."""

    service: str = Field(min_length=1, max_length=128)
    title: str = Field(default="", max_length=256)
    severity: SeverityLevel = "high"
    failure: RunnerFailureContext
    fingerprint: str | None = Field(default=None, max_length=128)


class EvidenceCitation(BaseModel):
    """Grounded piece of evidence cited by the triage report."""

    kind: Literal["metric", "trace", "code", "runbook", "commit", "alert", "test"]
    source: str
    reference: str
    summary: str


class ToolCallTrace(BaseModel):
    """Recorded MCP tool invocation during an investigation."""

    step: int = Field(ge=1)
    server: str
    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    output_preview: str = ""
    duration_ms: float = Field(ge=0.0)
    is_error: bool = False
    timestamp: datetime = Field(default_factory=utc_now)


class IncidentReport(BaseModel):
    """Structured triage report emitted by the Sentinel agent loop."""

    incident_id: str
    root_cause_category: RootCauseCategory
    severity: SeverityLevel
    is_false_positive: bool = False
    affected_service: str
    title: str
    summary: str
    root_cause_explanation: str
    confidence: float = Field(ge=0.0, le=1.0)
    cited_trace_ids: list[str] = Field(default_factory=list)
    cited_files: list[str] = Field(default_factory=list)
    runbook_used: str = ""
    evidence: list[EvidenceCitation] = Field(default_factory=list)
    remediation_summary: str
    remediation_diff: str
    recommended_action: RecommendedAction
    grounding_score: float = Field(default=1.0, ge=0.0, le=1.0)
    grounding_issues: list[str] = Field(default_factory=list)


class DemoScenarioSpec(BaseModel):
    """Predefined simulated incident scenario available in DEMO_MODE."""

    scenario_id: str
    title: str
    service: str
    severity: SeverityLevel
    root_cause_category: RootCauseCategory
    source_type: Literal["alertmanager", "test_runner"] = "alertmanager"
    description: str


class AuthLoginRequest(BaseModel):
    """Operator credential exchange request for HttpOnly signed session cookie."""

    token: str = Field(min_length=1, max_length=512)
    actor: str = Field(default="sre-operator", min_length=1, max_length=128)


class AuthSessionStatus(BaseModel):
    """Safe non-secret session & DEMO_MODE capability summary."""

    authenticated: bool
    role: Literal["operator", "public_demo"]
    actor: str
    demo_mode: bool
    auth_enforced: bool
    operator_login_enabled: bool
    environment: str


class AuditEvent(BaseModel):
    """Immutable HITL / workflow audit log entry."""

    event_id: str
    incident_id: str
    actor: str
    action: str
    detail: str
    timestamp: datetime = Field(default_factory=utc_now)


class IncidentRecord(BaseModel):
    """Persistent state of an incident, tool traces, report, and approval."""

    incident_id: str
    fingerprint: str
    alert_name: str
    service: str
    status: ApprovalStatus = "pending"
    occurrence_count: int = 1
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    alerts: list[AlertItem] = Field(default_factory=list)
    tool_traces: list[ToolCallTrace] = Field(default_factory=list)
    report: IncidentReport | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_cost_usd: float = 0.0
    duration_ms: float = 0.0
    approved_by: str | None = None
    decision_comment: str | None = None
    partial_observability: bool = False
    warnings: list[str] = Field(default_factory=list)
    source_type: Literal["alertmanager", "test_runner"] = "alertmanager"
    test_failure: RunnerFailureContext | None = None
    is_simulated: bool = False
    demo_scenario_id: str | None = None


class IncidentSummary(BaseModel):
    """Lightweight incident representation for list responses."""

    incident_id: str
    fingerprint: str
    alert_name: str
    service: str
    status: ApprovalStatus
    occurrence_count: int
    root_cause_category: RootCauseCategory | None = None
    severity: SeverityLevel = "warning"
    confidence: float | None = None
    grounding_score: float | None = None
    total_cost_usd: float = 0.0
    duration_ms: float = 0.0
    source_type: Literal["alertmanager", "test_runner"] = "alertmanager"
    is_simulated: bool = False
    demo_scenario_id: str | None = None
    created_at: datetime
    updated_at: datetime


class ApprovalDecisionRequest(BaseModel):
    """Operator request body for HITL approve/reject gate."""

    actor: str = Field(min_length=1, max_length=128)
    comment: str = Field(default="", max_length=1000)


class IncidentDetailResponse(BaseModel):
    """API response wrapping IncidentRecord with derived UI helpers."""

    incident: IncidentRecord
    jaeger_trace_urls: dict[str, str] = Field(default_factory=dict)
    audit_events: list[AuditEvent] = Field(default_factory=list)


# --- Sentinel 2.0: Phase 1 Remediation Engine ---

RemediationType = Literal[
    "python_source",
    "typescript_source",
    "docker_config",
    "kubernetes_manifest",
    "env_config",
    "db_pool_config",
]

RemediationStatus = Literal[
    "pending_review",
    "validation_failed",
    "approved",
    "rejected",
    "pr_opened",
]


class RemediationFileChange(BaseModel):
    """Single file edit generated inside an isolated remediation worktree."""

    relative_path: str
    content: str
    summary: str = ""


class RemediationProposal(BaseModel):
    """Validated code/config patch and regression test proposal for an incident."""

    proposal_id: str
    incident_id: str
    remediation_type: RemediationType
    root_cause: str
    affected_files: list[str] = Field(default_factory=list)
    file_changes: list[RemediationFileChange] = Field(default_factory=list)
    unified_diff: str = ""
    tests_added: list[str] = Field(default_factory=list)
    test_files: list[RemediationFileChange] = Field(default_factory=list)
    validation_passed: bool = False
    validation_output: str = ""
    validated_commands: list[str] = Field(default_factory=list)
    risk_assessment: str = ""
    rollback_strategy: str = ""
    proposal_hash: str
    status: RemediationStatus = "pending_review"
    approved_by: str | None = None
    decision_comment: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class RemediationRequest(BaseModel):
    """Request to generate & validate an isolated remediation patch for an incident."""

    remediation_type: RemediationType | None = None
    use_llm: bool = False
    repo_url: str | None = Field(default=None, max_length=512)
    repo_path: str | None = Field(default=None, max_length=512)


class CustomTriageRequest(BaseModel):
    """User-supplied incident logs/stack trace and optional repository target for live analysis."""

    title: str = Field(min_length=2, max_length=200)
    service: str = Field(min_length=1, max_length=120)
    severity: SeverityLevel = "critical"
    logs_or_trace: str = Field(min_length=4, max_length=40_000)
    repo_url: str | None = Field(default=None, max_length=512)
    repo_path: str | None = Field(default=None, max_length=512)
    file_path: str | None = Field(default=None, max_length=512)


class RemediationDecisionRequest(BaseModel):
    """Operator approval or rejection for a specific remediation proposal hash."""

    actor: str = Field(min_length=1, max_length=128)
    comment: str = Field(default="", max_length=1000)
    expected_proposal_hash: str | None = None


# --- Sentinel 2.0: Phase 2 GitHub Draft PR Automation ---


class GitHubPRRecord(BaseModel):
    """Tracked GitHub Draft Pull Request created from an approved remediation."""

    pr_id: str
    proposal_id: str
    incident_id: str
    repo: str
    base_branch: str
    branch: str
    commit_sha: str
    pr_number: int
    pr_url: str
    pr_status: Literal["draft", "open", "closed", "merged"] = "draft"
    commit_status: Literal["committed", "pushed", "failed"] = "pushed"
    created_by: str
    created_at: datetime = Field(default_factory=utc_now)


class CreateDraftPRRequest(BaseModel):
    """Operator request to open a GitHub Draft PR from a validated remediation proposal."""

    repo: str | None = None
    base_branch: str | None = None
    head_branch: str | None = None
    actor: str = Field(default="sre-operator", min_length=1, max_length=128)


# --- Sentinel 2.0: Phase 3 Slack & PagerDuty Notifications ---

NotificationChannel = Literal["slack", "pagerduty"]
DeliveryStatus = Literal["sent", "failed", "skipped_unconfigured", "received"]


class NotificationDelivery(BaseModel):
    """Recorded outbound or inbound webhook notification delivery attempt."""

    delivery_id: str
    incident_id: str
    channel: NotificationChannel
    event_type: str
    idempotency_key: str
    status: DeliveryStatus
    attempts: int = Field(default=1, ge=0)
    external_reference: str = ""
    detail: str = ""
    created_at: datetime = Field(default_factory=utc_now)


class IntegrationStatusItem(BaseModel):
    """Safe non-secret status indicator for external integrations."""

    name: Literal["slack", "pagerduty", "github", "remediation_executor"]
    configured: bool
    mode: str
    detail: str
    deliveries_sent: int = 0
    deliveries_failed: int = 0


class IntegrationsStatusResponse(BaseModel):
    """Aggregated integration readiness snapshot."""

    integrations: list[IntegrationStatusItem]
    recent_deliveries: list[NotificationDelivery] = Field(default_factory=list)


# --- Sentinel 2.0: Phase 4 Approval-Gated Production Executor ---

ExecutionActionType = Literal[
    "k8s_pod_restart",
    "k8s_deployment_rollback",
    "k8s_scale_replicas",
    "k8s_apply_patch",
    "revert_app_change",
    "trigger_github_workflow",
]

ExecutionStatus = Literal[
    "pending_approval",
    "approved",
    "rejected",
    "executing",
    "verified",
    "verification_failed",
    "failed",
    "halted",
]


class ExecutionProposalRequest(BaseModel):
    """Operator or agent proposal for a bounded production-changing action."""

    incident_id: str
    proposal_id: str | None = None
    action_type: ExecutionActionType
    target_service: str = Field(min_length=1, max_length=128)
    parameters: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str | None = None
    reason: str = Field(default="", max_length=1000)


class ExecutionApprovalRequest(BaseModel):
    """Explicit human authorization bound to an action hash and TTL."""

    actor: str = Field(min_length=1, max_length=128)
    reason: str = Field(min_length=3, max_length=1000)
    expected_action_hash: str | None = None
    ttl_seconds: int = Field(default=300, ge=1, le=3600)


class ExecutionApprovalToken(BaseModel):
    """Signed short-lived single-use approval bound to action_hash & nonce."""

    approval_id: str
    execution_id: str
    incident_id: str
    action_type: ExecutionActionType
    action_hash: str
    actor: str
    reason: str
    nonce: str
    issued_at: datetime
    expires_at: datetime
    signature: str


class ExecutionAuditEvent(BaseModel):
    """Immutable audit record for production execution steps."""

    event_id: str
    execution_id: str
    incident_id: str
    actor: str
    stage: str
    detail: str
    timestamp: datetime = Field(default_factory=utc_now)


class ExecutionRecord(BaseModel):
    """Full lifecycle record for an approval-gated remediation execution."""

    execution_id: str
    incident_id: str
    proposal_id: str | None = None
    action_type: ExecutionActionType
    target_service: str
    parameters: dict[str, Any] = Field(default_factory=dict)
    proposal_hash: str = ""
    action_hash: str
    idempotency_key: str
    status: ExecutionStatus = "pending_approval"
    dry_run: bool = True
    approval: ExecutionApprovalToken | None = None
    execution_output: str = ""
    verification_passed: bool | None = None
    verification_detail: str = ""
    halted_reason: str = ""
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    executed_at: datetime | None = None


# --- Sentinel 2.0: Phase 5 Automated Postmortems ---


class PostmortemTimelineEvent(BaseModel):
    """Chronological timeline event reconstructed from alerts, traces, and actions."""

    timestamp: datetime
    phase: str
    actor: str
    description: str


class PostmortemActionItem(BaseModel):
    """Follow-up preventive action item with owner and priority."""

    owner: str
    priority: Literal["P0", "P1", "P2"] = "P1"
    description: str
    status: Literal["open", "in_progress", "done"] = "open"


class PostmortemRecord(BaseModel):
    """Complete structured SRE postmortem exportable as Markdown or PDF."""

    postmortem_id: str
    incident_id: str
    service: str
    severity: SeverityLevel
    root_cause_category: RootCauseCategory
    executive_summary: str
    impact: str
    detection: str
    timeline: list[PostmortemTimelineEvent] = Field(default_factory=list)
    root_cause: str
    contributing_factors: list[str] = Field(default_factory=list)
    resolution: str
    what_went_well: list[str] = Field(default_factory=list)
    what_went_wrong: list[str] = Field(default_factory=list)
    preventive_actions: list[PostmortemActionItem] = Field(default_factory=list)
    action_owners: list[str] = Field(default_factory=list)
    supporting_evidence: list[str] = Field(default_factory=list)
    alert_timestamp: datetime
    resolved_timestamp: datetime
    mttr_seconds: float = 0.0
    markdown_path: str = ""
    pdf_path: str = ""
    created_at: datetime = Field(default_factory=utc_now)
