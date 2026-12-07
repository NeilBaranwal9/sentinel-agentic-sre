resource "aws_s3_bucket" "postmortems" {
  bucket        = "${local.name_prefix}-postmortems-${data.aws_caller_identity.current.account_id}"
  force_destroy = var.environment != "prod"

  tags = {
    Name = "${local.name_prefix}-postmortems"
  }
}

resource "aws_s3_bucket_public_access_block" "postmortems" {
  bucket                  = aws_s3_bucket.postmortems.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "postmortems" {
  bucket = aws_s3_bucket.postmortems.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "postmortems" {
  bucket = aws_s3_bucket.postmortems.id
  rule {
    apply_server_side_encryption_by_default {
      kms_master_key_id = aws_kms_key.sentinel.arn
      sse_algorithm     = "aws:kms"
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "postmortems" {
  bucket = aws_s3_bucket.postmortems.id

  rule {
    id     = "archive-old-postmortems"
    status = "Enabled"
    filter {
      prefix = ""
    }
    transition {
      days          = 90
      storage_class = "STANDARD_IA"
    }
    noncurrent_version_expiration {
      noncurrent_days = 180
    }
  }
}

data "aws_iam_policy_document" "postmortems_tls_only" {
  statement {
    sid     = "DenyInsecureTransport"
    effect  = "Deny"
    actions = ["s3:*"]
    principals {
      type        = "*"
      identifiers = ["*"]
    }
    resources = [
      aws_s3_bucket.postmortems.arn,
      "${aws_s3_bucket.postmortems.arn}/*",
    ]
    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_s3_bucket_policy" "postmortems" {
  bucket = aws_s3_bucket.postmortems.id
  policy = data.aws_iam_policy_document.postmortems_tls_only.json
}
