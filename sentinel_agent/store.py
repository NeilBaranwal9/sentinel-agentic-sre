from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

import sqlalchemy
from sqlalchemy import Column, DateTime, Float, Integer, MetaData, String, Table, Text, select
from sqlalchemy.engine import Engine

from sentinel_agent.schemas import (
    ApprovalDecisionRequest,
    AuditEvent,
    ExecutionAuditEvent,
    ExecutionRecord,
    GitHubPRRecord,
    IncidentRecord,
    IncidentSummary,
    NotificationDelivery,
    PostmortemRecord,
    RemediationDecisionRequest,
    RemediationProposal,
    utc_now,
)

metadata = MetaData()

incidents_table = Table(
    "incidents",
    metadata,
    Column("incident_id", String(64), primary_key=True),
    Column("fingerprint", String(64), index=True, nullable=False),
    Column("alert_name", String(128), nullable=False),
    Column("service", String(128), nullable=False),
    Column("status", String(32), index=True, nullable=False),
    Column("occurrence_count", Integer, nullable=False, default=1),
    Column("created_at", DateTime(timezone=True), index=True, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Column("total_cost_usd", Float, nullable=False, default=0.0),
    Column("duration_ms", Float, nullable=False, default=0.0),
    Column("payload_json", Text, nullable=False),
)

audit_events_table = Table(
    "audit_events",
    metadata,
    Column("event_id", String(64), primary_key=True),
    Column("incident_id", String(64), index=True, nullable=False),
    Column("actor", String(128), nullable=False),
    Column("action", String(64), nullable=False),
    Column("detail", Text, nullable=False),
    Column("timestamp", DateTime(timezone=True), index=True, nullable=False),
)

remediations_table = Table(
    "remediations",
    metadata,
    Column("proposal_id", String(64), primary_key=True),
    Column("incident_id", String(64), index=True, nullable=False),
    Column("status", String(32), index=True, nullable=False),
    Column("proposal_hash", String(64), nullable=False),
    Column("created_at", DateTime(timezone=True), index=True, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Column("payload_json", Text, nullable=False),
)

github_prs_table = Table(
    "github_prs",
    metadata,
    Column("pr_id", String(64), primary_key=True),
    Column("proposal_id", String(64), index=True, nullable=False),
    Column("incident_id", String(64), index=True, nullable=False),
    Column("repo", String(256), nullable=False),
    Column("branch", String(256), nullable=False),
    Column("pr_number", Integer, nullable=False),
    Column("status", String(32), nullable=False),
    Column("created_at", DateTime(timezone=True), index=True, nullable=False),
    Column("payload_json", Text, nullable=False),
)

notification_deliveries_table = Table(
    "notification_deliveries",
    metadata,
    Column("delivery_id", String(64), primary_key=True),
    Column("incident_id", String(64), index=True, nullable=False),
    Column("channel", String(32), index=True, nullable=False),
    Column("event_type", String(64), nullable=False),
    Column("idempotency_key", String(128), unique=True, nullable=False),
    Column("status", String(32), nullable=False),
    Column("created_at", DateTime(timezone=True), index=True, nullable=False),
    Column("payload_json", Text, nullable=False),
)

execution_requests_table = Table(
    "execution_requests",
    metadata,
    Column("execution_id", String(64), primary_key=True),
    Column("incident_id", String(64), index=True, nullable=False),
    Column("action_type", String(64), nullable=False),
    Column("status", String(32), index=True, nullable=False),
    Column("action_hash", String(64), nullable=False),
    Column("idempotency_key", String(128), unique=True, nullable=False),
    Column("created_at", DateTime(timezone=True), index=True, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Column("payload_json", Text, nullable=False),
)

used_approval_nonces_table = Table(
    "used_approval_nonces",
    metadata,
    Column("nonce", String(128), primary_key=True),
    Column("execution_id", String(64), nullable=False),
    Column("used_at", DateTime(timezone=True), nullable=False),
)

execution_audit_events_table = Table(
    "execution_audit_events",
    metadata,
    Column("event_id", String(64), primary_key=True),
    Column("execution_id", String(64), index=True, nullable=False),
    Column("incident_id", String(64), index=True, nullable=False),
    Column("actor", String(128), nullable=False),
    Column("stage", String(64), nullable=False),
    Column("detail", Text, nullable=False),
    Column("timestamp", DateTime(timezone=True), index=True, nullable=False),
)

postmortems_table = Table(
    "postmortems",
    metadata,
    Column("postmortem_id", String(64), primary_key=True),
    Column("incident_id", String(64), index=True, nullable=False),
    Column("created_at", DateTime(timezone=True), index=True, nullable=False),
    Column("payload_json", Text, nullable=False),
)


class EventBroker:
    """In-memory per-incident SSE pub/sub broker with history replay."""

    def __init__(self) -> None:
        self._history: dict[str, list[dict[str, Any]]] = {}
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = {}

    def publish(self, incident_id: str, event_type: str, data: dict[str, Any]) -> None:
        """Append event to history and fan out to live SSE subscribers."""
        event = {
            "event": event_type,
            "incident_id": incident_id,
            "timestamp": utc_now().isoformat(),
            "data": data,
        }
        hist = self._history.setdefault(incident_id, [])
        hist.append(event)
        if len(hist) > 100:
            del hist[0 : len(hist) - 100]

        for queue in list(self._subscribers.get(incident_id, set())):
            queue.put_nowait(event)

    async def subscribe(
        self,
        incident_id: str,
        replay_history: bool = True,
    ) -> AsyncIterator[dict[str, Any]]:
        """Yield historical events then live updates until stream completion."""
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        subs = self._subscribers.setdefault(incident_id, set())
        subs.add(queue)
        try:
            seen_count = 0
            if replay_history:
                snapshot = list(self._history.get(incident_id, []))
                seen_count = len(snapshot)
                for ev in snapshot:
                    yield ev
                    if ev["event"] in ("report_completed", "investigation_failed"):
                        return

            while True:
                try:
                    ev = await asyncio.wait_for(queue.get(), timeout=15.0)
                except TimeoutError:
                    yield {"event": "heartbeat", "incident_id": incident_id, "data": {}}
                    continue

                if seen_count > 0:
                    # Drop duplicates already replayed before subscription
                    hist = self._history.get(incident_id, [])
                    if ev in hist[:seen_count]:
                        continue
                yield ev
                if ev["event"] in ("report_completed", "investigation_failed"):
                    return
        finally:
            subs.discard(queue)
            if not subs:
                self._subscribers.pop(incident_id, None)


class IncidentStore:
    """SQLAlchemy-backed incident repository with append-only audit log."""

    def __init__(self, database_url: str) -> None:
        self._database_url = database_url
        connect_args: dict[str, Any] = {}
        engine_kwargs: dict[str, Any] = {}
        if database_url.startswith("sqlite"):
            connect_args = {"check_same_thread": False}
        else:
            engine_kwargs = {"pool_pre_ping": True, "pool_size": 5, "max_overflow": 5}

        self._engine: Engine = sqlalchemy.create_engine(
            database_url,
            connect_args=connect_args,
            **engine_kwargs,
        )
        metadata.create_all(self._engine)

    def dispose(self) -> None:
        """Close pooled database connections cleanly."""
        self._engine.dispose()

    def ping(self) -> bool:
        """Verify active database connectivity for readiness probes."""
        try:
            with self._engine.connect() as conn:
                conn.execute(sqlalchemy.text("SELECT 1"))
            return True
        except Exception:
            return False

    def prune_transient_demo_incidents(self, max_keep: int = 30) -> int:
        """Remove oldest non-seed simulated demo incidents beyond max_keep."""
        with self._engine.begin() as conn:
            rows = conn.execute(
                select(incidents_table.c.incident_id)
                .where(
                    incidents_table.c.incident_id.like("demo-%"),
                    ~incidents_table.c.incident_id.like("demo-seed-%"),
                )
                .order_by(incidents_table.c.created_at.desc())
            ).fetchall()
            to_delete = [str(r[0]) for r in rows[max_keep:]]
            if not to_delete:
                return 0
            for tbl in (
                postmortems_table,
                execution_audit_events_table,
                execution_requests_table,
                github_prs_table,
                remediations_table,
                notification_deliveries_table,
                audit_events_table,
                incidents_table,
            ):
                conn.execute(tbl.delete().where(tbl.c.incident_id.in_(to_delete)))
            return len(to_delete)

    def create_incident(self, record: IncidentRecord) -> IncidentRecord:
        """Persist a newly created incident."""
        payload = record.model_dump_json()
        with self._engine.begin() as conn:
            conn.execute(
                incidents_table.insert().values(
                    incident_id=record.incident_id,
                    fingerprint=record.fingerprint,
                    alert_name=record.alert_name,
                    service=record.service,
                    status=record.status,
                    occurrence_count=record.occurrence_count,
                    created_at=record.created_at,
                    updated_at=record.updated_at,
                    total_cost_usd=record.total_cost_usd,
                    duration_ms=record.duration_ms,
                    payload_json=payload,
                )
            )
        return record

    def save_incident(self, record: IncidentRecord) -> IncidentRecord:
        """Update an existing incident snapshot."""
        record.updated_at = utc_now()
        payload = record.model_dump_json()
        with self._engine.begin() as conn:
            conn.execute(
                incidents_table.update()
                .where(incidents_table.c.incident_id == record.incident_id)
                .values(
                    status=record.status,
                    occurrence_count=record.occurrence_count,
                    updated_at=record.updated_at,
                    total_cost_usd=record.total_cost_usd,
                    duration_ms=record.duration_ms,
                    payload_json=payload,
                )
            )
        return record

    def increment_occurrence(self, incident_id: str) -> IncidentRecord | None:
        """Increment deduplication occurrence counter for an active incident."""
        with self._engine.begin() as conn:
            row = conn.execute(
                select(incidents_table.c.payload_json).where(
                    incidents_table.c.incident_id == incident_id
                )
            ).first()
            if row is None:
                return None
            record = IncidentRecord.model_validate_json(row[0])
            record.occurrence_count += 1
            record.updated_at = utc_now()
            conn.execute(
                incidents_table.update()
                .where(incidents_table.c.incident_id == incident_id)
                .values(
                    occurrence_count=record.occurrence_count,
                    updated_at=record.updated_at,
                    payload_json=record.model_dump_json(),
                )
            )
            return record

    def get_incident(self, incident_id: str) -> IncidentRecord | None:
        """Fetch full IncidentRecord by ID."""
        with self._engine.connect() as conn:
            row = conn.execute(
                select(incidents_table.c.payload_json).where(
                    incidents_table.c.incident_id == incident_id
                )
            ).first()
            if row is None:
                return None
            return IncidentRecord.model_validate_json(row[0])

    def list_incidents(self, limit: int = 50) -> list[IncidentSummary]:
        """List recent incidents ordered newest-first."""
        bounded = max(1, min(limit, 200))
        with self._engine.connect() as conn:
            rows = conn.execute(
                select(incidents_table.c.payload_json)
                .order_by(incidents_table.c.created_at.desc())
                .limit(bounded)
            ).fetchall()
        summaries: list[IncidentSummary] = []
        for row in rows:
            rec = IncidentRecord.model_validate_json(str(row[0]))
            summaries.append(
                IncidentSummary(
                    incident_id=rec.incident_id,
                    fingerprint=rec.fingerprint,
                    alert_name=rec.alert_name,
                    service=rec.service,
                    status=rec.status,
                    occurrence_count=rec.occurrence_count,
                    root_cause_category=(rec.report.root_cause_category if rec.report else None),
                    severity=(rec.report.severity if rec.report else "warning"),
                    confidence=(rec.report.confidence if rec.report else None),
                    grounding_score=(rec.report.grounding_score if rec.report else None),
                    total_cost_usd=rec.total_cost_usd,
                    duration_ms=rec.duration_ms,
                    source_type=rec.source_type,
                    is_simulated=rec.is_simulated,
                    demo_scenario_id=rec.demo_scenario_id,
                    created_at=rec.created_at,
                    updated_at=rec.updated_at,
                )
            )
        return summaries

    def append_audit_event(
        self,
        incident_id: str,
        actor: str,
        action: str,
        detail: str,
        timestamp: datetime | None = None,
    ) -> AuditEvent:
        """Append an immutable audit log event (append-only table)."""
        event = AuditEvent(
            event_id=f"evt-{uuid.uuid4().hex[:12]}",
            incident_id=incident_id,
            actor=actor,
            action=action,
            detail=detail,
            timestamp=timestamp or utc_now(),
        )
        with self._engine.begin() as conn:
            conn.execute(
                audit_events_table.insert().values(
                    event_id=event.event_id,
                    incident_id=event.incident_id,
                    actor=event.actor,
                    action=event.action,
                    detail=event.detail,
                    timestamp=event.timestamp,
                )
            )
        return event

    def list_audit_events(self, incident_id: str) -> list[AuditEvent]:
        """Return chronological immutable audit trail for an incident."""
        with self._engine.connect() as conn:
            rows = conn.execute(
                select(
                    audit_events_table.c.event_id,
                    audit_events_table.c.incident_id,
                    audit_events_table.c.actor,
                    audit_events_table.c.action,
                    audit_events_table.c.detail,
                    audit_events_table.c.timestamp,
                )
                .where(audit_events_table.c.incident_id == incident_id)
                .order_by(audit_events_table.c.timestamp.asc())
            ).fetchall()
        return [
            AuditEvent(
                event_id=r[0],
                incident_id=r[1],
                actor=r[2],
                action=r[3],
                detail=r[4],
                timestamp=r[5],
            )
            for r in rows
        ]

    def record_approval_decision(
        self,
        incident_id: str,
        decision: ApprovalDecisionRequest,
        approved: bool,
    ) -> tuple[IncidentRecord, AuditEvent]:
        """Enforce HITL state machine and record immutable decision audit event."""
        action = "approved" if approved else "rejected"
        with self._engine.begin() as conn:
            row = conn.execute(
                select(incidents_table.c.payload_json).where(
                    incidents_table.c.incident_id == incident_id
                )
            ).first()
            if row is None:
                raise LookupError(f"Incident '{incident_id}' not found.")

            record = IncidentRecord.model_validate_json(row[0])
            if record.status in ("approved", "rejected"):
                raise ValueError(
                    f"Incident '{incident_id}' is already finalized with status '{record.status}'."
                )
            if record.report is None or record.status not in (
                "awaiting_approval",
                "no_action_required",
            ):
                raise ValueError(
                    f"Incident '{incident_id}' cannot be {action} from status '{record.status}'."
                )

            record.status = "approved" if approved else "rejected"
            record.approved_by = decision.actor
            record.decision_comment = decision.comment
            record.updated_at = utc_now()

            conn.execute(
                incidents_table.update()
                .where(incidents_table.c.incident_id == incident_id)
                .values(
                    status=record.status,
                    updated_at=record.updated_at,
                    payload_json=record.model_dump_json(),
                )
            )
            event = AuditEvent(
                event_id=f"evt-{uuid.uuid4().hex[:12]}",
                incident_id=incident_id,
                actor=decision.actor,
                action=action,
                detail=json.dumps({"comment": decision.comment, "status": record.status}),
                timestamp=utc_now(),
            )
            conn.execute(
                audit_events_table.insert().values(
                    event_id=event.event_id,
                    incident_id=event.incident_id,
                    actor=event.actor,
                    action=event.action,
                    detail=event.detail,
                    timestamp=event.timestamp,
                )
            )
            return record, event

    # --- Sentinel 2.0 Persistence Helpers ---

    def save_remediation(self, proposal: RemediationProposal) -> RemediationProposal:
        """Insert or update a validated remediation proposal."""
        proposal.updated_at = utc_now()
        payload = proposal.model_dump_json()
        with self._engine.begin() as conn:
            exists = conn.execute(
                select(remediations_table.c.proposal_id).where(
                    remediations_table.c.proposal_id == proposal.proposal_id
                )
            ).first()
            if exists is None:
                conn.execute(
                    remediations_table.insert().values(
                        proposal_id=proposal.proposal_id,
                        incident_id=proposal.incident_id,
                        status=proposal.status,
                        proposal_hash=proposal.proposal_hash,
                        created_at=proposal.created_at,
                        updated_at=proposal.updated_at,
                        payload_json=payload,
                    )
                )
            else:
                conn.execute(
                    remediations_table.update()
                    .where(remediations_table.c.proposal_id == proposal.proposal_id)
                    .values(
                        status=proposal.status,
                        proposal_hash=proposal.proposal_hash,
                        updated_at=proposal.updated_at,
                        payload_json=payload,
                    )
                )
        return proposal

    def get_remediation(self, proposal_id: str) -> RemediationProposal | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                select(remediations_table.c.payload_json).where(
                    remediations_table.c.proposal_id == proposal_id
                )
            ).first()
        return RemediationProposal.model_validate_json(row[0]) if row else None

    def get_latest_remediation_for_incident(self, incident_id: str) -> RemediationProposal | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                select(remediations_table.c.payload_json)
                .where(remediations_table.c.incident_id == incident_id)
                .order_by(remediations_table.c.created_at.desc())
                .limit(1)
            ).first()
        return RemediationProposal.model_validate_json(row[0]) if row else None

    def list_remediations(
        self, incident_id: str | None = None, limit: int = 50
    ) -> list[RemediationProposal]:
        bounded = max(1, min(limit, 200))
        with self._engine.connect() as conn:
            stmt = select(remediations_table.c.payload_json)
            if incident_id:
                stmt = stmt.where(remediations_table.c.incident_id == incident_id)
            rows = conn.execute(
                stmt.order_by(remediations_table.c.created_at.desc()).limit(bounded)
            ).fetchall()
        return [RemediationProposal.model_validate_json(str(r[0])) for r in rows]

    def decide_remediation(
        self,
        proposal_id: str,
        decision: RemediationDecisionRequest,
        approved: bool,
    ) -> RemediationProposal:
        action = "remediation_approved" if approved else "remediation_rejected"
        with self._engine.begin() as conn:
            row = conn.execute(
                select(remediations_table.c.payload_json).where(
                    remediations_table.c.proposal_id == proposal_id
                )
            ).first()
            if row is None:
                raise LookupError(f"Remediation proposal '{proposal_id}' not found.")
            proposal = RemediationProposal.model_validate_json(row[0])
            if (
                decision.expected_proposal_hash
                and decision.expected_proposal_hash != proposal.proposal_hash
            ):
                raise ValueError(
                    "Proposal integrity check failed: hash mismatch (proposal was modified)."
                )
            if approved and not proposal.validation_passed:
                raise ValueError(
                    "Cannot approve a remediation proposal whose validation suite failed."
                )
            if proposal.status in ("approved", "rejected", "pr_opened"):
                raise ValueError(
                    f"Remediation '{proposal_id}' already finalized as '{proposal.status}'."
                )
            proposal.status = "approved" if approved else "rejected"
            proposal.approved_by = decision.actor
            proposal.decision_comment = decision.comment
            proposal.updated_at = utc_now()
            conn.execute(
                remediations_table.update()
                .where(remediations_table.c.proposal_id == proposal_id)
                .values(
                    status=proposal.status,
                    updated_at=proposal.updated_at,
                    payload_json=proposal.model_dump_json(),
                )
            )
            conn.execute(
                audit_events_table.insert().values(
                    event_id=f"evt-{uuid.uuid4().hex[:12]}",
                    incident_id=proposal.incident_id,
                    actor=decision.actor,
                    action=action,
                    detail=json.dumps(
                        {
                            "proposal_id": proposal_id,
                            "proposal_hash": proposal.proposal_hash,
                            "comment": decision.comment,
                        }
                    ),
                    timestamp=utc_now(),
                )
            )
            return proposal

    def save_github_pr(self, pr: GitHubPRRecord) -> GitHubPRRecord:
        with self._engine.begin() as conn:
            conn.execute(
                github_prs_table.insert().values(
                    pr_id=pr.pr_id,
                    proposal_id=pr.proposal_id,
                    incident_id=pr.incident_id,
                    repo=pr.repo,
                    branch=pr.branch,
                    pr_number=pr.pr_number,
                    status=pr.pr_status,
                    created_at=pr.created_at,
                    payload_json=pr.model_dump_json(),
                )
            )
        return pr

    def list_github_prs(
        self, incident_id: str | None = None, limit: int = 50
    ) -> list[GitHubPRRecord]:
        with self._engine.connect() as conn:
            stmt = select(github_prs_table.c.payload_json)
            if incident_id:
                stmt = stmt.where(github_prs_table.c.incident_id == incident_id)
            rows = conn.execute(
                stmt.order_by(github_prs_table.c.created_at.desc()).limit(limit)
            ).fetchall()
        return [GitHubPRRecord.model_validate_json(str(r[0])) for r in rows]

    def get_delivery_by_idempotency_key(self, key: str) -> NotificationDelivery | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                select(notification_deliveries_table.c.payload_json).where(
                    notification_deliveries_table.c.idempotency_key == key
                )
            ).first()
        return NotificationDelivery.model_validate_json(row[0]) if row else None

    def save_delivery(self, delivery: NotificationDelivery) -> NotificationDelivery:
        with self._engine.begin() as conn:
            exists = conn.execute(
                select(notification_deliveries_table.c.delivery_id).where(
                    notification_deliveries_table.c.idempotency_key == delivery.idempotency_key
                )
            ).first()
            if exists is None:
                conn.execute(
                    notification_deliveries_table.insert().values(
                        delivery_id=delivery.delivery_id,
                        incident_id=delivery.incident_id,
                        channel=delivery.channel,
                        event_type=delivery.event_type,
                        idempotency_key=delivery.idempotency_key,
                        status=delivery.status,
                        created_at=delivery.created_at,
                        payload_json=delivery.model_dump_json(),
                    )
                )
            else:
                conn.execute(
                    notification_deliveries_table.update()
                    .where(
                        notification_deliveries_table.c.idempotency_key == delivery.idempotency_key
                    )
                    .values(status=delivery.status, payload_json=delivery.model_dump_json())
                )
        return delivery

    def list_deliveries(
        self, incident_id: str | None = None, limit: int = 100
    ) -> list[NotificationDelivery]:
        with self._engine.connect() as conn:
            stmt = select(notification_deliveries_table.c.payload_json)
            if incident_id:
                stmt = stmt.where(notification_deliveries_table.c.incident_id == incident_id)
            rows = conn.execute(
                stmt.order_by(notification_deliveries_table.c.created_at.desc()).limit(limit)
            ).fetchall()
        return [NotificationDelivery.model_validate_json(str(r[0])) for r in rows]

    def save_execution(self, rec: ExecutionRecord) -> ExecutionRecord:
        rec.updated_at = utc_now()
        payload = rec.model_dump_json()
        with self._engine.begin() as conn:
            exists = conn.execute(
                select(execution_requests_table.c.execution_id).where(
                    execution_requests_table.c.execution_id == rec.execution_id
                )
            ).first()
            if exists is None:
                conn.execute(
                    execution_requests_table.insert().values(
                        execution_id=rec.execution_id,
                        incident_id=rec.incident_id,
                        action_type=rec.action_type,
                        status=rec.status,
                        action_hash=rec.action_hash,
                        idempotency_key=rec.idempotency_key,
                        created_at=rec.created_at,
                        updated_at=rec.updated_at,
                        payload_json=payload,
                    )
                )
            else:
                conn.execute(
                    execution_requests_table.update()
                    .where(execution_requests_table.c.execution_id == rec.execution_id)
                    .values(
                        status=rec.status,
                        updated_at=rec.updated_at,
                        payload_json=payload,
                    )
                )
        return rec

    def get_execution(self, execution_id: str) -> ExecutionRecord | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                select(execution_requests_table.c.payload_json).where(
                    execution_requests_table.c.execution_id == execution_id
                )
            ).first()
        return ExecutionRecord.model_validate_json(row[0]) if row else None

    def get_execution_by_idempotency_key(self, key: str) -> ExecutionRecord | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                select(execution_requests_table.c.payload_json).where(
                    execution_requests_table.c.idempotency_key == key
                )
            ).first()
        return ExecutionRecord.model_validate_json(row[0]) if row else None

    def list_executions(
        self, incident_id: str | None = None, limit: int = 50
    ) -> list[ExecutionRecord]:
        with self._engine.connect() as conn:
            stmt = select(execution_requests_table.c.payload_json)
            if incident_id:
                stmt = stmt.where(execution_requests_table.c.incident_id == incident_id)
            rows = conn.execute(
                stmt.order_by(execution_requests_table.c.created_at.desc()).limit(limit)
            ).fetchall()
        return [ExecutionRecord.model_validate_json(str(r[0])) for r in rows]

    def consume_approval_nonce(self, nonce: str, execution_id: str) -> bool:
        """Atomically record a single-use approval nonce; return False if replayed."""
        with self._engine.begin() as conn:
            existing = conn.execute(
                select(used_approval_nonces_table.c.nonce).where(
                    used_approval_nonces_table.c.nonce == nonce
                )
            ).first()
            if existing is not None:
                return False
            conn.execute(
                used_approval_nonces_table.insert().values(
                    nonce=nonce,
                    execution_id=execution_id,
                    used_at=utc_now(),
                )
            )
            return True

    def append_execution_audit(
        self,
        execution_id: str,
        incident_id: str,
        actor: str,
        stage: str,
        detail: str,
    ) -> ExecutionAuditEvent:
        ev = ExecutionAuditEvent(
            event_id=f"xevt-{uuid.uuid4().hex[:12]}",
            execution_id=execution_id,
            incident_id=incident_id,
            actor=actor,
            stage=stage,
            detail=detail,
            timestamp=utc_now(),
        )
        with self._engine.begin() as conn:
            conn.execute(
                execution_audit_events_table.insert().values(
                    event_id=ev.event_id,
                    execution_id=ev.execution_id,
                    incident_id=ev.incident_id,
                    actor=ev.actor,
                    stage=ev.stage,
                    detail=ev.detail,
                    timestamp=ev.timestamp,
                )
            )
        return ev

    def list_execution_audit(self, execution_id: str) -> list[ExecutionAuditEvent]:
        with self._engine.connect() as conn:
            rows = conn.execute(
                select(
                    execution_audit_events_table.c.event_id,
                    execution_audit_events_table.c.execution_id,
                    execution_audit_events_table.c.incident_id,
                    execution_audit_events_table.c.actor,
                    execution_audit_events_table.c.stage,
                    execution_audit_events_table.c.detail,
                    execution_audit_events_table.c.timestamp,
                )
                .where(execution_audit_events_table.c.execution_id == execution_id)
                .order_by(execution_audit_events_table.c.timestamp.asc())
            ).fetchall()
        return [
            ExecutionAuditEvent(
                event_id=r[0],
                execution_id=r[1],
                incident_id=r[2],
                actor=r[3],
                stage=r[4],
                detail=r[5],
                timestamp=r[6],
            )
            for r in rows
        ]

    def save_postmortem(self, postmortem: PostmortemRecord) -> PostmortemRecord:
        with self._engine.begin() as conn:
            exists = conn.execute(
                select(postmortems_table.c.postmortem_id).where(
                    postmortems_table.c.postmortem_id == postmortem.postmortem_id
                )
            ).first()
            if exists is None:
                conn.execute(
                    postmortems_table.insert().values(
                        postmortem_id=postmortem.postmortem_id,
                        incident_id=postmortem.incident_id,
                        created_at=postmortem.created_at,
                        payload_json=postmortem.model_dump_json(),
                    )
                )
            else:
                conn.execute(
                    postmortems_table.update()
                    .where(postmortems_table.c.postmortem_id == postmortem.postmortem_id)
                    .values(payload_json=postmortem.model_dump_json())
                )
        return postmortem

    def get_postmortem_for_incident(self, incident_id: str) -> PostmortemRecord | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                select(postmortems_table.c.payload_json)
                .where(postmortems_table.c.incident_id == incident_id)
                .order_by(postmortems_table.c.created_at.desc())
                .limit(1)
            ).first()
        return PostmortemRecord.model_validate_json(row[0]) if row else None

    def list_postmortems(self, limit: int = 50) -> list[PostmortemRecord]:
        with self._engine.connect() as conn:
            rows = conn.execute(
                select(postmortems_table.c.payload_json)
                .order_by(postmortems_table.c.created_at.desc())
                .limit(limit)
            ).fetchall()
        return [PostmortemRecord.model_validate_json(str(r[0])) for r in rows]
