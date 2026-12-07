resource "aws_ecs_cluster" "main" {
  name = "${local.name_prefix}-cluster"

  setting {
    name  = "containerInsights"
    value = "enabled"
  }

  tags = {
    Name = "${local.name_prefix}-cluster"
  }
}

resource "aws_service_discovery_private_dns_namespace" "internal" {
  name        = "sentinel.local"
  description = "Private Cloud Map DNS namespace for Sentinel ECS services"
  vpc         = aws_vpc.main.id
}

resource "aws_service_discovery_service" "services" {
  for_each = toset([
    "api-gateway",
    "order-service",
    "inventory-service",
    "mcp-prometheus",
    "mcp-otel",
    "mcp-repo",
    "sentinel-agent",
    "remediation-executor",
  ])
  name = each.key

  dns_config {
    namespace_id = aws_service_discovery_private_dns_namespace.internal.id
    dns_records {
      ttl  = 10
      type = "A"
    }
    routing_policy = "MULTIVALUE"
  }

  health_check_custom_config {
    failure_threshold = 1
  }
}

resource "aws_lb" "public" {
  name                       = "${local.name_prefix}-alb"
  internal                   = false
  load_balancer_type         = "application"
  security_groups            = [aws_security_group.alb.id]
  subnets                    = aws_subnet.public[*].id
  drop_invalid_header_fields = true

  tags = {
    Name = "${local.name_prefix}-alb"
  }
}

resource "aws_lb_target_group" "ui" {
  name        = "${local.name_prefix}-ui-tg"
  port        = 3000
  protocol    = "HTTP"
  vpc_id      = aws_vpc.main.id
  target_type = "ip"

  health_check {
    path                = "/health"
    interval            = 15
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }
}

resource "aws_lb_target_group" "sentinel_agent" {
  name        = "${local.name_prefix}-agent-tg"
  port        = 8000
  protocol    = "HTTP"
  vpc_id      = aws_vpc.main.id
  target_type = "ip"

  health_check {
    path                = "/health"
    interval            = 15
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }
}

resource "aws_lb_target_group" "api_gateway" {
  name        = "${local.name_prefix}-gw-tg"
  port        = 8001
  protocol    = "HTTP"
  vpc_id      = aws_vpc.main.id
  target_type = "ip"

  health_check {
    path                = "/health"
    interval            = 15
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }
}

resource "aws_lb_listener" "http" {
  load_balancer_arn = aws_lb.public.arn
  port              = 80
  protocol          = "HTTP"

  dynamic "default_action" {
    for_each = var.acm_certificate_arn != "" ? [1] : []
    content {
      type = "redirect"
      redirect {
        port        = "443"
        protocol    = "HTTPS"
        status_code = "HTTP_301"
      }
    }
  }

  dynamic "default_action" {
    for_each = var.acm_certificate_arn == "" ? [1] : []
    content {
      type             = "forward"
      target_group_arn = aws_lb_target_group.ui.arn
    }
  }
}

resource "aws_lb_listener" "https" {
  count             = var.acm_certificate_arn != "" ? 1 : 0
  load_balancer_arn = aws_lb.public.arn
  port              = 443
  protocol          = "HTTPS"
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  certificate_arn   = var.acm_certificate_arn

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.ui.arn
  }
}

locals {
  active_listener_arn = var.acm_certificate_arn != "" ? aws_lb_listener.https[0].arn : aws_lb_listener.http.arn
}

resource "aws_lb_listener_rule" "sentinel_agent_api" {
  listener_arn = local.active_listener_arn
  priority     = 10

  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.sentinel_agent.arn
  }

  condition {
    path_pattern {
      values = ["/webhooks/*", "/incidents*", "/remediations*", "/execution*", "/postmortems*", "/integrations*", "/github/*", "/evals*"]
    }
  }
}

resource "aws_lb_listener_rule" "api_gateway" {
  listener_arn = local.active_listener_arn
  priority     = 20

  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.api_gateway.arn
  }

  condition {
    path_pattern {
      values = ["/checkout*", "/chaos/*"]
    }
  }
}

locals {
  service_specs = {
    "inventory-service" = {
      port          = 8003
      cpu           = 256
      mem           = 512
      task_role_arn = aws_iam_role.ecs_task.arn
      env           = []
      secrets = [
        {
          name      = "DATABASE_URL"
          valueFrom = "${aws_secretsmanager_secret.app_secrets.arn}:DATABASE_URL::"
        }
      ]
    }
    "order-service" = {
      port          = 8002
      cpu           = 256
      mem           = 512
      task_role_arn = aws_iam_role.ecs_task.arn
      env = [
        { name = "INVENTORY_SERVICE_URL", value = "http://inventory-service.sentinel.local:8003" }
      ]
      secrets = [
        {
          name      = "DATABASE_URL"
          valueFrom = "${aws_secretsmanager_secret.app_secrets.arn}:DATABASE_URL::"
        }
      ]
    }
    "api-gateway" = {
      port          = 8001
      cpu           = 256
      mem           = 512
      task_role_arn = aws_iam_role.ecs_task.arn
      env = [
        { name = "ORDER_SERVICE_URL", value = "http://order-service.sentinel.local:8002" },
        { name = "INVENTORY_SERVICE_URL", value = "http://inventory-service.sentinel.local:8003" }
      ]
      secrets = []
    }
    "mcp-prometheus" = {
      port          = 8101
      cpu           = 256
      mem           = 512
      task_role_arn = aws_iam_role.ecs_task.arn
      env           = [{ name = "PROMETHEUS_URL", value = "http://prometheus.sentinel.local:9090" }]
      secrets       = []
    }
    "mcp-otel" = {
      port          = 8102
      cpu           = 256
      mem           = 512
      task_role_arn = aws_iam_role.ecs_task.arn
      env           = [{ name = "JAEGER_URL", value = "http://jaeger.sentinel.local:16686" }]
      secrets       = []
    }
    "mcp-repo" = {
      port          = 8103
      cpu           = 256
      mem           = 512
      task_role_arn = aws_iam_role.ecs_task.arn
      env           = [{ name = "REPO_ROOT", value = "/app" }]
      secrets       = []
    }
    "remediation-executor" = {
      port          = 8104
      cpu           = 256
      mem           = 512
      task_role_arn = aws_iam_role.ecs_executor_task.arn
      env = [
        { name = "EXECUTOR_DRY_RUN", value = var.executor_dry_run ? "true" : "false" },
        { name = "GITHUB_ALLOWED_REPOS", value = var.github_allowed_repos },
      ]
      secrets = [
        {
          name      = "EXECUTOR_SHARED_SECRET"
          valueFrom = "${aws_secretsmanager_secret.app_secrets.arn}:EXECUTOR_SHARED_SECRET::"
        }
      ]
    }
    "sentinel-agent" = {
      port          = 8000
      cpu           = 512
      mem           = 1024
      task_role_arn = aws_iam_role.ecs_agent_task.arn
      env = [
        { name = "LLM_PROVIDER", value = var.llm_provider },
        { name = "LLM_MODEL", value = var.llm_model },
        { name = "MCP_PROMETHEUS_URL", value = "http://mcp-prometheus.sentinel.local:8101/mcp" },
        { name = "MCP_OTEL_URL", value = "http://mcp-otel.sentinel.local:8102/mcp" },
        { name = "MCP_REPO_URL", value = "http://mcp-repo.sentinel.local:8103/mcp" },
        { name = "EXECUTOR_URL", value = "http://remediation-executor.sentinel.local:8104" },
        { name = "EXECUTOR_DRY_RUN", value = var.executor_dry_run ? "true" : "false" },
        { name = "GITHUB_ALLOWED_REPOS", value = var.github_allowed_repos },
        { name = "DASHBOARD_BASE_URL", value = var.dashboard_base_url },
        { name = "POSTMORTEM_S3_BUCKET", value = aws_s3_bucket.postmortems.bucket },
      ]
      secrets = [
        {
          name      = "SENTINEL_DATABASE_URL"
          valueFrom = "${aws_secretsmanager_secret.app_secrets.arn}:DATABASE_URL::"
        },
        {
          name      = "EXECUTOR_SHARED_SECRET"
          valueFrom = "${aws_secretsmanager_secret.app_secrets.arn}:EXECUTOR_SHARED_SECRET::"
        },
        {
          name      = "OPENAI_API_KEY"
          valueFrom = "${aws_secretsmanager_secret.app_secrets.arn}:OPENAI_API_KEY::"
        },
        {
          name      = "ANTHROPIC_API_KEY"
          valueFrom = "${aws_secretsmanager_secret.app_secrets.arn}:ANTHROPIC_API_KEY::"
        },
        {
          name      = "GEMINI_API_KEY"
          valueFrom = "${aws_secretsmanager_secret.app_secrets.arn}:GEMINI_API_KEY::"
        },
        {
          name      = "GITHUB_TOKEN"
          valueFrom = "${aws_secretsmanager_secret.app_secrets.arn}:GITHUB_TOKEN::"
        },
        {
          name      = "SLACK_WEBHOOK_URL"
          valueFrom = "${aws_secretsmanager_secret.app_secrets.arn}:SLACK_WEBHOOK_URL::"
        },
        {
          name      = "SLACK_SIGNING_SECRET"
          valueFrom = "${aws_secretsmanager_secret.app_secrets.arn}:SLACK_SIGNING_SECRET::"
        },
        {
          name      = "PAGERDUTY_ROUTING_KEY"
          valueFrom = "${aws_secretsmanager_secret.app_secrets.arn}:PAGERDUTY_ROUTING_KEY::"
        },
        {
          name      = "PAGERDUTY_WEBHOOK_SECRET"
          valueFrom = "${aws_secretsmanager_secret.app_secrets.arn}:PAGERDUTY_WEBHOOK_SECRET::"
        },
      ]
    }
    "sentinel-ui" = {
      port          = 3000
      cpu           = 256
      mem           = 512
      task_role_arn = aws_iam_role.ecs_task.arn
      env           = []
      secrets       = []
    }
  }
}

resource "aws_ecs_task_definition" "services" {
  for_each                 = local.service_specs
  family                   = "${local.name_prefix}-${each.key}"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = each.value.cpu
  memory                   = each.value.mem
  execution_role_arn       = aws_iam_role.ecs_execution.arn
  task_role_arn            = each.value.task_role_arn

  container_definitions = jsonencode([
    {
      name      = each.key
      image     = "${aws_ecr_repository.services[each.key].repository_url}:${var.image_tag}"
      essential = true
      portMappings = [
        {
          containerPort = each.value.port
          hostPort      = each.value.port
          protocol      = "tcp"
        }
      ]
      healthCheck = {
        command     = ["CMD-SHELL", "python -c \"import urllib.request; urllib.request.urlopen('http://127.0.0.1:${each.value.port}/health', timeout=3)\" || exit 1"]
        interval    = 15
        timeout     = 5
        retries     = 3
        startPeriod = 15
      }
      environment = each.value.env
      secrets     = each.value.secrets
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.ecs.name
          "awslogs-region"        = var.aws_region
          "awslogs-stream-prefix" = each.key
        }
      }
    }
  ])
}

resource "aws_ecs_task_definition" "db_migrate" {
  family                   = "${local.name_prefix}-db-migrate"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 256
  memory                   = 512
  execution_role_arn       = aws_iam_role.ecs_execution.arn
  task_role_arn            = aws_iam_role.ecs_task.arn

  container_definitions = jsonencode([
    {
      name      = "db-migrate"
      image     = "${aws_ecr_repository.services["sentinel-agent"].repository_url}:${var.image_tag}"
      essential = true
      command   = ["python", "-m", "sentinel_agent.migrations"]
      secrets = [
        {
          name      = "SENTINEL_DATABASE_URL"
          valueFrom = "${aws_secretsmanager_secret.app_secrets.arn}:DATABASE_URL::"
        }
      ]
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.ecs.name
          "awslogs-region"        = var.aws_region
          "awslogs-stream-prefix" = "db-migrate"
        }
      }
    }
  ])
}

resource "aws_ecs_service" "services" {
  for_each        = local.service_specs
  name            = "${local.name_prefix}-${each.key}"
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.services[each.key].arn
  desired_count   = 1
  launch_type     = "FARGATE"

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  network_configuration {
    subnets          = aws_subnet.private[*].id
    security_groups  = [aws_security_group.ecs_tasks.id]
    assign_public_ip = false
  }

  dynamic "service_registries" {
    for_each = contains(keys(aws_service_discovery_service.services), each.key) ? [1] : []
    content {
      registry_arn = aws_service_discovery_service.services[each.key].arn
    }
  }

  dynamic "load_balancer" {
    for_each = each.key == "sentinel-ui" ? [aws_lb_target_group.ui.arn] : (
      each.key == "sentinel-agent" ? [aws_lb_target_group.sentinel_agent.arn] : (
        each.key == "api-gateway" ? [aws_lb_target_group.api_gateway.arn] : []
      )
    )
    content {
      target_group_arn = load_balancer.value
      container_name   = each.key
      container_port   = each.value.port
    }
  }

  depends_on = [aws_lb_listener.http]
}
