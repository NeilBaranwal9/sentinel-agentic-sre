from __future__ import annotations

from typing import Any

from sentinel_agent.llm.types import TriageContext

_VALID_CATEGORIES: set[str] = {
    "db_pool_exhaustion",
    "downstream_latency_spike",
    "bad_config_env",
    "memory_leak_pressure",
    "n_plus_one_query",
    "false_positive_traffic_burst",
    "code_regression",
    "unknown",
}
_VALID_SEVERITIES: set[str] = {"critical", "high", "warning", "info"}
_VALID_ACTIONS: set[str] = {"apply_patch", "rollback_config", "scale_or_tune", "no_action_needed"}
_VALID_EVIDENCE_KINDS: set[str] = {"metric", "trace", "code", "runbook", "commit", "alert", "test"}

_CATEGORY_SYNONYMS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("db_pool_exhaustion", ("pool", "db")),
    ("downstream_latency_spike", ("latency", "timeout", "slow")),
    ("bad_config_env", ("config", "tax", "pricing")),
    ("memory_leak_pressure", ("memory", "leak", "oom")),
    ("n_plus_one_query", ("n+1", "n_plus_one", "query")),
    ("false_positive_traffic_burst", ("false", "traffic", "load", "burst")),
    ("code_regression", ("regress", "test", "code", "bug")),
)


def _normalize_category(raw_value: Any) -> str:
    raw_cat = str(raw_value or "unknown").strip().lower()
    if raw_cat in _VALID_CATEGORIES:
        return raw_cat
    for mapped, keywords in _CATEGORY_SYNONYMS:
        if any(kw in raw_cat for kw in keywords):
            return mapped
    return "unknown"


def _normalize_severity(raw_value: Any) -> str:
    raw_sev = str(raw_value or "warning").strip().lower()
    if raw_sev == "medium":
        return "warning"
    if raw_sev == "low":
        return "info"
    return raw_sev if raw_sev in _VALID_SEVERITIES else "warning"


def _normalize_is_false_positive(raw_value: Any, category: str) -> bool:
    if isinstance(raw_value, str):
        return raw_value.strip().lower() in {"true", "1", "yes"}
    if raw_value is not None:
        return bool(raw_value)
    return category == "false_positive_traffic_burst"


def _normalize_confidence(raw_value: Any) -> float:
    try:
        conf = float(0.75 if raw_value is None else raw_value)
    except (TypeError, ValueError):
        conf = 0.75
    return round(max(0.0, min(1.0, conf)), 4)


def _normalize_str_list(val: Any) -> list[str]:
    if isinstance(val, str):
        return [v.strip() for v in val.split(",") if v.strip()]
    if isinstance(val, list):
        return [str(v).strip() for v in val if str(v).strip()]
    return []


def _normalize_evidence_item(item: Any, alert_name: str) -> dict[str, str] | None:
    if isinstance(item, dict):
        kind = str(item.get("kind") or "alert").lower()
        return {
            "kind": kind if kind in _VALID_EVIDENCE_KINDS else "alert",
            "source": str(item.get("source") or "sentinel"),
            "reference": str(item.get("reference") or alert_name),
            "summary": str(item.get("summary") or "Observed evidence"),
        }
    if isinstance(item, str) and item.strip():
        return {
            "kind": "alert",
            "source": "sentinel",
            "reference": alert_name,
            "summary": item.strip()[:300],
        }
    return None


def _normalize_evidence(raw_evidence: Any, alert_name: str) -> list[dict[str, str]]:
    if not isinstance(raw_evidence, list):
        return []
    out: list[dict[str, str]] = []
    for item in raw_evidence:
        entry = _normalize_evidence_item(item, alert_name)
        if entry is not None:
            out.append(entry)
    return out


def _normalize_action(raw_value: Any, category: str) -> str:
    raw_action = str(raw_value or "").strip().lower()
    if raw_action in _VALID_ACTIONS:
        return raw_action
    fallback = {
        "false_positive_traffic_burst": "no_action_needed",
        "bad_config_env": "rollback_config",
        "unknown": "scale_or_tune",
    }
    return fallback.get(category, "apply_patch")


def _normalize_report_payload(raw: dict[str, Any], context: TriageContext) -> dict[str, Any]:
    """Normalize local/cloud LLM JSON output cleanly into strict IncidentReport shape."""
    data = dict(raw)
    category = _normalize_category(data.get("root_cause_category"))
    affected_service = str(data.get("affected_service") or context.service)
    title = str(data.get("title") or f"{category} on {affected_service}")
    summary = str(data.get("summary") or title)

    data["incident_id"] = str(data.get("incident_id") or context.incident_id)
    data["root_cause_category"] = category
    data["severity"] = _normalize_severity(data.get("severity"))
    data["is_false_positive"] = _normalize_is_false_positive(
        data.get("is_false_positive"), category
    )
    data["affected_service"] = affected_service
    data["title"] = title
    data["summary"] = summary
    data["root_cause_explanation"] = str(data.get("root_cause_explanation") or summary)
    data["confidence"] = _normalize_confidence(data.get("confidence"))
    data["cited_trace_ids"] = _normalize_str_list(data.get("cited_trace_ids"))
    data["cited_files"] = _normalize_str_list(data.get("cited_files"))
    data["runbook_used"] = str(data.get("runbook_used") or "")
    data["evidence"] = _normalize_evidence(data.get("evidence"), context.alert_name)
    data["remediation_summary"] = str(
        data.get("remediation_summary") or "Review grounded evidence and remediate target service."
    )
    data["remediation_diff"] = str(
        data.get("remediation_diff") or "# Review service configuration and source code."
    )
    data["recommended_action"] = _normalize_action(data.get("recommended_action"), category)
    return data
