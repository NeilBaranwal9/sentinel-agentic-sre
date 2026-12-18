resource "aws_lambda_function" "processor" {
  function_name    = "${var.project_prefix}-event-processor"
  role             = aws_iam_role.processor_lambda.arn
  runtime          = "python3.12"
  architectures    = ["arm64"]
  handler          = "sentinel_agent.aws.live_lambda_processor.handler"
  filename         = "${path.module}/artifacts/live_processor.zip"
  source_code_hash = filebase64sha256("${path.module}/artifacts/live_processor.zip")
  memory_size      = 256
  timeout          = 15

  environment {
    variables = {
      AWS_PROVIDER            = "live"
      AWS_INTEGRATION_ENABLED = "true"
      AWS_S3_BUCKET           = aws_s3_bucket.artifacts.bucket
      AWS_SQS_QUEUE_NAME      = aws_sqs_queue.incident_queue.name
      AWS_SQS_DLQ_NAME        = aws_sqs_queue.incident_dlq.name
      AWS_SNS_TOPIC_NAME      = aws_sns_topic.incident_alerts.name
      AWS_SNS_TOPIC_ARN       = aws_sns_topic.incident_alerts.arn
      AWS_DYNAMODB_TABLE_NAME = aws_dynamodb_table.incidents.name
      AWS_CW_LOG_GROUP        = aws_cloudwatch_log_group.processor.name
      AWS_CW_METRIC_NAMESPACE = "Sentinel/LiveDemo"
      AWS_CW_ALARM_NAME       = aws_cloudwatch_metric_alarm.critical_incidents.alarm_name
    }
  }

  depends_on = [aws_cloudwatch_log_group.processor]
}

resource "aws_lambda_event_source_mapping" "sqs_to_processor" {
  event_source_arn        = aws_sqs_queue.incident_queue.arn
  function_name           = aws_lambda_function.processor.arn
  batch_size              = 1
  function_response_types = ["ReportBatchItemFailures"]
}

resource "aws_lambda_function" "api" {
  function_name    = "${var.project_prefix}-api"
  role             = aws_iam_role.api_lambda.arn
  runtime          = "python3.12"
  architectures    = ["arm64"]
  handler          = "sentinel_agent.aws.live_lambda_api.handler"
  filename         = "${path.module}/artifacts/live_api.zip"
  source_code_hash = filebase64sha256("${path.module}/artifacts/live_api.zip")
  memory_size      = 256
  timeout          = 20

  environment {
    variables = {
      AWS_PROVIDER                      = "live"
      AWS_INTEGRATION_ENABLED           = "true"
      AWS_ZERO_COST_LOCAL_ONLY          = "false"
      AWS_S3_BUCKET                     = aws_s3_bucket.artifacts.bucket
      AWS_SQS_QUEUE_NAME                = aws_sqs_queue.incident_queue.name
      AWS_SQS_DLQ_NAME                  = aws_sqs_queue.incident_dlq.name
      AWS_SQS_DLQ_PROBE_QUEUE_NAME      = aws_sqs_queue.dlq_probe.name
      AWS_SQS_ALERTS_ARCHIVE_QUEUE_NAME = aws_sqs_queue.sns_archive.name
      AWS_SNS_TOPIC_NAME                = aws_sns_topic.incident_alerts.name
      AWS_SNS_TOPIC_ARN                 = aws_sns_topic.incident_alerts.arn
      AWS_DYNAMODB_TABLE_NAME           = aws_dynamodb_table.incidents.name
      SENTINEL_PROCESSOR_LAMBDA_NAME    = aws_lambda_function.processor.function_name
      SENTINEL_API_LAMBDA_NAME          = "${var.project_prefix}-api"
      AWS_CW_LOG_GROUP                  = aws_cloudwatch_log_group.processor.name
      AWS_CW_METRIC_NAMESPACE           = "Sentinel/LiveDemo"
      AWS_CW_ALARM_NAME                 = aws_cloudwatch_metric_alarm.critical_incidents.alarm_name
      AWS_IAM_ROLE_PREFIX               = var.project_prefix
    }
  }

  depends_on = [aws_cloudwatch_log_group.api]
}

resource "aws_lambda_function_url" "api" {
  function_name      = aws_lambda_function.api.function_name
  authorization_type = "AWS_IAM"
}
