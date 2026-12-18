# Pre-create LogGroups with 7-day retention so logs stay within Always Free tier.
resource "aws_cloudwatch_log_group" "processor" {
  name              = "/aws/lambda/${var.project_prefix}-event-processor"
  retention_in_days = 7

  tags = {
    Name = "${var.project_prefix}-processor-logs"
  }
}

resource "aws_cloudwatch_log_group" "api" {
  name              = "/aws/lambda/${var.project_prefix}-api"
  retention_in_days = 7

  tags = {
    Name = "${var.project_prefix}-api-logs"
  }
}

resource "aws_cloudwatch_metric_alarm" "critical_incidents" {
  alarm_name          = "${var.project_prefix}-critical-incidents-alarm"
  comparison_operator = "GreaterThanOrEqualToThreshold"
  evaluation_periods  = 1
  metric_name         = "CriticalIncidentCount"
  namespace           = "Sentinel/LiveDemo"
  period              = 60
  statistic           = "Sum"
  threshold           = 1
  alarm_description   = "Triggers when Sentinel live AWS pipeline processes a critical incident."
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.incident_alerts.arn]
}

resource "aws_cloudwatch_metric_alarm" "dlq_visible" {
  alarm_name          = "${var.project_prefix}-dlq-messages-alarm"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "ApproximateNumberOfMessagesVisible"
  namespace           = "AWS/SQS"
  period              = 60
  statistic           = "Maximum"
  threshold           = 0
  alarm_description   = "Triggers when Sentinel live SQS DLQ receives a failed event."
  treat_missing_data  = "notBreaching"

  dimensions = {
    QueueName = aws_sqs_queue.incident_dlq.name
  }
}

resource "aws_budgets_budget" "zero_cost_guardrail" {
  name         = "${var.project_prefix}-zero-cost-guard"
  budget_type  = "COST"
  limit_amount = var.monthly_budget_usd
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 80
    threshold_type             = "PERCENTAGE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = var.budget_alert_email != "" ? [var.budget_alert_email] : []
    subscriber_sns_topic_arns  = [aws_sns_topic.incident_alerts.arn]
  }

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "FORECASTED"
    subscriber_email_addresses = var.budget_alert_email != "" ? [var.budget_alert_email] : []
    subscriber_sns_topic_arns  = [aws_sns_topic.incident_alerts.arn]
  }
}
