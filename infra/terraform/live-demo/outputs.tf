output "aws_region" {
  description = "AWS region hosting the live Sentinel serverless stack."
  value       = var.aws_region
}

output "account_id" {
  description = "AWS account ID where live resources reside."
  value       = data.aws_caller_identity.current.account_id
}

output "lambda_api_function_url" {
  description = "AWS_IAM-authenticated Lambda Function URL fronted by Cloudflare Pages Function."
  value       = aws_lambda_function_url.api.function_url
}

output "s3_bucket_name" {
  description = "Private SSE-S3 bucket storing incident JSON artifacts."
  value       = aws_s3_bucket.artifacts.bucket
}

output "sqs_queue_url" {
  description = "Primary SQS queue triggering sentinel-live-event-processor."
  value       = aws_sqs_queue.incident_queue.url
}

output "sqs_dlq_url" {
  description = "SQS dead-letter queue for failed event redrive."
  value       = aws_sqs_queue.incident_dlq.url
}

output "sns_topic_arn" {
  description = "SNS alert topic ARN."
  value       = aws_sns_topic.incident_alerts.arn
}

output "dynamodb_table_name" {
  description = "DynamoDB on-demand incident state table."
  value       = aws_dynamodb_table.incidents.name
}

output "processor_lambda_name" {
  description = "SQS event processor Lambda function name."
  value       = aws_lambda_function.processor.function_name
}

output "api_lambda_name" {
  description = "API handler Lambda function name."
  value       = aws_lambda_function.api.function_name
}

output "cw_log_group" {
  description = "CloudWatch log group monitored for event processing."
  value       = aws_cloudwatch_log_group.processor.name
}

output "cf_invoker_access_key_id" {
  description = "Access Key ID of the scoped sentinel-live-cf-invoker IAM principal."
  value       = aws_iam_access_key.cf_invoker.id
}

output "cf_invoker_secret_access_key" {
  description = "Sensitive Secret Access Key stored strictly in Cloudflare encrypted secrets."
  value       = aws_iam_access_key.cf_invoker.secret
  sensitive   = true
}
