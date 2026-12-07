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
    IncidentRecord,
    IncidentSummary,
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
