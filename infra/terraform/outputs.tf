output "alb_dns_name" {
  description = "Public Application Load Balancer DNS name for Sentinel UI and APIs."
  value       = aws_lb.public.dns_name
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
