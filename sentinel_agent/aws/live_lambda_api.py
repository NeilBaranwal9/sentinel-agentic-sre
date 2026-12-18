from __future__ import annotations

import base64
import json
import logging
from typing import Any

from sentinel_agent.aws.live_config import LiveAWSConfig
from sentinel_agent.aws.orchestrator import DEMO_AWS_PAYLOADS, LocalStackAWSOrchestrator

logger = logging.getLogger("sentinel.live_api")
if not logger.handlers:
    logging.basicConfig(level=logging.INFO)

_ALLOWED_S3_PREFIXES = ("incidents/", "postmortems/")
_MAX_BODY_BYTES = 4096


def _json_response(status_code: int, payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
        "body": json.dumps(payload, default=str),
    }


def _normalize_route_path(raw_path: str) -> str:
    clean = raw_path.strip() or "/"
    for prefix in ("/api/sentinel/aws", "/api/aws", "/aws"):
        if clean == prefix:
            return "/"
        if clean.startswith(prefix + "/"):
            return clean[len(prefix) :]
    return clean


def _parse_json_body(event: dict[str, Any]) -> dict[str, Any]:
    raw_body = event.get("body")
    if raw_body is None or raw_body == "":
        return {}
    if not isinstance(raw_body, str):
        raise ValueError("Request body must be JSON string.")
    if event.get("isBase64Encoded"):
        raw_bytes = base64.b64decode(raw_body)
        if len(raw_bytes) > _MAX_BODY_BYTES:
            raise ValueError("Payload exceeds 4096-byte limit.")
        raw_body = raw_bytes.decode("utf-8")
    elif len(raw_body.encode("utf-8")) > _MAX_BODY_BYTES:
        raise ValueError("Payload exceeds 4096-byte limit.")
    parsed = json.loads(raw_body)
    if not isinstance(parsed, dict):
        raise ValueError("JSON body must be an object.")
    return parsed


def handler(
    event: dict[str, Any],
    context: Any,
    *,
    orchestrator: LocalStackAWSOrchestrator | None = None,
) -> dict[str, Any]:
    """AWS Lambda Function URL (AWS_IAM) handler serving strictly scoped /api/aws/* operations."""
    cfg = LiveAWSConfig.from_env()
    orch = orchestrator or LocalStackAWSOrchestrator(cfg)

    http_ctx = event.get("requestContext", {}).get("http", {})
    method = str(http_ctx.get("method") or event.get("httpMethod") or "GET").upper()
    raw_path = str(event.get("rawPath") or event.get("path") or "/")
    route = _normalize_route_path(raw_path)
    query = event.get("queryStringParameters") or {}

    try:
        if method == "GET" and route == "/status":
            snap = orch.status_snapshot()
            return _json_response(200, snap)

        if route == "/bootstrap":
            return _json_response(
                403,
                {"error": "Runtime resource creation is forbidden on live public API."},
            )

        if method == "POST" and route == "/pipeline/run":
            body = _parse_json_body(event)
            scenario_id = str(body.get("scenario_id", "demo-db-pool")).strip()
            if scenario_id not in DEMO_AWS_PAYLOADS:
                return _json_response(
                    400, {"error": f"Scenario '{scenario_id}' is not allowlisted."}
                )
            res = orch.run_event_pipeline(scenario_id)
            return _json_response(200, res)

        if method == "GET" and route == "/s3/objects":
            prefix = str(query.get("prefix") or "").strip()
            if ".." in prefix or prefix.startswith("/"):
                return _json_response(400, {"error": "Invalid S3 prefix."})
            if prefix and not prefix.startswith(_ALLOWED_S3_PREFIXES):
                return _json_response(
                    403, {"error": "S3 prefix restricted to incidents/ or postmortems/."}
                )
            return _json_response(
                200,
                {
                    "bucket": cfg.aws_s3_bucket,
                    "security": orch.s3.inspect_bucket_security(),
                    "objects": orch.s3.list_artifacts(prefix=prefix),
                    "mode": "live_aws",
                },
            )

        if method == "GET" and route == "/s3/object":
            key = str(query.get("key") or "").strip()
            if not key or ".." in key or key.startswith("/"):
                return _json_response(400, {"error": "Invalid S3 object key."})
            if not key.startswith(_ALLOWED_S3_PREFIXES):
                return _json_response(
                    403, {"error": "Live S3 reads restricted to incidents/ and postmortems/."}
                )
            try:
                return _json_response(200, orch.s3.download_artifact(key))
            except Exception as exc:
                return _json_response(404, {"error": str(exc)})

        if method == "GET" and route == "/sqs/status":
            return _json_response(
                200,
                {
                    "mode": "live_aws",
                    "queues": orch.sqs.get_queue_metrics(),
                },
            )

        if method == "POST" and route == "/sqs/simulate-dlq":
            dlq_res = orch.sqs.simulate_retry_to_dlq(
                payload={
                    "incident_id": "inc-dlq-poison-pill",
                    "service": "order-service",
                    "reason": "Poison-pill event verifying AWS SQS MaxReceiveCount -> DLQ.",
                },
                max_attempts=2,
            )
            return _json_response(200, {"mode": "live_aws", **dlq_res})

        if method == "GET" and route == "/sns/status":
            return _json_response(
                200,
                {
                    "mode": "live_aws",
                    **orch.get_sns_status_with_deliveries(),
                },
            )

        if method == "GET" and route == "/lambda/status":
            funcs = [orch.lambda_mgr.get_function_status(cfg.aws_lambda_function_name)]
            if cfg.aws_lambda_api_function_name:
                funcs.append(orch.lambda_mgr.get_function_status(cfg.aws_lambda_api_function_name))
            return _json_response(200, {"mode": "live_aws", "functions": funcs})

        if method == "POST" and route == "/lambda/invoke":
            body = _parse_json_body(event)
            scenario_id = str(body.get("scenario_id", "demo-db-pool")).strip()
            force_error = bool(body.get("force_error", False))
            if scenario_id not in DEMO_AWS_PAYLOADS:
                return _json_response(
                    400, {"error": f"Scenario '{scenario_id}' is not allowlisted."}
                )
            ev_payload = dict(DEMO_AWS_PAYLOADS[scenario_id])
            if force_error:
                ev_payload["force_error"] = True
            return _json_response(200, orch.lambda_mgr.invoke_normalizer(ev_payload))

        if method == "GET" and route == "/dynamodb/incidents":
            service = str(query.get("service") or "").strip()
            items = (
                orch.dynamodb.query_by_service(service)
                if service
                else orch.dynamodb.list_all(limit=25)
            )
            return _json_response(
                200,
                {
                    "table": cfg.aws_dynamodb_table_name,
                    "items": items,
                    "mode": "live_aws",
                },
            )

        if method == "GET" and route == "/iam/policies":
            ident = orch.factory.get_caller_identity()
            sqs_info = orch.sqs.get_queue_metrics()
            audit = orch.iam.audit_live_roles(
                sqs_queue_arn=sqs_info["main"]["queue_arn"],
                account_id=ident["account_id"],
            )
            return _json_response(200, {"mode": "live_aws", **audit})

        if method == "GET" and route == "/cloudwatch/telemetry":
            return _json_response(
                200,
                {"mode": "live_aws", **orch.cloudwatch.get_telemetry_snapshot()},
            )

        return _json_response(
            403,
            {"error": f"Unsupported or disallowed live AWS route: {method} {route}"},
        )
    except ValueError as exc:
        return _json_response(400, {"error": str(exc), "provider": "aws", "emulator": False})
    except Exception as exc:
        logger.exception("Live AWS API error on %s %s: %s", method, route, exc)
        return _json_response(
            503,
            {
                "error": str(exc),
                "provider": "aws",
                "emulator": False,
                "healthy": False,
                "region": cfg.aws_region,
            },
        )
