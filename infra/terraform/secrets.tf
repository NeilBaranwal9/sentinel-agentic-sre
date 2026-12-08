data "aws_caller_identity" "current" {}

data "aws_iam_policy_document" "sentinel_kms" {
  statement {
    sid    = "EnableRootAccountPermissions"
    effect = "Allow"
    principals {
      type        = "AWS"
      identifiers = ["arn:aws:iam::${data.aws_caller_identity.current.account_id}:root"]
    }
    actions   = ["kms:*"]
    resources = ["*"]
  }

  statement {
    sid    = "AllowCloudWatchLogsEncryption"
    effect = "Allow"
    principals {
      type        = "Service"
      identifiers = ["logs.${var.aws_region}.amazonaws.com"]
    }
    actions = [
      "kms:Encrypt*",
      "kms:Decrypt*",
      "kms:ReEncrypt*",
      "kms:GenerateDataKey*",
      "kms:Describe*",
    ]
    resources = ["*"]
    condition {
      test     = "ArnLike"
      variable = "kms:EncryptionContext:aws:logs:arn"
      values   = ["arn:aws:logs:${var.aws_region}:${data.aws_caller_identity.current.account_id}:log-group:/ecs/${local.name_prefix}*"]
    }
  }
}

resource "aws_kms_key" "sentinel" {
  description             = "Customer-managed KMS key encrypting Sentinel RDS, Secrets Manager, CloudWatch Logs, SNS, and S3 postmortems."
  deletion_window_in_days = var.environment == "prod" ? 30 : 7
  enable_key_rotation     = true
  policy                  = data.aws_iam_policy_document.sentinel_kms.json

  tags = {
    Name = "${local.name_prefix}-kms"
  }
}

resource "aws_kms_alias" "sentinel" {
  name          = "alias/${local.name_prefix}-key"
  target_key_id = aws_kms_key.sentinel.key_id
}

resource "random_password" "db_password" {
  length           = 24
  special          = true
  override_special = "_-"
}

resource "random_password" "executor_secret" {
  length  = 32
  special = false
}

resource "random_password" "operator_auth_token" {
  length  = 40
  special = false
}

resource "random_password" "session_signing_secret" {
  length  = 48
  special = false
}

resource "random_password" "alertmanager_webhook_secret" {
  length  = 40
  special = false
}

resource "random_password" "test_failure_webhook_secret" {
  length  = 40
  special = false
}

resource "random_password" "cloudfront_origin_verify" {
  length  = 40
  special = false
}

resource "aws_db_subnet_group" "postgres" {
  name       = "${local.name_prefix}-db-subnets"
  subnet_ids = aws_subnet.private[*].id

  tags = {
    Name = "${local.name_prefix}-db-subnets"
  }
}

resource "aws_db_instance" "postgres" {
  identifier                      = "${local.name_prefix}-pg"
  engine                          = "postgres"
  engine_version                  = "16.4"
  instance_class                  = var.db_instance_class
  allocated_storage               = 20
  max_allocated_storage           = 100
  storage_type                    = "gp3"
  storage_encrypted               = true
  kms_key_id                      = aws_kms_key.sentinel.arn
  db_name                         = "sentinel"
  username                        = "sentinel"
  password                        = random_password.db_password.result
  db_subnet_group_name            = aws_db_subnet_group.postgres.name
  vpc_security_group_ids          = [aws_security_group.rds.id]
  publicly_accessible             = false
  multi_az                        = var.db_multi_az
  backup_retention_period         = var.environment == "prod" ? 14 : 7
  copy_tags_to_snapshot           = true
  enabled_cloudwatch_logs_exports = ["postgresql"]
  skip_final_snapshot             = var.environment != "prod"
  final_snapshot_identifier       = var.environment == "prod" ? "${local.name_prefix}-pg-final" : null
  deletion_protection             = var.db_deletion_protection
  auto_minor_version_upgrade      = true

  tags = {
    Name = "${local.name_prefix}-postgres"
  }
}

resource "aws_secretsmanager_secret" "app_secrets" {
  name                    = "${local.name_prefix}/runtime-secrets"
  description             = "Runtime database URL, executor HMAC secret, LLM keys, GitHub/Slack/PagerDuty credentials for Sentinel."
  kms_key_id              = aws_kms_key.sentinel.arn
  recovery_window_in_days = var.environment == "prod" ? 30 : 0

  tags = {
    Name = "${local.name_prefix}-runtime-secrets"
  }
}

resource "aws_secretsmanager_secret_version" "app_secrets_initial" {
  secret_id = aws_secretsmanager_secret.app_secrets.id
  secret_string = jsonencode({
    DATABASE_URL                = "postgresql+psycopg://sentinel:${random_password.db_password.result}@${aws_db_instance.postgres.address}:5432/sentinel"
    EXECUTOR_SHARED_SECRET      = random_password.executor_secret.result
    OPERATOR_AUTH_TOKEN         = random_password.operator_auth_token.result
    SESSION_SIGNING_SECRET      = random_password.session_signing_secret.result
    ALERTMANAGER_WEBHOOK_SECRET = random_password.alertmanager_webhook_secret.result
    TEST_FAILURE_WEBHOOK_SECRET = random_password.test_failure_webhook_secret.result
    OPENAI_API_KEY              = ""
    ANTHROPIC_API_KEY           = ""
    GEMINI_API_KEY              = ""
    GITHUB_TOKEN                = ""
    SLACK_WEBHOOK_URL           = ""
    SLACK_SIGNING_SECRET        = ""
    PAGERDUTY_ROUTING_KEY       = ""
    PAGERDUTY_WEBHOOK_SECRET    = ""
  })

  lifecycle {
    ignore_changes = [secret_string]
  }
}
