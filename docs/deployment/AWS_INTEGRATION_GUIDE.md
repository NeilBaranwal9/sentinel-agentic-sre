# Sentinel — Zero-Cost AWS & LocalStack Integration Guide

This guide documents how Sentinel integrates real AWS SDK (`boto3`) workflows locally using **LocalStack Community Edition `4.4.0`** with zero cloud account requirements, zero AWS credentials, and zero billing.

> **`LOCAL AWS EMULATION — NO AWS RESOURCES DEPLOYED`**

---

## 1. Zero-Cost Safety Guardrails

Implemented in [`sentinel_agent/aws/client_factory.py`](../../sentinel_agent/aws/client_factory.py):
- **Endpoint Locking (`AWS_ZERO_COST_LOCAL_ONLY=true`):** Refuses any `AWS_ENDPOINT_URL` that does not resolve to `localhost`, `127.0.0.1`, `localstack`, `host.docker.internal`, or `.local`, raising `ZeroCostAWSViolationError` before any SDK call can target `*.amazonaws.com`.
- **Disabled Fallback (`AWS_INTEGRATION_ENABLED=false`):** Never falls back to default AWS STS/EC2 IMDS metadata chains when disabled or offline.
- **No Secret Leakage:** Dummy LocalStack credentials (`test`/`test`) never authenticate against AWS and are never embedded in frontend bundles.
- **Token-Free Community Container:** Pinned to `localstack/localstack:4.4.0` (the final LocalStack release before mandatory account `LOCALSTACK_AUTH_TOKEN` onboarding).

---

## 2. Implemented Integrations (`sentinel_agent/aws/`)

1. **Amazon S3 (`s3_store.py`)**
   - Creates `sentinel-incidents-local`, configures `PublicAccessBlock`, attaches a TLS-only `aws:SecureTransport` bucket policy, and installs a `StandardIA` (90d) + expiration (365d) lifecycle rule on `postmortems/`.
   - Stores normalized JSON incident reports (`incidents/<id>/report.json`) and Markdown postmortems (`postmortems/<id>/postmortem.md`).
2. **Amazon SQS + DLQ (`sqs_pipeline.py`)**
   - Creates `sentinel-incident-dlq` and `sentinel-incident-queue` wired with `RedrivePolicy` (`maxReceiveCount=3`, `VisibilityTimeout=15s`).
   - Supports live message enqueue, receive/delete consumption, and isolated poison-pill simulation (`POST /aws/sqs/simulate-dlq`) verifying redrive to DLQ after visibility timeout resets.
3. **Amazon SNS (`sns_publisher.py`)**
   - Creates `sentinel-incident-alerts`, applies scoped `sqs:SendMessage` queue policy (`aws:SourceArn`), creates a raw-delivery `sqs` subscription, publishes severity/service-tagged alerts, and tracks delivery metadata.
4. **AWS Lambda (`lambda_normalizer.py` & `lambda_manager.py`)**
   - Packages `lambda_normalizer.py` cleanly into `infra/terraform/artifacts/lambda_normalizer.zip`, creates/waits on `sentinel-incident-normalizer` (`python3.12`), and executes real Lambda invocations across Alertmanager, SQS/SNS wrapped records, and forced-error (`force_error=true`) paths.
5. **Amazon DynamoDB (`dynamodb_store.py`)**
   - Provisions `sentinel-incidents` (`incident_id` partition key + `by-service-updated` GSI) with Decimal conversion helpers for `PutItem`, `GetItem`, `UpdateItem`, `Query`, and `Scan`.
6. **AWS IAM (`iam_audit.py`)**
   - Provisions 3 duty-separated roles (`sentinel-investigation-role`, `sentinel-storage-role`, `sentinel-remediation-role`), validates statements against wildcard abuse / `NotAction`, and runs `SimulatePrincipalPolicy`.
   - **Community Honesty Note:** LocalStack Community evaluates `SimulatePrincipalPolicy` and validates policies via API; active runtime permission blocking across S3/DDB (`ENFORCE_IAM=1`) requires LocalStack Pro or real AWS IAM.
7. **Amazon CloudWatch (`cloudwatch_client.py`)**
   - Creates Log Group `/sentinel/incidents` (`incident-events` stream), emits structured logs (`PutLogEvents`), custom metrics (`Sentinel/Observability`), and configures `sentinel-critical-incidents-alarm` (`PutMetricAlarm`, `DescribeAlarms`, `SetAlarmState`).
   - **Wire Protocol Note (`botocore >= 1.42` + LocalStack `4.4.0`):** Recent `botocore` negotiates `smithy-rpc-v2-cbor`/`json` for CloudWatch by default while LocalStack `4.4.0` serves AWS Query protocol. `AWSClientFactory.client("cloudwatch")` overrides `protocols = ["query"]` on an isolated `botocore.session.Session` instance so CloudWatch calls work seamlessly.

---

## 3. REST API Endpoints (`sentinel-agent /aws/*`)

| Method & Path | Access | Purpose |
| --- | --- | --- |
| `GET /aws/status` | Public / Read-only | Truth table, LocalStack health, environment & IaC badges |
| `POST /aws/pipeline/run` | Predefined demo scenarios public; custom requires operator | Executes `SQS -> Lambda -> DynamoDB -> SNS -> S3 -> CloudWatch` |
| `GET /aws/s3/objects`, `GET /aws/s3/object?key=...` | Public / Read-only | Inspect bucket policy/lifecycle & S3 artifact bodies |
| `GET /aws/sqs/status`, `POST /aws/sqs/simulate-dlq` | Demo / Read-only | Inspect queue depths & verify retry redrive into DLQ |
| `GET /aws/sns/status` | Public / Read-only | Inspect topic subscriptions & recent alert deliveries |
| `POST /aws/lambda/invoke` | Predefined demo scenarios public | Invoke `sentinel-incident-normalizer` (with optional `force_error`) |
| `GET /aws/dynamodb/incidents` | Public / Read-only | Scan or filter by `?service=` via GSI |
| `GET /aws/iam/policies` | Public / Read-only | View 3 least-privilege policies, static validation & simulation matrix |
| `GET /aws/cloudwatch/telemetry` | Public / Read-only | Retrieve structured logs, custom metrics & alarm states |
