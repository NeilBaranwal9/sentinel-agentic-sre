resource "aws_sqs_queue" "incident_dlq" {
  name                              = "${local.name_prefix}-incident-dlq"
  kms_master_key_id                 = aws_kms_key.sentinel.arn
  kms_data_key_reuse_period_seconds = 300
  message_retention_seconds         = 1209600

  tags = {
    Name = "${local.name_prefix}-incident-dlq"
  }
}

resource "aws_sqs_queue" "incident_queue" {
  name                              = "${local.name_prefix}-incident-queue"
  kms_master_key_id                 = aws_kms_key.sentinel.arn
  kms_data_key_reuse_period_seconds = 300
  visibility_timeout_seconds        = 30
  message_retention_seconds         = 345600
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.incident_dlq.arn
    maxReceiveCount     = 3
  })

  tags = {
    Name = "${local.name_prefix}-incident-queue"
  }
}

resource "aws_sns_topic" "incident_alerts" {
  name              = "${local.name_prefix}-incident-alerts"
  kms_master_key_id = aws_kms_key.sentinel.arn

  tags = {
    Name = "${local.name_prefix}-incident-alerts"
  }
}

data "aws_iam_policy_document" "incident_queue_policy" {
  statement {
    sid    = "AllowSNSToPublishToIncidentQueue"
    effect = "Allow"
    principals {
      type        = "Service"
      identifiers = ["sns.amazonaws.com"]
    }
    actions   = ["sqs:SendMessage"]
    resources = [aws_sqs_queue.incident_queue.arn]

    condition {
      test     = "ArnEquals"
      variable = "aws:SourceArn"
      values   = [aws_sns_topic.incident_alerts.arn]
    }
  }
}

resource "aws_sqs_queue_policy" "incident_queue" {
  queue_url = aws_sqs_queue.incident_queue.id
  policy    = data.aws_iam_policy_document.incident_queue_policy.json
}

resource "aws_sns_topic_subscription" "incident_alerts_to_sqs" {
  topic_arn            = aws_sns_topic.incident_alerts.arn
  protocol             = "sqs"
  endpoint             = aws_sqs_queue.incident_queue.arn
  raw_message_delivery = true
}

resource "aws_dynamodb_table" "incidents" {
  name         = "${local.name_prefix}-incidents"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "incident_id"

  attribute {
    name = "incident_id"
    type = "S"
  }

  attribute {
    name = "service"
    type = "S"
  }

  attribute {
    name = "updated_at"
    type = "S"
  }

  global_secondary_index {
    name            = "by-service-updated"
    hash_key        = "service"
    range_key       = "updated_at"
    projection_type = "ALL"
  }

  server_side_encryption {
    enabled     = true
    kms_key_arn = aws_kms_key.sentinel.arn
  }

  point_in_time_recovery {
    enabled = true
  }

  tags = {
    Name = "${local.name_prefix}-incidents-ddb"
  }
}

data "aws_iam_policy_document" "lambda_assume_role" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }
  }
}

resource "aws_iam_role" "lambda_normalizer" {
  name               = "${local.name_prefix}-lambda-normalizer-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume_role.json

  tags = {
    Name = "${local.name_prefix}-lambda-normalizer-role"
  }
}

data "aws_iam_policy_document" "lambda_normalizer_permissions" {
  statement {
    sid    = "LambdaLogGroupWrite"
    effect = "Allow"
    actions = [
      "logs:CreateLogGroup",
      "logs:CreateLogStream",
      "logs:PutLogEvents",
    ]
    resources = [
      "arn:aws:logs:${var.aws_region}:${data.aws_caller_identity.current.account_id}:log-group:/aws/lambda/${local.name_prefix}-incident-normalizer:*",
    ]
  }

  statement {
    sid    = "LambdaConsumeSQSAndWriteDDB"
    effect = "Allow"
    actions = [
      "sqs:ReceiveMessage",
      "sqs:DeleteMessage",
      "sqs:GetQueueAttributes",
    ]
    resources = [aws_sqs_queue.incident_queue.arn]
  }

  statement {
    sid    = "LambdaDynamoDBUpsert"
    effect = "Allow"
    actions = [
      "dynamodb:PutItem",
      "dynamodb:UpdateItem",
      "dynamodb:GetItem",
    ]
    resources = [aws_dynamodb_table.incidents.arn]
  }

  statement {
    sid    = "LambdaKMSSQSDecrypt"
    effect = "Allow"
    actions = [
      "kms:Decrypt",
      "kms:GenerateDataKey",
    ]
    resources = [aws_kms_key.sentinel.arn]
  }
}

resource "aws_iam_role_policy" "lambda_normalizer_inline" {
  name   = "${local.name_prefix}-lambda-normalizer-policy"
  role   = aws_iam_role.lambda_normalizer.id
  policy = data.aws_iam_policy_document.lambda_normalizer_permissions.json
}

resource "aws_lambda_function" "incident_normalizer" {
  function_name    = "${local.name_prefix}-incident-normalizer"
  role             = aws_iam_role.lambda_normalizer.arn
  handler          = "lambda_normalizer.handler"
  runtime          = "python3.12"
  filename         = "${path.module}/artifacts/lambda_normalizer.zip"
  source_code_hash = filebase64sha256("${path.module}/artifacts/lambda_normalizer.zip")
  timeout          = 15
  memory_size      = 128

  environment {
    variables = {
      SENTINEL_MODE   = var.environment
      DDB_TABLE_NAME  = aws_dynamodb_table.incidents.name
      POSTMORTEM_S3   = aws_s3_bucket.postmortems.bucket
      ALERT_TOPIC_ARN = aws_sns_topic.incident_alerts.arn
    }
  }

  tags = {
    Name = "${local.name_prefix}-incident-normalizer"
  }
}

resource "aws_lambda_event_source_mapping" "sqs_to_normalizer" {
  event_source_arn = aws_sqs_queue.incident_queue.arn
  function_name    = aws_lambda_function.incident_normalizer.arn
  batch_size       = 5
  enabled          = true
}

resource "aws_cloudwatch_metric_alarm" "sqs_dlq_visible" {
  alarm_name          = "${local.name_prefix}-incident-dlq-messages"
  comparison_operator = "GreaterThanOrEqualToThreshold"
  evaluation_periods  = 1
  metric_name         = "ApproximateNumberOfMessagesVisible"
  namespace           = "AWS/SQS"
  period              = 60
  statistic           = "Maximum"
  threshold           = 1
  alarm_description   = "Triggers when failed incident events arrive in the Sentinel dead-letter queue."
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]

  dimensions = {
    QueueName = aws_sqs_queue.incident_dlq.name
  }
}
