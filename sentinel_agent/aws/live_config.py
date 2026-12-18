from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Literal, Protocol


class AWSConfigProtocol(Protocol):
    """Minimal configuration contract shared between FastAPI Settings and AWS Lambda."""

    @property
    def aws_provider(self) -> Literal["localstack", "live"]: ...

    @property
    def aws_integration_enabled(self) -> bool: ...

    @property
    def aws_zero_cost_local_only(self) -> bool: ...

    @property
    def aws_endpoint_url(self) -> str: ...

    @property
    def aws_region(self) -> str: ...

    @property
    def aws_access_key_id(self) -> str: ...

    @property
    def aws_secret_access_key(self) -> str: ...

    @property
    def aws_s3_bucket(self) -> str: ...

    @property
    def aws_sqs_queue_name(self) -> str: ...

    @property
    def aws_sqs_dlq_name(self) -> str: ...

    @property
    def aws_sqs_dlq_probe_queue_name(self) -> str: ...

    @property
    def aws_sqs_alerts_archive_queue_name(self) -> str: ...

    @property
    def aws_sns_topic_name(self) -> str: ...

    @property
    def aws_sns_topic_arn(self) -> str: ...

    @property
    def aws_dynamodb_table_name(self) -> str: ...

    @property
    def aws_lambda_function_name(self) -> str: ...

    @property
    def aws_lambda_api_function_name(self) -> str: ...

    @property
    def aws_cw_log_group(self) -> str: ...

    @property
    def aws_cw_metric_namespace(self) -> str: ...

    @property
    def aws_cw_alarm_name(self) -> str: ...

    @property
    def aws_iam_role_prefix(self) -> str: ...


@dataclass(frozen=True)
class LiveAWSConfig:
    """Dependency-free AWS configuration loaded from environment variables inside AWS Lambda."""

    aws_provider: Literal["localstack", "live"] = "live"
    aws_integration_enabled: bool = True
    aws_zero_cost_local_only: bool = False
    aws_endpoint_url: str = ""
    aws_region: str = "us-east-1"
    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""
    aws_s3_bucket: str = ""
    aws_sqs_queue_name: str = "sentinel-live-incident-queue"
    aws_sqs_dlq_name: str = "sentinel-live-incident-dlq"
    aws_sqs_dlq_probe_queue_name: str = "sentinel-live-dlq-probe"
    aws_sqs_alerts_archive_queue_name: str = "sentinel-live-sns-archive"
    aws_sns_topic_name: str = "sentinel-live-incident-alerts"
    aws_sns_topic_arn: str = ""
    aws_dynamodb_table_name: str = "sentinel-live-incidents"
    aws_lambda_function_name: str = "sentinel-live-event-processor"
    aws_lambda_api_function_name: str = "sentinel-live-api"
    aws_cw_log_group: str = "/aws/lambda/sentinel-live-event-processor"
    aws_cw_metric_namespace: str = "Sentinel/LiveDemo"
    aws_cw_alarm_name: str = "sentinel-live-critical-incidents-alarm"
    aws_iam_role_prefix: str = "sentinel-live"

    @classmethod
    def from_env(cls) -> LiveAWSConfig:
        raw_provider = os.getenv("AWS_PROVIDER", "live").strip().lower()
        provider: Literal["localstack", "live"] = (
            "localstack" if raw_provider == "localstack" else "live"
        )
        # Inside AWS Lambda, AWS injects temporary STS credentials (including AWS_SESSION_TOKEN).
        # Leaving static keys empty lets boto3 use the full IAM execution role credential chain.
        in_lambda = bool(os.getenv("AWS_LAMBDA_FUNCTION_NAME") or os.getenv("AWS_SESSION_TOKEN"))
        return cls(
            aws_provider=provider,
            aws_integration_enabled=os.getenv("AWS_INTEGRATION_ENABLED", "true").lower()
            in {"1", "true", "yes"},
            aws_zero_cost_local_only=os.getenv("AWS_ZERO_COST_LOCAL_ONLY", "false").lower()
            in {"1", "true", "yes"},
            aws_endpoint_url=os.getenv("AWS_ENDPOINT_URL", "").strip(),
            aws_region=os.getenv("AWS_REGION", os.getenv("AWS_DEFAULT_REGION", "us-east-1")).strip()
            or "us-east-1",
            aws_access_key_id="" if in_lambda else os.getenv("AWS_ACCESS_KEY_ID", "").strip(),
            aws_secret_access_key=(
                "" if in_lambda else os.getenv("AWS_SECRET_ACCESS_KEY", "").strip()
            ),
            aws_s3_bucket=os.getenv("AWS_S3_BUCKET", "").strip(),
            aws_sqs_queue_name=os.getenv(
                "AWS_SQS_QUEUE_NAME", "sentinel-live-incident-queue"
            ).strip(),
            aws_sqs_dlq_name=os.getenv("AWS_SQS_DLQ_NAME", "sentinel-live-incident-dlq").strip(),
            aws_sqs_dlq_probe_queue_name=os.getenv(
                "AWS_SQS_DLQ_PROBE_QUEUE_NAME", "sentinel-live-dlq-probe"
            ).strip(),
            aws_sqs_alerts_archive_queue_name=os.getenv(
                "AWS_SQS_ALERTS_ARCHIVE_QUEUE_NAME", "sentinel-live-sns-archive"
            ).strip(),
            aws_sns_topic_name=os.getenv(
                "AWS_SNS_TOPIC_NAME", "sentinel-live-incident-alerts"
            ).strip(),
            aws_sns_topic_arn=os.getenv("AWS_SNS_TOPIC_ARN", "").strip(),
            aws_dynamodb_table_name=os.getenv(
                "AWS_DYNAMODB_TABLE_NAME", "sentinel-live-incidents"
            ).strip(),
            aws_lambda_function_name=(
                os.getenv("SENTINEL_PROCESSOR_LAMBDA_NAME", "").strip()
                or os.getenv("SENTINEL_LAMBDA_FUNCTION_NAME", "").strip()
                or (
                    ""
                    if os.getenv("AWS_EXECUTION_ENV")
                    else os.getenv("AWS_LAMBDA_FUNCTION_NAME", "").strip()
                )
                or "sentinel-live-event-processor"
            ),
            aws_lambda_api_function_name=(
                os.getenv("SENTINEL_API_LAMBDA_NAME", "").strip()
                or os.getenv("AWS_LAMBDA_API_FUNCTION_NAME", "").strip()
                or "sentinel-live-api"
            ),
            aws_cw_log_group=os.getenv(
                "AWS_CW_LOG_GROUP", "/aws/lambda/sentinel-live-event-processor"
            ).strip(),
            aws_cw_metric_namespace=os.getenv(
                "AWS_CW_METRIC_NAMESPACE", "Sentinel/LiveDemo"
            ).strip(),
            aws_cw_alarm_name=os.getenv(
                "AWS_CW_ALARM_NAME", "sentinel-live-critical-incidents-alarm"
            ).strip(),
            aws_iam_role_prefix=os.getenv("AWS_IAM_ROLE_PREFIX", "sentinel-live").strip(),
        )
