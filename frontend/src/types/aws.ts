export interface AWSServiceStatusEntry {
  service: string;
  localstack_state: string;
  botocore_api: string;
  terraform_file: string;
  status: "live_aws" | "live_localstack" | "not_connected" | "terraform_validated_only";
  limitations: string;
}

export interface AWSLastOperation {
  operation: string;
  timestamp: string;
}

export interface AWSLambdaFunctionSummary {
  function_name: string;
  function_arn: string;
  runtime: string;
  handler: string;
  state: string;
  memory_size: number;
  timeout: number;
  last_modified: string;
  architectures: string[];
}

export interface AWSLambdaStatusResponse {
  mode: string;
  functions: AWSLambdaFunctionSummary[];
}

export interface AWSStatusResponse {
  provider?: "aws" | "localstack";
  emulator?: boolean;
  actual_aws_deployed: boolean;
  healthy?: boolean;
  region?: string;
  masked_account_id?: string;
  environment_badge: string;
  iac_badge: string;
  zero_cost_local_only: boolean;
  aws_integration_enabled: boolean;
  endpoint_url: string;
  localstack_reachable: boolean;
  localstack_version: string;
  localstack_error?: string | null;
  resource_identifiers?: Record<string, string>;
  last_successful_operation?: AWSLastOperation | null;
  services: AWSServiceStatusEntry[];
  is_static_snapshot?: boolean;
}

export interface AWSPipelineStep {
  stage: string;
  service: string;
  status: string;
  detail: string;
  output: Record<string, unknown>;
}

export interface AWSPipelineRunResponse {
  pipeline_run_id: string;
  incident_id: string;
  scenario_key: string;
  provider?: "aws" | "localstack";
  emulator?: boolean;
  actual_aws_deployed: boolean;
  execution_source: string;
  completed_at: string;
  steps: AWSPipelineStep[];
  dynamodb_record: Record<string, unknown>;
  s3_artifact: Record<string, unknown>;
}

export interface AWSS3ObjectEntry {
  key: string;
  size_bytes: number;
  etag: string;
  last_modified: string;
}

export interface AWSS3ObjectsResponse {
  bucket: string;
  mode: string;
  objects: AWSS3ObjectEntry[];
  security?: {
    public_access_block?: Record<string, boolean>;
    bucket_policy?: Record<string, unknown>;
    lifecycle_rules?: Record<string, unknown>[];
  };
}

export interface AWSSQSQueueMetric {
  queue_name: string;
  queue_url: string;
  queue_arn: string;
  messages_available: number;
  messages_in_flight: number;
  messages_delayed: number;
  visibility_timeout: number;
  redrive_policy: string;
}

export interface AWSSQSStatusResponse {
  mode: string;
  queues: Record<string, AWSSQSQueueMetric>;
}

export interface AWSDlqSimResponse {
  mode: string;
  source_queue: string;
  dlq_name: string;
  published_message_id: string;
  delivery_attempts: number;
  moved_to_dlq: boolean;
  dlq_message_count: number;
}

export interface AWSSNSStatusResponse {
  mode: string;
  topic_name: string;
  topic_arn: string;
  subscription_count: number;
  subscriptions: { protocol: string; endpoint: string; subscription_arn: string }[];
  recent_deliveries: {
    message_id: string;
    topic_arn: string;
    subject: string;
    service: string;
    severity: string;
    incident_id: string;
    published_at: string;
    status: string;
  }[];
}

export interface AWSLambdaInvokeResponse {
  function_name: string;
  status_code: number;
  function_error?: string | null;
  payload: Record<string, unknown>;
}

export interface AWSDynamoDBResponse {
  table: string;
  mode: string;
  items: Record<string, unknown>[];
}

export interface AWSIAMRoleAudit {
  role_name: string;
  role_arn: string;
  duty: string;
  description: string;
  static_validation: { valid: boolean; statement_count?: number; violations: string[] };
  policy_document: Record<string, unknown>;
  simulation_checks: { action: string; decision: string }[];
}

export interface AWSIAMResponse {
  mode: string;
  all_static_checks_passed: boolean;
  iam_enforcement_note: string;
  roles: AWSIAMRoleAudit[];
}

export interface AWSCloudWatchResponse {
  mode: string;
  log_group: string;
  log_stream: string;
  log_events: { timestamp_ms: number; message: string }[];
  alarms: {
    alarm_name: string;
    state_value: string;
    state_reason: string;
    metric_name: string;
    threshold: number;
  }[];
  metrics: {
    metric_name: string;
    namespace: string;
    dimensions: { Name: string; Value: string }[];
  }[];
  localstack_note?: string;
}
