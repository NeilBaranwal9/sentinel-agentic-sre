from __future__ import annotations

import hashlib
import json
import os
from datetime import UTC, datetime
from typing import Any

SEVERITY_BY_CATEGORY = {
    "db_pool_exhaustion": "critical",
    "bad_config_env": "critical",
    "memory_leak_pressure": "high",
    "test_regression": "high",
    "downstream_latency_spike": "warning",
    "n_plus_one_queries": "warning",
    "traffic_surge": "warning",
    "false_positive_noise": "info",
}


def normalize_event(event: dict[str, Any], context: Any = None) -> dict[str, Any]:
    """Validate and normalize Sentinel failure/alert event dict."""
    if not isinstance(event, dict):
        raise ValueError("Lambda event payload must be a JSON object.")
    if event.get("force_error"):
        raise ValueError("Simulated Lambda normalization failure requested via force_error=true.")

    unwrapped = event
    records = event.get("Records")
    if isinstance(records, list) and records:
        first = records[0]
        if isinstance(first, dict) and isinstance(first.get("body"), str):
            unwrapped = json.loads(first["body"])
        elif isinstance(first, dict) and isinstance(first.get("Sns"), dict):
            sns_msg = first["Sns"].get("Message", "{}")
            unwrapped = json.loads(sns_msg) if isinstance(sns_msg, str) else {}

    incident_id = str(
        unwrapped.get("incident_id") or unwrapped.get("normalized_incident_id") or ""
    ).strip()
    if not incident_id:
        raise ValueError("Missing required field 'incident_id' in normalization payload.")

    service = str(unwrapped.get("service") or "unknown-service").strip()
    alert_name = str(unwrapped.get("alert_name") or "NormalizedIncident").strip()
    category = str(unwrapped.get("root_cause_category") or "unknown").strip()
    severity = str(
        unwrapped.get("severity") or SEVERITY_BY_CATEGORY.get(category, "warning")
    ).lower()
    source = str(unwrapped.get("source") or "sentinel-webhook").strip()
    error_count = int(unwrapped.get("occurrence_count") or unwrapped.get("error_count") or 1)

    digest_input = json.dumps(
        {
            "incident_id": incident_id,
            "service": service,
            "alert_name": alert_name,
            "category": category,
        },
        sort_keys=True,
    ).encode("utf-8")
    payload_sha256 = hashlib.sha256(digest_input).hexdigest()

    request_id = getattr(context, "aws_request_id", "local-invoke")
    function_name = getattr(
        context,
        "function_name",
        os.getenv("AWS_LAMBDA_FUNCTION_NAME", "sentinel-incident-normalizer"),
    )
    exec_env = os.getenv("AWS_EXECUTION_ENV", "").strip() or "localstack-lambda-python3.12"

    return {
        "normalized_incident_id": incident_id,
        "service": service,
        "alert_name": alert_name,
        "root_cause_category": category,
        "severity": severity,
        "source": source,
        "error_count": max(1, error_count),
        "recommended_queue_route": (
            "priority-incident-triage" if severity in ("critical", "high") else "standard-triage"
        ),
        "checksum_sha256": payload_sha256,
        "normalized_at": datetime.now(UTC).isoformat(),
        "lambda_function": function_name,
        "aws_request_id": request_id,
        "execution_environment": exec_env,
    }


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """AWS Lambda entrypoint normalizing heterogeneous Sentinel failure events.

    Supports Alertmanager webhooks, CI/test-runner regressions, and SQS/SNS wrapped
    records. Fails explicitly with ValueError when event contains `force_error=true`
    so callers and dead-letter pipelines can test Lambda error handling paths.
    """
    normalized = normalize_event(event, context)
    return {
        "statusCode": 200,
        "ok": True,
        "normalized": normalized,
    }
