from __future__ import annotations

import os
from typing import Any

import httpx
import pytest

from sentinel_agent.aws import LocalStackAWSOrchestrator
from sentinel_agent.config import Settings

LOCALSTACK_URL = os.getenv("E2E_LOCALSTACK_URL", "http://127.0.0.1:4566")

pytestmark = pytest.mark.integration


def _localstack_settings() -> Settings:
    return Settings(
        aws_integration_enabled=True,
        aws_zero_cost_local_only=True,
        aws_endpoint_url=LOCALSTACK_URL,
        aws_region="us-east-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )


def test_localstack_s3_sqs_sns_lambda_dynamodb_iam_cloudwatch_end_to_end() -> None:
    """Verify real boto3 workflows execute across LocalStack Community services."""
    health = httpx.get(f"{LOCALSTACK_URL.rstrip('/')}/_localstack/health", timeout=5.0)
    assert health.status_code == 200, f"LocalStack unhealthy at {LOCALSTACK_URL}"

    orch = LocalStackAWSOrchestrator(_localstack_settings())
    boot = orch.bootstrap_all()
    assert boot["status"] == "initialized"
    assert boot["actual_aws_deployed"] is False

    # 1. Full Event Pipeline: SQS -> Lambda -> DynamoDB -> SNS -> S3 -> CloudWatch
    pipe = orch.run_event_pipeline("demo-db-pool")
    assert pipe["actual_aws_deployed"] is False
    assert len(pipe["steps"]) == 7
    inc_id = pipe["incident_id"]

    # 2. Amazon S3 upload / download / security policy / lifecycle verification
    s3_key = f"incidents/{inc_id}/report.json"
    obj = orch.s3.download_artifact(s3_key)
    assert inc_id in obj["content"]
    sec = orch.s3.inspect_bucket_security()
    assert sec["public_access_block"]["BlockPublicAcls"] is True
    assert len(sec["lifecycle_rules"]) >= 1

    # 3. Amazon DynamoDB GetItem & GSI Query verification
    ddb_item = orch.dynamodb.get_incident_metadata(inc_id)
    assert ddb_item is not None
    assert ddb_item["s3_report_key"] == s3_key
    queried = orch.dynamodb.query_by_service("order-service")
    assert any(item["incident_id"] == inc_id for item in queried)

    # 4. Amazon SQS Visibility Timeout + Retries -> Dead-Letter Queue verification
    dlq_res = orch.sqs.simulate_retry_to_dlq(
        {"incident_id": f"{inc_id}-poison", "service": "order-service"},
        max_attempts=2,
    )
    assert dlq_res["moved_to_dlq"] is True
    assert dlq_res["dlq_message_count"] >= 1

    # 5. Amazon SNS Topic -> SQS Fanout Subscription + Publish Delivery verification
    sns_status = orch.sns.get_status()
    assert sns_status["subscription_count"] >= 1
    assert any(sub["protocol"] == "sqs" for sub in sns_status["subscriptions"])
    # Consume message delivered via SNS->SQS subscription
    fanout_msgs = orch.sqs.consume_batch(max_messages=5, auto_delete=True)
    assert isinstance(fanout_msgs, list)

    # 6. AWS Lambda explicit error handling verification (force_error=true)
    err_inv = orch.lambda_mgr.invoke_normalizer({"incident_id": inc_id, "force_error": True})
    assert err_inv["function_error"] is not None

    # 7. AWS IAM role separation & simulation verification
    sqs_info = orch.sqs.ensure_queues()
    iam_audit = orch.iam.ensure_and_audit_roles(sqs_queue_arn=sqs_info["queue_arn"])
    assert iam_audit["all_static_checks_passed"] is True
    assert len(iam_audit["roles"]) == 3

    # 8. Amazon CloudWatch Logs, Custom Metrics & Alarm state verification
    cw_snap: dict[str, Any] = orch.cloudwatch.get_telemetry_snapshot(limit=20)
    assert len(cw_snap["log_events"]) >= 1
    assert any(al["alarm_name"] == "sentinel-critical-incidents-alarm" for al in cw_snap["alarms"])
    assert len(cw_snap["metrics"]) >= 1
