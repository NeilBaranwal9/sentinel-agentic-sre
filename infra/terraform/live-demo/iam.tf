locals {
  account_id = data.aws_caller_identity.current.account_id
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
      values   = [local.account_id]
    }
  }
}

data "aws_iam_policy_document" "ecs_audit_assume_role" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }
  }
}

# --- Audited Least-Privilege Role Boundaries (exercised via live iam:SimulatePrincipalPolicy) ---

resource "aws_iam_role" "audit_investigation" {
  name               = "${var.project_prefix}-investigation-role"
  assume_role_policy = data.aws_iam_policy_document.ecs_audit_assume_role.json
  description        = "Read-only telemetry and metadata access; cannot modify S3 or mutate infra."
}

resource "aws_iam_role_policy" "audit_investigation" {
  name = "sentinel-investigation-least-privilege"
  role = aws_iam_role.audit_investigation.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "ReadOnlyTelemetryAndState"
        Effect = "Allow"
        Action = [
          "logs:FilterLogEvents",
          "logs:GetLogEvents",
          "cloudwatch:GetMetricData",
          "cloudwatch:DescribeAlarms",
          "dynamodb:GetItem",
          "dynamodb:Query",
        ]
        Resource = [
          "arn:aws:logs:${var.aws_region}:${local.account_id}:log-group:/sentinel/*",
          "arn:aws:cloudwatch:${var.aws_region}:${local.account_id}:alarm:${var.project_prefix}-*",
          aws_dynamodb_table.incidents.arn,
          "${aws_dynamodb_table.incidents.arn}/index/*",
        ]
      },
      {
        Sid    = "ConsumeIncidentQueue"
        Effect = "Allow"
        Action = [
          "sqs:ReceiveMessage",
          "sqs:DeleteMessage",
          "sqs:GetQueueAttributes",
        ]
        Resource = [aws_sqs_queue.incident_queue.arn]
      },
    ]
  })
}

resource "aws_iam_role" "audit_storage" {
  name               = "${var.project_prefix}-storage-role"
  assume_role_policy = data.aws_iam_policy_document.ecs_audit_assume_role.json
  description        = "Scoped S3 artifact read/write on Sentinel prefix; denies destructive bucket ops."
}

resource "aws_iam_role_policy" "audit_storage" {
  name = "sentinel-storage-least-privilege"
  role = aws_iam_role.audit_storage.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "ScopedArtifactObjects"
        Effect = "Allow"
        Action = ["s3:PutObject", "s3:GetObject"]
        Resource = [
          "${aws_s3_bucket.artifacts.arn}/incidents/*",
          "${aws_s3_bucket.artifacts.arn}/postmortems/*",
        ]
      },
      {
        Sid      = "ExplicitDenyDestructiveStorage"
        Effect   = "Deny"
        Action   = ["s3:DeleteBucket", "s3:PutBucketPolicy"]
        Resource = [aws_s3_bucket.artifacts.arn]
      },
    ]
  })
}

resource "aws_iam_role" "audit_remediation" {
  name               = "${var.project_prefix}-remediation-role"
  assume_role_policy = data.aws_iam_policy_document.ecs_audit_assume_role.json
  description        = "Scoped service rollout permissions only; explicitly denies IAM escalation."
}

resource "aws_iam_role_policy" "audit_remediation" {
  name = "sentinel-remediation-least-privilege"
  role = aws_iam_role.audit_remediation.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "ScopedECSUpdateService"
        Effect = "Allow"
        Action = ["ecs:DescribeServices", "ecs:UpdateService"]
        Resource = [
          "arn:aws:ecs:${var.aws_region}:${local.account_id}:service/sentinel-cluster/sentinel-*",
        ]
      },
      {
        Sid      = "DenyPrivilegeEscalation"
        Effect   = "Deny"
        Action   = ["iam:*", "sts:AssumeRole"]
        Resource = ["*"]
      },
    ]
  })
}

# --- Execution Role: Event Processor Lambda ---

resource "aws_iam_role" "processor_lambda" {
  name               = "${var.project_prefix}-processor-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume_role.json
}

data "aws_iam_policy_document" "processor_lambda" {
  statement {
    sid    = "SQSConsumeIncidentQueue"
    effect = "Allow"
    actions = [
      "sqs:ReceiveMessage",
      "sqs:DeleteMessage",
      "sqs:GetQueueAttributes",
      "sqs:ChangeMessageVisibility",
    ]
    resources = [aws_sqs_queue.incident_queue.arn]
  }

  statement {
    sid    = "DynamoDBIncidentWrite"
    effect = "Allow"
    actions = [
      "dynamodb:PutItem",
      "dynamodb:UpdateItem",
      "dynamodb:GetItem",
    ]
    resources = [aws_dynamodb_table.incidents.arn]
  }

  statement {
    sid       = "SNSPublishAlerts"
    effect    = "Allow"
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.incident_alerts.arn]
  }

  statement {
    sid     = "S3WriteDemoArtifacts"
    effect  = "Allow"
    actions = ["s3:PutObject", "s3:GetObject"]
    resources = [
      "${aws_s3_bucket.artifacts.arn}/incidents/*",
      "${aws_s3_bucket.artifacts.arn}/postmortems/*",
    ]
  }

  statement {
    sid       = "CloudWatchPutScopedMetrics"
    effect    = "Allow"
    actions   = ["cloudwatch:PutMetricData"]
    resources = ["*"]

    condition {
      test     = "StringEquals"
      variable = "cloudwatch:namespace"
      values   = ["Sentinel/LiveDemo"]
    }
  }

  statement {
    sid    = "ProcessorLogGroupWrite"
    effect = "Allow"
    actions = [
      "logs:CreateLogStream",
      "logs:PutLogEvents",
    ]
    resources = ["${aws_cloudwatch_log_group.processor.arn}:*"]
  }
}

resource "aws_iam_role_policy" "processor_lambda" {
  name   = "${var.project_prefix}-processor-policy"
  role   = aws_iam_role.processor_lambda.id
  policy = data.aws_iam_policy_document.processor_lambda.json
}

# --- Execution Role: Public API Handler Lambda ---

resource "aws_iam_role" "api_lambda" {
  name               = "${var.project_prefix}-api-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume_role.json
}

data "aws_iam_policy_document" "api_lambda" {
  statement {
    sid    = "SQSLiveDemoOperations"
    effect = "Allow"
    actions = [
      "sqs:GetQueueUrl",
      "sqs:GetQueueAttributes",
      "sqs:SendMessage",
      "sqs:ReceiveMessage",
      "sqs:DeleteMessage",
      "sqs:ChangeMessageVisibility",
    ]
    resources = [
      aws_sqs_queue.incident_queue.arn,
      aws_sqs_queue.incident_dlq.arn,
      aws_sqs_queue.dlq_probe.arn,
      aws_sqs_queue.sns_archive.arn,
    ]
  }

  statement {
    sid    = "SNSReadStatus"
    effect = "Allow"
    actions = [
      "sns:GetTopicAttributes",
      "sns:ListSubscriptionsByTopic",
    ]
    resources = [aws_sns_topic.incident_alerts.arn]
  }

  statement {
    sid    = "S3InspectAndReadArtifacts"
    effect = "Allow"
    actions = [
      "s3:ListBucket",
      "s3:GetBucketPublicAccessBlock",
      "s3:GetBucketPolicy",
      "s3:GetLifecycleConfiguration",
    ]
    resources = [aws_s3_bucket.artifacts.arn]
  }

  statement {
    sid    = "S3ReadDemoObjects"
    effect = "Allow"
    actions = [
      "s3:GetObject",
      "s3:PutObject",
    ]
    resources = [
      "${aws_s3_bucket.artifacts.arn}/incidents/*",
      "${aws_s3_bucket.artifacts.arn}/postmortems/*",
    ]
  }

  statement {
    sid    = "DynamoDBReadIncidentState"
    effect = "Allow"
    actions = [
      "dynamodb:DescribeTable",
      "dynamodb:GetItem",
      "dynamodb:Query",
      "dynamodb:Scan",
    ]
    resources = [
      aws_dynamodb_table.incidents.arn,
      "${aws_dynamodb_table.incidents.arn}/index/*",
    ]
  }

  statement {
    sid     = "LambdaReadAndDemoInvokeProcessor"
    effect  = "Allow"
    actions = ["lambda:GetFunctionConfiguration"]
    resources = [
      aws_lambda_function.processor.arn,
      "arn:aws:lambda:${var.aws_region}:${local.account_id}:function:${var.project_prefix}-api",
    ]
  }

  statement {
    sid       = "LambdaInvokeProcessorOnly"
    effect    = "Allow"
    actions   = ["lambda:InvokeFunction"]
    resources = [aws_lambda_function.processor.arn]
  }

  statement {
    sid    = "IAMAuditAndSimulateScopedRoles"
    effect = "Allow"
    actions = [
      "iam:GetRole",
      "iam:GetRolePolicy",
      "iam:SimulatePrincipalPolicy",
    ]
    resources = [
      aws_iam_role.audit_investigation.arn,
      aws_iam_role.audit_storage.arn,
      aws_iam_role.audit_remediation.arn,
    ]
  }

  statement {
    sid    = "CloudWatchTelemetryReadAndApiLog"
    effect = "Allow"
    actions = [
      "logs:CreateLogStream",
      "logs:PutLogEvents",
      "logs:DescribeLogStreams",
      "logs:GetLogEvents",
    ]
    resources = [
      "${aws_cloudwatch_log_group.processor.arn}:*",
      "${aws_cloudwatch_log_group.api.arn}:*",
    ]
  }

  statement {
    sid    = "CloudWatchDescribeAlarmsAndMetrics"
    effect = "Allow"
    actions = [
      "cloudwatch:DescribeAlarms",
      "cloudwatch:ListMetrics",
    ]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "api_lambda" {
  name   = "${var.project_prefix}-api-policy"
  role   = aws_iam_role.api_lambda.id
  policy = data.aws_iam_policy_document.api_lambda.json
}

# --- Dedicated Least-Privilege IAM Principal for Cloudflare Pages Function SigV4 ---
# Strictly scoped ONLY to invoking sentinel-live-api via AWS_IAM Function URL.

resource "aws_iam_user" "cf_invoker" {
  name = "${var.project_prefix}-cf-invoker"
  path = "/sentinel-demo/"
}

resource "aws_iam_user_policy" "cf_invoker" {
  name = "${var.project_prefix}-cf-invoke-url-only"
  user = aws_iam_user.cf_invoker.name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "AllowInvokeFunctionUrlIAMOnly"
        Effect    = "Allow"
        Action    = "lambda:InvokeFunctionUrl"
        Resource  = aws_lambda_function.api.arn
        Condition = { StringEquals = { "lambda:FunctionUrlAuthType" = "AWS_IAM" } }
      },
      {
        Sid       = "AllowUnderlyingInvokeViaFunctionUrlOnly"
        Effect    = "Allow"
        Action    = "lambda:InvokeFunction"
        Resource  = aws_lambda_function.api.arn
        Condition = { Bool = { "lambda:InvokedViaFunctionUrl" = "true" } }
      },
    ]
  })
}

resource "aws_iam_access_key" "cf_invoker" {
  user = aws_iam_user.cf_invoker.name
}
