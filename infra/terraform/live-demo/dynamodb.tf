resource "aws_dynamodb_table" "incidents" {
  name         = "${var.project_prefix}-incidents"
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

  tags = {
    Name = "${var.project_prefix}-incidents"
  }
}
