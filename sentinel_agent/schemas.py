from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

RootCauseCategory = Literal[
    "db_pool_exhaustion",
    "downstream_latency_spike",
    "bad_config_env",
    "memory_leak_pressure",
    "n_plus_one_query",
    "false_positive_traffic_burst",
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


class EvidenceCitation(BaseModel):
    """Grounded piece of evidence cited by the triage report."""

    kind: Literal["metric", "trace", "code", "runbook", "commit", "alert"]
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
