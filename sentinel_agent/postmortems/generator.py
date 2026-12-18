from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path

from sentinel_agent.postmortems.exporter import export_postmortem_files
from sentinel_agent.schemas import (
    AuditEvent,
    ExecutionRecord,
    GitHubPRRecord,
    IncidentRecord,
    PostmortemActionItem,
    PostmortemRecord,
    PostmortemTimelineEvent,
    RemediationProposal,
    utc_now,
)


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _build_timeline(
    incident: IncidentRecord,
    audit_events: list[AuditEvent],
    executions: list[ExecutionRecord],
) -> list[PostmortemTimelineEvent]:
    """Reconstruct chronological detection, investigation, governance, and execution events."""
    events: list[PostmortemTimelineEvent] = [
        PostmortemTimelineEvent(
            timestamp=incident.created_at,
            phase="detection",
            actor="alertmanager",
            description=(
                f"Alert '{incident.alert_name}' triggered for service '{incident.service}' "
                f"(occurrences={incident.occurrence_count})."
            ),
        ),
        *(
            PostmortemTimelineEvent(
                timestamp=tr.timestamp,
                phase="investigation",
                actor=tr.server,
                description=(
                    f"Called `{tr.tool_name}` ({tr.duration_ms:.1f}ms, error={tr.is_error})."
                ),
            )
            for tr in incident.tool_traces
        ),
        *(
            PostmortemTimelineEvent(
                timestamp=ev.timestamp,
                phase="governance",
                actor=ev.actor,
                description=f"{ev.action}: {ev.detail[:180]}",
            )
            for ev in audit_events
        ),
        *(
            PostmortemTimelineEvent(
                timestamp=ex.executed_at or ex.updated_at,
                phase="execution",
                actor=ex.approval.actor if ex.approval else "policy-engine",
                description=(
                    f"Executed {ex.action_type} on {ex.target_service} "
                    f"(status={ex.status}, dry_run={ex.dry_run}, "
                    f"verified={ex.verification_passed})."
                ),
            )
            for ex in executions
        ),
    ]
    events.sort(key=lambda item: _as_utc(item.timestamp))
    return events


def _compute_resolution_timing(
    incident: IncidentRecord, executions: list[ExecutionRecord]
) -> tuple[datetime, float]:
    """Return resolved timestamp in UTC and computed MTTR in seconds."""
    verified = [ex for ex in executions if ex.status == "verified"]
    resolved_ts = (
        max(_as_utc(ex.executed_at or ex.updated_at) for ex in verified)
        if verified
        else _as_utc(incident.updated_at or utc_now())
    )
    mttr = max(0.0, round((resolved_ts - _as_utc(incident.created_at)).total_seconds(), 2))
    return resolved_ts, mttr


def _collect_evidence(
    incident: IncidentRecord, pr_links: list[str], exec_summaries: list[str]
) -> list[str]:
    """Collect grounded trace IDs, file citations, runbooks, PR links, and execution summaries."""
    evidence: list[str] = []
    report = incident.report
    if report:
        evidence.extend(f"Jaeger Trace: {tid}" for tid in report.cited_trace_ids)
        evidence.extend(f"Source File: {cf}" for cf in report.cited_files)
        if report.runbook_used:
            evidence.append(f"Runbook: {report.runbook_used}")
        evidence.extend(
            f"[{cit.kind}] {cit.source} ({cit.reference}): {cit.summary}" for cit in report.evidence
        )
    evidence.extend(pr_links)
    evidence.extend(exec_summaries)
    return evidence


def _collect_owners(
    incident: IncidentRecord, prs: list[GitHubPRRecord], executions: list[ExecutionRecord]
) -> list[str]:
    """Collect deduplicated action owners ordered deterministically."""
    return sorted(
        {
            *(o for o in [incident.approved_by] if o),
            *(p.created_by for p in prs),
            *(ex.approval.actor for ex in executions if ex.approval),
            f"{incident.service}-oncall",
        }
    )


def _build_resolution_text(
    incident: IncidentRecord,
    remediations: list[RemediationProposal],
    pr_links: list[str],
    exec_summaries: list[str],
) -> str:
    """Format the resolution summary covering patches, PRs, execution outcomes, or HITL status."""
    parts: list[str] = []
    if remediations:
        parts.append(
            f"Generated {len(remediations)} isolated worktree patch proposal(s) "
            f"(latest: {remediations[0].proposal_id}, status={remediations[0].status})."
        )
    if pr_links:
        parts.append("Opened GitHub Draft PR(s): " + "; ".join(pr_links))
    if exec_summaries:
        parts.append("Execution history: " + "; ".join(exec_summaries))
    if not parts:
        parts.append(
            f"Incident finalized with HITL status '{incident.status}' "
            f"(approved_by={incident.approved_by or 'pending'})."
        )
    return " ".join(parts)


def _build_retrospective_sections(
    incident: IncidentRecord,
    root_cat: str,
    executions: list[ExecutionRecord],
    primary_owner: str,
    pr_links: list[str],
) -> tuple[list[str], list[str], list[str], list[PostmortemActionItem]]:
    """Build contributing factors, what-went-well/wrong lists, and preventive action items."""
    storm_note = (
        f"Alert storm coalesced {incident.occurrence_count} duplicate triggers."
        if incident.occurrence_count > 1
        else "Single deterministic fault burst detected cleanly."
    )
    contributing = [f"Primary fault signature: {root_cat} on {incident.service}.", storm_note]
    if any(ex.status in ("verification_failed", "halted", "failed") for ex in executions):
        contributing.append(
            "One or more production execution attempts failed post-action health checks."
        )

    grounding_note = (
        f"Evidence grounding score verified at {incident.report.grounding_score:.2f}."
        if incident.report
        else "Audit log captured complete event trace."
    )
    went_well = [
        f"Zero-touch telemetry correlation via MCP completed in {incident.duration_ms:.1f}ms.",
        grounding_note,
        "HITL approval & policy gates prevented unreviewed production mutations.",
    ]
    went_wrong = [
        f"{root_cat} surfaced in {incident.service} prior to automated circuit mitigation."
    ]
    if incident.partial_observability:
        went_wrong.append("Partial observability warning occurred on one or more MCP servers.")
    if any(ex.status == "verification_failed" for ex in executions):
        went_wrong.append(
            "Post-action verification detected unhealthy state and halted subsequent steps."
        )

    actions = [
        PostmortemActionItem(
            owner=primary_owner,
            priority="P0",
            description=(
                f"Merge validated patch & regression test for {root_cat} on {incident.service}."
            ),
            status="in_progress" if pr_links else "open",
        ),
        PostmortemActionItem(
            owner=f"{incident.service}-oncall",
            priority="P1",
            description=(
                f"Add synthetic load/chaos CI regression gate covering {incident.alert_name}."
            ),
            status="open",
        ),
    ]
    return contributing, went_well, went_wrong, actions


class PostmortemGenerator:
    """Reconstructs grounded incident timelines and 12-section postmortem records."""

    def __init__(self, export_dir: Path) -> None:
        self._export_dir = export_dir

    def generate(
        self,
        *,
        incident: IncidentRecord,
        audit_events: list[AuditEvent],
        remediations: list[RemediationProposal],
        prs: list[GitHubPRRecord],
        executions: list[ExecutionRecord],
    ) -> PostmortemRecord:
        report = incident.report
        root_cat = report.root_cause_category if report else "unknown"
        severity = report.severity if report else "warning"
        timeline = _build_timeline(incident, audit_events, executions)
        resolved_ts, mttr = _compute_resolution_timing(incident, executions)
        pr_links = [f"Draft PR #{p.pr_number}: {p.pr_url} ({p.branch})" for p in prs]
        exec_summaries = [
            f"{ex.execution_id}: {ex.action_type} -> {ex.status} ({ex.verification_detail})"
            for ex in executions
        ]
        evidence = _collect_evidence(incident, pr_links, exec_summaries)
        owners = _collect_owners(incident, prs, executions)
        contributing, went_well, went_wrong, actions = _build_retrospective_sections(
            incident, root_cat, executions, owners[0], pr_links
        )

        pm = PostmortemRecord(
            postmortem_id=f"pm-{uuid.uuid4().hex[:10]}",
            incident_id=incident.incident_id,
            service=incident.service,
            severity=severity,
            root_cause_category=root_cat,
            executive_summary=(
                f"Service '{incident.service}' experienced {root_cat} triggered by alert "
                f"'{incident.alert_name}'. Sentinel correlated {len(incident.tool_traces)} "
                f"telemetry tool calls across {incident.occurrence_count} deduplicated alert "
                f"event(s) and tracked resolution over {mttr:.1f}s."
            ),
            impact=(
                f"Severity '{severity}' degradation impacting '{incident.service}' "
                f"({incident.occurrence_count} alert trigger(s) observed between "
                f"{incident.created_at.isoformat()} and {resolved_ts.isoformat()})."
            ),
            detection=(
                f"Alertmanager fired '{incident.alert_name}' routed via Sentinel deduplication "
                f"(fingerprint `{incident.fingerprint}`)."
            ),
            timeline=timeline,
            root_cause=(
                report.root_cause_explanation
                if report
                else f"Unresolved root cause on {incident.service} ({incident.alert_name})."
            ),
            contributing_factors=contributing,
            resolution=_build_resolution_text(incident, remediations, pr_links, exec_summaries),
            what_went_well=went_well,
            what_went_wrong=went_wrong,
            preventive_actions=actions,
            action_owners=owners,
            supporting_evidence=evidence,
            alert_timestamp=incident.created_at,
            resolved_timestamp=resolved_ts,
            mttr_seconds=mttr,
        )
        md_path, pdf_path = export_postmortem_files(pm, self._export_dir)
        pm.markdown_path = md_path.as_posix()
        pm.pdf_path = pdf_path.as_posix()
        return pm
