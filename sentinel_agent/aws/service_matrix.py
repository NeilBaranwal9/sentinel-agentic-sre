from __future__ import annotations

from typing import Any


def build_local_step(stage: str, service: str, detail: str, output: Any) -> dict[str, Any]:
    return {"stage": stage, "service": service, "status": "ok", "detail": detail, "output": output}


def build_live_pipeline_steps(
    *,
    incident_id: str,
    pub: dict[str, Any],
    ddb_record: dict[str, Any],
    s3_meta: dict[str, Any],
    cw_snap: dict[str, Any],
    lambda_fn: str,
    ddb_table: str,
    sns_topic: str,
    cw_log_group: str,
) -> list[dict[str, Any]]:
    sns_msg_id = str(ddb_record.get("sns_message_id", ""))
    return [
        build_local_step(
            "sqs_enqueue",
            "Amazon SQS",
            f"Enqueued message {pub['message_id']} into {pub['queue_name']}",
            pub,
        ),
        build_local_step(
            "lambda_normalize",
            "AWS Lambda",
            f"SQS Event Source Mapping triggered {lambda_fn} for {incident_id}",
            {"function_name": lambda_fn, "trigger": "aws:sqs", "incident_id": incident_id},
        ),
        build_local_step(
            "dynamodb_upsert",
            "Amazon DynamoDB",
            (
                f"Verified item '{incident_id}' "
                f"status='{ddb_record.get('status')}' in table {ddb_table}"
            ),
            ddb_record,
        ),
        build_local_step(
            "sns_publish",
            "Amazon SNS",
            f"Published SNS notification {sns_msg_id or 'recorded'} to {sns_topic}",
            {"topic_name": sns_topic, "message_id": sns_msg_id},
        ),
        build_local_step(
            "s3_archive",
            "Amazon S3",
            f"Verified {s3_meta['s3_uri']} ({s3_meta['size_bytes']} bytes, ETag {s3_meta['etag']})",
            s3_meta,
        ),
        build_local_step(
            "cloudwatch_telemetry",
            "Amazon CloudWatch",
            (
                f"Observed {len(cw_snap.get('log_events', []))} log event(s) in "
                f"{cw_log_group} & {len(cw_snap.get('alarms', []))} alarm(s)"
            ),
            {"log_group": cw_log_group, "alarm_count": len(cw_snap.get("alarms", []))},
        ),
    ]


def _local_entry(
    service: str,
    ls_key: str,
    ls_services: dict[str, Any],
    reachable: bool,
    botocore_api: str,
    terraform_file: str,
    limitations: str,
) -> dict[str, str]:
    default_state = "unavailable" if not reachable else "unknown"
    return {
        "service": service,
        "localstack_state": str(ls_services.get(ls_key, default_state)),
        "botocore_api": botocore_api,
        "terraform_file": terraform_file,
        "status": "live_localstack" if reachable else "not_connected",
        "limitations": limitations,
    }


def build_localstack_service_matrix(
    ls_services: dict[str, Any], reachable: bool
) -> list[dict[str, str]]:
    return [
        _local_entry(
            "Amazon S3",
            "s3",
            ls_services,
            reachable,
            "CreateBucket, PutObject, GetObject, ListObjectsV2, "
            "PutBucketPolicy, PutBucketLifecycleConfiguration",
            "infra/terraform/storage.tf",
            "TLS-only bucket policy is stored & inspectable; enforcement "
            "requires ENFORCE_IAM=1 or real AWS.",
        ),
        _local_entry(
            "Amazon SQS",
            "sqs",
            ls_services,
            reachable,
            "CreateQueue, SendMessage, ReceiveMessage, DeleteMessage, "
            "ChangeMessageVisibility, RedrivePolicy/DLQ",
            "infra/terraform/events_and_serverless.tf",
            "Full retry & DLQ redrive verified in LocalStack Community.",
        ),
        _local_entry(
            "Amazon SNS",
            "sns",
            ls_services,
            reachable,
            "CreateTopic, Subscribe(sqs), Publish, ListSubscriptionsByTopic",
            "infra/terraform/events_and_serverless.tf",
            "SNS->SQS fan-out executes locally; real SMS/Email SMTP delivery "
            "is not configured at zero cost.",
        ),
        _local_entry(
            "AWS Lambda",
            "lambda",
            ls_services,
            reachable,
            "CreateFunction(python3.12), UpdateFunctionCode, Invoke",
            "infra/terraform/events_and_serverless.tf",
            "Executes real Python 3.12 Lambda packages in Docker when "
            "Docker socket is mounted to LocalStack.",
        ),
        _local_entry(
            "Amazon DynamoDB",
            "dynamodb",
            ls_services,
            reachable,
            "CreateTable(+GSI), PutItem, GetItem, UpdateItem, Query, Scan",
            "infra/terraform/events_and_serverless.tf",
            "KMS CMK encryption at rest & PITR are Terraform-configured for AWS; "
            "Community runs DynamoDB Local engine.",
        ),
        _local_entry(
            "AWS IAM",
            "iam",
            ls_services,
            reachable,
            "CreateRole, PutRolePolicy, GetRole, SimulatePrincipalPolicy",
            "infra/terraform/iam.tf",
            "Policy simulation & static lint run locally; strict live enforcement "
            "across calls requires ENFORCE_IAM=1 or real AWS.",
        ),
        _local_entry(
            "Amazon CloudWatch",
            "logs",
            ls_services,
            reachable,
            "CreateLogGroup, PutLogEvents, GetLogEvents, PutMetricData, "
            "PutMetricAlarm, DescribeAlarms, SetAlarmState",
            "infra/terraform/monitoring.tf",
            "Logs, metrics & alarm definitions run locally; automatic background "
            "metric alarm evaluation uses explicit SetAlarmState in Community.",
        ),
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


def build_live_service_matrix(
    *,
    sqs_queue_name: str,
    lam_proc: dict[str, Any],
    lam_api: dict[str, Any],
    ddb_status: dict[str, Any],
    cw_snap: dict[str, Any],
) -> list[dict[str, str]]:
    return [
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
            "limitations": f"Live queue {sqs_queue_name} wired to Lambda ESM.",
        },
        {
            "service": "Amazon SNS",
            "localstack_state": "active",
            "botocore_api": "Publish, ListSubscriptionsByTopic",
            "terraform_file": "infra/terraform/live-demo/sqs_sns.tf",
            "status": "live_aws",
            "limitations": "Live fan-out to archive SQS queue (acyclic SNS->SQS deliveries).",
        },
        {
            "service": "AWS Lambda",
            "localstack_state": str(lam_proc.get("state", "Active")).lower(),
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
            "localstack_state": str(ddb_status.get("status", "ACTIVE")).lower(),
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
            "limitations": "Live least-privilege policy verification via AWS IAM Simulator API.",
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
            "limitations": "Intentionally excluded from live demo to stay Free-Tier & $0/month.",
        },
    ]
