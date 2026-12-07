output "alb_dns_name" {
  description = "Public Application Load Balancer DNS name for Sentinel UI and APIs."
  value       = aws_lb.public.dns_name
}

output "https_enabled" {
  description = "Whether HTTPS TLS 1.3 listener is active on the ALB."
  value       = var.acm_certificate_arn != ""
}

output "ecs_cluster_name" {
  description = "Amazon ECS cluster name."
  value       = aws_ecs_cluster.main.name
}

output "cloudwatch_log_group_name" {
  description = "CloudWatch Log Group storing Sentinel container logs (14-day retention)."
  value       = aws_cloudwatch_log_group.ecs.name
}

output "ecr_repository_urls" {
  description = "Map of service names to Amazon ECR repository URLs."
  value       = { for k, repo in aws_ecr_repository.services : k => repo.repository_url }
}

output "rds_endpoint" {
  description = "Private RDS PostgreSQL endpoint."
  value       = aws_db_instance.postgres.endpoint
  sensitive   = true
}

output "secrets_manager_arn" {
  description = "Secrets Manager ARN storing runtime credentials."
  value       = aws_secretsmanager_secret.app_secrets.arn
}

output "postmortem_bucket_name" {
  description = "Private KMS-encrypted S3 bucket for postmortem Markdown and PDF archival."
  value       = aws_s3_bucket.postmortems.bucket
}

output "alarms_sns_topic_arn" {
  description = "KMS-encrypted SNS topic ARN receiving CloudWatch operational alarms."
  value       = aws_sns_topic.alarms.arn
}

output "db_migrate_task_definition_arn" {
  description = "ECS task definition ARN for idempotent database schema migrations."
  value       = aws_ecs_task_definition.db_migrate.arn
}

output "private_subnet_ids" {
  description = "Private subnet IDs hosting ECS Fargate tasks and RDS."
  value       = aws_subnet.private[*].id
}

output "ecs_tasks_security_group_id" {
  description = "Security group ID attached to ECS Fargate tasks."
  value       = aws_security_group.ecs_tasks.id
}
