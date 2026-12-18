from __future__ import annotations

import json
import logging
from typing import Any

from sentinel_agent.aws.client_factory import AWSClientFactory
from sentinel_agent.aws.cloudwatch_client import CloudWatchTelemetryClient
from sentinel_agent.aws.dynamodb_store import DynamoDBIncidentStore
from sentinel_agent.aws.lambda_normalizer import normalize_event
from sentinel_agent.aws.live_config import LiveAWSConfig
from sentinel_agent.aws.s3_store import S3ArtifactStore
from sentinel_agent.aws.sns_publisher import SNSNotificationPublisher

logger = logging.getLogger("sentinel.live_processor")
if not logger.handlers:
    logging.basicConfig(level=logging.INFO)


def _process_single_record(
    *,
    raw_body: dict[str, Any],
    sqs_message_id: str,
    cfg: LiveAWSConfig,
    dynamodb: DynamoDBIncidentStore,
    sns: SNSNotificationPublisher,
    s3: S3ArtifactStore,
    cw: CloudWatchTelemetryClient,
    aws_request_id: str,
) -> dict[str, Any]:
    if raw_body.get("force_error") is True:
        raise ValueError("Intentional Sentinel demo failure triggered via force_error=true")

    normalized = normalize_event(raw_body)
    incident_id = normalized["normalized_incident_id"]
    service = normalized["service"]
    alert_name = normalized["alert_name"]
    severity = normalized["severity"]

    # 1. Initial DynamoDB state write
    ddb_initial = dynamodb.put_incident_metadata(
        {
            "incident_id": incident_id,
            "service": service,
            "alert_name": alert_name,
            "status": "normalized_in_aws_pipeline",
            "severity": severity,
            "root_cause_category": normalized["root_cause_category"],
            "confidence": 0.94,
            "source": normalized["source"],
        }
    )

    # 2. Publish alert notification through Amazon SNS
    sns_subject = f"[{severity.upper()}] {service}: {alert_name}"
    sns_out = sns.publish_alert(
        subject=sns_subject,
        payload={
            **normalized,
            "sqs_message_id": sqs_message_id,
            "aws_request_id": aws_request_id,
        },
    )

    # 3. Upload grounded JSON evidence artifact to Amazon S3
    report_key = f"incidents/{incident_id}/report.json"
    artifact_doc = {
        "incident": {**ddb_initial, "sns_message_id": sns_out["message_id"]},
        "lambda_normalization": normalized,
        "sns_delivery": sns_out,
        "sqs_message_id": sqs_message_id,
        "aws_request_id": aws_request_id,
        "aws_region": cfg.aws_region,
        "provider": "aws",
        "emulator": False,
    }
    s3_out = s3.upload_artifact(
        key=report_key,
        body=json.dumps(artifact_doc, indent=2),
        content_type="application/json",
        metadata={"incident-id": incident_id, "service": service},
    )

    # 4. Update final DynamoDB status + S3 pointer + SNS ID
    dynamodb.put_incident_metadata(
        {
            **ddb_initial,
            "status": "archived_to_s3",
            "s3_report_key": report_key,
            "sns_message_id": sns_out["message_id"],
        }
    )

    # 5. Emit structured Lambda CloudWatch log + custom CloudWatch metrics
    print(
        json.dumps(
            {
                "event": "sentinel_live_event_processed",
                "incident_id": incident_id,
                "service": service,
                "severity": severity,
                "sqs_message_id": sqs_message_id,
                "sns_message_id": sns_out["message_id"],
                "s3_uri": s3_out["s3_uri"],
                "aws_request_id": aws_request_id,
            }
        )
    )
    cw._cw().put_metric_data(
        Namespace=cfg.aws_cw_metric_namespace,
        MetricData=[
            {
                "MetricName": "CriticalIncidentCount",
                "Dimensions": [{"Name": "Service", "Value": service}],
                "Value": 1.0 if severity in ("critical", "high") else 0.0,
                "Unit": "Count",
            },
            {
                "MetricName": "DiagnosticConfidence",
                "Dimensions": [{"Name": "Service", "Value": service}],
                "Value": 0.94,
                "Unit": "None",
            },
        ],
    )

    return {
        "incident_id": incident_id,
        "sqs_message_id": sqs_message_id,
        "sns_message_id": sns_out["message_id"],
        "s3_uri": s3_out["s3_uri"],
        "normalized": normalized,
        "aws_request_id": aws_request_id,
    }


def handler(
    event: dict[str, Any],
    context: Any,
    *,
    config: LiveAWSConfig | None = None,
    factory: AWSClientFactory | None = None,
    dynamodb: DynamoDBIncidentStore | None = None,
    sns: SNSNotificationPublisher | None = None,
    s3: S3ArtifactStore | None = None,
    cw: CloudWatchTelemetryClient | None = None,
) -> dict[str, Any]:
    """AWS Lambda handler processing real SQS Event Source Mapping batches & direct checks."""
    cfg = config or LiveAWSConfig.from_env()
    cli_factory = factory or AWSClientFactory(cfg)
    ddb_store = dynamodb or DynamoDBIncidentStore(cli_factory)
    sns_pub = sns or SNSNotificationPublisher(cli_factory)
    s3_store = s3 or S3ArtifactStore(cli_factory)
    cw_client = cw or CloudWatchTelemetryClient(cli_factory)
    req_id = getattr(context, "aws_request_id", "local-invoke")

    if isinstance(event, dict) and isinstance(event.get("Records"), list):
        processed: list[dict[str, Any]] = []
        failures: list[dict[str, str]] = []
        for rec in event["Records"]:
            msg_id = str(rec.get("messageId", ""))
            raw_str = rec.get("body", "{}")
            try:
                body_obj = json.loads(raw_str) if isinstance(raw_str, str) else dict(raw_str)
                out = _process_single_record(
                    raw_body=body_obj,
                    sqs_message_id=msg_id,
                    cfg=cfg,
                    dynamodb=ddb_store,
                    sns=sns_pub,
                    s3=s3_store,
                    cw=cw_client,
                    aws_request_id=req_id,
                )
                processed.append(out)
            except Exception as exc:
                logger.exception("Failed processing SQS record %s: %s", msg_id, exc)
                if msg_id:
                    failures.append({"itemIdentifier": msg_id})
                else:
                    raise
        return {
            "statusCode": 200,
            "processed_count": len(processed),
            "processed": processed,
            "batchItemFailures": failures,
        }

    # Direct synchronous lambda:Invoke test (used by UI 'Invoke Lambda' / 'Force Error' button)
    payload_dict = dict(event) if isinstance(event, dict) else {}
    if payload_dict.get("force_error") is True:
        raise ValueError("Intentional demo failure triggered via force_error=true")

    normalized = normalize_event(payload_dict)
    print(
        json.dumps(
            {
                "event": "sentinel_live_lambda_direct_invoke",
                "incident_id": normalized["normalized_incident_id"],
                "aws_request_id": req_id,
            }
        )
    )
    return {
        "statusCode": 200,
        "provider": "aws",
        "aws_request_id": req_id,
        "normalized": normalized,
    }
