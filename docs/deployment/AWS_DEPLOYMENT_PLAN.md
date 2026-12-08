# Sentinel — Public AWS Deployment Plan (Phase 5 Approval Gate)

> **Zero-Cost Portfolio Note:** Per project zero-cost constraints, no live AWS deployment is active. For zero-cost public showcasing, deploy the static dashboard to **Cloudflare Pages Free** ([CLOUDFLARE_PAGES_DEPLOYMENT.md](CLOUDFLARE_PAGES_DEPLOYMENT.md)) and run AWS APIs locally on **LocalStack Community `4.4.0`** ([LOCAL_DEVELOPMENT_GUIDE.md](LOCAL_DEVELOPMENT_GUIDE.md)). The plan below remains an un-applied Terraform cost/architecture reference.

> **Status:** **READY FOR REVIEW — NOT APPLIED.**
> Zero AWS resources have been provisioned and zero cloud charges have been incurred (`terraform apply` has **not** been executed). Local host and workspace do not have active AWS credentials (`Error: No valid credential sources found` during `terraform plan`).

---

## 1. Executive Summary & Deployment Architecture

Sentinel locally orchestrates **14 containers** in `docker-compose.yml` for development, chaos injection, observability simulation, and local MCP tooling. Deploying all 14 containers to always-on ECS Fargate would waste compute, widen the public attack surface, and expose internal chaos/execution endpoints.

For the **public AWS HTTPS portfolio deployment**, Terraform (`infra/terraform/`) deploys the **Lean Public Demo Profile** (`demo_mode = true`, `deploy_sandbox_services = false`, `deploy_private_executor = false`, `db_multi_az = false`):

- **Public Edge HTTPS:** Amazon CloudFront (`PriceClass_100`, TLS 1.2+, `Managed-CachingDisabled`, `Managed-AllViewer`, `Managed-SecurityHeadersPolicy`) provides a zero-domain public `https://<distribution>.cloudfront.net` URL with full support for SSE live streaming (`GET /api/sentinel/incidents/{id}/stream`) and `HttpOnly` operator session cookies (or optional Route 53 + ACM custom domain TLS 1.3 directly on the ALB).
- **Origin Protection:** Public ALB (`drop_invalid_header_fields = true`) restricts HTTP ingress in CloudFront-default mode to the AWS CloudFront managed prefix list (`com.amazonaws.global.cloudfront.origin-facing`) plus an injected secret header `X-Sentinel-Origin-Verify`; direct ALB requests without the header receive `HTTP 403`.
- **Private ECS Fargate Compute (`assign_public_ip = false`):** Only **2 always-on services** run:
  - `sentinel-ui` (`0.25 vCPU`, `0.5 GB`, `nginx:1.27-alpine` non-root, port `3000`): serves static React SPA and reverse-proxies `/api/sentinel/*` to `sentinel-agent.sentinel.local:8000` over AWS Cloud Map using VPC DNS resolver (`10.42.0.2`). Hard-blocks `/api/executor/*` (`403`) and disables `/api/gateway/*` (`403` when `API_GATEWAY_HOST=disabled`).
  - `sentinel-agent` (`0.5 vCPU`, `1.0 GB`, `python:3.12-slim` non-root, port `8000`): FastAPI API + `DEMO_MODE` deterministic simulator + fail-closed HMAC session/Bearer auth + sliding-window IP rate limiter + payload limit.
- **One-Shot Schema Task & Private Storage:**
  - `db-migrate` (`0.25 vCPU`, `0.5 GB`, on-demand): runs `python -m sentinel_agent.migrations` during rollout.
  - Amazon RDS PostgreSQL `16.4` (`db.t4g.micro`, `20 GB gp3`, KMS-encrypted, `publicly_accessible = false`, security group strictly allowing `5432` from `ecs_tasks` SG).
  - Private KMS-encrypted S3 bucket (`block_public_acls = true`, SSL-only bucket policy) for postmortems, AWS Secrets Manager for all credentials, CloudWatch Logs (14-day retention) + KMS-encrypted SNS alarms.

```text
Internet Visitor (HTTPS)
   │
   ▼
Amazon CloudFront (TLS, Managed-CachingDisabled, Managed-AllViewer, SecurityHeaders)
   │  adds X-Sentinel-Origin-Verify header; ingress limited by AWS CloudFront prefix list
   ▼
Public Application Load Balancer (Public Subnets, drop_invalid_header_fields=true)
   ├── /api/sentinel/*, /webhooks/*, /demo/*, /auth/*, /ready, ... ──► sentinel-agent (Private Subnet :8000)
   └── /* (React SPA + Nginx proxy + SSE + /api/executor/*=403)   ──► sentinel-ui    (Private Subnet :3000)
                                                                          │
                                                    AWS Cloud Map (.local)│
                                                                          ▼
                                                     sentinel-agent (Private Subnet :8000)
                                                       ├──► RDS PostgreSQL 16.4 (Private :5432)
                                                       ├──► AWS Secrets Manager + KMS
                                                       ├──► S3 Postmortems Bucket (Private + KMS)
                                                       └──► NAT Gateway ─► Outbound GitHub/Slack/LLM (optional)
```

---

## 2. Container Audit: Development (`docker-compose.yml`) vs Production (ECS)

| # | Compose Service | Dev Role | Production (`DEMO_MODE`) Decision | Notes |
|---|---|---|---|---|
| 1 | `sentinel-ui` | React/Vite SPA + Nginx proxy | **DEPLOY (`0.25 vCPU / 0.5 GB`)** | Non-root Alpine Nginx, envsubst Cloud Map resolver, `/api/executor/` blocked (`403`). |
| 2 | `sentinel-agent` | FastAPI backend & orchestrator | **DEPLOY (`0.5 vCPU / 1.0 GB`)** | Non-root Python 3.12, `DEMO_MODE=true`, fail-closed auth, rate limits, SSE demo engine. |
| 3 | `postgres` | Local PostgreSQL 16 | **REPLACED BY MANAGED RDS** | `aws_db_instance.postgres` (`db.t4g.micro`, KMS encrypted, private subnets, no public IP). |
| 4 | `remediation-executor` | Execution worker (`:8104`) | **EXCLUDED by default** (`deploy_private_executor=false`) | Never exposed to ALB/Nginx; can be enabled strictly on Cloud Map with `EXECUTOR_DRY_RUN=true`. |
| 5 | `api-gateway` | Chaos target microservice (`:8001`) | **EXCLUDED by default** (`deploy_sandbox_services=false`) | Dev chaos simulator; unnecessary for public portfolio demo (`DEMO_MODE` simulates telemetry safely). |
| 6 | `order-service` | Chaos target microservice (`:8002`) | **EXCLUDED by default** | Same as above; private only when sandbox enabled. |
| 7 | `inventory-service` | Chaos target microservice (`:8003`) | **EXCLUDED by default** | Same as above; private only when sandbox enabled. |
| 8 | `mcp-prometheus` | Prometheus MCP bridge (`:8101`) | **EXCLUDED by default** | Internal only when sandbox enabled. |
| 9 | `mcp-otel` | Jaeger MCP bridge (`:8102`) | **EXCLUDED by default** | Internal only when sandbox enabled. |
| 10 | `mcp-repo` | Repo/Runbook MCP bridge (`:8103`) | **EXCLUDED by default** | Internal only when sandbox enabled. |
| 11 | `jaeger` | Local trace backend | **EXCLUDED (Dev/Local only)** | No production container needed when sandbox offloads to demo traces. |
| 12 | `otel-collector` | Local OTLP collector | **EXCLUDED (Dev/Local only)** | Logs route natively to CloudWatch (`awslogs`). |
| 13 | `prometheus` | Local metrics scraper | **EXCLUDED (Dev/Local only)** | CloudWatch Container Insights & ALB/RDS alarms replace local Prometheus in prod profile. |
| 14 | `alertmanager` | Local webhook router | **EXCLUDED (Dev/Local only)** | Real/CI webhooks authenticate directly via HMAC/secret at `POST /webhooks/*`. |

---

## 3. Public `DEMO_MODE` & Security Controls

### Allowed for Unauthenticated Public Visitors (`DEMO_MODE=true`)
- Read-only dashboard browsing (`GET /incidents`, `GET /incidents/{id}`, `GET /incidents/{id}/stream`, `GET /evals/latest`, `GET /benchmarks`, `GET /benchmarks/history`, `GET /remediations`, `GET /postmortems`, `GET /github/prs`, `GET /execution`, `GET /health`, `GET /ready`).
- Deterministic seeded showcase incidents (database connection pool exhaustion, downstream p95 latency spike, PicoBlocks TypeScript test regression).
- Safe simulated workflow triggers:
  - `GET /demo/scenarios` — catalog of curated scenarios.
  - `POST /demo/incidents/{scenario_id}/trigger` — runs zero-cost simulated ReAct timeline + SSE stream + seeded RCA/diff, auto-pruning past `MAX_DEMO_INCIDENTS` (`30`).
  - `POST /demo/incidents/{incident_id}/postmortem` — generates Markdown postmortems strictly for `is_simulated=true` incidents without writing S3 or hitting execution/LLM APIs.
- Public session probe `GET /auth/session` returns role metadata (`public_demo` vs `operator`) with zero secret leakage.

### Blocked / Fail-Closed Controls (`ENVIRONMENT=prod` + `OPERATOR_AUTH_REQUIRED=true`)
- **Operator Auth (`HttpOnly` HMAC Cookie + Bearer):** Mutating/sensitive routes (`/incidents/{id}/approve`, `/incidents/{id}/reject`, `/remediations/generate`, `/remediations/{id}/validate`, `/remediations/{id}/approve`, `/remediations/{id}/reject`, `/remediations/{id}/github-pr`, `/execution/*`, `/integrations/config`, `/github/prs/create`, `/integrations/notify`, `/evals/run`, `/benchmarks/run`, `/postmortems/export`) require operator authentication and fail closed with `401` (unauthenticated) or `403` (if `OPERATOR_AUTH_TOKEN` is unset).
- **Webhook Authenticity:** `/webhooks/alertmanager` and `/webhooks/test-failure` require constant-time `X-Webhook-Secret` or HMAC-SHA256 `X-Sentinel-Signature` verification (or authenticated operator session).
- **Network & Proxy Isolation:** `sentinel-ui` Nginx returns `403` on `/api/executor/*` and `/api/gateway/*` (`API_GATEWAY_HOST=disabled`). All ECS tasks sit in private subnets (`assign_public_ip = false`). RDS allows port `5432` strictly from `ecs_tasks` SG.
- **Abuse & SSRF Safeguards:** `RequestSizeLimitMiddleware` (`512 KiB` HTTP `413`), `SlidingWindowRateLimiter` (`120 req/min` global, `12 req/min` demo trigger, HTTP `429`), strict CORS origin allowlist matching the deployed HTTPS origin, SSRF validation blocking link-local metadata `169.254.169.254` / private webhook targets, Swagger `/docs` & `/redoc` disabled in `prod`, and zero secrets in frontend Vite artifacts.

---

## 4. Provisioned Terraform Resource Inventory (`infra/terraform/`)

When applied with default Lean Public Demo settings (`demo_mode = true`, `deploy_sandbox_services = false`, `deploy_private_executor = false`, `enable_cloudfront_https = true`, `enable_nat_gateway = true`, `enable_github_oidc = true`):

| Layer | Terraform File(s) | Resources |
|---|---|---|
| **Network & Security Groups** | `network.tf` | 1 VPC (`10.42.0.0/16`), 1 IGW, 2 public subnets, 2 private subnets, 2 route tables + 4 subnet associations, 1 EIP + 1 NAT Gateway, 3 security groups (`alb-sg`, `ecs-tasks-sg`, `rds-sg`), managed prefix list lookup (`com.amazonaws.global.cloudfront.origin-facing`). |
| **Edge & Load Balancing** | `ecs.tf` | 1 CloudFront distribution (`PriceClass_100`), 1 public ALB (`drop_invalid_header_fields = true`), 2 target groups (`ui-tg`, `agent-tg`), 1 HTTP listener (403 default without `X-Sentinel-Origin-Verify`), 4 listener rules (`sentinel_agent_api`, `sentinel_agent_ops`, `sentinel_agent_auth`, `ui_cloudfront_origin`). Optional Route 53 + ACM if custom domain vars are set. |
| **Compute & Discovery** | `ecs.tf`, `ecr.tf` | 1 ECS cluster (Container Insights enabled), 1 Cloud Map private namespace (`sentinel.local`), 1 Cloud Map service (`sentinel-agent`), 2 ECR repos (`sentinel-ui`, `sentinel-agent` with `IMMUTABLE` tags + `scan_on_push = true` + 10-image lifecycle rules), 3 ECS task definitions (`sentinel-ui`, `sentinel-agent`, `db-migrate`), 2 ECS Fargate services (`desired_count = 1`, deployment circuit breaker + rollback). |
| **Database & Secrets** | `secrets.tf` | 1 CMK (`aws_kms_key.sentinel` + alias, key rotation enabled), 7 `random_password` secrets, 1 DB subnet group, 1 RDS PostgreSQL `16.4` (`db.t4g.micro`, `20 GB gp3`, `multi_az = false`, `publicly_accessible = false`), 1 Secrets Manager secret + initial version (`OPERATOR_AUTH_TOKEN`, `SESSION_SIGNING_SECRET`, `EXECUTOR_SHARED_SECRET`, webhook secrets, `DATABASE_URL`, blank integration keys). |
| **Storage, IAM & Monitoring** | `storage.tf`, `iam.tf`, `monitoring.tf` | 1 S3 postmortems bucket (versioned, KMS-encrypted, Block Public Access, SSL-only bucket policy, 90-day IA / 365-day expiration), 1 CloudWatch Log Group (14-day KMS-encrypted), 4 IAM ECS roles + inline scoped policies, 1 GitHub Actions OIDC provider + least-privilege `github-deploy-role` (ECR push + ECS task/service rollout only), 1 KMS-encrypted SNS topic + 4 CloudWatch metric alarms (ALB 5XX, RDS CPU, RDS free storage, Agent memory). |

---

## 5. Monthly Cost Estimate (`us-east-1`, 730 hours/month)

Rates sourced from official AWS pricing documentation (`aws.amazon.com/fargate/pricing/`, `aws.amazon.com/vpc/pricing/`, `aws.amazon.com/kms/pricing/`, `aws.amazon.com/blogs/...` verified during Phase 4–5):

| Component | Configuration (Lean Profile) | Unit Rate (`us-east-1`) | Estimated Monthly Cost |
|---|---|---|---|
| **Fargate: `sentinel-ui`** | `0.25 vCPU`, `0.5 GB`, Linux/x86, 20 GB ephemeral included | `$0.000011244/vCPU-s` + `$0.000001235/GB-s` | **$9.01** (`$7.39` CPU + `$1.62` mem) |
| **Fargate: `sentinel-agent`** | `0.5 vCPU`, `1.0 GB`, Linux/x86, 20 GB ephemeral included | `$0.000011244/vCPU-s` + `$0.000001235/GB-s` | **$18.02** (`$14.77` CPU + `$3.25` mem) |
| **One-shot `db-migrate` Task** | `0.25 vCPU`, `0.5 GB` (~2 min per deploy) | Per-second Fargate billing | **< $0.01** |
| **NAT Gateway** | 1 single-AZ NAT Gateway + low demo egress | `$0.045/hr` × 730 hrs + `$0.045/GB` data | **~$32.95** (+\$3.65 EIP public IPv4 note below) |
| **Application Load Balancer** | 1 ALB + ~0.1–0.5 avg LCUs in portfolio demo | `$0.0225/hr` base + `$0.008/LCU-hr` | **~$17.00 – $20.00** |
| **Amazon RDS PostgreSQL** | `db.t4g.micro`, Single-AZ (`db_multi_az=false`), `20 GB gp3` | Single-AZ On-Demand (~`$0.016–$0.018/hr` est.) + `20 GB gp3` | **~$14.00 – $17.00** *(or `$0` if Free Tier / credits apply)* |
| **Amazon CloudFront** | `PriceClass_100`, portfolio demo traffic | Always-free tier includes 1 TB data transfer out & 10M HTTP/S reqs/mo | **$0.00** *(within Free Tier)* |
| **AWS KMS CMK** | 1 customer-managed key + `< 20,000` API reqs/mo | `$1.00/key/mo` (20,000 req/mo free tier) | **$1.00** |
| **Secrets Manager** | 1 secret (`sentinel-prod/runtime-secrets`) | `$0.40/secret/mo` + `$0.05/10k` calls (30-day new-secret trial) | **~$0.45** |
| **Public IPv4 Addresses** | 1 NAT Gateway EIP (+ ALB managed/idle IPv4s; ECS tasks have NO public IPs) | `$0.005/hr` per allocated/in-use public IPv4 (`~$3.65/IP/mo`) | **~$3.65 – $7.30** |
| **CloudWatch Logs / S3 / ECR** | 14-day logs + Container Insights + <1 GB images & S3 postmortems | Usage-based (~1–3 GB logs/storage) | **~$2.00 – $5.00** |
| **Estimated Monthly Total** | **Lean Public Demo Profile (`deploy_sandbox_services=false`)** | | **~$98 – $116 / month** |

### Cost Comparison & Optimization Notes
- **Why NAT Gateway dominates (`~$33–$37/mo`):** Private ECS tasks (`assign_public_ip = false`) pull images from ECR, push logs to CloudWatch, fetch Secrets Manager secrets, and optionally call external APIs via the single NAT Gateway.
- **Full 9-service ECS comparison:** Setting `deploy_sandbox_services = true` + `deploy_private_executor = true` adds 7 × (`0.25 vCPU` / `0.5 GB`) Fargate tasks (`7 × $9.01 = +$63.07/mo`), pushing total monthly spend to **~$161 – $180+/month**. Keeping defaults at `false` saves **~$63/month** with zero impact on the public demo experience.
- **Multi-AZ RDS impact:** Setting `db_multi_az = true` doubles RDS compute and storage (~`+$14–$17/mo`). Kept `false` by default in `variables.tf` (`db_multi_az = false`) to stay lean while preserving `environment = "prod"` app security controls.
- **Cost Reduction Option (if NAT cost is too high):** Replacing the NAT Gateway (`enable_nat_gateway = false`) with AWS PrivateLink VPC endpoints for ECR (`ecr.api`, `ecr.dkr`), S3 Gateway Endpoint (`$0`), CloudWatch Logs, and Secrets Manager avoids external internet access completely; however, 4 Interface VPC Endpoints in 2 AZs still cost ~`4 × $0.01/hr × 2 AZs × 730h ≈ $58/mo` — **more expensive** than 1 NAT Gateway! The single NAT Gateway is therefore the most cost-effective private-subnet egress design when outbound access is needed. *(True zero-NAT savings require Fargate public subnets with strict security groups, which weakens network isolation and is **not** recommended without explicit opt-in.)*

---

## 6. Local Verification Status (Pre-Apply)

| Check | Command / Scope | Observed Result |
|---|---|---|
| **Terraform Formatting** | `docker run ... hashicorp/terraform:1.9.8 fmt -check -recursive` | **PASS** (exit `0` after final edit) |
| **Terraform Validation** | `docker run ... hashicorp/terraform:1.9.8 validate` | **PASS** (`Success! The configuration is valid.`, exit `0` after final edit) |
| **Terraform Policy Security Tests** | `pytest tests/security/test_terraform_security.py` | **PASS** (verified zero em-dashes, IAM least privilege, confused deputy conditions, no executor/DB ALB rules) |
| **Terraform Plan** | `docker run ... terraform plan -input=false -lock=false` | **BLOCKED BY MISSING CREDENTIALS:** Planned 7 `random_password` resources and stopped on `provider["registry.terraform.io/hashicorp/aws"]`: `Error: No valid credential sources found` (`exit 1`) because no AWS CLI/STS credentials exist on this machine. |
| **Docker Prod Image Builds** | `docker build -f sentinel_agent/Dockerfile` & `docker build -f frontend/Dockerfile` | **PASS** (`BUILD_AGENT_EXIT=0`, `BUILD_UI=0`; temporary verification containers/images removed afterward) |
| **Container Runtime Smoke Test** | Non-root `sentinel-agent` + `sentinel-ui` containers in isolated bridge network (`ENVIRONMENT=prod`, `DEMO_MODE=true`) | **PASS** (`/health=200`, `/ready=200`, `/api/sentinel/demo/scenarios=200`, `POST /demo/incidents/demo-db-pool/trigger=202`; `/api/executor/*=403`, `/api/gateway/*=403`, unauth `/approve=401`) |
| **Python Lint & Types** | `.venv\Scripts\ruff.exe check .`, `ruff format --check .`, `mypy --no-incremental sentinel_agent remediation_executor mcp_servers services evals` | **PASS** (`0` issues across 102 formatted / 64 type-checked files) |
| **Full Pytest Suite + Coverage** | `.venv\Scripts\pytest.exe tests/unit tests/contract tests/security tests/load --cov=... --cov-fail-under=85` | **PASS** (`60 passed in 181.73s`, `85.84%` coverage) |
| **Eval Harness & CI Gates** | `python -m evals.harness` + `python -m evals.check_gates` | **PASS** (`8/8 scenarios`, `diagnostic_accuracy: 1.0`, `grounding_score: 1.0`, `security_injection_pass_rate: 1.0`, `p95_latency_ms: 391.24`, `mean_cost_usd: 0.002781`) |
| **Frontend Checks & Secret Scan** | `tsc --noEmit`, `vitest --run`, `vite build`, string grep over `frontend/dist/assets/*` | **PASS** (`2/2 tests`, Vite built `230.83 kB` bundle, zero hardcoded tokens/API keys) |

---

## 7. Next Steps for Phase 6 (Only After Explicit User Approval)

1. **Authenticate AWS Session:** Configure AWS CLI / SSO (`aws sts get-caller-identity` verified in `us-east-1`) and remote Terraform S3/DynamoDB backend if multi-operator state locking is desired.
2. **Bootstrap ECR & Build/Push Immutable Images:**
   - Apply target `aws_ecr_repository.services` first (or build & push `sentinel-ui` and `sentinel-agent` images tagged with git SHA immediately after ECR creation so ECS tasks pull a concrete immutable image tag).
3. **Full Terraform Apply (`terraform apply`):** Provision VPC, CloudFront, ALB, RDS PostgreSQL, Secrets Manager, KMS, S3, CloudWatch alarms, and ECS services.
4. **Run Initial Schema Migration (`db-migrate` Fargate Task):** Execute one-shot migration task in private subnets and wait for `exitCode == 0`.
5. **Rotate/Populate Optional Integration Secrets in AWS Secrets Manager:** Only if non-demo LLM calls or Slack/GitHub/PagerDuty integrations are wanted (`aws secretsmanager put-secret-value`), keeping `DEMO_MODE=true` for public visitors. Retrieve the generated `OPERATOR_AUTH_TOKEN` directly from Secrets Manager at operator sign-in time (never pasted into repo files or frontend builds).
6. **Live Verification:** Verify `https://<cloudfront-domain>/health`, `/api/sentinel/ready`, demo incident trigger & SSE stream, and negative security checks (`/api/executor/` -> `403`, unauthenticated `/approve` -> `401`).
7. **GitHub OIDC Rollouts:** Save `terraform output -raw github_deploy_role_arn` as repository variable `AWS_DEPLOY_ROLE_ARN` for least-privilege image rollouts via `.github/workflows/deploy-aws.yml`.

---

## 8. Teardown Plan (Zero Ongoing Charges)

To tear down the entire stack cleanly when finished showcasing:

```bash
cd infra/terraform
# Empty S3 postmortems bucket versions first if any non-current objects exist, then:
terraform destroy -var-file=prod.tfvars
```

- Note on `environment = "prod"` retention safeguards:
  - KMS key schedules a 30-day deletion window (`~$1` until expired if not already past period, zero new API charges).
  - Secrets Manager secret uses a 30-day recovery window in `prod` (`recovery_window_in_days = 30`).
  - RDS has `skip_final_snapshot = false` in `prod`, creating `${local.name_prefix}-pg-final` unless set to `true` before destroy.
