variable "aws_region" {
  type        = string
  description = "Target AWS region for Sentinel zero-cost serverless live demo."
  default     = "us-east-1"
}

variable "environment" {
  type        = string
  description = "Deployment environment tag."
  default     = "prod"
}

variable "project_prefix" {
  type        = string
  description = "Prefix for Sentinel live demo serverless resources."
  default     = "sentinel-live"
}

variable "budget_alert_email" {
  type        = string
  description = "Optional email address to receive AWS $1.00 monthly zero-cost budget notifications."
  default     = ""
}

variable "monthly_budget_usd" {
  type        = string
  description = "Monthly USD threshold for the AWS zero-cost safeguard budget."
  default     = "1.0"
}
