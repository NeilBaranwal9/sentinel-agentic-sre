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

locals {
  discovery_service_names = toset(concat(
    ["sentinel-agent"],
    var.deploy_private_executor ? ["remediation-executor"] : [],
    var.deploy_sandbox_services ? [
      "api-gateway",
      "order-service",
      "inventory-service",
      "mcp-prometheus",
      "mcp-otel",
      "mcp-repo",
    ] : []
  ))
}

resource "aws_service_discovery_service" "services" {
  for_each = local.discovery_service_names
  name     = each.key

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

resource "aws_acm_certificate" "custom" {
  count             = var.acm_certificate_arn == "" && var.custom_domain_name != "" && var.route53_zone_id != "" ? 1 : 0
  domain_name       = var.custom_domain_name
  validation_method = "DNS"

  lifecycle {
    create_before_destroy = true
  }

  tags = {
    Name = "${local.name_prefix}-acm-cert"
  }
}

resource "aws_route53_record" "cert_validation" {
  for_each = length(aws_acm_certificate.custom) > 0 ? {
    for dvo in aws_acm_certificate.custom[0].domain_validation_options : dvo.domain_name => {
      name   = dvo.resource_record_name
      record = dvo.resource_record_value
      type   = dvo.resource_record_type
    }
  } : {}

  allow_overwrite = true
  name            = each.value.name
  records         = [each.value.record]
  ttl             = 60
  type            = each.value.type
  zone_id         = var.route53_zone_id
}

resource "aws_acm_certificate_validation" "custom" {
  count                   = length(aws_acm_certificate.custom) > 0 ? 1 : 0
  certificate_arn         = aws_acm_certificate.custom[0].arn
  validation_record_fqdns = [for record in aws_route53_record.cert_validation : record.fqdn]
}

locals {
  effective_acm_arn = var.acm_certificate_arn != "" ? var.acm_certificate_arn : (
    length(aws_acm_certificate_validation.custom) > 0 ? aws_acm_certificate_validation.custom[0].certificate_arn : ""
  )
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
  count       = var.deploy_sandbox_services ? 1 : 0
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
    for_each = local.effective_acm_arn != "" ? [1] : []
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
    for_each = local.effective_acm_arn == "" && var.enable_cloudfront_https ? [1] : []
    content {
      type = "fixed-response"
      fixed_response {
        content_type = "application/json"
        message_body = "{\"detail\":\"Direct ALB access is disabled. Connect through the HTTPS CloudFront endpoint.\"}"
        status_code  = "403"
      }
    }
  }

  dynamic "default_action" {
    for_each = local.effective_acm_arn == "" && !var.enable_cloudfront_https ? [1] : []
    content {
      type             = "forward"
      target_group_arn = aws_lb_target_group.ui.arn
    }
  }
}

resource "aws_lb_listener" "https" {
  count             = local.effective_acm_arn != "" ? 1 : 0
  load_balancer_arn = aws_lb.public.arn
  port              = 443
  protocol          = "HTTPS"
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  certificate_arn   = local.effective_acm_arn

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.ui.arn
  }
}

locals {
  active_listener_arn = local.effective_acm_arn != "" ? aws_lb_listener.https[0].arn : aws_lb_listener.http.arn
  origin_header_guard = local.use_cloudfront_http_origin ? [1] : []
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
      values = ["/api/sentinel/*", "/webhooks/*", "/incidents*", "/remediations*", "/postmortems*"]
    }
  }

  dynamic "condition" {
    for_each = local.origin_header_guard
    content {
      http_header {
        http_header_name = "X-Sentinel-Origin-Verify"
        values           = [random_password.cloudfront_origin_verify.result]
      }
    }
  }
}

resource "aws_lb_listener_rule" "sentinel_agent_ops" {
  listener_arn = local.active_listener_arn
  priority     = 15

  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.sentinel_agent.arn
  }

  condition {
    path_pattern {
      values = ["/execution*", "/integrations*", "/github/*", "/evals*", "/demo/*"]
    }
  }

  dynamic "condition" {
    for_each = local.origin_header_guard
    content {
      http_header {
        http_header_name = "X-Sentinel-Origin-Verify"
        values           = [random_password.cloudfront_origin_verify.result]
      }
    }
  }
}

resource "aws_lb_listener_rule" "sentinel_agent_auth" {
  listener_arn = local.active_listener_arn
  priority     = 18

  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.sentinel_agent.arn
  }

  condition {
    path_pattern {
      values = ["/auth/*", "/ready"]
    }
  }

  dynamic "condition" {
    for_each = local.origin_header_guard
    content {
      http_header {
        http_header_name = "X-Sentinel-Origin-Verify"
        values           = [random_password.cloudfront_origin_verify.result]
      }
    }
  }
}

resource "aws_lb_listener_rule" "api_gateway" {
  count        = var.deploy_sandbox_services ? 1 : 0
  listener_arn = local.active_listener_arn
  priority     = 20

  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.api_gateway[0].arn
  }

  condition {
    path_pattern {
      values = ["/checkout*", "/chaos/*"]
    }
  }

  dynamic "condition" {
    for_each = local.origin_header_guard
    content {
      http_header {
        http_header_name = "X-Sentinel-Origin-Verify"
        values           = [random_password.cloudfront_origin_verify.result]
      }
    }
  }
}

resource "aws_lb_listener_rule" "ui_cloudfront_origin" {
  count        = local.use_cloudfront_http_origin ? 1 : 0
  listener_arn = aws_lb_listener.http.arn
  priority     = 30

  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.ui.arn
  }

  condition {
    path_pattern {
      values = ["/*"]
    }
  }

  condition {
    http_header {
      http_header_name = "X-Sentinel-Origin-Verify"
      values           = [random_password.cloudfront_origin_verify.result]
    }
  }
}

data "aws_cloudfront_cache_policy" "caching_disabled" {
  count = var.enable_cloudfront_https ? 1 : 0
  name  = "Managed-CachingDisabled"
}

data "aws_cloudfront_origin_request_policy" "all_viewer" {
  count = var.enable_cloudfront_https ? 1 : 0
  name  = "Managed-AllViewer"
}

data "aws_cloudfront_response_headers_policy" "security_headers" {
  count = var.enable_cloudfront_https ? 1 : 0
  name  = "Managed-SecurityHeadersPolicy"
}

resource "aws_cloudfront_distribution" "public" {
  count           = var.enable_cloudfront_https ? 1 : 0
  enabled         = true
  is_ipv6_enabled = true
  comment         = "HTTPS edge entrypoint for ${local.name_prefix} dashboard and SSE demo API"
  price_class     = "PriceClass_100"
  aliases         = local.effective_acm_arn != "" && var.custom_domain_name != "" ? [var.custom_domain_name] : []

  origin {
    domain_name = aws_lb.public.dns_name
    origin_id   = "${local.name_prefix}-alb-origin"

    custom_origin_config {
      http_port              = 80
      https_port             = 443
      origin_protocol_policy = local.effective_acm_arn != "" ? "https-only" : "http-only"
      origin_ssl_protocols   = ["TLSv1.2"]
      origin_read_timeout    = 60
    }

    dynamic "custom_header" {
      for_each = local.use_cloudfront_http_origin ? [1] : []
      content {
        name  = "X-Sentinel-Origin-Verify"
        value = random_password.cloudfront_origin_verify.result
      }
    }
  }

  default_cache_behavior {
    target_origin_id           = "${local.name_prefix}-alb-origin"
    viewer_protocol_policy     = "redirect-to-https"
    allowed_methods            = ["DELETE", "GET", "HEAD", "OPTIONS", "PATCH", "POST", "PUT"]
    cached_methods             = ["GET", "HEAD"]
    compress                   = true
    cache_policy_id            = data.aws_cloudfront_cache_policy.caching_disabled[0].id
    origin_request_policy_id   = data.aws_cloudfront_origin_request_policy.all_viewer[0].id
    response_headers_policy_id = data.aws_cloudfront_response_headers_policy.security_headers[0].id
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  viewer_certificate {
    cloudfront_default_certificate = local.effective_acm_arn == ""
    acm_certificate_arn            = local.effective_acm_arn != "" ? local.effective_acm_arn : null
    ssl_support_method             = local.effective_acm_arn != "" ? "sni-only" : null
    minimum_protocol_version       = local.effective_acm_arn != "" ? "TLSv1.2_2021" : "TLSv1"
  }

  tags = {
    Name = "${local.name_prefix}-cloudfront"
  }
}

resource "aws_route53_record" "dashboard_alias" {
  count   = var.custom_domain_name != "" && var.route53_zone_id != "" ? 1 : 0
  zone_id = var.route53_zone_id
  name    = var.custom_domain_name
  type    = "A"

  alias {
    name                   = var.enable_cloudfront_https ? aws_cloudfront_distribution.public[0].domain_name : aws_lb.public.dns_name
    zone_id                = var.enable_cloudfront_https ? aws_cloudfront_distribution.public[0].hosted_zone_id : aws_lb.public.zone_id
    evaluate_target_health = !var.enable_cloudfront_https
  }
}

locals {
  effective_dashboard_url = var.custom_domain_name != "" ? "https://${var.custom_domain_name}" : (
    var.enable_cloudfront_https ? "https://${aws_cloudfront_distribution.public[0].domain_name}" : (
      local.effective_acm_arn != "" ? "https://${aws_lb.public.dns_name}" : var.dashboard_base_url
    )
  )
  public_url_is_https    = startswith(local.effective_dashboard_url, "https://")
  effective_cors_origins = var.cors_allowed_origins != "" ? var.cors_allowed_origins : local.effective_dashboard_url
  vpc_dns_resolver       = cidrhost(var.vpc_cidr, 2)

  all_service_specs = {
    "inventory-service" = {
      enabled       = var.deploy_sandbox_services
      port          = 8003
      cpu           = 256
      mem           = 512
      task_role_arn = aws_iam_role.ecs_task.arn
      health_cmd    = ["CMD-SHELL", "python -c \"import urllib.request; urllib.request.urlopen('http://127.0.0.1:8003/health', timeout=3)\" || exit 1"]
      env           = []
      secrets = [
        {
          name      = "DATABASE_URL"
          valueFrom = "${aws_secretsmanager_secret.app_secrets.arn}:DATABASE_URL::"
        }
      ]
    }
    "order-service" = {
      enabled       = var.deploy_sandbox_services
      port          = 8002
      cpu           = 256
      mem           = 512
      task_role_arn = aws_iam_role.ecs_task.arn
      health_cmd    = ["CMD-SHELL", "python -c \"import urllib.request; urllib.request.urlopen('http://127.0.0.1:8002/health', timeout=3)\" || exit 1"]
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
      enabled       = var.deploy_sandbox_services
      port          = 8001
      cpu           = 256
      mem           = 512
      task_role_arn = aws_iam_role.ecs_task.arn
      health_cmd    = ["CMD-SHELL", "python -c \"import urllib.request; urllib.request.urlopen('http://127.0.0.1:8001/health', timeout=3)\" || exit 1"]
      env = [
        { name = "ORDER_SERVICE_URL", value = "http://order-service.sentinel.local:8002" },
        { name = "INVENTORY_SERVICE_URL", value = "http://inventory-service.sentinel.local:8003" }
      ]
      secrets = []
    }
    "mcp-prometheus" = {
      enabled       = var.deploy_sandbox_services
      port          = 8101
      cpu           = 256
      mem           = 512
      task_role_arn = aws_iam_role.ecs_task.arn
      health_cmd    = ["CMD-SHELL", "python -c \"import urllib.request; urllib.request.urlopen('http://127.0.0.1:8101/health', timeout=3)\" || exit 1"]
      env           = [{ name = "PROMETHEUS_URL", value = "http://prometheus.sentinel.local:9090" }]
      secrets       = []
    }
    "mcp-otel" = {
      enabled       = var.deploy_sandbox_services
      port          = 8102
      cpu           = 256
      mem           = 512
      task_role_arn = aws_iam_role.ecs_task.arn
      health_cmd    = ["CMD-SHELL", "python -c \"import urllib.request; urllib.request.urlopen('http://127.0.0.1:8102/health', timeout=3)\" || exit 1"]
      env           = [{ name = "JAEGER_URL", value = "http://jaeger.sentinel.local:16686" }]
      secrets       = []
    }
    "mcp-repo" = {
      enabled       = var.deploy_sandbox_services
      port          = 8103
      cpu           = 256
      mem           = 512
      task_role_arn = aws_iam_role.ecs_task.arn
      health_cmd    = ["CMD-SHELL", "python -c \"import urllib.request; urllib.request.urlopen('http://127.0.0.1:8103/health', timeout=3)\" || exit 1"]
      env           = [{ name = "REPO_ROOT", value = "/app" }]
      secrets       = []
    }
    "remediation-executor" = {
      enabled       = var.deploy_private_executor
      port          = 8104
      cpu           = 256
      mem           = 512
      task_role_arn = aws_iam_role.ecs_executor_task.arn
      health_cmd    = ["CMD-SHELL", "python -c \"import urllib.request; urllib.request.urlopen('http://127.0.0.1:8104/health', timeout=3)\" || exit 1"]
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
      enabled       = true
      port          = 8000
      cpu           = 512
      mem           = 1024
      task_role_arn = aws_iam_role.ecs_agent_task.arn
      health_cmd    = ["CMD-SHELL", "python -c \"import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)\" || exit 1"]
      env = [
        { name = "ENVIRONMENT", value = var.environment },
        { name = "DEMO_MODE", value = var.demo_mode ? "true" : "false" },
        { name = "OPERATOR_AUTH_REQUIRED", value = "true" },
        { name = "COOKIE_SECURE", value = local.public_url_is_https ? "true" : "false" },
        { name = "CORS_ALLOWED_ORIGINS", value = local.effective_cors_origins },
        { name = "LLM_PROVIDER", value = var.llm_provider },
        { name = "LLM_MODEL", value = var.llm_model },
        { name = "MCP_PROMETHEUS_URL", value = var.deploy_sandbox_services ? "http://mcp-prometheus.sentinel.local:8101/mcp" : "" },
        { name = "MCP_OTEL_URL", value = var.deploy_sandbox_services ? "http://mcp-otel.sentinel.local:8102/mcp" : "" },
        { name = "MCP_REPO_URL", value = var.deploy_sandbox_services ? "http://mcp-repo.sentinel.local:8103/mcp" : "" },
        { name = "EXECUTOR_URL", value = var.deploy_private_executor ? "http://remediation-executor.sentinel.local:8104" : "" },
        { name = "EXECUTOR_DRY_RUN", value = var.executor_dry_run ? "true" : "false" },
        { name = "GITHUB_ALLOWED_REPOS", value = var.github_allowed_repos },
        { name = "DASHBOARD_BASE_URL", value = local.effective_dashboard_url },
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
          name      = "OPERATOR_AUTH_TOKEN"
          valueFrom = "${aws_secretsmanager_secret.app_secrets.arn}:OPERATOR_AUTH_TOKEN::"
        },
        {
          name      = "SESSION_SIGNING_SECRET"
          valueFrom = "${aws_secretsmanager_secret.app_secrets.arn}:SESSION_SIGNING_SECRET::"
        },
        {
          name      = "ALERTMANAGER_WEBHOOK_SECRET"
          valueFrom = "${aws_secretsmanager_secret.app_secrets.arn}:ALERTMANAGER_WEBHOOK_SECRET::"
        },
        {
          name      = "TEST_FAILURE_WEBHOOK_SECRET"
          valueFrom = "${aws_secretsmanager_secret.app_secrets.arn}:TEST_FAILURE_WEBHOOK_SECRET::"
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
      enabled       = true
      port          = 3000
      cpu           = 256
      mem           = 512
      task_role_arn = aws_iam_role.ecs_task.arn
      health_cmd    = ["CMD-SHELL", "wget -q -O /dev/null http://127.0.0.1:3000/health || exit 1"]
      env = [
        { name = "NGINX_RESOLVER", value = local.vpc_dns_resolver },
        { name = "SENTINEL_AGENT_HOST", value = "sentinel-agent.sentinel.local:8000" },
        { name = "API_GATEWAY_HOST", value = var.deploy_sandbox_services ? "api-gateway.sentinel.local:8001" : "disabled" },
      ]
      secrets = []
    }
  }

  service_specs = {
    for k, spec in local.all_service_specs : k => spec if spec.enabled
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
        command     = each.value.health_cmd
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
        each.key == "api-gateway" && var.deploy_sandbox_services ? [aws_lb_target_group.api_gateway[0].arn] : []
      )
    )
    content {
      target_group_arn = load_balancer.value
      container_name   = each.key
      container_port   = each.value.port
    }
  }

  depends_on = [aws_lb_listener.http, aws_lb_listener.https]
}
