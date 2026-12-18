# Sentinel AWS Infrastructure Guide

> **Two Deployment Tracks:**
> 1. **Live Serverless Demo (`infra/terraform/live-demo/`)** — Deployed on AWS Free Tier (`$0.00/mo` with `$1.00` AWS Budgets guardrail): 2× Python 3.12 ARM64 Lambdas, `AWS_IAM` Function URL fronted by Cloudflare Pages SigV4 proxy (`frontend/functions/api/aws/[[path]].ts`), DynamoDB `PAY_PER_REQUEST`, SQS + DLQ, SNS, SSE-S3, and 7-day CloudWatch Logs.
> 2. **Full ECS Fargate Blueprint (`infra/terraform/`)** — Production-aligned IaC (`terraform validate` / `fmt` verified); runtime tests run locally against `localstack/localstack:4.4.0` (`$0`) without provisioning paid NAT/ALB/RDS/Fargate resources.

This directory contains production-aligned Terraform IaC describing how **Sentinel** would deploy onto AWS with least-privilege IAM, private networking, secret injection, SQS/SNS eventing, DynamoDB, Lambda normalization, and cost controls.

## Architecture Overview (`infra/terraform/`)

- **VPC & Segmentation (`network.tf`)**: 2-AZ VPC (`10.42.0.0/16`) with public subnets for the Application Load Balancer (`sentinel-*-alb`) and private subnets for ECS Fargate tasks and RDS PostgreSQL (`sentinel-*-pg`).
- **CloudFront + ALB TLS Ingress (`ecs.tf`)**: Amazon CloudFront HTTPS edge distribution (`PriceClass_100`, `Managed-SecurityHeadersPolicy`) with `X-Sentinel-Origin-Verify` header validation + ALB `ELBSecurityPolicy-TLS13-1-2-2021-06` support.
- **Event-Driven & Serverless Pipeline (`events_and_serverless.tf`)**: KMS-encrypted SQS main queue (`VisibilityTimeout=30s`) wired to a 14-day dead-letter queue (`maxReceiveCount=3`), SNS fan-out topic with scoped `aws:SourceArn` SQS policy, DynamoDB table (`sentinel-incidents`, `PAY_PER_REQUEST`, KMS CMK, PITR, `by-service-updated` GSI), packaged Python 3.12 Lambda (`artifacts/lambda_normalizer.zip`) with scoped least-privilege execution role, and CloudWatch DLQ metric alarm.
- **Least-Privilege Security Groups (`network.tf`)**:
  - `alb_sg`: HTTP restricted to AWS CloudFront managed prefix list (`com.amazonaws.global.cloudfront.origin-facing`) when CloudFront default HTTPS fronts HTTP origins, plus direct HTTP/HTTPS rules when ACM certs are supplied.
  - `ecs_tasks_sg`: Ingress strictly from `alb_sg` on ports `3000`/`8000` (optional `8001` when sandbox enabled); `remediation-executor` port `8104` has zero ALB exposure.
  - `rds_sg`: PostgreSQL port `5432` reachable strictly from `ecs_tasks_sg` (`publicly_accessible = false`).
- **Immutable Container Registry (`ecr.tf`)**: Private ECR repositories configured with `IMMUTABLE` image tags, `scan_on_push = true`, AES-256 encryption, and automated lifecycle cleanup.
- **Secrets, KMS Encryption, Storage & Backups (`secrets.tf`, `storage.tf`, `monitoring.tf`)**: Customer-managed rotating KMS key encrypting RDS PostgreSQL 16, Secrets Manager secrets (`DATABASE_URL`, `OPERATOR_AUTH_TOKEN`, `SESSION_SIGNING_SECRET`, `EXECUTOR_SHARED_SECRET`, webhook secrets), CloudWatch Logs, SNS topics, SQS queues, DynamoDB, and the private versioned S3 Postmortem bucket (`aws:SecureTransport` enforced).
- **IAM Least Privilege (`iam.tf`)**: Separate `ecs-execution-role`, `ecs-agent-task-role`, `ecs-executor-task-role`, and `github-deploy-role` (OIDC) enforcing `aws:SourceAccount` / `aws:SourceArn` conditions with zero wildcard `*` on `*` grants.

## Validate Locally (No AWS Account Changes)

```bash
cd infra/terraform
terraform init -backend=false
terraform fmt -check -recursive
terraform validate
```

Or via Docker without installing Terraform locally:

```bash
docker run --rm -v "$(pwd)/infra/terraform:/tf" -w /tf hashicorp/terraform:1.9.8 init -backend=false
docker run --rm -v "$(pwd)/infra/terraform:/tf" -w /tf hashicorp/terraform:1.9.8 fmt -check -recursive
docker run --rm -v "$(pwd)/infra/terraform:/tf" -w /tf hashicorp/terraform:1.9.8 validate
```

## Estimated Monthly AWS Cost

### Option A: Full ECS Fargate Architecture (`infra/terraform/`)

| Component | Dev Estimate (`us-east-1`) | Notes |
| --- | --- | --- |
| Application Load Balancer | ~$18-22 / mo | LCU baseline + hourly charge |
| NAT Gateway (1 AZ, toggleable) | ~$33 / mo | Disable via `enable_nat_gateway = false` if not needed |
| RDS `db.t4g.micro` (20 GB gp3) | ~$13-16 / mo | Eligible under 12-mo Free Tier if applicable |
| ECS Fargate (9 lightweight tasks incl. `remediation-executor`) | ~$40-62 / mo | Scale down to `desired_count = 0` when idle |
| KMS CMK + S3 Postmortems + CloudWatch + ECR | ~$4-8 / mo | Key rotation + lifecycle pruning + 14-day cap |
| **Total Full Fargate Stack** | **~$108-140 / mo** | Scale tasks to 0 when idle to cut compute to ~$0 |

### Option B: Low-Cost Single-EC2 Sandbox (~$15-25 / mo)

For demos, personal experimentation, or budget-constrained environments:

1. Provision a single **`t4g.small`** (ARM64 Graviton, 2 vCPU, 2 GB RAM, ~$12/mo) or **`t3.small`** EC2 instance with an encrypted EBS gp3 volume (~$2/mo).
2. Attach an **SSM Instance Profile** (`AmazonSSMManagedInstanceCore`) so zero SSH ports (`22`) need to be opened publicly.
3. Run Docker Compose directly on the host with Caddy or Nginx terminating TLS on port 443 (`docker compose up -d`).
4. Total cost stays roughly **$15-25/month** (and under $3/month for weekend use if stopped when idle).

## Clean Teardown

When finished evaluating Sentinel on AWS:

```bash
cd infra/terraform
terraform destroy -var-file="terraform.tfvars"
```
