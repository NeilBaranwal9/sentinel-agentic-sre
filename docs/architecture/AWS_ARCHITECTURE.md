# Sentinel — Zero-Cost AWS Architecture & Service Boundaries

> **`LOCAL AWS EMULATION — NO AWS RESOURCES DEPLOYED`**
> **`TERRAFORM — DEPLOYMENT CONFIGURATION VALIDATED`**

Sentinel demonstrates cloud-native AWS engineering patterns with **₹0 cloud spend**. Local execution uses real `boto3` SDK calls pointed strictly at `localstack/localstack:4.4.0` (verified token-free Community image), while production infrastructure definitions live under [`infra/terraform/`](../../infra/terraform/) (`terraform validate` and static IAM/network security policies verified; `terraform apply` intentionally withheld).

---

## 1. End-to-End Architecture

```mermaid
flowchart TB
    subgraph PublicWeb["Zero-Cost Public Demo (Cloudflare Pages Free)"]
        CF["React 18 + Vite Static SPA<br/>(VITE_STATIC_DEMO=true / Fallback Snapshot<br/>_headers CSP + _redirects SPA)"]
    end

    subgraph LocalStackDocker["Local Docker Execution Profile (docker compose up --build · ₹0)"]
        UI["sentinel-ui<br/>(Nginx :3000)"]
        AGENT["sentinel-agent<br/>(FastAPI + boto3 :8000)"]
        PG["PostgreSQL 16"]

        subgraph LS["LocalStack Community 4.4.0 (127.0.0.1:4566 loopback only)"]
            SQS["Amazon SQS<br/>sentinel-incident-queue<br/>+ DLQ (maxReceiveCount=3)"]
            LAM["AWS Lambda (Python 3.12)<br/>sentinel-incident-normalizer"]
            DDB["Amazon DynamoDB<br/>sentinel-incidents + GSI"]
            SNS["Amazon SNS<br/>sentinel-incident-alerts"]
            S3["Amazon S3<br/>sentinel-incidents-local"]
            CW["Amazon CloudWatch<br/>Logs + Metrics + Alarms"]
            IAM["AWS IAM<br/>3 Separated Roles"]
        end

        subgraph OBS["Full Observability Stack (Optional in Minimal Mode)"]
            PROM["Prometheus + Alertmanager"]
            OTEL["OTel Collector -> Jaeger"]
            MCP["3 Read-Only MCP Servers<br/>(Prom / OTel / Repo)"]
            EXEC["remediation-executor<br/>(:8104 · DRY_RUN=true)"]
        end
    end

    CF -. "Static Demo Snapshot or Optional API Base" .-> UI
    UI --> AGENT
    AGENT --> PG
    AGENT -->|"1. SendMessage"| SQS
    SQS -->|"2. Receive Event"| LAM
    LAM -->|"3. Normalized JSON"| AGENT
    AGENT -->|"4. PutItem / UpdateItem"| DDB
    AGENT -->|"5. Publish Fan-Out"| SNS
    SNS -->|"SQS Subscription"| SQS
    AGENT -->|"6. PutObject Report/PM"| S3
    AGENT -->|"7. PutLogEvents + Metrics + Alarm"| CW
    AGENT --- IAM
    PROM --> AGENT
    AGENT --> MCP
    AGENT -->|"HMAC Token"| EXEC
```

---

## 2. IAM Duty & Security Boundaries

All Sentinel cloud permissions separate **read-only investigation**, **scoped artifact archival**, and **approval-gated execution** across distinct IAM roles (defined in [`sentinel_agent/aws/iam_audit.py`](../../sentinel_agent/aws/iam_audit.py) and [`infra/terraform/iam.tf`](../../infra/terraform/iam.tf) / [`events_and_serverless.tf`](../../infra/terraform/events_and_serverless.tf)):

| Role | Purpose | Allowed Operations (Scoped) | Explicit Safeguards |
| --- | --- | --- | --- |
| `sentinel-investigation-role` | Telemetry & incident inspection | `logs:FilterLogEvents`, `cloudwatch:GetMetricData`, `dynamodb:GetItem/Query`, `sqs:ReceiveMessage/DeleteMessage` | Cannot write/delete S3 buckets or touch `iam:*` or ECS services. |
| `sentinel-storage-role` | Report & postmortem archival | `s3:PutObject`, `s3:GetObject` strictly under `incidents/*` and `postmortems/*` | Explicit `Deny` on `s3:DeleteBucket` and `s3:PutBucketPolicy`. |
| `sentinel-remediation-role` | Controlled rollout execution | `ecs:DescribeServices`, `ecs:UpdateService` scoped to `sentinel-*` services | Explicit `Deny` on `iam:*` and `sts:AssumeRole`. |
| `sentinel-prod-lambda-normalizer-role` *(Terraform)* | Event normalization | `logs:*` on `/aws/lambda/sentinel-*`, `sqs:ReceiveMessage/DeleteMessage`, `dynamodb:PutItem/UpdateItem/GetItem`, `kms:Decrypt` | Trust policy includes `aws:SourceAccount` condition. |

---

## 3. Infrastructure Validation vs Emulation Split

| Component | LocalStack 4.4.0 Execution (`₹0`) | Terraform Configuration (`infra/terraform/`) |
| --- | --- | --- |
| **Amazon S3** | Executed live (`CreateBucket`, `PutObject`, `GetObject`, `PutBucketPolicy`, `PutBucketLifecycleConfiguration`) | Validated (`storage.tf`: KMS CMK SSE, BlockPublicAccess, 90d IA lifecycle) |
| **Amazon SQS + DLQ** | Executed live (main queue, visibility timeouts, `maxReceiveCount` redrive into DLQ) | Validated (`events_and_serverless.tf`: KMS SSE, 14d DLQ retention) |
| **Amazon SNS** | Executed live (`CreateTopic`, `Subscribe` SQS queue, `Publish`) | Validated (`events_and_serverless.tf`: `aws:SourceArn` SQS policy, KMS) |
| **AWS Lambda** | Executed live (`python3.12` container zip invoked via LocalStack Docker) | Validated (`events_and_serverless.tf`: SQS event source mapping + DLQ alarm) |
| **Amazon DynamoDB** | Executed live (`CreateTable`, `by-service-updated` GSI, `PutItem`, `Query`) | Validated (`events_and_serverless.tf`: PAY_PER_REQUEST, KMS, PITR) |
| **AWS IAM** | Executed live (`CreateRole`, `PutRolePolicy`, `SimulatePrincipalPolicy` + static linter) | Validated (`iam.tf`: execution/task/agent/executor/GitHub OIDC roles) |
| **Amazon CloudWatch** | Executed live (Logs, Custom Metrics, Metric Alarms + `SetAlarmState`) | Validated (`monitoring.tf` & `events_and_serverless.tf`) |
| **VPC / ECS / RDS / ALB / CloudFront / Secrets Manager** | Not emulated in Community | Validated via `terraform validate` & `test_terraform_security.py` — **not deployed to AWS** |
