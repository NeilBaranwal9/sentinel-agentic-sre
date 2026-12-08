output "public_https_url" {
  description = "Primary public HTTPS URL serving Sentinel (CloudFront, Route53 custom domain, or ALB)."
  value       = local.effective_dashboard_url
}

output "cloudfront_domain_name" {
  description = "Amazon CloudFront distribution domain name when CloudFront HTTPS is enabled."
  value       = var.enable_cloudfront_https ? aws_cloudfront_distribution.public[0].domain_name : ""
}

output "alb_dns_name" {
  description = "Public Application Load Balancer DNS name for Sentinel UI and APIs."
  value       = aws_lb.public.dns_name
}

output "https_enabled" {
  description = "Whether HTTPS TLS is enabled at the public edge (CloudFront or ALB ACM)."
  value       = local.public_url_is_https
}

output "ecs_cluster_name" {
  description = "Amazon ECS cluster name."
  value       = aws_ecs_cluster.main.name
}

output "deployed_services" {
  description = "ECS Fargate services enabled for this deployment profile."
  value       = sort(keys(local.service_specs))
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

output "github_deploy_role_arn" {
  description = "IAM role ARN assumed via GitHub Actions OIDC when enabled."
  value       = var.enable_github_oidc ? aws_iam_role.github_deploy[0].arn : ""
}

output "sqs_incident_queue_url" {
  description = "KMS-encrypted SQS queue URL for asynchronous Sentinel incident ingestion."
  value       = aws_sqs_queue.incident_queue.url
}

output "sqs_incident_dlq_url" {
  description = "Dead-letter queue URL capturing failed Sentinel incident messages after 3 retries."
  value       = aws_sqs_queue.incident_dlq.url
}

output "sns_incident_topic_arn" {
  description = "KMS-encrypted SNS topic ARN fanning out Sentinel incident notifications."
  value       = aws_sns_topic.incident_alerts.arn
}

output "dynamodb_incidents_table" {
  description = "DynamoDB table storing normalized Sentinel incident metadata and workflow state."
  value       = aws_dynamodb_table.incidents.name
}

output "lambda_normalizer_arn" {
  description = "ARN of the Python 3.12 incident normalization Lambda function."
  value       = aws_lambda_function.incident_normalizer.arn
}
