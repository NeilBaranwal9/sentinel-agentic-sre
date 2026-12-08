locals {
  core_ecr_services     = ["sentinel-ui", "sentinel-agent"]
  executor_ecr_services = var.deploy_private_executor ? ["remediation-executor"] : []
  sandbox_ecr_services = var.deploy_sandbox_services ? [
    "api-gateway",
    "order-service",
    "inventory-service",
    "mcp-prometheus",
    "mcp-otel",
    "mcp-repo",
  ] : []
  ecr_services = toset(concat(
    local.core_ecr_services,
    local.executor_ecr_services,
    local.sandbox_ecr_services,
  ))
}

resource "aws_ecr_repository" "services" {
  for_each             = local.ecr_services
  name                 = "${local.name_prefix}/${each.key}"
  image_tag_mutability = "IMMUTABLE"
  force_delete         = var.environment != "prod"

  image_scanning_configuration {
    scan_on_push = true
  }

  encryption_configuration {
    encryption_type = "AES256"
  }

  tags = {
    Name    = "${local.name_prefix}-${each.key}-ecr"
    Service = each.key
  }
}

resource "aws_ecr_lifecycle_policy" "prune_old_images" {
  for_each   = aws_ecr_repository.services
  repository = each.value.name

  policy = jsonencode({
    rules = [
      {
        rulePriority = 1
        description  = "Expire untagged images older than 7 days"
        selection = {
          tagStatus   = "untagged"
          countType   = "sinceImagePushed"
          countUnit   = "days"
          countNumber = 7
        }
        action = {
          type = "expire"
        }
      },
      {
        rulePriority = 2
        description  = "Keep last 10 tagged container images"
        selection = {
          tagStatus     = "tagged"
          tagPrefixList = ["v", "sha-"]
          countType     = "imageCountMoreThan"
          countNumber   = 10
        }
        action = {
          type = "expire"
        }
      }
    ]
  })
}
