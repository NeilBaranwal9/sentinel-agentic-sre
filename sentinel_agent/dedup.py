from __future__ import annotations

import hashlib
import threading
import time
from dataclasses import dataclass

from sentinel_agent.schemas import AlertItem, AlertmanagerWebhookPayload


def compute_alert_fingerprint(alert: AlertItem, common_labels: dict[str, str]) -> str:
    """Return Alertmanager fingerprint or deterministic SHA-256 over identity labels."""
    if alert.fingerprint and alert.fingerprint.strip():
        return alert.fingerprint.strip()

    labels = {**common_labels, **alert.labels}
    alertname = labels.get("alertname", "unknown")
    service = labels.get("service", "unknown")
    severity = labels.get("severity", "warning")
    raw = f"{alertname}|{service}|{severity}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def extract_alert_identity(payload: AlertmanagerWebhookPayload) -> tuple[str, str, str]:
    """Extract (fingerprint, alertname, service) from primary firing alert in webhook."""
    firing = [a for a in payload.alerts if a.status.lower() != "resolved"]
    primary = firing[0] if firing else (payload.alerts[0] if payload.alerts else AlertItem())
    labels = {**payload.commonLabels, **payload.groupLabels, **primary.labels}
    fp = compute_alert_fingerprint(primary, labels)
    alertname = labels.get("alertname", "UnknownAlert")
    service = labels.get("service", "order-service")
    return fp, alertname, service


@dataclass
class _WindowEntry:
    incident_id: str
    expires_at: float


class AlertDeduplicator:
    """Thread-safe sliding-window alert deduplicator blocking alert storms."""

    def __init__(self, cooldown_seconds: int = 60) -> None:
        self._cooldown_seconds = max(0, cooldown_seconds)
        self._active: dict[str, _WindowEntry] = {}
        self._lock = threading.Lock()

    def _prune(self, now: float) -> None:
        expired = [fp for fp, entry in self._active.items() if entry.expires_at <= now]
        for fp in expired:
            del self._active[fp]

    def register_or_coalesce(
        self,
        fingerprint: str,
        new_incident_id: str,
        now: float | None = None,
    ) -> tuple[bool, str]:
        """Register new incident or return (True, existing_incident_id) if within cooldown."""
        ts = time.monotonic() if now is None else now
        with self._lock:
            self._prune(ts)
            if self._cooldown_seconds == 0:
                self._active[fingerprint] = _WindowEntry(
                    incident_id=new_incident_id,
                    expires_at=ts,
                )
                return False, new_incident_id

            existing = self._active.get(fingerprint)
            if existing is not None and existing.expires_at > ts:
                return True, existing.incident_id

            self._active[fingerprint] = _WindowEntry(
                incident_id=new_incident_id,
                expires_at=ts + self._cooldown_seconds,
            )
            return False, new_incident_id

    def resolve(self, fingerprint: str) -> str | None:
        """Clear a fingerprint entry when an explicit resolved webhook arrives."""
        with self._lock:
            entry = self._active.pop(fingerprint, None)
            return entry.incident_id if entry is not None else None
