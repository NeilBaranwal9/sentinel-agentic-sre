resource "aws_sqs_queue" "incident_dlq" {
  name                      = "${var.project_prefix}-incident-dlq"
  sqs_managed_sse_enabled   = true
  message_retention_seconds = 345600

  tags = {
    Name = "${var.project_prefix}-incident-dlq"
  }
}

# VisibilityTimeout >= 6x processor Lambda timeout (15s) per AWS SQS best practices.
resource "aws_sqs_queue" "incident_queue" {
  name                       = "${var.project_prefix}-incident-queue"
  sqs_managed_sse_enabled    = true
  visibility_timeout_seconds = 90
  message_retention_seconds  = 86400
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.incident_dlq.arn
    maxReceiveCount     = 3
  })

  tags = {
    Name = "${var.project_prefix}-incident-queue"
  }
}

# Dedicated short-timeout probe queue (not wired to Lambda ESM) for instant DLQ redrive demos.
resource "aws_sqs_queue" "dlq_probe" {
  name                       = "${var.project_prefix}-dlq-probe"
  sqs_managed_sse_enabled    = true
  visibility_timeout_seconds = 5
  message_retention_seconds  = 3600
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.incident_dlq.arn
    maxReceiveCount     = 2
  })

  tags = {
    Name = "${var.project_prefix}-dlq-probe"
  }
}

# Acyclic fan-out destination proving live SNS->SQS delivery without triggering Lambda loops.
resource "aws_sqs_queue" "sns_archive" {
  name                      = "${var.project_prefix}-sns-archive"
  sqs_managed_sse_enabled   = true
  message_retention_seconds = 86400

  tags = {
    Name = "${var.project_prefix}-sns-archive"
  }
}

resource "aws_sns_topic" "incident_alerts" {
  name = "${var.project_prefix}-incident-alerts"

  tags = {
    Name = "${var.project_prefix}-incident-alerts"
  }
}

data "aws_iam_policy_document" "sns_archive_policy" {
  statement {
    sid    = "AllowSNSToPublishToArchiveQueue"
    effect = "Allow"
    principals {
      type        = "Service"
      identifiers = ["sns.amazonaws.com"]
    }
    actions   = ["sqs:SendMessage"]
    resources = [aws_sqs_queue.sns_archive.arn]

    condition {
      test     = "ArnEquals"
      variable = "aws:SourceArn"
      values   = [aws_sns_topic.incident_alerts.arn]
    }
  }
}

resource "aws_sqs_queue_policy" "sns_archive" {
  queue_url = aws_sqs_queue.sns_archive.id
  policy    = data.aws_iam_policy_document.sns_archive_policy.json
}

resource "aws_sns_topic_subscription" "alerts_to_archive" {
  topic_arn            = aws_sns_topic.incident_alerts.arn
  protocol             = "sqs"
  endpoint             = aws_sqs_queue.sns_archive.arn
  raw_message_delivery = true
}

data "aws_iam_policy_document" "sns_budget_publish" {
  statement {
    sid    = "AllowAccountAndBudgetsPublish"
    effect = "Allow"
    principals {
      type        = "Service"
      identifiers = ["budgets.amazonaws.com", "cloudwatch.amazonaws.com"]
    }
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.incident_alerts.arn]

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }
  }
}

resource "aws_sns_topic_policy" "incident_alerts" {
  arn    = aws_sns_topic.incident_alerts.arn
  policy = data.aws_iam_policy_document.sns_budget_publish.json
}
