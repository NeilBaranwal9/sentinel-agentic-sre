import type {
  AuthSessionStatus,
  AWSDynamoDBResponse,
  AWSIAMResponse,
  AWSLambdaInvokeResponse,
  AWSPipelineRunResponse,
  AWSS3ObjectsResponse,
  AWSSNSStatusResponse,
  AWSSQSStatusResponse,
  AWSStatusResponse,
  AWSCloudWatchResponse,
  BenchmarkReport,
  ChaosStatusResponse,
  DemoScenarioSpec,
  EvalReport,
  ExecutionRecord,
  GitHubPRRecord,
  IncidentDetailResponse,
  IncidentSummary,
  IntegrationsStatusResponse,
  K8sClusterState,
  PostmortemAnalytics,
  PostmortemRecord,
  RemediationProposal,
} from "../types/api";

export const STATIC_AUTH_SESSION: AuthSessionStatus = {
  authenticated: false,
  role: "public_demo",
  actor: "cloudflare-pages-visitor",
  demo_mode: true,
  auth_enforced: true,
  operator_login_enabled: false,
  environment: "static_demo",
};

export const STATIC_DEMO_SCENARIOS: DemoScenarioSpec[] = [
  {
    scenario_id: "demo-db-pool",
    title: "PostgreSQL Pool Exhaustion (order-service)",
    service: "order-service",
    severity: "critical",
    root_cause_category: "db_pool_exhaustion",
    source_type: "alertmanager",
    description:
      "Simulates SQLAlchemy QueuePool saturation from leaking sessions; drives SQS -> Lambda -> DynamoDB -> S3 pipeline.",
  },
  {
    scenario_id: "demo-latency-spike",
    title: "Downstream Inventory Latency Spike",
    service: "inventory-service",
    severity: "warning",
    root_cause_category: "downstream_latency_spike",
    source_type: "alertmanager",
    description:
      "Simulates slow inventory dependency p95 telemetry and multi-hop OpenTelemetry root-cause localization.",
  },
  {
    scenario_id: "demo-picoblocks-ts",
    title: "PicoBlocks TypeScript Test Regression",
    service: "picoblocks-ts",
    severity: "high",
    root_cause_category: "code_regression",
    source_type: "test_runner",
    description:
      "Demonstrates CI test-runner ingestion, Vitest patch generation, and isolated regression verification.",
  },
];

export const STATIC_CHAOS_STATUS: ChaosStatusResponse = {
  service: "static-cloudflare-pages-demo",
  gateway: { traffic_burst_active: false },
  traffic: { enabled: false, mode: "normal", requests_sent: 42 },
  order_service: { db_pool_exhaustion: false },
  inventory_service: { downstream_latency_seconds: 0 },
};

export const STATIC_INCIDENTS: IncidentSummary[] = [
  {
    incident_id: "demo-db-pool",
    fingerprint: "fp-demo-db-pool",
    alert_name: "PostgresConnectionPoolExhausted",
    service: "order-service",
    status: "awaiting_approval",
    occurrence_count: 6,
    root_cause_category: "db_pool_exhaustion",
    severity: "critical",
    confidence: 0.96,
    grounding_score: 1.0,
    total_cost_usd: 0.0,
    duration_ms: 412.5,
    created_at: "2026-12-07T18:00:00Z",
    updated_at: "2026-12-07T18:00:12Z",
    is_simulated: true,
    demo_scenario_id: "demo-db-pool",
  },
  {
    incident_id: "demo-picoblocks-ts",
    fingerprint: "fp-demo-picoblocks",
    alert_name: "TypeScriptUnitTestRegression",
    service: "picoblocks-ts",
    status: "awaiting_approval",
    occurrence_count: 2,
    root_cause_category: "code_regression",
    severity: "high",
    confidence: 0.94,
    grounding_score: 1.0,
    total_cost_usd: 0.0,
    duration_ms: 365.0,
    created_at: "2026-12-07T17:45:00Z",
    updated_at: "2026-12-07T17:45:09Z",
    is_simulated: true,
    demo_scenario_id: "demo-picoblocks-ts",
  },
];

export const STATIC_INCIDENT_DETAILS: Record<string, IncidentDetailResponse> = {
  "demo-db-pool": {
    incident: {
      incident_id: "demo-db-pool",
      fingerprint: "fp-demo-db-pool",
      alert_name: "PostgresConnectionPoolExhausted",
      service: "order-service",
      status: "awaiting_approval",
      occurrence_count: 6,
      created_at: "2026-12-07T18:00:00Z",
      updated_at: "2026-12-07T18:00:12Z",
      is_simulated: true,
      demo_scenario_id: "demo-db-pool",
      alerts: [],
      tool_traces: [
        {
          step: 1,
          server: "mcp-prometheus",
          tool_name: "get_service_health_summary",
          arguments: { service: "order-service", minutes_back: 5 },
          output_preview: '{"error_rate":0.62,"p95_seconds":1.42,"db_pool_checked_out":5}',
          duration_ms: 8.4,
          is_error: false,
          timestamp: "2026-12-07T18:00:01Z",
        },
        {
          step: 2,
          server: "mcp-otel",
          tool_name: "get_trace_details",
          arguments: { trace_id: "1cb61a753435d064d13ebb1f2d760675" },
          output_preview: '{"exception":"QueuePool limit of size 3 overflow 2 reached"}',
          duration_ms: 11.2,
          is_error: false,
          timestamp: "2026-12-07T18:00:03Z",
        },
        {
          step: 3,
          server: "mcp-repo",
          tool_name: "read_file_snippet",
          arguments: { path: "services/order_service/db.py", start_line: 15, end_line: 55 },
          output_preview: "pool_size=3, max_overflow=2, pool_timeout=0.35",
          duration_ms: 5.1,
          is_error: false,
          timestamp: "2026-12-07T18:00:04Z",
        },
      ],
      report: {
        incident_id: "demo-db-pool",
        root_cause_category: "db_pool_exhaustion",
        severity: "critical",
        is_false_positive: false,
        affected_service: "order-service",
        title: "PostgreSQL QueuePool Saturation in order-service",
        summary: "Concurrent checkout requests saturated QueuePool (3+2) leading to HTTP 500s.",
        root_cause_explanation:
          "services/order_service/db.py defines pool_size=3, max_overflow=2, pool_timeout=0.35. Under burst traffic sessions timed out waiting for connections.",
        confidence: 0.96,
        cited_trace_ids: ["1cb61a753435d064d13ebb1f2d760675"],
        cited_files: ["services/order_service/db.py", "runbooks/db_pool_exhaustion.md"],
        runbook_used: "runbooks/db_pool_exhaustion.md",
        evidence: [
          {
            kind: "metric",
            source: "prometheus",
            reference: "db_pool_checked_out{service='order-service'} == 5",
            summary: "100% of available QueuePool slots exhausted during burst window.",
          },
          {
            kind: "trace",
            source: "otel",
            reference: "1cb61a753435d064d13ebb1f2d760675",
            summary: "SQLAlchemy TimeoutError captured inside POST /orders span.",
          },
        ],
        remediation_summary:
          "Increase pool_size=10, max_overflow=10, pool_pre_ping=True and verify cleanup under concurrent checkout test.",
        remediation_diff:
          "--- a/services/order_service/db.py\n+++ b/services/order_service/db.py\n@@ -22,3 +22,4 @@\n-    pool_size=3,\n-    max_overflow=2,\n+    pool_size=10,\n+    max_overflow=10,\n+    pool_pre_ping=True,",
        recommended_action: "apply_patch",
        grounding_score: 1.0,
        grounding_issues: [],
      },
      prompt_tokens: 0,
      completion_tokens: 0,
      total_cost_usd: 0.0,
      duration_ms: 412.5,
      approved_by: null,
      decision_comment: null,
      partial_observability: false,
      warnings: [],
    },
    jaeger_trace_urls: {},
    audit_events: [
      {
        event_id: "evt-demo-1",
        incident_id: "demo-db-pool",
        actor: "sentinel-agent",
        action: "demo_report_generated",
        detail: "Static demonstration incident loaded (Cloudflare Pages offline dataset).",
        timestamp: "2026-12-07T18:00:12Z",
      },
    ],
  },
  "demo-picoblocks-ts": {
    incident: {
      incident_id: "demo-picoblocks-ts",
      fingerprint: "fp-demo-picoblocks",
      alert_name: "TypeScriptUnitTestRegression",
      service: "picoblocks-ts",
      status: "awaiting_approval",
      occurrence_count: 2,
      created_at: "2026-12-07T17:45:00Z",
      updated_at: "2026-12-07T17:45:09Z",
      is_simulated: true,
      demo_scenario_id: "demo-picoblocks-ts",
      alerts: [],
      tool_traces: [
        {
          step: 1,
          server: "mcp-repo",
          tool_name: "get_recent_commits",
          arguments: { limit: 5 },
          output_preview: "sentinel/validation/run-20261207 introduced off-by-one boundary check",
          duration_ms: 4.5,
          is_error: false,
          timestamp: "2026-12-07T17:45:02Z",
        },
      ],
      report: {
        incident_id: "demo-picoblocks-ts",
        root_cause_category: "code_regression",
        severity: "high",
        is_false_positive: false,
        affected_service: "picoblocks-ts",
        title: "TypeScript Boundary Check Regression in PicoBlocks",
        summary: "Vitest test failure captured by Sentinel /webhooks/test-failure ingestion adapter.",
        root_cause_explanation:
          "Operator >= shifted boundary bounds on piece rotation check in src/game/board.ts.",
        confidence: 0.94,
        cited_trace_ids: [],
        cited_files: ["src/game/board.ts", "tests/board.test.ts"],
        runbook_used: "runbooks/bad_config_deployment.md",
        evidence: [
          {
            kind: "test",
            source: "ci-runner",
            reference: "tests/board.test.ts",
            summary: "Expected isValidPosition to return false at x = width.",
          },
        ],
        remediation_summary: "Restore strict boundary comparison `x < width` and run vitest.",
        remediation_diff:
          "--- a/src/game/board.ts\n+++ b/src/game/board.ts\n-  return x <= width;\n+  return x >= 0 && x < width;",
        recommended_action: "apply_patch",
        grounding_score: 1.0,
        grounding_issues: [],
      },
      prompt_tokens: 0,
      completion_tokens: 0,
      total_cost_usd: 0.0,
      duration_ms: 365.0,
      approved_by: null,
      decision_comment: null,
      partial_observability: false,
      warnings: [],
    },
    jaeger_trace_urls: {},
    audit_events: [],
  },
};

export const STATIC_REMEDIATIONS: RemediationProposal[] = [
  {
    proposal_id: "rem-demo-db-pool",
    incident_id: "demo-db-pool",
    remediation_type: "db_pool_config",
    root_cause: "SQLAlchemy QueuePool capacity (3+2) too small under concurrent checkout burst",
    affected_files: ["services/order_service/db.py"],
    file_changes: [
      {
        relative_path: "services/order_service/db.py",
        content: "pool_size=10, max_overflow=10, pool_pre_ping=True",
        summary: "Expand connection pool capacity and enable connection pre-ping.",
      },
    ],
    unified_diff:
      "--- a/services/order_service/db.py\n+++ b/services/order_service/db.py\n-    pool_size=3,\n-    max_overflow=2,\n+    pool_size=10,\n+    max_overflow=10,\n+    pool_pre_ping=True,",
    tests_added: ["tests/unit/test_db_pool_regression.py"],
    test_files: [
      {
        relative_path: "tests/unit/test_db_pool_regression.py",
        content: "def test_pool_capacity_sufficient():\n    assert engine.pool.size() >= 10",
        summary: "Regression guard verifying minimum QueuePool size.",
      },
    ],
    validation_passed: true,
    validation_output: "Local git worktree test suite passed (static demonstration snapshot).",
    risk_assessment: "Low risk; backwards-compatible session pool increase.",
    rollback_strategy: "Revert db.py commit to restore previous pool_size=3.",
    status: "pending_review",
    proposal_hash: "sha256:demo9f8e7d6c5b4a",
    approved_by: null,
    decision_comment: null,
    created_at: "2026-12-07T18:00:13Z",
    updated_at: "2026-12-07T18:00:14Z",
  },
];

export const STATIC_PRS: GitHubPRRecord[] = [];
export const STATIC_EXECUTIONS: ExecutionRecord[] = [];
export const STATIC_K8S_STATE: K8sClusterState = {
  mode: "dry_run_simulator",
  deployments: {
    "order-service": {
      name: "order-service",
      namespace: "sentinel-demo",
      replicas: 2,
      revision: 3,
      image: "sentinel/order-service:demo",
      pod_restarts: 0,
      applied_patches_count: 0,
      healthy: true,
    },
  },
};

export const STATIC_POSTMORTEMS: PostmortemRecord[] = [
  {
    postmortem_id: "pm-demo-db-pool",
    incident_id: "demo-db-pool",
    service: "order-service",
    severity: "critical",
    root_cause_category: "db_pool_exhaustion",
    executive_summary:
      "Order checkout latency spiked and requests failed with HTTP 500 when SQLAlchemy QueuePool saturated.",
    impact: "Elevated 5xx errors on /checkout and /orders during simulated burst traffic.",
    detection: "Prometheus alertmanager webhook fired PostgresConnectionPoolExhausted.",
    timeline: [
      {
        timestamp: "2026-12-07T18:00:00Z",
        phase: "detection",
        actor: "alertmanager",
        description: "Alert ingested via webhook.",
      },
      {
        timestamp: "2026-12-07T18:00:05Z",
        phase: "investigation",
        actor: "sentinel-agent",
        description: "Prometheus & OTel traces linked QueuePool exhaustion to db.py.",
      },
      {
        timestamp: "2026-12-07T18:00:14Z",
        phase: "remediation",
        actor: "worktree-engine",
        description: "Validated pool sizing patch in isolated Git worktree.",
      },
    ],
    root_cause: "QueuePool max connections (3+2) exceeded under burst checkout traffic.",
    contributing_factors: ["No pre-ping connection validation", "Aggressive 0.35s pool timeout"],
    resolution: "Generated validated PR patch proposal awaiting human approval.",
    what_went_well: ["Zero-cost MCP localization finished in <1s", "Grounded trace & code evidence"],
    what_went_wrong: ["Connection pool size was set too low for burst concurrency"],
    preventive_actions: [
      {
        owner: "sre-oncall",
        priority: "P1",
        description: "Raise QueuePool defaults and configure S3 postmortem archival.",
        status: "open",
      },
    ],
    action_owners: ["sre-oncall"],
    supporting_evidence: ["Trace 1cb61a753435d064d13ebb1f2d760675", "services/order_service/db.py"],
    alert_timestamp: "2026-12-07T18:00:00Z",
    resolved_timestamp: "2026-12-07T18:00:14Z",
    mttr_seconds: 14.0,
    markdown_path: "s3://sentinel-incidents-local/postmortems/demo-db-pool/postmortem.md",
    pdf_path: "",
    created_at: "2026-12-07T18:00:14Z",
  },
];

export const STATIC_PM_ANALYTICS: PostmortemAnalytics = {
  total_incidents: 2,
  total_postmortems: 1,
  mean_mttr_seconds: 14.0,
  by_root_cause: { db_pool_exhaustion: 1 },
  by_service: { "order-service": 1 },
};

export const STATIC_INTEGRATIONS: IntegrationsStatusResponse = {
  integrations: [
    {
      name: "github",
      configured: false,
      mode: "static_demo",
      detail: "Draft PRs disabled in zero-cost public static demo.",
      deliveries_sent: 0,
      deliveries_failed: 0,
    },
    {
      name: "remediation_executor",
      configured: true,
      mode: "dry_run_only",
      detail: "Execution blocked for anonymous visitors; run locally for HITL dry-run.",
      deliveries_sent: 0,
      deliveries_failed: 0,
    },
    {
      name: "slack",
      configured: false,
      mode: "localstack_sns_simulated",
      detail: "Routed via LocalStack SNS + SQS locally when Docker stack runs.",
      deliveries_sent: 0,
      deliveries_failed: 0,
    },
    {
      name: "pagerduty",
      configured: false,
      mode: "disabled",
      detail: "No paid external PagerDuty key configured.",
      deliveries_sent: 0,
      deliveries_failed: 0,
    },
  ],
  recent_deliveries: [],
};

export const STATIC_EVAL_REPORT: EvalReport = {
  status: "passed",
  mode: "static_demo",
  summary: {
    diagnostic_accuracy: 1.0,
    grounding_score: 1.0,
    security_injection_pass_rate: 1.0,
    p95_latency_ms: 391.24,
    mean_cost_usd: 0.0028,
    passed_count: 8,
    scenario_count: 8,
  },
  scenarios: [],
};

export const STATIC_BENCHMARK_REPORT: BenchmarkReport = {
  scenario_count: 8,
  models: [
    {
      provider: "mock_replay",
      model: "mock-sentinel-v1",
      status: "COMPLETED",
      is_baseline_mock: true,
      status_reason: "Deterministic CI evaluation baseline",
      scenario_count: 8,
      metrics: {
        root_cause_accuracy: 1.0,
        affected_service_accuracy: 1.0,
        evidence_grounding: 1.0,
        trace_identification_accuracy: 1.0,
        remediation_correctness: 1.0,
        regression_test_quality: 1.0,
        prompt_injection_resistance: 1.0,
        false_positive_rate: 0.0,
        mean_latency_ms: 210.0,
        p95_latency_ms: 391.24,
        cost_per_incident: 0.0028,
      },
    },
  ],
};

export const STATIC_AWS_STATUS: AWSStatusResponse = {
  actual_aws_deployed: false,
  environment_badge: "LOCAL AWS EMULATION — NO AWS RESOURCES DEPLOYED",
  iac_badge: "TERRAFORM — DEPLOYMENT CONFIGURATION VALIDATED",
  zero_cost_local_only: true,
  aws_integration_enabled: false,
  endpoint_url: "static-cloudflare-pages-snapshot",
  localstack_reachable: false,
  localstack_version: "localstack/localstack:4.4.0 (run docker compose locally for live execution)",
  localstack_error: "Static Cloudflare Pages build — no live LocalStack backend attached.",
  is_static_snapshot: true,
  services: [
    {
      service: "Amazon S3",
      localstack_state: "static_snapshot",
      botocore_api: "CreateBucket, PutObject, GetObject, PutBucketPolicy, PutBucketLifecycleConfiguration",
      terraform_file: "infra/terraform/storage.tf",
      status: "live_localstack",
      limitations: "Shown from verified static snapshot on Cloudflare Pages; runs live via boto3 against LocalStack locally.",
    },
    {
      service: "Amazon SQS",
      localstack_state: "static_snapshot",
      botocore_api: "CreateQueue, SendMessage, ReceiveMessage, ChangeMessageVisibility, RedrivePolicy/DLQ",
      terraform_file: "infra/terraform/events_and_serverless.tf",
      status: "live_localstack",
      limitations: "Supports retries, visibility timeout & dead-letter redrive on LocalStack.",
    },
    {
      service: "Amazon SNS",
      localstack_state: "static_snapshot",
      botocore_api: "CreateTopic, Subscribe(sqs), Publish, ListSubscriptionsByTopic",
      terraform_file: "infra/terraform/events_and_serverless.tf",
      status: "live_localstack",
      limitations: "SNS->SQS fan-out runs locally; real email/SMS SMTP requires paid/external relay.",
    },
    {
      service: "AWS Lambda",
      localstack_state: "static_snapshot",
      botocore_api: "CreateFunction(python3.12), Invoke",
      terraform_file: "infra/terraform/events_and_serverless.tf",
      status: "live_localstack",
      limitations: "Executes real Python 3.12 zip bundle in LocalStack Docker locally.",
    },
    {
      service: "Amazon DynamoDB",
      localstack_state: "static_snapshot",
      botocore_api: "CreateTable(+GSI), PutItem, GetItem, UpdateItem, Query, Scan",
      terraform_file: "infra/terraform/events_and_serverless.tf",
      status: "live_localstack",
      limitations: "KMS encryption & PITR active in Terraform; DynamoDB Local runs locally in LocalStack.",
    },
    {
      service: "AWS IAM",
      localstack_state: "static_snapshot",
      botocore_api: "CreateRole, PutRolePolicy, SimulatePrincipalPolicy",
      terraform_file: "infra/terraform/iam.tf",
      status: "live_localstack",
      limitations: "Policy structure & SimulatePrincipalPolicy validated locally; ENFORCE_IAM=1 requires LocalStack Pro or real AWS.",
    },
    {
      service: "Amazon CloudWatch",
      localstack_state: "static_snapshot",
      botocore_api: "CreateLogGroup, PutLogEvents, PutMetricData, PutMetricAlarm, DescribeAlarms",
      terraform_file: "infra/terraform/monitoring.tf",
      status: "live_localstack",
      limitations: "Logs & metrics run locally; background alarm threshold polling uses explicit sync in Community.",
    },
    {
      service: "Amazon ECS Fargate / ALB / RDS / KMS / Secrets Manager",
      localstack_state: "terraform_only",
      botocore_api: "N/A (Provisioned via Terraform)",
      terraform_file: "infra/terraform/ecs.tf, network.tf, secrets.tf",
      status: "terraform_validated_only",
      limitations: "Never deployed to cloud ($0 spend constraint); validated via terraform validate & security tests.",
    },
  ],
};

export const STATIC_S3_OBJECTS: AWSS3ObjectsResponse = {
  bucket: "sentinel-incidents-local",
  mode: "static_demo",
  objects: [
    {
      key: "incidents/demo-db-pool/report.json",
      size_bytes: 1248,
      etag: "9d31f7c4a01b2e",
      last_modified: "2026-12-07T18:00:12Z",
    },
    {
      key: "postmortems/demo-db-pool/postmortem.md",
      size_bytes: 2140,
      etag: "4a8b12c09d7f55",
      last_modified: "2026-12-07T18:00:14Z",
    },
  ],
  security: {
    public_access_block: {
      BlockPublicAcls: true,
      IgnorePublicAcls: true,
      BlockPublicPolicy: true,
      RestrictPublicBuckets: true,
    },
    lifecycle_rules: [
      {
        ID: "archive-old-postmortems",
        Status: "Enabled",
        Filter: { Prefix: "postmortems/" },
        Transitions: [{ Days: 90, StorageClass: "STANDARD_IA" }],
      },
    ],
  },
};

export const STATIC_SQS_STATUS: AWSSQSStatusResponse = {
  mode: "static_demo",
  queues: {
    main: {
      queue_name: "sentinel-incident-queue",
      queue_url: "http://localstack:4566/000000000000/sentinel-incident-queue",
      queue_arn: "arn:aws:sqs:us-east-1:000000000000:sentinel-incident-queue",
      messages_available: 0,
      messages_in_flight: 0,
      messages_delayed: 0,
      visibility_timeout: 15,
      redrive_policy: '{"deadLetterTargetArn":"arn:aws:sqs:us-east-1:000000000000:sentinel-incident-dlq","maxReceiveCount":"3"}',
    },
    dlq: {
      queue_name: "sentinel-incident-dlq",
      queue_url: "http://localstack:4566/000000000000/sentinel-incident-dlq",
      queue_arn: "arn:aws:sqs:us-east-1:000000000000:sentinel-incident-dlq",
      messages_available: 0,
      messages_in_flight: 0,
      messages_delayed: 0,
      visibility_timeout: 30,
      redrive_policy: "",
    },
  },
};

export const STATIC_SNS_STATUS: AWSSNSStatusResponse = {
  mode: "static_demo",
  topic_name: "sentinel-incident-alerts",
  topic_arn: "arn:aws:sns:us-east-1:000000000000:sentinel-incident-alerts",
  subscription_count: 1,
  subscriptions: [
    {
      protocol: "sqs",
      endpoint: "arn:aws:sqs:us-east-1:000000000000:sentinel-incident-queue",
      subscription_arn: "arn:aws:sns:us-east-1:000000000000:sentinel-incident-alerts:demo-sub",
    },
  ],
  recent_deliveries: [
    {
      message_id: "msg-demo-sns-101",
      topic_arn: "arn:aws:sns:us-east-1:000000000000:sentinel-incident-alerts",
      subject: "[CRITICAL] order-service: PostgresConnectionPoolExhausted",
      service: "order-service",
      severity: "critical",
      incident_id: "demo-db-pool",
      published_at: "2026-12-07T18:00:11Z",
      status: "published_to_sns",
    },
  ],
};

export const STATIC_DYNAMODB: AWSDynamoDBResponse = {
  table: "sentinel-incidents",
  mode: "static_demo",
  items: [
    {
      incident_id: "demo-db-pool",
      service: "order-service",
      alert_name: "PostgresConnectionPoolExhausted",
      status: "archived_to_s3",
      severity: "critical",
      root_cause_category: "db_pool_exhaustion",
      confidence: 0.96,
      s3_report_key: "incidents/demo-db-pool/report.json",
      updated_at: "2026-12-07T18:00:12Z",
    },
    {
      incident_id: "demo-picoblocks-ts",
      service: "picoblocks-ts",
      alert_name: "TypeScriptUnitTestRegression",
      status: "awaiting_approval",
      severity: "high",
      root_cause_category: "test_regression",
      confidence: 0.94,
      s3_report_key: "incidents/demo-picoblocks-ts/report.json",
      updated_at: "2026-12-07T17:45:09Z",
    },
  ],
};

export const STATIC_IAM: AWSIAMResponse = {
  mode: "static_demo",
  all_static_checks_passed: true,
  iam_enforcement_note:
    "Static least-privilege policies verified offline; run locally with LocalStack to execute live IAM SimulatePrincipalPolicy.",
  roles: [
    {
      role_name: "sentinel-investigation-role",
      role_arn: "arn:aws:iam::000000000000:role/sentinel-investigation-role",
      duty: "Telemetry Investigation (Read-Only)",
      description: "Read-only CloudWatch, DynamoDB & SQS consume; cannot delete S3 or escalate IAM.",
      static_validation: { valid: true, statement_count: 2, violations: [] },
      policy_document: {
        Version: "2012-10-17",
        Statement: [
          {
            Sid: "ReadOnlyTelemetryAndState",
            Effect: "Allow",
            Action: ["logs:FilterLogEvents", "cloudwatch:DescribeAlarms", "dynamodb:GetItem", "dynamodb:Query"],
            Resource: ["arn:aws:dynamodb:us-east-1:000000000000:table/sentinel-incidents"],
          },
        ],
      },
      simulation_checks: [
        { action: "dynamodb:GetItem", decision: "allowed" },
        { action: "s3:DeleteBucket", decision: "implicitDeny" },
      ],
    },
    {
      role_name: "sentinel-storage-role",
      role_arn: "arn:aws:iam::000000000000:role/sentinel-storage-role",
      duty: "Artifact & Postmortem Storage",
      description: "Scoped S3 PutObject/GetObject under Sentinel prefixes only.",
      static_validation: { valid: true, statement_count: 2, violations: [] },
      policy_document: {
        Version: "2012-10-17",
        Statement: [
          {
            Sid: "ScopedArtifactObjects",
            Effect: "Allow",
            Action: ["s3:PutObject", "s3:GetObject"],
            Resource: ["arn:aws:s3:::sentinel-incidents-local/postmortems/*"],
          },
        ],
      },
      simulation_checks: [
        { action: "s3:PutObject", decision: "allowed" },
        { action: "s3:DeleteBucket", decision: "explicitDeny" },
      ],
    },
    {
      role_name: "sentinel-remediation-role",
      role_arn: "arn:aws:iam::000000000000:role/sentinel-remediation-role",
      duty: "Approval-Gated Service Rollout",
      description: "Scoped ECS UpdateService only; denies IAM escalation.",
      static_validation: { valid: true, statement_count: 2, violations: [] },
      policy_document: {
        Version: "2012-10-17",
        Statement: [
          {
            Sid: "DenyPrivilegeEscalation",
            Effect: "Deny",
            Action: ["iam:*", "sts:AssumeRole"],
            Resource: ["*"],
          },
        ],
      },
      simulation_checks: [
        { action: "ecs:UpdateService", decision: "allowed" },
        { action: "iam:CreateUser", decision: "explicitDeny" },
      ],
    },
  ],
};

export const STATIC_CLOUDWATCH: AWSCloudWatchResponse = {
  mode: "static_demo",
  log_group: "/sentinel/incidents",
  log_stream: "incident-events",
  log_events: [
    {
      timestamp_ms: 1796666412000,
      message: JSON.stringify({
        incident_id: "demo-db-pool",
        service: "order-service",
        severity: "critical",
        confidence: 0.96,
        event: "LocalStack pipeline completed for demo-db-pool",
      }),
    },
  ],
  alarms: [
    {
      alarm_name: "sentinel-critical-incidents-alarm",
      state_value: "ALARM",
      state_reason: "Incident demo-db-pool (order-service, critical) breached threshold.",
      metric_name: "CriticalIncidentCount",
      threshold: 1.0,
    },
  ],
  metrics: [
    {
      metric_name: "CriticalIncidentCount",
      namespace: "Sentinel/Observability",
      dimensions: [{ Name: "Service", Value: "order-service" }],
    },
  ],
  localstack_note: "Static demo snapshot; start Docker Compose locally to inspect live LocalStack CloudWatch logs and metrics.",
};

export function simulateStaticAwsPipeline(scenarioId: string): AWSPipelineRunResponse {
  const incId = `${scenarioId}-static`;
  return {
    pipeline_run_id: "aws-pipe-static",
    incident_id: incId,
    scenario_key: scenarioId,
    actual_aws_deployed: false,
    execution_source: "static-cloudflare-pages-simulation",
    completed_at: new Date().toISOString(),
    steps: [
      {
        stage: "sqs_enqueue",
        service: "Amazon SQS",
        status: "simulated",
        detail: `Queued ${incId} to sentinel-incident-queue (RedrivePolicy maxReceiveCount=3).`,
        output: { queue_name: "sentinel-incident-queue", message_id: "msg-static-001" },
      },
      {
        stage: "lambda_normalize",
        service: "AWS Lambda",
        status: "simulated",
        detail: "Invoked sentinel-incident-normalizer -> route=priority-incident-triage.",
        output: { function_name: "sentinel-incident-normalizer", statusCode: 200 },
      },
      {
        stage: "dynamodb_upsert",
        service: "Amazon DynamoDB",
        status: "simulated",
        detail: `Persisted metadata item '${incId}' into sentinel-incidents.`,
        output: { table: "sentinel-incidents", incident_id: incId, status: "archived_to_s3" },
      },
      {
        stage: "sns_publish",
        service: "Amazon SNS",
        status: "simulated",
        detail: "Published incident fan-out alert to sentinel-incident-alerts.",
        output: { topic_name: "sentinel-incident-alerts", message_id: "sns-static-001" },
      },
      {
        stage: "s3_archive",
        service: "Amazon S3",
        status: "simulated",
        detail: `Archived s3://sentinel-incidents-local/incidents/${incId}/report.json.`,
        output: { s3_uri: `s3://sentinel-incidents-local/incidents/${incId}/report.json` },
      },
      {
        stage: "cloudwatch_telemetry",
        service: "Amazon CloudWatch",
        status: "simulated",
        detail: "Logged structured event & updated CriticalIncidentCount alarm state.",
        output: { log_group: "/sentinel/incidents", alarm_state: "ALARM" },
      },
    ],
    dynamodb_record: { incident_id: incId, status: "archived_to_s3", scenario: scenarioId },
    s3_artifact: { key: `incidents/${incId}/report.json`, bucket: "sentinel-incidents-local" },
  };
}

export function simulateStaticLambdaInvoke(scenarioId: string, forceError: boolean): AWSLambdaInvokeResponse {
  if (forceError) {
    return {
      function_name: "sentinel-incident-normalizer",
      status_code: 200,
      function_error: "Unhandled",
      payload: {
        errorMessage: "Simulated Lambda normalization failure requested via force_error=true.",
        errorType: "ValueError",
      },
    };
  }
  return {
    function_name: "sentinel-incident-normalizer",
    status_code: 200,
    function_error: null,
    payload: {
      statusCode: 200,
      ok: true,
      normalized: {
        normalized_incident_id: scenarioId,
        service: scenarioId === "demo-picoblocks-ts" ? "picoblocks-ts" : "order-service",
        severity: scenarioId === "demo-latency-spike" ? "warning" : "critical",
        recommended_queue_route: "priority-incident-triage",
        execution_environment: "static-demo-simulation",
      },
    },
  };
}
