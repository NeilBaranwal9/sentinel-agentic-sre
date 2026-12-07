variable "project_name" {
  type        = string
  description = "Base name prefix for Sentinel AWS resources."
  default     = "sentinel"
}

variable "environment" {
  type        = string
  description = "Deployment environment identifier (dev, staging, prod)."
  default     = "dev"
}

variable "aws_region" {
  type        = string
  description = "Target AWS region."
  default     = "us-east-1"
}

variable "vpc_cidr" {
  type        = string
  description = "CIDR block allocated to the Sentinel VPC."
  default     = "10.42.0.0/16"
}

variable "allowed_ingress_cidrs" {
  type        = list(string)
  description = "CIDR ranges permitted to reach the public Application Load Balancer."
  default     = ["0.0.0.0/0"]
}

variable "enable_nat_gateway" {
  type        = bool
  description = "Provision a NAT Gateway for private subnet outbound access (disable to reduce dev cost)."
  default     = true
}

variable "image_tag" {
  type        = string
  description = "Immutable container image tag pushed to ECR."
  default     = "v0.1.0"
}

variable "llm_provider" {
  type        = string
  description = "Sentinel Agent LLM provider (mock_replay, openai, anthropic, gemini)."
  default     = "mock_replay"
}

variable "llm_model" {
  type        = string
  description = "Model identifier configured for Sentinel Agent."
  default     = "mock-sentinel-v1"
}

variable "db_instance_class" {
  type        = string
  description = "RDS PostgreSQL instance class."
  default     = "db.t4g.micro"
}

variable "db_deletion_protection" {
  type        = bool
  description = "Enable RDS deletion protection (set true for production)."
  default     = false
}

variable "acm_certificate_arn" {
  type        = string
  description = "Optional ACM TLS certificate ARN to enable HTTPS 443 and HTTP-to-HTTPS redirect on the ALB."
  default     = ""
}

variable "executor_dry_run" {
  type        = bool
  description = "Enforce dry-run mode on the Remediation Executor service unless explicitly disabled for controlled rollout."
  default     = true
}

variable "github_allowed_repos" {
  type        = string
  description = "Comma-separated owner/repo allowlist for Sentinel Draft PR creation and workflow dispatch."
  default     = ""
}

variable "dashboard_base_url" {
  type        = string
  description = "Public Sentinel dashboard base URL used in Slack/PagerDuty links."
  default     = "https://sentinel.example.com"
}

variable "alarm_notification_email" {
  type        = string
  description = "Optional email endpoint subscribed to CloudWatch operational alarms SNS topic."
  default     = ""
}
