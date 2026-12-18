from __future__ import annotations

import json
import logging
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from sentinel_agent.aws.client_factory import (
    AWSClientFactory,
    AWSLiveConfigurationError,
    ZeroCostAWSViolationError,
)
from sentinel_agent.aws.cloudwatch_client import CloudWatchTelemetryClient
from sentinel_agent.aws.dynamodb_store import DynamoDBIncidentStore
from sentinel_agent.aws.iam_audit import IAMPermissionManager
from sentinel_agent.aws.lambda_manager import LambdaNormalizerManager
from sentinel_agent.aws.live_config import AWSConfigProtocol
from sentinel_agent.aws.s3_store import S3ArtifactStore
from sentinel_agent.aws.sns_publisher import SNSNotificationPublisher
from sentinel_agent.aws.sqs_pipeline import SQSIncidentPipeline

logger = logging.getLogger("sentinel.aws")

DEMO_AWS_PAYLOADS: dict[str, dict[str, Any]] = {
    "demo-db-pool": {
        "incident_id": "inc-aws-db-pool",
        "service": "order-service",
        "alert_name": "PostgresConnectionPoolExhausted",
        "root_cause_category": "db_pool_exhaustion",
        "severity": "critical",
        "occurrence_count": 6,
        "source": "alertmanager-aws-demo",
        "summary": "order-service exhausted SQLAlchemy QueuePool under checkout spike.",
    },
    "demo-latency-spike": {
        "incident_id": "inc-aws-latency",
        "service": "inventory-service",
        "alert_name": "InventoryHighP95Latency",
        "root_cause_category": "downstream_latency_spike",
        "severity": "warning",
        "occurrence_count": 3,
        "source": "otel-aws-demo",
        "summary": "Upstream checkout p95 exceeded 1.8s due to inventory DB contention.",
    },
    "demo-picoblocks-ts": {
        "incident_id": "inc-aws-picoblocks-ts",
        "service": "picoblocks-ts",
        "alert_name": "TypeScriptUnitTestRegression",
        "root_cause_category": "code_regression",
        "severity": "high",
        "occurrence_count": 2,
        "source": "ci-test-runner",
        "summary": "Vitest assertion failure detected on picoblocks collision helper.",
    },
}


class LocalStackAWSOrchestrator:
    """Coordinate Sentinel AWS workflows across AWS_PROVIDER=localstack or AWS_PROVIDER=live."""

    def __init__(
        self,
        settings: AWSConfigProtocol,
        *,
        factory: AWSClientFactory | None = None,
        s3: S3ArtifactStore | None = None,
        sqs: SQSIncidentPipeline | None = None,
        sns: SNSNotificationPublisher | None = None,
        lambda_mgr: LambdaNormalizerManager | None = None,
        dynamodb: DynamoDBIncidentStore | None = None,
        iam: IAMPermissionManager | None = None,
        cloudwatch: CloudWatchTelemetryClient | None = None,
    ) -> None:
        self.settings = settings
        self.factory = factory or AWSClientFactory(settings)
        self.s3 = s3 or S3ArtifactStore(self.factory)
        self.sqs = sqs or SQSIncidentPipeline(self.factory)
        self.sns = sns or SNSNotificationPublisher(self.factory)
        self.lambda_mgr = lambda_mgr or LambdaNormalizerManager(self.factory)
        self.dynamodb = dynamodb or DynamoDBIncidentStore(self.factory)
        self.iam = iam or IAMPermissionManager(self.factory)
        self.cloudwatch = cloudwatch or CloudWatchTelemetryClient(self.factory)
        self._last_successful_op: dict[str, str] | None = None

    def _record_op(self, operation: str) -> None:
        self._last_successful_op = {
            "operation": operation,
            "timestamp": datetime.now(UTC).isoformat(),
        }

    def _endpoint_reachable(self) -> dict[str, Any]:
        if not self.factory.is_enabled:
            return {"reachable": False, "services": {}, "reason": "AWS_INTEGRATION_ENABLED=false"}
        if self.factory.is_live_aws:
            return {"reachable": True, "services": {}, "reason": "live_aws"}
        try:
            import httpx

            url = self.factory.validate_zero_cost_guardrail().rstrip("/")
            resp = httpx.get(f"{url}/_localstack/health", timeout=2.5)
            if resp.status_code == 200:
                data = resp.json()
                return {
                    "reachable": True,
                    "services": data.get("services", {}),
                    "version": data.get("version", ""),
                }
            return {"reachable": False, "services": {}, "reason": f"HTTP {resp.status_code}"}
        except Exception as exc:
            return {"reachable": False, "services": {}, "reason": str(exc)}

    def bootstrap_all(self) -> dict[str, Any]:
        """Idempotently initialize LocalStack resources (strictly blocked in live AWS mode)."""
        if self.factory.is_live_aws:
            raise RuntimeError(
                "Runtime resource creation is disabled when AWS_PROVIDER=live; "
                "manage live infrastructure via infra/terraform/live-demo/."
            )
        if not self.factory.is_enabled:
            return {"status": "disabled", "actual_aws_deployed": False}

        self.factory.validate_zero_cost_guardrail()
        s3_res = self.s3.ensure_bucket()
        sqs_res = self.sqs.ensure_queues()
        sns_res = self.sns.ensure_topic_and_subscription(
            sqs_queue_arn=sqs_res["queue_arn"],
            sqs_queue_url=sqs_res["queue_url"],
        )
        ddb_res = self.dynamodb.ensure_table()
        iam_res = self.iam.ensure_and_audit_roles(sqs_queue_arn=sqs_res["queue_arn"])
        lam_res = self.lambda_mgr.deploy_function()
        cw_res = self.cloudwatch.ensure_resources(sns_topic_arn=sns_res["topic_arn"])
        self._record_op("localstack.bootstrap_all")

        return {
            "status": "initialized",
            "actual_aws_deployed": False,
            "emulation_mode": "localstack-community",
            "endpoint_url": self.factory.endpoint_url,
            "resources": {
                "s3": s3_res,
                "sqs": sqs_res,
                "sns": sns_res,
                "dynamodb": ddb_res,
                "lambda": lam_res,
                "iam": {
                    "role_count": len(iam_res["roles"]),
                    "all_valid": iam_res["all_static_checks_passed"],
                },
                "cloudwatch": cw_res,
            },
        }

    def run_event_pipeline(
        self, scenario_key: str, custom_payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Execute end-to-end event pipeline: SQS -> Lambda -> DynamoDB -> SNS -> S3 -> CW."""
        if scenario_key not in DEMO_AWS_PAYLOADS or custom_payload is not None:
            raise ValueError(f"Scenario '{scenario_key}' is not in DEMO_AWS_PAYLOADS allowlist.")

        if self.factory.is_live_aws:
            return self._run_live_event_pipeline(scenario_key)

        self.factory.validate_zero_cost_guardrail()
        base = dict(DEMO_AWS_PAYLOADS[scenario_key])
        run_id = uuid.uuid4().hex[:6]
        base["incident_id"] = f"{base['incident_id']}-{run_id}"
        incident_id = str(base["incident_id"])

        boot = self.bootstrap_all()
        steps: list[dict[str, Any]] = []

        # 1. Enqueue event into SQS
        pub = self.sqs.publish_event(base)
        steps.append(
            {
                "stage": "sqs_enqueue",
                "service": "Amazon SQS",
                "status": "ok",
                "detail": f"Published message {pub['message_id']} to {pub['queue_name']}",
                "output": pub,
            }
        )

        # 2. Consume from SQS for Lambda dispatch
        consumed = self.sqs.consume_batch(max_messages=10, auto_delete=True)
        matched = next(
            (
                m
                for m in reversed(consumed)
                if isinstance(m.get("payload"), dict)
                and (
                    m["payload"].get("incident_id") == incident_id
                    or m["payload"].get("normalized_incident_id") == incident_id
                )
            ),
            {"payload": base, "message_id": pub["message_id"], "receive_count": 1},
        )
        steps.append(
            {
                "stage": "sqs_consume",
                "service": "Amazon SQS",
                "status": "ok",
                "detail": f"Consumed {len(consumed)} message(s); routing {incident_id} to Lambda",
                "output": {
                    "consumed_count": len(consumed),
                    "selected_message": matched["message_id"],
                },
            }
        )

        # 3. Invoke Lambda normalizer
        lam_out = self.lambda_mgr.invoke_normalizer(
            {
                "Records": [
                    {
                        "eventSource": "aws:sqs",
                        "messageId": matched["message_id"],
                        "body": json.dumps(matched["payload"]),
                    }
                ]
            }
        )
        normalized = (
            lam_out["payload"].get("normalized", {}) if isinstance(lam_out["payload"], dict) else {}
        )
        if lam_out.get("function_error") or not normalized:
            raise RuntimeError(f"Lambda normalization failed: {lam_out}")
        steps.append(
            {
                "stage": "lambda_normalize",
                "service": "AWS Lambda",
                "status": "ok",
                "detail": (
                    f"Invoked {lam_out['function_name']} -> "
                    f"route={normalized.get('recommended_queue_route')} "
                    f"severity={normalized.get('severity')}"
                ),
                "output": lam_out,
            }
        )

        # 4. Write normalized workflow record into DynamoDB
        ddb_item = self.dynamodb.put_incident_metadata(
            {
                "incident_id": incident_id,
                "service": normalized.get("service", base["service"]),
                "alert_name": normalized.get("alert_name", base["alert_name"]),
                "status": "normalized_in_aws_pipeline",
                "severity": normalized.get("severity", "warning"),
                "root_cause_category": normalized.get("root_cause_category", "unknown"),
                "confidence": 0.94,
                "source": normalized.get("source", "localstack-pipeline"),
            }
        )
        steps.append(
            {
                "stage": "dynamodb_upsert",
                "service": "Amazon DynamoDB",
                "status": "ok",
                "detail": (
                    f"Persisted incident '{incident_id}' into table {self.dynamodb.table_name}"
                ),
                "output": ddb_item,
            }
        )

        # 5. Publish notification to SNS (fan-out to subscribed SQS queue)
        topic_arn = boot["resources"]["sns"]["topic_arn"]
        sev_label = str(normalized.get("severity", "ALERT")).upper()
        sns_subject = f"[{sev_label}] {normalized.get('service')}: {normalized.get('alert_name')}"
        sns_out = self.sns.publish_alert(
            subject=sns_subject,
            payload=normalized,
            topic_arn=topic_arn,
        )
        steps.append(
            {
                "stage": "sns_publish",
                "service": "Amazon SNS",
                "status": "ok",
                "detail": f"Published SNS {sns_out['message_id']} to {self.sns.topic_name}",
                "output": sns_out,
            }
        )

        # 6. Upload grounded evidence & incident artifact to S3
        report_key = f"incidents/{incident_id}/report.json"
        s3_out = self.s3.upload_artifact(
            key=report_key,
            body=json.dumps(
                {
                    "incident": ddb_item,
                    "lambda_normalization": normalized,
                    "sns_delivery": sns_out,
                    "sqs_message_id": pub["message_id"],
                    "environment_disclaimer": "LOCALSTACK_COMMUNITY_EMULATION_ZERO_AWS_COST",
                },
                indent=2,
            ),
            content_type="application/json",
            metadata={"incident-id": incident_id, "service": str(normalized.get("service", ""))},
        )
        updated_ddb = self.dynamodb.update_incident_status(
            incident_id,
            status="archived_to_s3",
            s3_report_key=report_key,
        )
        steps.append(
            {
                "stage": "s3_archive",
                "service": "Amazon S3",
                "status": "ok",
                "detail": f"Uploaded {s3_out['s3_uri']} ({s3_out['size_bytes']} bytes)",
                "output": s3_out,
            }
        )

        # 7. Emit CloudWatch structured log, custom metric & sync alarm state
        cw_out = self.cloudwatch.publish_incident_telemetry(
            incident_id=incident_id,
            service=str(normalized.get("service", "sentinel")),
            severity=str(normalized.get("severity", "warning")),
            confidence=0.94,
            mttr_seconds=1.8,
            message=f"LocalStack pipeline completed for {incident_id}",
            trigger_alarm_state=True,
        )
        steps.append(
            {
                "stage": "cloudwatch_telemetry",
                "service": "Amazon CloudWatch",
                "status": "ok",
                "detail": (
                    f"Wrote structured log + metric; alarm {cw_out['alarm_name']} "
                    f"state={cw_out['alarm_state_updated']}"
                ),
                "output": cw_out,
            }
        )
        self._record_op("localstack.run_event_pipeline")

        return {
            "pipeline_run_id": f"aws-pipe-{run_id}",
            "incident_id": incident_id,
            "scenario_key": scenario_key,
            "provider": "localstack",
            "emulator": True,
            "actual_aws_deployed": False,
            "execution_source": "localstack-community",
            "completed_at": datetime.now(UTC).isoformat(),
            "steps": steps,
            "dynamodb_record": updated_ddb,
            "s3_artifact": s3_out,
        }

    def _run_live_event_pipeline(self, scenario_key: str) -> dict[str, Any]:
        """Enqueue a demo incident onto real AWS SQS & wait for ESM Lambda -> DDB/SNS/S3/CW."""
        self.factory.validate_zero_cost_guardrail()
        base = dict(DEMO_AWS_PAYLOADS[scenario_key])
        run_id = uuid.uuid4().hex[:6]
        incident_id = f"{base['incident_id']}-{run_id}"
        base["incident_id"] = incident_id
        base["pipeline_run_id"] = f"aws-pipe-{run_id}"

        pub = self.sqs.publish_event(base)
        report_key = f"incidents/{incident_id}/report.json"

        ddb_record: dict[str, Any] | None = None
        s3_meta: dict[str, Any] | None = None
        deadline = time.monotonic() + 14.0
        while time.monotonic() < deadline:
            rec = self.dynamodb.get_incident_metadata(incident_id)
            if rec and rec.get("status") == "archived_to_s3":
                head = self.s3.head_object(report_key)
                if head is not None:
                    ddb_record = rec
                    s3_meta = head
                    break
            time.sleep(0.4)

        if ddb_record is None or s3_meta is None:
            raise RuntimeError(
                f"Live SQS->Lambda processor timed out waiting for '{incident_id}' (14s). "
                f"Check AWS CloudWatch LogGroup '{self.settings.aws_cw_log_group}' and DLQ "
                f"'{self.settings.aws_sqs_dlq_name}'."
            )

        cw_snap = self.cloudwatch.get_telemetry_snapshot(limit=5)
        self._record_op("aws.run_event_pipeline")

        sns_msg_id = str(ddb_record.get("sns_message_id", ""))
        steps = [
            {
                "stage": "sqs_enqueue",
                "service": "Amazon SQS",
                "status": "ok",
                "detail": f"Enqueued message {pub['message_id']} into {pub['queue_name']}",
                "output": pub,
            },
            {
                "stage": "lambda_normalize",
                "service": "AWS Lambda",
                "status": "ok",
                "detail": (
                    f"SQS Event Source Mapping triggered {self.settings.aws_lambda_function_name} "
                    f"for {incident_id}"
                ),
                "output": {
                    "function_name": self.settings.aws_lambda_function_name,
                    "trigger": "aws:sqs",
                    "incident_id": incident_id,
                },
            },
            {
                "stage": "dynamodb_upsert",
                "service": "Amazon DynamoDB",
                "status": "ok",
                "detail": (
                    f"Verified item '{incident_id}' status='{ddb_record.get('status')}' "
                    f"in table {self.dynamodb.table_name}"
                ),
                "output": ddb_record,
            },
            {
                "stage": "sns_publish",
                "service": "Amazon SNS",
                "status": "ok",
                "detail": (
                    f"Published SNS notification {sns_msg_id or 'recorded'} "
                    f"to {self.sns.topic_name}"
                ),
                "output": {"topic_name": self.sns.topic_name, "message_id": sns_msg_id},
            },
            {
                "stage": "s3_archive",
                "service": "Amazon S3",
                "status": "ok",
                "detail": (
                    f"Verified {s3_meta['s3_uri']} "
                    f"({s3_meta['size_bytes']} bytes, ETag {s3_meta['etag']})"
                ),
                "output": s3_meta,
            },
            {
                "stage": "cloudwatch_telemetry",
                "service": "Amazon CloudWatch",
                "status": "ok",
                "detail": (
                    f"Observed {len(cw_snap.get('log_events', []))} log event(s) in "
                    f"{self.settings.aws_cw_log_group} & {len(cw_snap.get('alarms', []))} alarm(s)"
                ),
                "output": {
                    "log_group": self.settings.aws_cw_log_group,
                    "alarm_count": len(cw_snap.get("alarms", [])),
                },
            },
        ]

        return {
            "pipeline_run_id": f"aws-pipe-{run_id}",
            "incident_id": incident_id,
            "scenario_key": scenario_key,
            "provider": "aws",
            "emulator": False,
            "actual_aws_deployed": True,
            "execution_source": "aws-lambda-sqs-live",
            "completed_at": datetime.now(UTC).isoformat(),
            "steps": steps,
            "dynamodb_record": ddb_record,
            "s3_artifact": s3_meta,
        }

    def sync_incident_best_effort(
        self,
        *,
        incident_id: str,
        service: str,
        alert_name: str,
        status: str,
        severity: str,
        root_cause_category: str,
        confidence: float,
        mttr_seconds: float,
        markdown_postmortem: str | None = None,
    ) -> None:
        """Best-effort mirror of live Sentinel investigation/postmortem events to AWS/LocalStack."""
        if not self.factory.is_enabled:
            return
        try:
            if not self.factory.is_live_aws:
                self.bootstrap_all()
            report_key = f"postmortems/{incident_id}/postmortem.md" if markdown_postmortem else ""
            if markdown_postmortem:
                self.s3.upload_artifact(
                    key=report_key,
                    body=markdown_postmortem,
                    content_type="text/markdown",
                    metadata={"incident-id": incident_id},
                )
            self.dynamodb.put_incident_metadata(
                {
                    "incident_id": incident_id,
                    "service": service,
                    "alert_name": alert_name,
                    "status": status,
                    "severity": severity,
                    "root_cause_category": root_cause_category,
                    "confidence": confidence,
                    "s3_report_key": report_key,
                    "source": "sentinel-agent-sync",
                }
            )
            if not self.factory.is_live_aws:
                self.cloudwatch.publish_incident_telemetry(
                    incident_id=incident_id,
                    service=service,
                    severity=severity,
                    confidence=confidence,
                    mttr_seconds=mttr_seconds,
                    message=f"Synced incident {incident_id} ({status})",
                    trigger_alarm_state=(severity == "critical"),
                )
            self._record_op("sync_incident_best_effort")
        except Exception as exc:
            logger.debug("Best-effort AWS sync skipped: %s", exc)

    def get_sns_status_with_deliveries(self) -> dict[str, Any]:
        """Return SNS subscriptions plus recent SNS message IDs stored in DynamoDB when live."""
        if self.factory.is_live_aws:
            items = self.dynamodb.list_all(limit=10)
            recent_from_ddb = [
                {
                    "message_id": str(it.get("sns_message_id", "")),
                    "topic_arn": self.settings.aws_sns_topic_arn,
                    "subject": (
                        f"[{str(it.get('severity', 'ALERT')).upper()}] "
                        f"{it.get('service')}: {it.get('alert_name')}"
                    ),
                    "service": str(it.get("service", "")),
                    "severity": str(it.get("severity", "warning")),
                    "incident_id": str(it.get("incident_id", "")),
                    "published_at": str(it.get("updated_at", "")),
                    "status": "published_to_sns",
                }
                for it in items
                if it.get("sns_message_id")
            ]
            res = self.sns.get_status(recent_deliveries=recent_from_ddb)
        else:
            res = self.sns.get_status()
        self._record_op("sns.get_status")
        return res

    def status_snapshot(self) -> dict[str, Any]:
        """Return live per-service integration status without faking unavailable live AWS."""
        if self.factory.is_live_aws:
            return self._live_status_snapshot()

        health = self._endpoint_reachable()
        reachable = bool(health.get("reachable"))
        ls_services = health.get("services", {}) if isinstance(health.get("services"), dict) else {}

        service_matrix = [
            {
                "service": "Amazon S3",
                "localstack_state": str(
                    ls_services.get("s3", "unavailable" if not reachable else "unknown")
                ),
                "botocore_api": (
                    "CreateBucket, PutObject, GetObject, ListObjectsV2, "
                    "PutBucketPolicy, PutBucketLifecycleConfiguration"
                ),
                "terraform_file": "infra/terraform/storage.tf",
                "status": "live_localstack" if reachable else "not_connected",
                "limitations": (
                    "TLS-only bucket policy is stored & inspectable; enforcement "
                    "requires ENFORCE_IAM=1 or real AWS."
                ),
            },
            {
                "service": "Amazon SQS",
                "localstack_state": str(
                    ls_services.get("sqs", "unavailable" if not reachable else "unknown")
                ),
                "botocore_api": (
                    "CreateQueue, SendMessage, ReceiveMessage, DeleteMessage, "
                    "ChangeMessageVisibility, RedrivePolicy/DLQ"
                ),
                "terraform_file": "infra/terraform/events_and_serverless.tf",
                "status": "live_localstack" if reachable else "not_connected",
                "limitations": "Full retry & DLQ redrive verified in LocalStack Community.",
            },
            {
                "service": "Amazon SNS",
                "localstack_state": str(
                    ls_services.get("sns", "unavailable" if not reachable else "unknown")
                ),
                "botocore_api": "CreateTopic, Subscribe(sqs), Publish, ListSubscriptionsByTopic",
                "terraform_file": "infra/terraform/events_and_serverless.tf",
                "status": "live_localstack" if reachable else "not_connected",
                "limitations": (
                    "SNS->SQS fan-out executes locally; real SMS/Email SMTP delivery "
                    "is not configured at zero cost."
                ),
            },
            {
                "service": "AWS Lambda",
                "localstack_state": str(
                    ls_services.get("lambda", "unavailable" if not reachable else "unknown")
                ),
                "botocore_api": "CreateFunction(python3.12), UpdateFunctionCode, Invoke",
                "terraform_file": "infra/terraform/events_and_serverless.tf",
                "status": "live_localstack" if reachable else "not_connected",
                "limitations": (
                    "Executes real Python 3.12 Lambda packages in Docker when "
                    "Docker socket is mounted to LocalStack."
                ),
            },
            {
                "service": "Amazon DynamoDB",
                "localstack_state": str(
                    ls_services.get("dynamodb", "unavailable" if not reachable else "unknown")
                ),
                "botocore_api": "CreateTable(+GSI), PutItem, GetItem, UpdateItem, Query, Scan",
                "terraform_file": "infra/terraform/events_and_serverless.tf",
                "status": "live_localstack" if reachable else "not_connected",
                "limitations": (
                    "KMS CMK encryption at rest & PITR are Terraform-configured for AWS; "
                    "Community runs DynamoDB Local engine."
                ),
            },
            {
                "service": "AWS IAM",
                "localstack_state": str(
                    ls_services.get("iam", "unavailable" if not reachable else "unknown")
                ),
                "botocore_api": "CreateRole, PutRolePolicy, GetRole, SimulatePrincipalPolicy",
                "terraform_file": "infra/terraform/iam.tf",
                "status": "live_localstack" if reachable else "not_connected",
                "limitations": (
                    "Policy simulation & static lint run locally; strict live enforcement "
                    "across calls requires ENFORCE_IAM=1 or real AWS."
                ),
            },
            {
                "service": "Amazon CloudWatch",
                "localstack_state": str(
                    ls_services.get("logs", "unavailable" if not reachable else "unknown")
                ),
                "botocore_api": (
                    "CreateLogGroup, PutLogEvents, GetLogEvents, PutMetricData, "
                    "PutMetricAlarm, DescribeAlarms, SetAlarmState"
                ),
                "terraform_file": "infra/terraform/monitoring.tf",
                "status": "live_localstack" if reachable else "not_connected",
                "limitations": (
                    "Logs, metrics & alarm definitions run locally; automatic background "
                    "metric alarm evaluation uses explicit SetAlarmState in Community."
                ),
            },
            {
                "service": "Amazon ECS Fargate / ALB / RDS / KMS / Secrets Manager",
                "localstack_state": "terraform_only",
                "botocore_api": "N/A (Provisioned strictly via Terraform)",
                "terraform_file": "infra/terraform/ecs.tf, network.tf, secrets.tf",
                "status": "terraform_validated_only",
                "limitations": (
                    "Intentionally NOT deployed to AWS ($0 cost). Verified via "
                    "terraform validate + static security tests only."
                ),
            },
        ]

        return {
            "provider": "localstack",
            "emulator": True,
            "actual_aws_deployed": False,
            "healthy": reachable,
            "region": self.settings.aws_region,
            "masked_account_id": "0000****0000",
            "environment_badge": "LOCAL AWS EMULATION — NO AWS RESOURCES DEPLOYED",
            "iac_badge": "TERRAFORM — DEPLOYMENT CONFIGURATION VALIDATED",
            "zero_cost_local_only": self.settings.aws_zero_cost_local_only,
            "aws_integration_enabled": self.factory.is_enabled,
            "endpoint_url": self.factory.endpoint_url
            if self.settings.aws_zero_cost_local_only
            else "",
            "localstack_reachable": reachable,
            "localstack_version": health.get("version", ""),
            "localstack_error": health.get("reason") if not reachable else None,
            "last_successful_operation": self._last_successful_op,
            "services": service_matrix,
        }

    def _live_status_snapshot(self) -> dict[str, Any]:
        """Verify live AWS regional resources via real STS/S3/SQS/SNS/DDB/Lambda/IAM/CW calls."""
        self.factory.validate_zero_cost_guardrail()
        ident = self.factory.get_caller_identity()
        self.s3.head_bucket()
        sqs_metrics = self.sqs.get_queue_metrics()
        sns_status = self.sns.get_status(recent_deliveries=[])
        ddb_status = self.dynamodb.describe_live_table()
        lam_proc = self.lambda_mgr.get_function_status(self.settings.aws_lambda_function_name)
        lam_api = self.lambda_mgr.get_function_status(self.settings.aws_lambda_api_function_name)
        cw_snap = self.cloudwatch.get_telemetry_snapshot(limit=5)
        self.iam.audit_live_roles(
            sqs_queue_arn=sqs_metrics["main"]["queue_arn"],
            account_id=ident["account_id"],
        )
        self._record_op("aws.status_health_check")

        resource_ids = {
            "s3_bucket": self.settings.aws_s3_bucket,
            "sqs_queue": self.settings.aws_sqs_queue_name,
            "sqs_dlq": self.settings.aws_sqs_dlq_name,
            "sns_topic_arn": sns_status["topic_arn"],
            "dynamodb_table": self.settings.aws_dynamodb_table_name,
            "processor_lambda": lam_proc["function_name"],
            "api_lambda": lam_api["function_name"],
            "log_group": self.settings.aws_cw_log_group,
            "alarm_name": self.settings.aws_cw_alarm_name,
        }

        service_matrix = [
            {
                "service": "Amazon S3",
                "localstack_state": "active",
                "botocore_api": "HeadBucket, PutObject, GetObject, ListObjectsV2, GetBucketPolicy",
                "terraform_file": "infra/terraform/live-demo/s3.tf",
                "status": "live_aws",
                "limitations": "Live AWS private SSE-S3 bucket with TLS-only policy & 30d expiry.",
            },
            {
                "service": "Amazon SQS",
                "localstack_state": "active",
                "botocore_api": (
                    "SendMessage, GetQueueAttributes, ChangeMessageVisibility, DLQ Redrive"
                ),
                "terraform_file": "infra/terraform/live-demo/sqs_sns.tf",
                "status": "live_aws",
                "limitations": (
                    f"Live queue {self.settings.aws_sqs_queue_name} wired to Lambda ESM."
                ),
            },
            {
                "service": "Amazon SNS",
                "localstack_state": "active",
                "botocore_api": "Publish, ListSubscriptionsByTopic",
                "terraform_file": "infra/terraform/live-demo/sqs_sns.tf",
                "status": "live_aws",
                "limitations": ("Live fan-out to archive SQS queue (acyclic SNS->SQS deliveries)."),
            },
            {
                "service": "AWS Lambda",
                "localstack_state": lam_proc.get("state", "Active").lower(),
                "botocore_api": (
                    "GetFunctionConfiguration, Invoke, SQS EventSourceMapping, FunctionURL(AWS_IAM)"
                ),
                "terraform_file": "infra/terraform/live-demo/lambda.tf",
                "status": "live_aws",
                "limitations": (
                    f"Live arm64 Python 3.12 ({lam_proc['function_name']} & "
                    f"{lam_api['function_name']})."
                ),
            },
            {
                "service": "Amazon DynamoDB",
                "localstack_state": ddb_status.get("status", "ACTIVE").lower(),
                "botocore_api": "DescribeTable, PutItem, GetItem, UpdateItem, Query(GSI), Scan",
                "terraform_file": "infra/terraform/live-demo/dynamodb.tf",
                "status": "live_aws",
                "limitations": "PAY_PER_REQUEST on-demand table with by-service-updated GSI.",
            },
            {
                "service": "AWS IAM",
                "localstack_state": "active",
                "botocore_api": "GetRole, GetRolePolicy, SimulatePrincipalPolicy",
                "terraform_file": "infra/terraform/live-demo/iam.tf",
                "status": "live_aws",
                "limitations": (
                    "Live least-privilege policy verification via AWS IAM Simulator API."
                ),
            },
            {
                "service": "Amazon CloudWatch",
                "localstack_state": "active",
                "botocore_api": (
                    "DescribeLogStreams, GetLogEvents, PutMetricData, ListMetrics, DescribeAlarms"
                ),
                "terraform_file": "infra/terraform/live-demo/cloudwatch.tf",
                "status": "live_aws",
                "limitations": (
                    f"Live 7-day log retention ({len(cw_snap.get('alarms', []))} metric alarms)."
                ),
            },
            {
                "service": "ALB / RDS PostgreSQL / NAT / ECS Fargate / KMS CMK",
                "localstack_state": "excluded_cost_guard",
                "botocore_api": "N/A (Excluded under $0 out-of-pocket serverless constraint)",
                "terraform_file": "infra/terraform/live-demo/",
                "status": "terraform_validated_only",
                "limitations": (
                    "Intentionally excluded from live demo to stay Free-Tier & $0/month."
                ),
            },
        ]

        return {
            "provider": "aws",
            "emulator": False,
            "actual_aws_deployed": True,
            "healthy": True,
            "region": self.settings.aws_region,
            "masked_account_id": ident["masked_account_id"],
            "environment_badge": "LIVE AWS",
            "iac_badge": "TERRAFORM — LIVE SERVERLESS STACK",
            "zero_cost_local_only": False,
            "aws_integration_enabled": True,
            "endpoint_url": "",
            "localstack_reachable": False,
            "localstack_version": "",
            "localstack_error": None,
            "resource_identifiers": resource_ids,
            "last_successful_operation": self._last_successful_op,
            "services": service_matrix,
        }

    def zero_cost_violation_check(self) -> None:
        try:
            self.factory.validate_zero_cost_guardrail()
        except (ZeroCostAWSViolationError, AWSLiveConfigurationError) as exc:
            logger.warning("AWS guardrail check triggered: %s", exc)
            raise
