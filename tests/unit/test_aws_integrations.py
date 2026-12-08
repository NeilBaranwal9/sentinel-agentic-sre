from __future__ import annotations

import io
import json
from datetime import UTC, datetime
from typing import Any

import boto3
import pytest
from botocore.stub import Stubber
from fastapi.testclient import TestClient

from sentinel_agent.aws import (
    AWSClientFactory,
    CloudWatchTelemetryClient,
    LambdaNormalizerManager,
    S3ArtifactStore,
    SNSNotificationPublisher,
    SQSIncidentPipeline,
    ZeroCostAWSViolationError,
    validate_iam_policy_least_privilege,
)
from sentinel_agent.aws.client_factory import is_localstack_endpoint
from sentinel_agent.aws.lambda_manager import build_normalizer_zip
from sentinel_agent.aws.lambda_normalizer import handler as lambda_handler
from sentinel_agent.config import Settings
from sentinel_agent.main import create_app


@pytest.mark.unit
def test_zero_cost_guardrail_blocks_non_local_endpoints() -> None:
    assert is_localstack_endpoint("http://localhost:4566")
    assert is_localstack_endpoint("http://localstack:4566")
    assert not is_localstack_endpoint("https://s3.us-east-1.amazonaws.com")

    bad_settings = Settings(
        aws_integration_enabled=True,
        aws_zero_cost_local_only=True,
        aws_endpoint_url="https://sqs.us-east-1.amazonaws.com",
    )
    factory = AWSClientFactory(bad_settings)
    with pytest.raises(ZeroCostAWSViolationError, match="zero-cost constraint"):
        factory.validate_zero_cost_guardrail()


@pytest.mark.unit
def test_lambda_normalizer_handles_direct_sqs_and_error_payloads() -> None:
    res = lambda_handler(
        {
            "incident_id": "inc-101",
            "service": "order-service",
            "root_cause_category": "db_pool_exhaustion",
            "occurrence_count": 4,
        },
        None,
    )
    assert res["statusCode"] == 200
    assert res["normalized"]["severity"] == "critical"
    assert res["normalized"]["recommended_queue_route"] == "priority-incident-triage"

    wrapped = lambda_handler(
        {
            "Records": [
                {
                    "body": json.dumps(
                        {
                            "incident_id": "inc-102",
                            "service": "inventory-service",
                            "root_cause_category": "downstream_latency_spike",
                        }
                    )
                }
            ]
        },
        None,
    )
    assert wrapped["normalized"]["normalized_incident_id"] == "inc-102"
    assert wrapped["normalized"]["severity"] == "warning"

    with pytest.raises(ValueError, match="force_error=true"):
        lambda_handler({"incident_id": "inc-err", "force_error": True}, None)

    zip_bytes = build_normalizer_zip()
    assert len(zip_bytes) > 500


@pytest.mark.unit
def test_iam_least_privilege_validator_rejects_wildcards_and_accepts_sentinel_roles() -> None:
    bad_policy = {
        "Version": "2012-10-17",
        "Statement": [{"Effect": "Allow", "Action": "*", "Resource": "*"}],
    }
    bad_res = validate_iam_policy_least_privilege(bad_policy)
    assert not bad_res["valid"]
    assert bad_res["violations"]

    cfg = Settings(
        aws_integration_enabled=False,
        aws_endpoint_url="http://localhost:4566",
    )
    app = create_app(settings=cfg)
    with TestClient(app) as client:
        iam_resp = client.get("/aws/iam/policies")
        assert iam_resp.status_code == 200
        data = iam_resp.json()
        assert data["all_static_checks_passed"] is True
        assert {r["role_name"] for r in data["roles"]} == {
            "sentinel-investigation-role",
            "sentinel-storage-role",
            "sentinel-remediation-role",
        }
        status_resp = client.get("/aws/status")
        assert status_resp.status_code == 200
        assert status_resp.json()["actual_aws_deployed"] is False
        assert "NO AWS RESOURCES DEPLOYED" in status_resp.json()["environment_badge"]


@pytest.mark.unit
def test_botocore_stubbed_aws_clients_execute_clean_contracts() -> None:
    cfg = Settings(
        aws_integration_enabled=True,
        aws_endpoint_url="http://localhost:4566",
        aws_region="us-east-1",
    )
    factory = AWSClientFactory(cfg)

    # S3 Stubber
    s3_raw = boto3.client(
        "s3", region_name="us-east-1", aws_access_key_id="t", aws_secret_access_key="t"
    )
    with Stubber(s3_raw) as s3_stub:
        s3_stub.add_response("put_object", {"ETag": '"abc123"'})
        s3_stub.add_response(
            "get_object",
            {
                "Body": io.BytesIO(b'{"ok":true}'),
                "ContentType": "application/json",
                "ETag": '"abc123"',
            },
        )
        s3_stub.add_response(
            "list_objects_v2",
            {
                "Contents": [
                    {
                        "Key": "incidents/i1/report.json",
                        "Size": 11,
                        "ETag": '"abc123"',
                        "LastModified": datetime.now(UTC),
                    }
                ]
            },
        )
        store = S3ArtifactStore(factory, client=s3_raw)
        up = store.upload_artifact(key="incidents/i1/report.json", body='{"ok":true}')
        assert up["s3_uri"] == f"s3://{cfg.aws_s3_bucket}/incidents/i1/report.json"
        dl = store.download_artifact("incidents/i1/report.json")
        assert dl["content"] == '{"ok":true}'
        objs = store.list_artifacts()
        assert len(objs) == 1

    # SQS & SNS Stubbers
    sqs_raw = boto3.client(
        "sqs", region_name="us-east-1", aws_access_key_id="t", aws_secret_access_key="t"
    )
    sns_raw = boto3.client(
        "sns", region_name="us-east-1", aws_access_key_id="t", aws_secret_access_key="t"
    )
    with Stubber(sqs_raw) as sqs_stub, Stubber(sns_raw) as sns_stub:
        sqs_stub.add_response("get_queue_url", {"QueueUrl": "http://localhost:4566/0/q"})
        sqs_stub.add_response("send_message", {"MessageId": "m-1"})
        sqs_pipe = SQSIncidentPipeline(factory, client=sqs_raw)
        sent = sqs_pipe.publish_event({"incident_id": "inc-1", "service": "order-service"})
        assert sent["message_id"] == "m-1"

        sns_stub.add_response("create_topic", {"TopicArn": "arn:aws:sns:us-east-1:000:t"})
        sns_stub.add_response("publish", {"MessageId": "sns-1"})
        sns_pub = SNSNotificationPublisher(factory, sns_client=sns_raw, sqs_client=sqs_raw)
        pub = sns_pub.publish_alert(
            subject="Alert", payload={"incident_id": "inc-1", "service": "order-service"}
        )
        assert pub["message_id"] == "sns-1"

    # Lambda & CloudWatch Stubbers
    lam_raw = boto3.client(
        "lambda", region_name="us-east-1", aws_access_key_id="t", aws_secret_access_key="t"
    )
    logs_raw = boto3.client(
        "logs", region_name="us-east-1", aws_access_key_id="t", aws_secret_access_key="t"
    )
    cw_raw = boto3.client(
        "cloudwatch", region_name="us-east-1", aws_access_key_id="t", aws_secret_access_key="t"
    )
    with Stubber(lam_raw) as lam_stub, Stubber(logs_raw) as logs_stub, Stubber(cw_raw) as cw_stub:
        lam_stub.add_response(
            "get_function", {"Configuration": {"FunctionName": cfg.aws_lambda_function_name}}
        )
        lam_stub.add_response(
            "invoke", {"StatusCode": 200, "Payload": io.BytesIO(b'{"statusCode":200,"ok":true}')}
        )
        lam_mgr = LambdaNormalizerManager(factory, lambda_client=lam_raw)
        inv = lam_mgr.invoke_normalizer({"incident_id": "inc-1"})
        assert inv["payload"]["ok"] is True

        logs_stub.add_response("put_log_events", {"nextSequenceToken": "1"})
        cw_stub.add_response("put_metric_data", {})
        cw_stub.add_response("set_alarm_state", {})
        cw = CloudWatchTelemetryClient(factory, logs_client=logs_raw, cw_client=cw_raw)
        cw_res = cw.publish_incident_telemetry(
            incident_id="inc-1",
            service="order-service",
            severity="critical",
            confidence=0.95,
            mttr_seconds=2.0,
            message="ok",
            trigger_alarm_state=True,
        )
        assert cw_res["alarm_state_updated"] == "ALARM"


@pytest.mark.unit
def test_aws_clients_extended_contracts_with_stubber_and_in_memory_ddb() -> None:
    cfg = Settings(
        aws_integration_enabled=True,
        aws_endpoint_url="http://localhost:4566",
        aws_region="us-west-2",
    )
    factory = AWSClientFactory(cfg)

    # S3 ensure_bucket + inspect_bucket_security (non-us-east-1 branch)
    s3_raw = boto3.client(
        "s3", region_name="us-west-2", aws_access_key_id="t", aws_secret_access_key="t"
    )
    with Stubber(s3_raw) as s3_stub:
        s3_stub.add_client_error("head_bucket", service_error_code="404")
        s3_stub.add_response("create_bucket", {"Location": f"/{cfg.aws_s3_bucket}"})
        s3_stub.add_response("put_public_access_block", {})
        s3_stub.add_response("put_bucket_policy", {})
        s3_stub.add_response("put_bucket_lifecycle_configuration", {})
        s3_stub.add_response(
            "get_public_access_block",
            {
                "PublicAccessBlockConfiguration": {
                    "BlockPublicAcls": True,
                    "IgnorePublicAcls": True,
                    "BlockPublicPolicy": True,
                    "RestrictPublicBuckets": True,
                }
            },
        )
        s3_stub.add_response("get_bucket_policy", {"Policy": '{"Version":"2012-10-17"}'})
        s3_stub.add_response(
            "get_bucket_lifecycle_configuration",
            {"Rules": [{"ID": "archive-old-postmortems", "Status": "Enabled"}]},
        )
        s3_store = S3ArtifactStore(factory, client=s3_raw)
        ensured = s3_store.ensure_bucket()
        assert ensured["created"] is True
        sec = s3_store.inspect_bucket_security()
        assert sec["public_access_block"]["BlockPublicAcls"] is True
        assert sec["lifecycle_rules"][0]["ID"] == "archive-old-postmortems"

    # SQS ensure_queues, consume_batch (SNS-wrapped), simulate_retry_to_dlq, get_queue_metrics
    sqs_raw = boto3.client(
        "sqs", region_name="us-west-2", aws_access_key_id="t", aws_secret_access_key="t"
    )
    with Stubber(sqs_raw) as sqs_stub:
        sqs_stub.add_response("create_queue", {"QueueUrl": "http://localhost:4566/0/dlq"})
        sqs_stub.add_response(
            "get_queue_attributes",
            {"Attributes": {"QueueArn": "arn:aws:sqs:us-west-2:000:dlq"}},
        )
        sqs_stub.add_response("create_queue", {"QueueUrl": "http://localhost:4566/0/main"})
        sqs_stub.add_response(
            "get_queue_attributes",
            {"Attributes": {"QueueArn": "arn:aws:sqs:us-west-2:000:main"}},
        )
        sqs_pipe = SQSIncidentPipeline(factory, client=sqs_raw)
        q_info = sqs_pipe.ensure_queues(max_receive_count=3)
        assert q_info["dlq_arn"] == "arn:aws:sqs:us-west-2:000:dlq"

        # consume_batch unwrapping SNS Notification envelope
        sqs_stub.add_response("get_queue_url", {"QueueUrl": "http://localhost:4566/0/main"})
        sqs_stub.add_response(
            "receive_message",
            {
                "Messages": [
                    {
                        "MessageId": "m-sns",
                        "ReceiptHandle": "rh-1",
                        "Body": json.dumps(
                            {
                                "Type": "Notification",
                                "Message": json.dumps({"incident_id": "inc-wrap"}),
                            }
                        ),
                        "Attributes": {"ApproximateReceiveCount": "1"},
                    }
                ]
            },
        )
        sqs_stub.add_response("delete_message", {})
        consumed = sqs_pipe.consume_batch(max_messages=5, auto_delete=True)
        assert consumed[0]["payload"]["incident_id"] == "inc-wrap"

        # simulate_retry_to_dlq
        sqs_stub.add_response("create_queue", {"QueueUrl": "http://localhost:4566/0/dlq-demo"})
        sqs_stub.add_response(
            "get_queue_attributes",
            {"Attributes": {"QueueArn": "arn:aws:sqs:us-west-2:000:dlq-demo"}},
        )
        sqs_stub.add_response("create_queue", {"QueueUrl": "http://localhost:4566/0/main-demo"})
        sqs_stub.add_response("send_message", {"MessageId": "poison-1"})
        sqs_stub.add_response(
            "receive_message",
            {"Messages": [{"MessageId": "poison-1", "ReceiptHandle": "r-a"}]},
        )
        sqs_stub.add_response("change_message_visibility", {})
        sqs_stub.add_response(
            "receive_message",
            {"Messages": [{"MessageId": "poison-1", "ReceiptHandle": "r-b"}]},
        )
        sqs_stub.add_response("change_message_visibility", {})
        sqs_stub.add_response("receive_message", {"Messages": []})
        sqs_stub.add_response(
            "receive_message",
            {"Messages": [{"MessageId": "poison-1", "ReceiptHandle": "r-dlq"}]},
        )
        sqs_stub.add_response("delete_message", {})
        dlq_res = sqs_pipe.simulate_retry_to_dlq({"incident_id": "inc-poison"}, max_attempts=2)
        assert dlq_res["moved_to_dlq"] is True
        assert dlq_res["delivery_attempts"] == 2

        # get_queue_metrics
        for qn in ("main", "dlq"):
            sqs_stub.add_response("get_queue_url", {"QueueUrl": f"http://localhost:4566/0/{qn}"})
            sqs_stub.add_response(
                "get_queue_attributes",
                {
                    "Attributes": {
                        "QueueArn": f"arn:aws:sqs:us-west-2:000:{qn}",
                        "ApproximateNumberOfMessages": "1",
                        "ApproximateNumberOfMessagesNotVisible": "0",
                        "ApproximateNumberOfMessagesDelayed": "0",
                        "VisibilityTimeout": "15",
                        "RedrivePolicy": "{}",
                    }
                },
            )
        metrics = sqs_pipe.get_queue_metrics()
        assert metrics["main"]["messages_available"] == 1
        assert metrics["dlq"]["queue_name"] == cfg.aws_sqs_dlq_name

    # SNS ensure_topic_and_subscription & get_status
    sns_raw = boto3.client(
        "sns", region_name="us-west-2", aws_access_key_id="t", aws_secret_access_key="t"
    )
    sqs_sns = boto3.client(
        "sqs", region_name="us-west-2", aws_access_key_id="t", aws_secret_access_key="t"
    )
    with Stubber(sns_raw) as sns_stub, Stubber(sqs_sns) as sqs_stub2:
        topic_arn = "arn:aws:sns:us-west-2:000:topic"
        sns_stub.add_response("create_topic", {"TopicArn": topic_arn})
        sqs_stub2.add_response("set_queue_attributes", {})
        sns_stub.add_response("list_subscriptions_by_topic", {"Subscriptions": []})
        sns_stub.add_response("subscribe", {"SubscriptionArn": f"{topic_arn}:sub1"})
        sns_pub = SNSNotificationPublisher(factory, sns_client=sns_raw, sqs_client=sqs_sns)
        sub_out = sns_pub.ensure_topic_and_subscription(
            sqs_queue_arn="arn:aws:sqs:us-west-2:000:main",
            sqs_queue_url="http://localhost:4566/0/main",
        )
        assert sub_out["subscription_arn"].endswith(":sub1")

        sns_stub.add_response("create_topic", {"TopicArn": topic_arn})
        sns_stub.add_response(
            "list_subscriptions_by_topic",
            {
                "Subscriptions": [
                    {
                        "Protocol": "sqs",
                        "Endpoint": "arn:aws:sqs:us-west-2:000:main",
                        "SubscriptionArn": f"{topic_arn}:sub1",
                    }
                ]
            },
        )
        status = sns_pub.get_status()
        assert status["subscription_count"] == 1

    # Lambda create_function + update_function_code paths
    lam_raw = boto3.client(
        "lambda", region_name="us-west-2", aws_access_key_id="t", aws_secret_access_key="t"
    )
    iam_lam = boto3.client(
        "iam", region_name="us-west-2", aws_access_key_id="t", aws_secret_access_key="t"
    )
    with Stubber(lam_raw) as lam_stub, Stubber(iam_lam) as iam_stub:
        iam_stub.add_client_error("get_role", service_error_code="NoSuchEntity")
        iam_stub.add_response(
            "create_role",
            {
                "Role": {
                    "Path": "/",
                    "RoleName": "sentinel-lambda-normalizer-role",
                    "RoleId": "AROA1234567890EXAMPLE",
                    "Arn": "arn:aws:iam::000:role/sentinel-lambda-normalizer-role",
                    "CreateDate": datetime.now(UTC),
                }
            },
        )
        lam_stub.add_client_error("get_function", service_error_code="ResourceNotFoundException")
        lam_stub.add_response(
            "create_function",
            {
                "FunctionName": cfg.aws_lambda_function_name,
                "FunctionArn": (
                    f"arn:aws:lambda:us-west-2:000:function:{cfg.aws_lambda_function_name}"
                ),
                "Runtime": "python3.12",
                "Handler": "lambda_normalizer.handler",
                "State": "Active",
            },
        )
        lam_mgr = LambdaNormalizerManager(factory, lambda_client=lam_raw, iam_client=iam_lam)
        created_fn = lam_mgr.deploy_function()
        assert created_fn["action"] == "created"

        iam_stub.add_response(
            "get_role",
            {
                "Role": {
                    "Path": "/",
                    "RoleName": "sentinel-lambda-normalizer-role",
                    "RoleId": "AROA1234567890EXAMPLE",
                    "Arn": "arn:aws:iam::000:role/sentinel-lambda-normalizer-role",
                    "CreateDate": datetime.now(UTC),
                }
            },
        )
        lam_stub.add_response(
            "get_function",
            {
                "Configuration": {
                    "FunctionName": cfg.aws_lambda_function_name,
                    "FunctionArn": (
                        f"arn:aws:lambda:us-west-2:000:function:{cfg.aws_lambda_function_name}"
                    ),
                    "State": "Active",
                }
            },
        )
        lam_stub.add_response(
            "update_function_code",
            {"FunctionName": cfg.aws_lambda_function_name},
        )
        updated_fn = lam_mgr.deploy_function(force_update=True)
        assert updated_fn["action"] == "updated"

    # CloudWatch ensure_resources & get_telemetry_snapshot
    logs_raw = boto3.client(
        "logs", region_name="us-west-2", aws_access_key_id="t", aws_secret_access_key="t"
    )
    cw_raw = boto3.client(
        "cloudwatch", region_name="us-west-2", aws_access_key_id="t", aws_secret_access_key="t"
    )
    with Stubber(logs_raw) as logs_stub, Stubber(cw_raw) as cw_stub:
        logs_stub.add_response("create_log_group", {})
        logs_stub.add_response("create_log_stream", {})
        cw_stub.add_response("put_metric_alarm", {})
        cw_client = CloudWatchTelemetryClient(factory, logs_client=logs_raw, cw_client=cw_raw)
        cw_init = cw_client.ensure_resources(sns_topic_arn="arn:aws:sns:us-west-2:000:topic")
        assert cw_init["alarm_name"] == "sentinel-critical-incidents-alarm"

        logs_stub.add_response(
            "get_log_events",
            {"events": [{"timestamp": 1700000000000, "message": '{"incident_id":"inc-1"}'}]},
        )
        cw_stub.add_response(
            "describe_alarms",
            {
                "MetricAlarms": [
                    {
                        "AlarmName": "sentinel-critical-incidents-alarm",
                        "StateValue": "ALARM",
                        "StateReason": "Threshold crossed",
                        "MetricName": "CriticalIncidentCount",
                        "Threshold": 1.0,
                    }
                ]
            },
        )
        cw_stub.add_response(
            "list_metrics",
            {
                "Metrics": [
                    {
                        "Namespace": "Sentinel/Observability",
                        "MetricName": "CriticalIncidentCount",
                        "Dimensions": [{"Name": "Service", "Value": "order-service"}],
                    }
                ]
            },
        )
        snap = cw_client.get_telemetry_snapshot(limit=10)
        assert len(snap["log_events"]) == 1
        assert snap["alarms"][0]["state_value"] == "ALARM"


@pytest.mark.unit
def test_dynamodb_store_iam_audit_and_orchestrator_unit_flows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sentinel_agent.aws import (
        DynamoDBIncidentStore,
        IAMPermissionManager,
        LocalStackAWSOrchestrator,
    )
    from sentinel_agent.aws.dynamodb_store import _from_ddb_safe, _to_ddb_safe

    # Decimal conversions
    encoded = _to_ddb_safe({"confidence": 0.94123456, "nested": [1.5, {"x": 2}]})
    decoded = _from_ddb_safe(encoded)
    assert decoded == {"confidence": 0.941235, "nested": [1.5, {"x": 2}]}

    class _FakeTable:
        def __init__(self) -> None:
            self.items: dict[str, dict[str, Any]] = {}

        def put_item(self, Item: dict[str, Any]) -> None:  # noqa: N803
            self.items[Item["incident_id"]] = Item

        def get_item(self, Key: dict[str, str]) -> dict[str, Any]:  # noqa: N803
            item = self.items.get(Key["incident_id"])
            return {"Item": item} if item else {}

        def update_item(self, **kwargs: Any) -> dict[str, Any]:
            iid = kwargs["Key"]["incident_id"]
            item = dict(self.items[iid])
            vals = kwargs["ExpressionAttributeValues"]
            item["status"] = vals[":st"]
            item["updated_at"] = vals[":upd"]
            if ":s3k" in vals:
                item["s3_report_key"] = vals[":s3k"]
            self.items[iid] = item
            return {"Attributes": item}

        def query(self, **kwargs: Any) -> dict[str, Any]:
            return {"Items": list(self.items.values())[: kwargs.get("Limit", 25)]}

        def scan(self, **kwargs: Any) -> dict[str, Any]:
            return {"Items": list(self.items.values())[: kwargs.get("Limit", 50)]}

    class _FakeDDBResource:
        def __init__(self) -> None:
            self.table = _FakeTable()

        def Table(self, _name: str) -> _FakeTable:  # noqa: N802
            return self.table

    cfg = Settings(
        aws_integration_enabled=True,
        aws_endpoint_url="http://localhost:4566",
        aws_region="us-east-1",
    )
    factory = AWSClientFactory(cfg)
    fake_res = _FakeDDBResource()
    ddb = DynamoDBIncidentStore(factory, resource=fake_res)
    ddb_low = boto3.client(
        "dynamodb", region_name="us-east-1", aws_access_key_id="t", aws_secret_access_key="t"
    )
    with Stubber(ddb_low) as ddb_stub:
        ddb_stub.add_client_error("describe_table", service_error_code="ResourceNotFoundException")
        table_arn = f"arn:aws:dynamodb:us-east-1:000:table/{cfg.aws_dynamodb_table_name}"
        ddb_stub.add_response(
            "create_table",
            {
                "TableDescription": {
                    "TableName": cfg.aws_dynamodb_table_name,
                    "TableStatus": "CREATING",
                    "TableArn": table_arn,
                }
            },
        )
        ddb_stub.add_response(
            "describe_table",
            {
                "Table": {
                    "TableName": cfg.aws_dynamodb_table_name,
                    "TableStatus": "ACTIVE",
                    "TableArn": table_arn,
                }
            },
        )
        monkeypatch.setattr(ddb, "_ddb_client", lambda: ddb_low)
        ensured_ddb = ddb.ensure_table()
        assert ensured_ddb["created"] is True

    monkeypatch.setattr(
        ddb,
        "ensure_table",
        lambda: {"table_name": cfg.aws_dynamodb_table_name, "created": False, "status": "ACTIVE"},
    )

    ddb.put_incident_metadata(
        {
            "incident_id": "inc-ddb-1",
            "service": "order-service",
            "alert_name": "PoolExhausted",
            "confidence": 0.92,
        }
    )
    got = ddb.get_incident_metadata("inc-ddb-1")
    assert got is not None and got["confidence"] == 0.92
    upd = ddb.update_incident_status(
        "inc-ddb-1", status="archived_to_s3", s3_report_key="incidents/inc-ddb-1/report.json"
    )
    assert upd["status"] == "archived_to_s3"
    assert len(ddb.query_by_service("order-service")) == 1
    assert len(ddb.list_all()) == 1

    # IAM static checks (NotAction + wildcard service) + IAMPermissionManager Stubber
    bad_not_action = validate_iam_policy_least_privilege(
        {"Statement": [{"Effect": "Allow", "NotAction": "s3:*", "Resource": "*"}]}
    )
    assert not bad_not_action["valid"]
    bad_svc_wildcard = validate_iam_policy_least_privilege(
        {"Statement": [{"Effect": "Allow", "Action": ["s3:*"], "Resource": ["*"]}]}
    )
    assert not bad_svc_wildcard["valid"]

    iam_raw = boto3.client(
        "iam", region_name="us-east-1", aws_access_key_id="t", aws_secret_access_key="t"
    )
    with Stubber(iam_raw) as iam_stub:
        for role_name in (
            "sentinel-investigation-role",
            "sentinel-storage-role",
            "sentinel-remediation-role",
        ):
            iam_stub.add_client_error("get_role", service_error_code="NoSuchEntity")
            iam_stub.add_response(
                "create_role",
                {
                    "Role": {
                        "Path": "/",
                        "RoleName": role_name,
                        "RoleId": "AROA1234567890EXAMPLE",
                        "Arn": f"arn:aws:iam::000:role/{role_name}",
                        "CreateDate": datetime.now(UTC),
                    }
                },
            )
            iam_stub.add_response("put_role_policy", {})
            iam_stub.add_response(
                "simulate_principal_policy",
                {
                    "EvaluationResults": [
                        {"EvalActionName": "dynamodb:GetItem", "EvalDecision": "allowed"},
                        {"EvalActionName": "s3:DeleteBucket", "EvalDecision": "explicitDeny"},
                    ]
                },
            )
        iam_mgr = IAMPermissionManager(factory, client=iam_raw)
        audit = iam_mgr.ensure_and_audit_roles(sqs_queue_arn="arn:aws:sqs:us-east-1:000:main")
        assert audit["all_static_checks_passed"] is True
        assert len(audit["roles"]) == 3

    # End-to-end Orchestrator flow using lightweight fakes + respx health probe
    import respx
    from httpx import Response

    class _FakeS3:
        def ensure_bucket(self) -> dict[str, Any]:
            return {"bucket": cfg.aws_s3_bucket, "created": False}

        def upload_artifact(self, **kwargs: Any) -> dict[str, Any]:
            return {
                "bucket": cfg.aws_s3_bucket,
                "key": kwargs["key"],
                "s3_uri": f"s3://{cfg.aws_s3_bucket}/{kwargs['key']}",
                "size_bytes": len(kwargs["body"]),
            }

        def list_artifacts(self, prefix: str = "") -> list[dict[str, Any]]:
            return [{"key": f"{prefix}report.json", "size_bytes": 42}]

        def inspect_bucket_security(self) -> dict[str, Any]:
            return {"public_access_block": {"BlockPublicAcls": True}}

        def download_artifact(self, key: str) -> dict[str, Any]:
            return {"key": key, "content": '{"ok":true}'}

    class _FakeSQS:
        def ensure_queues(self) -> dict[str, Any]:
            return {
                "queue_arn": "arn:aws:sqs:us-east-1:000:main",
                "queue_url": "http://localhost:4566/0/main",
            }

        def publish_event(self, payload: dict[str, Any]) -> dict[str, Any]:
            return {"message_id": "msg-1", "queue_name": cfg.aws_sqs_queue_name, "payload": payload}

        def consume_batch(self, **_kwargs: Any) -> list[dict[str, Any]]:
            return [{"message_id": "msg-1", "payload": {"incident_id": "inc-aws-db-pool"}}]

        def get_queue_metrics(self) -> dict[str, Any]:
            return {"main": {"messages_available": 0}}

        def simulate_retry_to_dlq(self, **_kwargs: Any) -> dict[str, Any]:
            return {"moved_to_dlq": True, "dlq_message_count": 1}

    class _FakeSNS:
        topic_name = "sentinel-alerts-local"

        def ensure_topic_and_subscription(self, **_kwargs: Any) -> dict[str, Any]:
            return {"topic_arn": "arn:aws:sns:us-east-1:000:topic"}

        def publish_alert(self, **_kwargs: Any) -> dict[str, Any]:
            return {"message_id": "sns-1", "status": "published_to_sns"}

        def get_status(self) -> dict[str, Any]:
            return {"subscription_count": 1, "subscriptions": [], "recent_deliveries": []}

    class _FakeLam:
        def deploy_function(self) -> dict[str, Any]:
            return {"function_name": cfg.aws_lambda_function_name, "state": "Active"}

        def invoke_normalizer(self, payload: dict[str, Any]) -> dict[str, Any]:
            return {
                "function_name": cfg.aws_lambda_function_name,
                "status_code": 200,
                "function_error": None,
                "payload": lambda_handler(payload, None),
            }

    class _FakeCW:
        def ensure_resources(self, **_kwargs: Any) -> dict[str, Any]:
            return {
                "log_group": "/sentinel/events",
                "alarm_name": "sentinel-critical-incidents-alarm",
            }

        def publish_incident_telemetry(self, **_kwargs: Any) -> dict[str, Any]:
            return {
                "alarm_name": "sentinel-critical-incidents-alarm",
                "alarm_state_updated": "ALARM",
            }

        def get_telemetry_snapshot(self) -> dict[str, Any]:
            return {"log_events": [], "alarms": [], "metrics": []}

    orchestrator = LocalStackAWSOrchestrator(
        cfg,
        factory=factory,
        s3=_FakeS3(),  # type: ignore[arg-type]
        sqs=_FakeSQS(),  # type: ignore[arg-type]
        sns=_FakeSNS(),  # type: ignore[arg-type]
        lambda_mgr=_FakeLam(),  # type: ignore[arg-type]
        dynamodb=ddb,
        iam=iam_mgr,
        cloudwatch=_FakeCW(),  # type: ignore[arg-type]
    )
    # Stub IAM calls inside orchestrator.bootstrap_all() without touching LocalStack
    monkeypatch.setattr(
        iam_mgr,
        "ensure_and_audit_roles",
        lambda sqs_queue_arn: {
            "all_static_checks_passed": True,
            "roles": [{"role_name": "sentinel-investigation-role"}],
        },
    )

    pipe = orchestrator.run_event_pipeline("demo-db-pool")
    assert pipe["actual_aws_deployed"] is False
    assert len(pipe["steps"]) == 7

    orchestrator.sync_incident_best_effort(
        incident_id="inc-sync-1",
        service="order-service",
        alert_name="SyncAlert",
        status="approved",
        severity="critical",
        root_cause_category="db_pool_exhaustion",
        confidence=0.9,
        mttr_seconds=1.5,
        markdown_postmortem="# Postmortem",
    )

    with respx.mock(assert_all_called=False) as mock_http:
        mock_http.get("http://localhost:4566/_localstack/health").mock(
            return_value=Response(
                200,
                json={"version": "4.4.0", "services": {"s3": "running", "sqs": "running"}},
            )
        )
        snap = orchestrator.status_snapshot()
        assert snap["localstack_reachable"] is True
        assert snap["services"][0]["status"] == "live_localstack"

    # HTTP routes via routes_aws + DEMO_MODE fail-closed enforcement
    demo_cfg = Settings(
        aws_integration_enabled=True,
        aws_endpoint_url="http://localhost:4566",
        demo_mode=True,
    )
    monkeypatch.setattr(
        "sentinel_agent.main.LocalStackAWSOrchestrator",
        lambda _cfg: orchestrator,
    )
    app = create_app(settings=demo_cfg)
    with TestClient(app) as client:
        assert client.post("/aws/bootstrap").status_code == 403
        assert (
            client.post("/aws/pipeline/run", json={"scenario_id": "custom-unlisted"}).status_code
            == 403
        )
        assert (
            client.post("/aws/pipeline/run", json={"scenario_id": "demo-db-pool"}).status_code
            == 200
        )
        assert client.get("/aws/s3/objects").status_code == 200
        assert client.get("/aws/s3/object?key=../etc/passwd").status_code == 400
        assert client.get("/aws/s3/object?key=incidents/i1/report.json").status_code == 200
        assert client.get("/aws/sqs/status").status_code == 200
        assert client.post("/aws/sqs/simulate-dlq").status_code == 200
        assert client.get("/aws/sns/status").status_code == 200
        assert (
            client.post("/aws/lambda/invoke", json={"scenario_id": "demo-db-pool"}).status_code
            == 200
        )
        assert client.get("/aws/dynamodb/incidents").status_code == 200
        assert client.get("/aws/dynamodb/incidents?service=order-service").status_code == 200
        assert client.get("/aws/iam/policies").status_code == 200
        assert client.get("/aws/cloudwatch/telemetry").status_code == 200


@pytest.mark.unit
def test_localstack_bootstrap_cli_wait_and_main(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx
    import respx

    from sentinel_agent.aws import bootstrap_cli

    with respx.mock(assert_all_called=False) as mock_http:
        mock_http.get("http://localhost:4566/_localstack/health").mock(
            return_value=httpx.Response(
                200,
                json={
                    "services": {
                        "s3": "running",
                        "sqs": "running",
                        "sns": "running",
                        "lambda": "running",
                        "dynamodb": "running",
                        "iam": "running",
                        "logs": "running",
                        "cloudwatch": "running",
                    }
                },
            )
        )
        assert bootstrap_cli.wait_for_localstack("http://localhost:4566", timeout_seconds=5) is True

    monkeypatch.setattr(bootstrap_cli, "wait_for_localstack", lambda *_a, **_kw: True)

    class _DummyOrchestrator:
        def __init__(self, _settings: Any) -> None:
            pass

        def bootstrap_all(self) -> dict[str, Any]:
            return {"status": "initialized"}

        def run_event_pipeline(self, _scenario: str) -> dict[str, Any]:
            return {
                "pipeline_run_id": "aws-pipe-test",
                "incident_id": "inc-aws-db-pool-test",
                "s3_artifact": {"s3_uri": "s3://sentinel-incidents-local/report.json"},
                "steps": [{"stage": "sqs_enqueue"}],
            }

    monkeypatch.setattr(bootstrap_cli, "LocalStackAWSOrchestrator", _DummyOrchestrator)
    assert bootstrap_cli.main() == 0
