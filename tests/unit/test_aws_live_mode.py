from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import boto3
import pytest
from botocore.stub import Stubber
from fastapi.testclient import TestClient

from sentinel_agent.aws.client_factory import (
    AWSClientFactory,
    AWSLiveConfigurationError,
    mask_account_id,
)
from sentinel_agent.aws.iam_audit import IAMPermissionManager
from sentinel_agent.aws.live_config import LiveAWSConfig
from sentinel_agent.aws.live_lambda_api import handler as live_api_handler
from sentinel_agent.aws.live_lambda_processor import handler as live_processor_handler
from sentinel_agent.aws.orchestrator import LocalStackAWSOrchestrator
from sentinel_agent.aws.s3_store import S3ArtifactStore
from sentinel_agent.aws.sns_publisher import SNSNotificationPublisher
from sentinel_agent.aws.sqs_pipeline import SQSIncidentPipeline
from sentinel_agent.config import Settings
from sentinel_agent.main import create_app


@pytest.mark.unit
def test_live_aws_factory_blocks_emulator_endpoints_and_masks_account_id() -> None:
    assert mask_account_id("123456789012") == "1234****9012"
    bad_live = Settings(
        aws_provider="live",
        aws_integration_enabled=True,
        aws_zero_cost_local_only=False,
        aws_endpoint_url="http://localstack:4566",
    )
    factory = AWSClientFactory(bad_live)
    with pytest.raises(AWSLiveConfigurationError, match="Blocked emulator endpoint"):
        factory.validate_zero_cost_guardrail()

    good_live = Settings(
        aws_provider="live",
        aws_integration_enabled=True,
        aws_zero_cost_local_only=False,
        aws_endpoint_url="",
        aws_region="us-east-1",
    )
    ok_factory = AWSClientFactory(good_live)
    assert ok_factory.is_live_aws is True
    assert ok_factory.validate_zero_cost_guardrail() == ""


@pytest.mark.unit
def test_live_lambda_processor_executes_sqs_to_ddb_sns_s3_and_cw_contracts() -> None:
    cfg = LiveAWSConfig(
        aws_provider="live",
        aws_s3_bucket="sentinel-live-artifacts-123456789012",
        aws_sns_topic_arn="arn:aws:sns:us-east-1:123456789012:sentinel-live-incident-alerts",
        aws_dynamodb_table_name="sentinel-live-incidents",
    )
    factory = AWSClientFactory(cfg)

    written_items: list[dict[str, Any]] = []

    class _FakeDynamo:
        def put_incident_metadata(self, record: dict[str, Any]) -> dict[str, Any]:
            written_items.append(dict(record))
            return dict(record)

    s3_raw = boto3.client(
        "s3", region_name="us-east-1", aws_access_key_id="t", aws_secret_access_key="t"
    )
    sns_raw = boto3.client(
        "sns", region_name="us-east-1", aws_access_key_id="t", aws_secret_access_key="t"
    )
    cw_raw = boto3.client(
        "cloudwatch", region_name="us-east-1", aws_access_key_id="t", aws_secret_access_key="t"
    )
    logs_raw = boto3.client(
        "logs", region_name="us-east-1", aws_access_key_id="t", aws_secret_access_key="t"
    )

    from sentinel_agent.aws.cloudwatch_client import CloudWatchTelemetryClient

    with Stubber(s3_raw) as s3_stub, Stubber(sns_raw) as sns_stub, Stubber(cw_raw) as cw_stub:
        sns_stub.add_response("publish", {"MessageId": "sns-live-msg-1"})
        s3_stub.add_response("put_object", {"ETag": '"etag-live-1"'})
        cw_stub.add_response("put_metric_data", {})

        res = live_processor_handler(
            {
                "Records": [
                    {
                        "messageId": "sqs-msg-1",
                        "body": json.dumps(
                            {
                                "incident_id": "inc-live-001",
                                "service": "order-service",
                                "alert_name": "DBPoolExhausted",
                                "root_cause_category": "db_pool_exhaustion",
                                "severity": "critical",
                            }
                        ),
                    }
                ]
            },
            None,
            config=cfg,
            factory=factory,
            dynamodb=_FakeDynamo(),  # type: ignore[arg-type]
            sns=SNSNotificationPublisher(factory, sns_client=sns_raw),
            s3=S3ArtifactStore(factory, client=s3_raw),
            cw=CloudWatchTelemetryClient(factory, logs_client=logs_raw, cw_client=cw_raw),
        )
        assert res["statusCode"] == 200
        assert res["processed_count"] == 1
        assert res["batchItemFailures"] == []
        assert written_items[-1]["status"] == "archived_to_s3"
        assert written_items[-1]["sns_message_id"] == "sns-live-msg-1"

    # Batch item failure reporting when poison record arrives in SQS ESM batch
    fail_batch = live_processor_handler(
        {
            "Records": [
                {
                    "messageId": "sqs-poison-1",
                    "body": json.dumps({"incident_id": "inc-bad", "force_error": True}),
                }
            ]
        },
        None,
        config=cfg,
        factory=factory,
        dynamodb=_FakeDynamo(),  # type: ignore[arg-type]
    )
    assert fail_batch["batchItemFailures"] == [{"itemIdentifier": "sqs-poison-1"}]


@pytest.mark.unit
def test_live_api_lambda_and_routes_enforce_fail_closed_and_allowlists() -> None:
    cfg = LiveAWSConfig(
        aws_provider="live",
        aws_s3_bucket="sentinel-live-artifacts-123456789012",
        aws_sns_topic_arn="arn:aws:sns:us-east-1:123456789012:sentinel-live-incident-alerts",
        aws_dynamodb_table_name="sentinel-live-incidents",
    )
    factory = AWSClientFactory(cfg)

    class _FakeOrch(LocalStackAWSOrchestrator):
        def __init__(self) -> None:
            super().__init__(cfg, factory=factory)

        def status_snapshot(self) -> dict[str, Any]:
            return {
                "provider": "aws",
                "emulator": False,
                "actual_aws_deployed": True,
                "healthy": True,
                "region": "us-east-1",
                "masked_account_id": "1234****9012",
                "environment_badge": "LIVE AWS",
                "iac_badge": "TERRAFORM — LIVE SERVERLESS STACK",
                "services": [],
            }

        def run_event_pipeline(
            self, scenario_key: str, custom_payload: dict[str, Any] | None = None
        ) -> dict[str, Any]:
            return {
                "pipeline_run_id": "aws-pipe-live01",
                "incident_id": f"{scenario_key}-live01",
                "provider": "aws",
                "emulator": False,
                "actual_aws_deployed": True,
                "steps": [],
            }

    fake_orch = _FakeOrch()

    # Allowed status route
    ok = live_api_handler(
        {"requestContext": {"http": {"method": "GET"}}, "rawPath": "/api/aws/status"},
        None,
        orchestrator=fake_orch,
    )
    assert ok["statusCode"] == 200
    assert json.loads(ok["body"])["provider"] == "aws"

    # Bootstrap strictly forbidden
    boot = live_api_handler(
        {"requestContext": {"http": {"method": "POST"}}, "rawPath": "/api/aws/bootstrap"},
        None,
        orchestrator=fake_orch,
    )
    assert boot["statusCode"] == 403

    # Unlisted scenario rejected
    bad_scen = live_api_handler(
        {
            "requestContext": {"http": {"method": "POST"}},
            "rawPath": "/api/aws/pipeline/run",
            "body": json.dumps({"scenario_id": "arbitrary-script"}),
        },
        None,
        orchestrator=fake_orch,
    )
    assert bad_scen["statusCode"] == 400

    # Disallowed S3 prefix rejected
    bad_s3 = live_api_handler(
        {
            "requestContext": {"http": {"method": "GET"}},
            "rawPath": "/api/aws/s3/object",
            "queryStringParameters": {"key": "secrets/creds.json"},
        },
        None,
        orchestrator=fake_orch,
    )
    assert bad_s3["statusCode"] == 403

    # FastAPI routes fail explicitly with 503 when live AWS is unavailable (never faking LocalStack)
    live_settings = Settings(
        aws_provider="live",
        aws_integration_enabled=True,
        aws_zero_cost_local_only=False,
        aws_endpoint_url="",
        aws_region="us-east-1",
    )
    app = create_app(settings=live_settings)
    with TestClient(app) as client:
        assert client.post("/aws/bootstrap").status_code == 403
        bad_res = client.post("/aws/pipeline/run", json={"scenario_id": "unlisted"})
        assert bad_res.status_code == 400
        # Override status check to fail explicitly
        broken = LocalStackAWSOrchestrator(live_settings)
        monkey = pytest.MonkeyPatch()
        monkey.setattr(
            broken.factory,
            "get_caller_identity",
            lambda: (_ for _ in ()).throw(RuntimeError("No live credentials")),
        )
        with pytest.raises(RuntimeError, match="No live credentials"):
            broken.status_snapshot()
        monkey.undo()


@pytest.mark.unit
def test_live_sqs_dlq_and_iam_audit_live_read_only_contracts() -> None:
    cfg = LiveAWSConfig(
        aws_provider="live",
        aws_s3_bucket="sentinel-live-artifacts-123456789012",
        aws_sqs_queue_name="sentinel-live-incident-queue",
        aws_sqs_dlq_name="sentinel-live-incident-dlq",
        aws_sqs_dlq_probe_queue_name="sentinel-live-dlq-probe",
        aws_dynamodb_table_name="sentinel-live-incidents",
        aws_iam_role_prefix="sentinel-live",
    )
    factory = AWSClientFactory(cfg)

    sqs_raw = boto3.client(
        "sqs", region_name="us-east-1", aws_access_key_id="t", aws_secret_access_key="t"
    )
    with Stubber(sqs_raw) as sqs_stub:
        sqs_stub.add_response("get_queue_url", {"QueueUrl": "https://sqs.us-east-1/main-probe"})
        sqs_stub.add_response("get_queue_url", {"QueueUrl": "https://sqs.us-east-1/dlq"})
        sqs_stub.add_response("send_message", {"MessageId": "live-poison-1"})
        sqs_stub.add_response(
            "receive_message",
            {"Messages": [{"MessageId": "live-poison-1", "ReceiptHandle": "rh1"}]},
        )
        sqs_stub.add_response("change_message_visibility", {})
        sqs_stub.add_response(
            "receive_message",
            {"Messages": [{"MessageId": "live-poison-1", "ReceiptHandle": "rh2"}]},
        )
        sqs_stub.add_response("change_message_visibility", {})
        sqs_stub.add_response("receive_message", {"Messages": []})
        sqs_stub.add_response(
            "receive_message",
            {"Messages": [{"MessageId": "live-poison-1", "ReceiptHandle": "rh-dlq"}]},
        )
        sqs_stub.add_response("delete_message", {})
        sqs_pipe = SQSIncidentPipeline(factory, client=sqs_raw)
        dlq_out = sqs_pipe.simulate_retry_to_dlq({"incident_id": "inc-dlq"}, max_attempts=2)
        assert dlq_out["moved_to_dlq"] is True
        assert dlq_out["source_queue"] == "sentinel-live-dlq-probe"

    iam_raw = boto3.client(
        "iam", region_name="us-east-1", aws_access_key_id="t", aws_secret_access_key="t"
    )
    policy_doc = json.dumps(
        {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Effect": "Allow",
                    "Action": ["dynamodb:GetItem"],
                    "Resource": [
                        "arn:aws:dynamodb:us-east-1:123456789012:table/sentinel-live-incidents"
                    ],
                }
            ],
        }
    )
    with Stubber(iam_raw) as iam_stub:
        for role_name in (
            "sentinel-live-investigation-role",
            "sentinel-live-storage-role",
            "sentinel-live-remediation-role",
        ):
            iam_stub.add_response(
                "get_role",
                {
                    "Role": {
                        "Path": "/",
                        "RoleName": role_name,
                        "RoleId": "AROA1234567890EXAMPLE",
                        "Arn": f"arn:aws:iam::123456789012:role/{role_name}",
                        "CreateDate": datetime.now(UTC),
                    }
                },
            )
            iam_stub.add_response(
                "get_role_policy",
                {"RoleName": role_name, "PolicyName": "p", "PolicyDocument": policy_doc},
            )
            iam_stub.add_response(
                "simulate_principal_policy",
                {
                    "EvaluationResults": [
                        {"EvalActionName": "dynamodb:GetItem", "EvalDecision": "allowed"},
                        {"EvalActionName": "s3:DeleteBucket", "EvalDecision": "implicitDeny"},
                    ]
                },
            )
        iam_mgr = IAMPermissionManager(factory, client=iam_raw)
        audit = iam_mgr.audit_live_roles(
            sqs_queue_arn="arn:aws:sqs:us-east-1:123456789012:sentinel-live-incident-queue",
            account_id="123456789012",
        )
        assert audit["all_static_checks_passed"] is True
        assert "live AWS IAM" in audit["iam_enforcement_note"]
        assert len(audit["roles"]) == 3


@pytest.mark.unit
def test_live_orchestrator_status_pipeline_and_all_lambda_api_routes() -> None:
    cfg = LiveAWSConfig(
        aws_provider="live",
        aws_integration_enabled=True,
        aws_zero_cost_local_only=False,
        aws_s3_bucket="sentinel-live-artifacts-123456789012",
        aws_sns_topic_arn="arn:aws:sns:us-east-1:123456789012:sentinel-live-incident-alerts",
        aws_dynamodb_table_name="sentinel-live-incidents",
    )
    factory = AWSClientFactory(cfg)
    sts_raw = boto3.client(
        "sts", region_name="us-east-1", aws_access_key_id="t", aws_secret_access_key="t"
    )
    with Stubber(sts_raw) as sts_stub:
        sts_stub.add_response(
            "get_caller_identity",
            {
                "UserId": "AIDATEST",
                "Account": "123456789012",
                "Arn": "arn:aws:iam::123456789012:user/test",
            },
        )
        monkey = pytest.MonkeyPatch()
        monkey.setattr(factory, "client", lambda svc: sts_raw if svc == "sts" else None)
        ident = factory.get_caller_identity()
        assert ident["masked_account_id"] == "1234****9012"
        monkey.undo()

    class _FakeS3:
        def head_bucket(self) -> dict[str, Any]:
            return {"bucket": cfg.aws_s3_bucket, "accessible": True}

        def head_object(self, key: str) -> dict[str, Any] | None:
            return {
                "bucket": cfg.aws_s3_bucket,
                "key": key,
                "s3_uri": f"s3://{cfg.aws_s3_bucket}/{key}",
                "etag": "etag123",
                "size_bytes": 256,
                "content_type": "application/json",
            }

        def inspect_bucket_security(self) -> dict[str, Any]:
            return {"public_access_block": {"BlockPublicAcls": True}}

        def list_artifacts(self, prefix: str = "") -> list[dict[str, Any]]:
            return [{"key": f"{prefix}incidents/demo/report.json", "size_bytes": 256}]

        def download_artifact(self, key: str) -> dict[str, Any]:
            if "missing" in key:
                raise KeyError("NoSuchKey")
            return {"key": key, "content": '{"ok":true}', "content_type": "application/json"}

    class _FakeSQS:
        def get_queue_metrics(self) -> dict[str, Any]:
            return {
                "main": {
                    "queue_name": cfg.aws_sqs_queue_name,
                    "queue_arn": "arn:aws:sqs:us-east-1:123456789012:sentinel-live-incident-queue",
                    "messages_available": 0,
                }
            }

        def publish_event(self, payload: dict[str, Any]) -> dict[str, Any]:
            return {
                "message_id": "sqs-live-1",
                "queue_name": cfg.aws_sqs_queue_name,
                "payload": payload,
            }

        def simulate_retry_to_dlq(self, **_kwargs: Any) -> dict[str, Any]:
            return {
                "source_queue": cfg.aws_sqs_dlq_probe_queue_name,
                "dlq_name": cfg.aws_sqs_dlq_name,
                "published_message_id": "poison-live-1",
                "delivery_attempts": 2,
                "moved_to_dlq": True,
                "dlq_message_count": 1,
            }

    class _FakeSNS:
        topic_name = cfg.aws_sns_topic_name

        def get_status(
            self, recent_deliveries: list[dict[str, Any]] | None = None
        ) -> dict[str, Any]:
            return {
                "topic_name": cfg.aws_sns_topic_name,
                "topic_arn": cfg.aws_sns_topic_arn,
                "subscription_count": 1,
                "subscriptions": [
                    {"protocol": "sqs", "endpoint": "arn:sqs", "subscription_arn": "sub:1"}
                ],
                "recent_deliveries": recent_deliveries or [],
            }

    class _FakeDDB:
        table_name = cfg.aws_dynamodb_table_name

        def describe_live_table(self) -> dict[str, Any]:
            return {"table_name": cfg.aws_dynamodb_table_name, "status": "ACTIVE"}

        def get_incident_metadata(self, incident_id: str) -> dict[str, Any] | None:
            return {
                "incident_id": incident_id,
                "service": "order-service",
                "alert_name": "DBPoolExhausted",
                "severity": "critical",
                "status": "archived_to_s3",
                "sns_message_id": "sns-live-1",
                "s3_report_key": f"incidents/{incident_id}/report.json",
            }

        def list_all(self, limit: int = 25) -> list[dict[str, Any]]:
            return [self.get_incident_metadata("inc-aws-db-pool-1") or {}][:limit]

        def query_by_service(self, service: str) -> list[dict[str, Any]]:
            return [
                {
                    **(self.get_incident_metadata("inc-aws-db-pool-1") or {}),
                    "service": service,
                }
            ]

    class _FakeLam:
        def get_function_status(self, function_name: str | None = None) -> dict[str, Any]:
            return {
                "function_name": function_name or cfg.aws_lambda_function_name,
                "function_arn": f"arn:aws:lambda:us-east-1:123456789012:function:{function_name}",
                "runtime": "python3.12",
                "handler": "handler",
                "state": "Active",
                "memory_size": 256,
                "timeout": 15,
                "last_modified": "2026-12-08T00:00:00Z",
                "architectures": ["arm64"],
            }

        def invoke_normalizer(self, payload: dict[str, Any]) -> dict[str, Any]:
            return {
                "function_name": cfg.aws_lambda_function_name,
                "status_code": 200,
                "function_error": "Unhandled" if payload.get("force_error") else None,
                "payload": {"statusCode": 200, "normalized": {"service": payload.get("service")}},
            }

    class _FakeIAM:
        def audit_live_roles(self, **_kwargs: Any) -> dict[str, Any]:
            return {
                "all_static_checks_passed": True,
                "iam_enforcement_note": "Verified read-only against live AWS IAM.",
                "roles": [{"role_name": "sentinel-live-investigation-role"}],
            }

    class _FakeCW:
        def get_telemetry_snapshot(self, limit: int = 20) -> dict[str, Any]:
            return {
                "log_group": cfg.aws_cw_log_group,
                "log_stream": "2026/12/08/[$LATEST]abc",
                "log_events": [{"timestamp_ms": 1, "message": "ok"}][:limit],
                "alarms": [{"alarm_name": cfg.aws_cw_alarm_name, "state_value": "OK"}],
                "metrics": [{"metric_name": "CriticalIncidentCount"}],
            }

    orch = LocalStackAWSOrchestrator(
        cfg,
        factory=factory,
        s3=_FakeS3(),  # type: ignore[arg-type]
        sqs=_FakeSQS(),  # type: ignore[arg-type]
        sns=_FakeSNS(),  # type: ignore[arg-type]
        lambda_mgr=_FakeLam(),  # type: ignore[arg-type]
        dynamodb=_FakeDDB(),  # type: ignore[arg-type]
        iam=_FakeIAM(),  # type: ignore[arg-type]
        cloudwatch=_FakeCW(),  # type: ignore[arg-type]
    )
    mp = pytest.MonkeyPatch()
    mp.setattr(
        factory,
        "get_caller_identity",
        lambda: {"account_id": "123456789012", "masked_account_id": "1234****9012"},
    )

    try:
        snap = orch.status_snapshot()
        assert snap["provider"] == "aws"
        assert snap["emulator"] is False
        assert snap["actual_aws_deployed"] is True
        assert snap["environment_badge"] == "LIVE AWS"
        assert snap["masked_account_id"] == "1234****9012"

        pipe = orch.run_event_pipeline("demo-db-pool")
        assert pipe["provider"] == "aws"
        assert pipe["actual_aws_deployed"] is True
        assert len(pipe["steps"]) == 6

        # Exercise every allowed route on live_lambda_api.handler
        for method, path, extra in (
            ("GET", "/api/aws/status", {}),
            (
                "POST",
                "/api/aws/pipeline/run",
                {"body": json.dumps({"scenario_id": "demo-db-pool"})},
            ),
            ("GET", "/api/aws/s3/objects", {"queryStringParameters": {"prefix": "incidents/"}}),
            (
                "GET",
                "/api/aws/s3/object",
                {"queryStringParameters": {"key": "incidents/demo/report.json"}},
            ),
            ("GET", "/api/aws/sqs/status", {}),
            ("POST", "/api/aws/sqs/simulate-dlq", {}),
            ("GET", "/api/aws/sns/status", {}),
            ("GET", "/api/aws/lambda/status", {}),
            (
                "POST",
                "/api/aws/lambda/invoke",
                {"body": json.dumps({"scenario_id": "demo-db-pool", "force_error": True})},
            ),
            (
                "GET",
                "/api/aws/dynamodb/incidents",
                {"queryStringParameters": {"service": "order-service"}},
            ),
            ("GET", "/api/aws/iam/policies", {}),
            ("GET", "/api/aws/cloudwatch/telemetry", {}),
        ):
            r = live_api_handler(
                {"requestContext": {"http": {"method": method}}, "rawPath": path, **extra},
                None,
                orchestrator=orch,
            )
            assert r["statusCode"] == 200, (method, path, r)

        # Error & validation guards on live_lambda_api
        assert (
            live_api_handler(
                {
                    "requestContext": {"http": {"method": "GET"}},
                    "rawPath": "/api/aws/s3/object",
                    "queryStringParameters": {"key": "incidents/missing.json"},
                },
                None,
                orchestrator=orch,
            )["statusCode"]
            == 404
        )
        assert (
            live_api_handler(
                {
                    "requestContext": {"http": {"method": "POST"}},
                    "rawPath": "/api/aws/pipeline/run",
                    "body": "{bad-json",
                },
                None,
                orchestrator=orch,
            )["statusCode"]
            == 400
        )
        assert (
            live_api_handler(
                {
                    "requestContext": {"http": {"method": "GET"}},
                    "rawPath": "/api/aws/unknown",
                },
                None,
                orchestrator=orch,
            )["statusCode"]
            == 403
        )

        # Exercise routes_aws FastAPI endpoints in live mode
        live_cfg = Settings(
            aws_provider="live",
            aws_integration_enabled=True,
            aws_zero_cost_local_only=False,
            aws_endpoint_url="",
            aws_region="us-east-1",
            demo_mode=True,
        )
        mp.setattr("sentinel_agent.main.LocalStackAWSOrchestrator", lambda _cfg: orch)
        app = create_app(settings=live_cfg)
        with TestClient(app) as client:
            assert client.get("/aws/status").status_code == 200
            assert (
                client.post("/aws/pipeline/run", json={"scenario_id": "demo-db-pool"}).status_code
                == 200
            )
            assert client.get("/aws/s3/objects?prefix=incidents/").status_code == 200
            assert client.get("/aws/s3/objects?prefix=bad/").status_code == 403
            assert client.get("/aws/s3/object?key=incidents/demo/report.json").status_code == 200
            assert client.get("/aws/sqs/status").status_code == 200
            assert client.post("/aws/sqs/simulate-dlq").status_code == 200
            assert client.get("/aws/sns/status").status_code == 200
            assert client.get("/aws/lambda/status").status_code == 200
            assert (
                client.post("/aws/lambda/invoke", json={"scenario_id": "demo-db-pool"}).status_code
                == 200
            )
            assert client.get("/aws/dynamodb/incidents").status_code == 200
            assert client.get("/aws/iam/policies").status_code == 200
            assert client.get("/aws/cloudwatch/telemetry").status_code == 200
    finally:
        mp.undo()
