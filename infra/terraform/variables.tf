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
  description = "Provision a NAT Gateway for private subnet outbound access."
  default     = true
}

variable "image_tag" {
  type        = string
  description = "Immutable container image tag pushed to ECR."
  default     = "v0.1.0"
}

variable "demo_mode" {
  type        = bool
  description = "Enable public read-only showcase and deterministic simulated incident mode."
  default     = true
}

variable "deploy_sandbox_services" {
  type        = bool
  description = "Deploy optional chaos microservices and read-only MCP sandbox containers inside private subnets."
  default     = false
}

variable "deploy_private_executor" {
  type        = bool
  description = "Deploy the private-only remediation-executor ECS service on Cloud Map."
  default     = false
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

variable "db_multi_az" {
  type        = bool
  description = "Enable Multi-AZ standby replication on Amazon RDS PostgreSQL (set false for lean single-AZ portfolio demo; true for HA production)."
  default     = false
}

variable "acm_certificate_arn" {
  type        = string
  description = "Optional existing ACM TLS certificate ARN to enable HTTPS 443 and HTTP-to-HTTPS redirect directly on the ALB."
  default     = ""
}

variable "enable_cloudfront_https" {
  type        = bool
  description = "Front the public ALB with an Amazon CloudFront HTTPS distribution for TLS termination without a custom domain."
  default     = true
}

variable "custom_domain_name" {
  type        = string
  description = "Optional custom DNS domain name for the Sentinel dashboard."
  default     = ""
}

variable "route53_zone_id" {
  type        = string
  description = "Optional Route53 hosted zone ID matching custom_domain_name."
  default     = ""
}

variable "cors_allowed_origins" {
  type        = string
  description = "Optional comma-separated CORS origin allowlist overriding auto-computed CloudFront/dashboard origin."
  default     = ""
}

variable "executor_dry_run" {
  type        = bool
  description = "Enforce dry-run mode on the Remediation Executor service unless explicitly disabled."
  default     = true
}

variable "github_allowed_repos" {
  type        = string
  description = "Comma-separated owner/repo allowlist for Sentinel Draft PR creation and workflow dispatch."
  default     = "NeilBaranwal9/picoblocks"
}

variable "enable_github_oidc" {
  type        = bool
  description = "Provision least-privilege IAM OIDC deployment role for GitHub Actions."
  default     = true
}

variable "existing_github_oidc_provider_arn" {
  type        = string
  description = "Optional existing GitHub OIDC provider ARN in the target AWS account."
  default     = ""
}

variable "github_repo" {
  type        = string
  description = "GitHub owner/repo allowed to assume the OIDC deployment role."
  default     = "NeilBaranwal9/sentinel-agentic-sre"
}

variable "dashboard_base_url" {
  type        = string
  description = "Fallback Sentinel dashboard base URL used in links when CloudFront is disabled."
  default     = "https://sentinel.example.com"
}

variable "alarm_notification_email" {
  type        = string
  description = "Optional email endpoint subscribed to CloudWatch operational alarms SNS topic."
  default     = ""
}
