terraform {
  required_version = ">= 1.9.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.70"
    }
  }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project     = "Sentinel-Live-Demo"
      Environment = var.environment
      ManagedBy   = "terraform"
      CostProfile = "free-tier-minimal"
    }
  }
}

data "aws_caller_identity" "current" {}
