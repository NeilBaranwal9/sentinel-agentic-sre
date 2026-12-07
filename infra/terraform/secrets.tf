data "aws_caller_identity" "current" {}

resource "random_password" "db_password" {
  length           = 24
  special          = true
  override_special = "_-"
}

resource "aws_db_subnet_group" "postgres" {
  name       = "${local.name_prefix}-db-subnets"
  subnet_ids = aws_subnet.private[*].id

  tags = {
    Name = "${local.name_prefix}-db-subnets"
  }
}

resource "aws_db_instance" "postgres" {
  identifier                 = "${local.name_prefix}-pg"
  engine                     = "postgres"
  engine_version             = "16.4"
  instance_class             = var.db_instance_class
  allocated_storage          = 20
  max_allocated_storage      = 50
  storage_type               = "gp3"
  storage_encrypted          = true
  db_name                    = "sentinel"
  username                   = "sentinel"
  password                   = random_password.db_password.result
  db_subnet_group_name       = aws_db_subnet_group.postgres.name
  vpc_security_group_ids     = [aws_security_group.rds.id]
  publicly_accessible        = false
  multi_az                   = var.environment == "prod"
  backup_retention_period    = var.environment == "prod" ? 7 : 1
  skip_final_snapshot        = var.environment != "prod"
  deletion_protection        = var.db_deletion_protection
  auto_minor_version_upgrade = true

  tags = {
    Name = "${local.name_prefix}-postgres"
  }
}

resource "aws_secretsmanager_secret" "app_secrets" {
  name                    = "${local.name_prefix}/runtime-secrets"
  description             = "Runtime database URL and optional LLM API keys for Sentinel"
  recovery_window_in_days = var.environment == "prod" ? 30 : 0

  tags = {
    Name = "${local.name_prefix}-runtime-secrets"
  }
}

resource "aws_secretsmanager_secret_version" "app_secrets_initial" {
  secret_id = aws_secretsmanager_secret.app_secrets.id
  secret_string = jsonencode({
    DATABASE_URL      = "postgresql+psycopg://sentinel:${random_password.db_password.result}@${aws_db_instance.postgres.address}:5432/sentinel"
    OPENAI_API_KEY    = ""
    ANTHROPIC_API_KEY = ""
    GEMINI_API_KEY    = ""
  })

  lifecycle {
    ignore_changes = [secret_string]
  }
}
