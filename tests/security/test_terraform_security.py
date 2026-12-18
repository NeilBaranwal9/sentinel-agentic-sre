from __future__ import annotations

import re
from pathlib import Path

import pytest


@pytest.mark.security
def test_terraform_iam_network_encryption_and_public_exposure_guards(repo_root: Path) -> None:
    """Validate AWS Terraform configuration against Sentinel security & Well-Architected rules."""
    tf_dir = repo_root / "infra" / "terraform"
    files = {p.name: p.read_text(encoding="utf-8") for p in tf_dir.glob("*.tf")}
    assert {
        "versions.tf",
        "variables.tf",
        "network.tf",
        "ecr.tf",
        "secrets.tf",
        "storage.tf",
        "iam.tf",
        "ecs.tf",
        "events_and_serverless.tf",
        "monitoring.tf",
        "outputs.tf",
    }.issubset(files.keys())

    # 1. Zero em dashes in AWS resource descriptions/names (project/AWS convention)
    for name, text in files.items():
        assert "\u2014" not in text, f"Em dash found in {name}; use hyphens instead."

    # 2. Least-privilege IAM + confused deputy protections
    iam = files["iam.tf"]
    assert '"aws:SourceAccount"' in iam
    assert '"aws:SourceArn"' in iam
    assert '"kms:Decrypt"' in iam
    assert "ecs_executor_task" in iam
    assert "ecs_agent_task" in iam
    # No wildcard Action="*" paired with Resource="*" in IAM role policies
    assert not re.search(
        r'actions\s*=\s*\[\s*"\*"\s*\][^\}]{0,200}resources\s*=\s*\[\s*"\*"\s*\]',
        iam,
        re.S,
    )

    # 3. Private networking & zero publicly exposed sensitive services
    network = files["network.tf"]
    assert "from_port       = 5432" in network
    assert "security_groups = [aws_security_group.ecs_tasks.id]" in network
    assert not re.search(r"5432[^\n]*\n[^\n]*0\.0\.0\.0/0", network)

    ecs = files["ecs.tf"]
    assert "assign_public_ip = false" in ecs
    assert "drop_invalid_header_fields = true" in ecs
    assert "ELBSecurityPolicy-TLS13-1-2-2021-06" in ecs
    assert 'type = "redirect"' in ecs
    # Executor and target DB services must NEVER have ALB load_balancer attachment
    lb_block = ecs.split('dynamic "load_balancer"', 1)[1].split("content {", 1)[0]
    assert "remediation-executor" not in lb_block
    assert "order-service" not in lb_block
    assert "inventory-service" not in lb_block
    assert "deployment_circuit_breaker" in ecs

    # 4. RDS, KMS, Secrets Manager & S3 private encryption + backup/recovery controls
    secrets = files["secrets.tf"]
    assert "enable_key_rotation     = true" in secrets
    assert "storage_encrypted               = true" in secrets
    assert "publicly_accessible             = false" in secrets
    assert "backup_retention_period" in secrets

    storage = files["storage.tf"]
    assert "block_public_acls       = true" in storage
    assert "block_public_policy     = true" in storage
    assert "ignore_public_acls      = true" in storage
    assert "restrict_public_buckets = true" in storage
    assert "aws:SecureTransport" in storage

    # 5. Monitoring alarms & ECR image scanning
    assert "aws_cloudwatch_metric_alarm" in files["monitoring.tf"]
    assert "scan_on_push = true" in files["ecr.tf"]
    assert "IMMUTABLE" in files["ecr.tf"]

    # 6. Event-driven SQS/DLQ, SNS fan-out, DynamoDB, and Lambda least-privilege checks
    events = files["events_and_serverless.tf"]
    assert "redrive_policy" in events
    assert "kms_master_key_id                 = aws_kms_key.sentinel.arn" in events
    assert "aws:SourceArn" in events
    assert "aws:SourceAccount" in events
    assert "point_in_time_recovery" in events
    assert "aws_lambda_function" in events
    assert not re.search(
        r'actions\s*=\s*\[\s*"\*"\s*\][^\}]{0,200}resources\s*=\s*\[\s*"\*"\s*\]',
        events,
        re.S,
    )


@pytest.mark.security
def test_live_demo_serverless_terraform_free_tier_and_least_privilege_guards(
    repo_root: Path,
) -> None:
    """Enforce zero-cost serverless-only & AWS_IAM security constraints on live-demo/."""
    live_dir = repo_root / "infra" / "terraform" / "live-demo"
    files = {p.name: p.read_text(encoding="utf-8") for p in live_dir.glob("*.tf")}
    assert {
        "versions.tf",
        "variables.tf",
        "s3.tf",
        "sqs_sns.tf",
        "dynamodb.tf",
        "iam.tf",
        "cloudwatch.tf",
        "lambda.tf",
        "outputs.tf",
    }.issubset(files.keys())

    combined = "\n".join(files.values())
    # Must NEVER provision always-on paid infrastructure or $1/mo custom KMS keys
    for forbidden in (
        "aws_lb",
        "aws_db_instance",
        "aws_nat_gateway",
        "aws_instance",
        "aws_ecs_cluster",
        "aws_ecs_service",
        "aws_eks_cluster",
        "aws_kms_key",
        'authorization_type = "NONE"',
    ):
        assert forbidden not in combined, f"Forbidden costly/insecure resource '{forbidden}' found"

    assert 'Project     = "Sentinel-Live-Demo"' in files["versions.tf"]
    assert 'sse_algorithm = "AES256"' in files["s3.tf"]
    assert "aws:SecureTransport" in files["s3.tf"]
    assert "block_public_acls       = true" in files["s3.tf"]
    assert "redrive_policy" in files["sqs_sns.tf"]
    assert 'billing_mode = "PAY_PER_REQUEST"' in files["dynamodb.tf"]
    assert 'authorization_type = "AWS_IAM"' in files["lambda.tf"]
    assert "retention_in_days = 7" in files["cloudwatch.tf"]
    assert "aws_budgets_budget" in files["cloudwatch.tf"]
    assert "lambda:InvokeFunctionUrl" in files["iam.tf"]
    assert "lambda:InvokedViaFunctionUrl" in files["iam.tf"]
    assert not re.search(
        r'actions\s*=\s*\[\s*"\*"\s*\][^\}]{0,200}resources\s*=\s*\[\s*"\*"\s*\]',
        files["iam.tf"],
        re.S,
    )
