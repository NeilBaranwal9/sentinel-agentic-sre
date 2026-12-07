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
