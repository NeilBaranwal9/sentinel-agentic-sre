# Sentinel AWS Infrastructure Guide

This directory contains production-aligned Terraform IaC to deploy **Sentinel** to AWS with strict least-privilege IAM, private networking, secret injection, and cost controls.

> **Important:** Nothing in this repository provisions AWS resources automatically. All infrastructure changes require explicit human action (`terraform apply` or a manually triggered GitHub Actions OIDC workflow with `apply=true`).

## Architecture Overview (`infra/terraform/`)

- **VPC & Segmentation (`network.tf`)**: 2-AZ VPC (`10.42.0.0/16`) with public subnets for the Application Load Balancer (`sentinel-*-alb`) and private subnets for ECS Fargate tasks and RDS PostgreSQL (`sentinel-*-pg`).
- **Least-Privilege Security Groups (`network.tf`)**:
  - `alb_sg`: HTTP (80, redirects to HTTPS when ACM cert configured) and HTTPS TLS 1.3 (443) ingress from `allowed_ingress_cidrs`, egress restricted to VPC CIDR.
  - `ecs_tasks_sg`: Ingress from `alb_sg` on ports `3000-8001` plus internal service mesh traffic (`remediation-executor` port `8104` has zero ALB exposure).
  - `rds_sg`: PostgreSQL port `5432` reachable strictly from `ecs_tasks_sg` (`publicly_accessible = false`).
- **Immutable Container Registry (`ecr.tf`)**: Private ECR repositories per Sentinel service (including `remediation-executor`) configured with `IMMUTABLE` image tags, `scan_on_push = true`, AES-256 encryption, and automated lifecycle cleanup (expires untagged images after 7 days; keeps last 10 tagged builds).
- **Secrets, KMS Encryption, Storage & Backups (`secrets.tf`, `storage.tf`, `monitoring.tf`)**: Customer-managed rotating KMS key (`aws_kms_key.sentinel`) encrypting RDS PostgreSQL 16 (7–14d backup retention, final snapshot in prod), Secrets Manager (`DATABASE_URL`, `EXECUTOR_SHARED_SECRET`, LLM keys, GitHub/Slack/PagerDuty creds), CloudWatch Logs, SNS alarms topic, and the private versioned S3 Postmortem bucket (public access blocked + TLS-only policy).
- **IAM Least Privilege (`iam.tf`)**:
  - **Execution Role (`ecs-execution-role`)**: Confused-deputy trust conditions (`aws:SourceAccount`, `aws:SourceArn`), scoped ECR pulls, CloudWatch Logs stream writes, `secretsmanager:GetSecretValue`, and `kms:Decrypt` strictly scoped to Sentinel resources.
  - **Agent Role (`ecs-agent-task-role`)**: Scoped solely to CloudWatch `Sentinel/Observability` metrics and `s3:PutObject`/`s3:GetObject` under `postmortems/*`.
  - **Executor Role (`ecs-executor-task-role`)**: Separate write-capable role scoped strictly to Sentinel ECS service `Describe*` and `UpdateService` on target services (`api-gateway`, `order-service`, `inventory-service`).
- **Database Migrations & Health Checks (`ecs.tf`)**: Every Fargate task runs an explicit HTTP `/health` check with ECS deployment circuit-breaker rollback; `db-migrate` runs `python -m sentinel_agent.migrations` idempotently prior to rollout.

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
