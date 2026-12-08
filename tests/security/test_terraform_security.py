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
