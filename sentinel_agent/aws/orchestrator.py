from __future__ import annotations

import json
import logging
import time
import uuid
from collections.abc import Callable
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
from sentinel_agent.aws.service_matrix import (
    build_live_pipeline_steps,
    build_live_service_matrix,
    build_local_step,
    build_localstack_service_matrix,
)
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


def _resolve_client[T](
    override: T | None,
    cls: Callable[[AWSClientFactory], T],
    factory: AWSClientFactory,
) -> T:
    return override if override is not None else cls(factory)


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
        effective_factory = factory if factory is not None else AWSClientFactory(settings)
        self.factory = effective_factory
        self.s3 = _resolve_client(s3, S3ArtifactStore, effective_factory)
        self.sqs = _resolve_client(sqs, SQSIncidentPipeline, effective_factory)
        self.sns = _resolve_client(sns, SNSNotificationPublisher, effective_factory)
        self.lambda_mgr = _resolve_client(lambda_mgr, LambdaNormalizerManager, effective_factory)
        self.dynamodb = _resolve_client(dynamodb, DynamoDBIncidentStore, effective_factory)
        self.iam = _resolve_client(iam, IAMPermissionManager, effective_factory)
        self.cloudwatch = _resolve_client(cloudwatch, CloudWatchTelemetryClient, effective_factory)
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

    def _run_local_sqs_and_lambda(
        self, base: dict[str, Any], incident_id: str, steps: list[dict[str, Any]]
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        pub = self.sqs.publish_event(base)
        steps.append(
            build_local_step(
                "sqs_enqueue",
                "Amazon SQS",
                f"Published message {pub['message_id']} to {pub['queue_name']}",
                pub,
            )
        )
        consumed = self.sqs.consume_batch(max_messages=10, auto_delete=True)
        matched = next(
            (
                m
                for m in reversed(consumed)
                if isinstance(m.get("payload"), dict)
                and incident_id
                in (m["payload"].get("incident_id"), m["payload"].get("normalized_incident_id"))
            ),
            {"payload": base, "message_id": pub["message_id"], "receive_count": 1},
        )
        steps.append(
            build_local_step(
                "sqs_consume",
                "Amazon SQS",
                f"Consumed {len(consumed)} message(s); routing {incident_id} to Lambda",
                {"consumed_count": len(consumed), "selected_message": matched["message_id"]},
            )
        )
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
            build_local_step(
                "lambda_normalize",
                "AWS Lambda",
                (
                    f"Invoked {lam_out['function_name']} -> "
                    f"route={normalized.get('recommended_queue_route')} "
                    f"severity={normalized.get('severity')}"
                ),
                lam_out,
            )
        )
        return pub, normalized

    def _run_local_persist_and_notify(
        self,
        *,
        base: dict[str, Any],
        incident_id: str,
        boot: dict[str, Any],
        pub: dict[str, Any],
        normalized: dict[str, Any],
        steps: list[dict[str, Any]],
    ) -> tuple[dict[str, Any], dict[str, Any]]:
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
            build_local_step(
                "dynamodb_upsert",
                "Amazon DynamoDB",
                f"Persisted incident '{incident_id}' into table {self.dynamodb.table_name}",
                ddb_item,
            )
        )
        topic_arn = boot["resources"]["sns"]["topic_arn"]
        sev_label = str(normalized.get("severity", "ALERT")).upper()
        sns_out = self.sns.publish_alert(
            subject=f"[{sev_label}] {normalized.get('service')}: {normalized.get('alert_name')}",
            payload=normalized,
            topic_arn=topic_arn,
        )
        steps.append(
            build_local_step(
                "sns_publish",
                "Amazon SNS",
                f"Published SNS {sns_out['message_id']} to {self.sns.topic_name}",
                sns_out,
            )
        )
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
            incident_id, status="archived_to_s3", s3_report_key=report_key
        )
        steps.append(
            build_local_step(
                "s3_archive",
                "Amazon S3",
                f"Uploaded {s3_out['s3_uri']} ({s3_out['size_bytes']} bytes)",
                s3_out,
            )
        )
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
            build_local_step(
                "cloudwatch_telemetry",
                "Amazon CloudWatch",
                (
                    f"Wrote structured log + metric; alarm {cw_out['alarm_name']} "
                    f"state={cw_out['alarm_state_updated']}"
                ),
                cw_out,
            )
        )
        return updated_ddb, s3_out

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
        incident_id = f"{base['incident_id']}-{run_id}"
        base["incident_id"] = incident_id
        boot = self.bootstrap_all()
        steps: list[dict[str, Any]] = []
        pub, normalized = self._run_local_sqs_and_lambda(base, incident_id, steps)
        updated_ddb, s3_out = self._run_local_persist_and_notify(
            base=base,
            incident_id=incident_id,
            boot=boot,
            pub=pub,
            normalized=normalized,
            steps=steps,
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

    def _poll_live_pipeline_completion(
        self, incident_id: str, report_key: str
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        deadline = time.monotonic() + 14.0
        while time.monotonic() < deadline:
            rec = self.dynamodb.get_incident_metadata(incident_id)
            if rec and rec.get("status") == "archived_to_s3":
                head = self.s3.head_object(report_key)
                if head is not None:
                    return rec, head
            time.sleep(0.4)
        raise RuntimeError(
            f"Live SQS->Lambda processor timed out waiting for '{incident_id}' (14s). "
            f"Check AWS CloudWatch LogGroup '{self.settings.aws_cw_log_group}' and DLQ "
            f"'{self.settings.aws_sqs_dlq_name}'."
        )

    def _run_live_event_pipeline(self, scenario_key: str) -> dict[str, Any]:
        """Enqueue a demo incident onto real AWS SQS & wait for ESM Lambda -> DDB/SNS/S3/CW."""
        self.factory.validate_zero_cost_guardrail()
        base = dict(DEMO_AWS_PAYLOADS[scenario_key])
        run_id = uuid.uuid4().hex[:6]
        incident_id = f"{base['incident_id']}-{run_id}"
        base["incident_id"] = incident_id
        base["pipeline_run_id"] = f"aws-pipe-{run_id}"

        pub = self.sqs.publish_event(base)
        ddb_record, s3_meta = self._poll_live_pipeline_completion(
            incident_id, f"incidents/{incident_id}/report.json"
        )
        cw_snap = self.cloudwatch.get_telemetry_snapshot(limit=5)
        self._record_op("aws.run_event_pipeline")

        steps = build_live_pipeline_steps(
            incident_id=incident_id,
            pub=pub,
            ddb_record=ddb_record,
            s3_meta=s3_meta,
            cw_snap=cw_snap,
            lambda_fn=self.settings.aws_lambda_function_name,
            ddb_table=self.dynamodb.table_name,
            sns_topic=self.sns.topic_name,
            cw_log_group=self.settings.aws_cw_log_group,
        )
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
            "endpoint_url": (
                self.factory.endpoint_url if self.settings.aws_zero_cost_local_only else ""
            ),
            "localstack_reachable": reachable,
            "localstack_version": health.get("version", ""),
            "localstack_error": None if reachable else health.get("reason"),
            "last_successful_operation": self._last_successful_op,
            "services": build_localstack_service_matrix(ls_services, reachable),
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
        service_matrix = build_live_service_matrix(
            sqs_queue_name=self.settings.aws_sqs_queue_name,
            lam_proc=lam_proc,
            lam_api=lam_api,
            ddb_status=ddb_status,
            cw_snap=cw_snap,
        )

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
