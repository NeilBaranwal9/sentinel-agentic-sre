<div align="center">

# Sentinel 2.0

### Autonomous Agentic SRE & Remediation Platform

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.6-3178C6?logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![Docker](https://img.shields.io/badge/Docker-16%20Services%20%7C%205%20Minimal-2496ED?logo=docker&logoColor=white)](docker-compose.yml)
[![LocalStack](https://img.shields.io/badge/LocalStack%20CE-4.4.0%20%28%240%29-4B32C3)](docs/deployment/AWS_INTEGRATION_GUIDE.md)
[![Terraform](https://img.shields.io/badge/Terraform-Live%20Demo%20%2B%20ECS%20Validated-7B42BC?logo=terraform&logoColor=white)](infra/terraform/live-demo/)
[![Cloudflare Pages](https://img.shields.io/badge/Cloudflare%20Pages-Live%20AWS%20SigV4%20Demo-F38020?logo=cloudflare&logoColor=white)](docs/deployment/CLOUDFLARE_PAGES_DEPLOYMENT.md)
[![CI](https://github.com/NeilBaranwal/sentinel/actions/workflows/ci.yml/badge.svg)](.github/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

**Read-only telemetry investigation. Isolated Git worktree remediation. Zero-cost LocalStack AWS pipeline. Human-gated execution.**

[Demo Showcase](#-demo-showcase) · [User Guide](#-user-guide-step-by-step) · [Architecture](#-system-architecture) · [AWS & LocalStack](#-zero-cost-aws--localstack-architecture) · [Benchmarks](#-evaluation--multi-model-benchmarks) · [Verification](#-security--verification-matrix)

</div>

---

**Sentinel** is an end-to-end, containerized **Agentic Site Reliability Engineering (SRE)** platform. When microservices fail, Sentinel ingests Alertmanager webhooks, investigates live metrics, traces, and source code over three strictly read-only **Model Context Protocol (MCP)** servers, validates code/config fixes + regression tests inside disposable **Git worktrees**, opens strictly **Draft Pull Requests**, gates production operations behind single-use **HMAC-SHA256 approval tokens**, generates 12-section **Markdown & PDF postmortems**, and benchmarks reasoning accuracy without fake fallbacks.

---

## 🎬 Demo Showcase

<div align="center">

[![Sentinel 2.0 Autonomous SRE Demo](docs/demo/sentinel-demo.gif)](docs/demo/sentinel-demo.mp4)

**[▶ Watch Full 1080p Demo Video with Audio (`sentinel-demo.mp4`, 3.4 MB)](docs/demo/sentinel-demo.mp4)** · **[View High-Res Poster (`sentinel-demo-poster.jpg`)](docs/demo/sentinel-demo-poster.jpg)**

</div>

> Generated locally with `/brag` + [Hyperframes](https://hyperframes.heygen.com/). All build intermediates (`brag-output/`, `.hyperframes/`) are excluded via `.gitignore`. Music credit: Sascha Ende, [ende.app](https://ende.app/en) ([CC BY 4.0](https://ende.app/en/standard-license)); UI SFX: [Kenney](https://kenney.nl/) (CC0).

---

## 📑 Table of Contents

- [System Architecture](#-system-architecture)
- [User Guide (Step-by-Step)](#-user-guide-step-by-step)
  - [Prerequisites & LLM Mode Selection](#1-prerequisites--choose-your-llm-mode)
  - [Start the Stack (Full or 5-Container Minimal Demo)](#2-start-the-stack)
  - [Interactive Console Walkthrough (All 7 Tabs)](#3-interactive-console-walkthrough-all-7-tabs)
  - [Configuring GitHub Draft PRs, Slack & PagerDuty](#4-optional-configuring-github-draft-prs-slack--pagerduty)
  - [Troubleshooting & FAQ](#5-troubleshooting--faq)
- [Core Capabilities & Chaos Scenarios](#-core-capabilities--chaos-scenarios)
- [API & MCP Reference](#-api--mcp-reference)
- [Evaluation & Multi-Model Benchmarks](#-evaluation--multi-model-benchmarks)
- [Repository Layout](#-repository-layout)
- [Configuration & Testing](#-configuration--testing)
- [Zero-Cost AWS & LocalStack Architecture](#-zero-cost-aws--localstack-architecture)
- [Security & Verification Matrix](#-security--verification-matrix)

---

## 🏗 System Architecture

```mermaid
flowchart LR
    UI["Sentinel React UI<br/>(Nginx :3000)"]
    GW["api-gateway<br/>(FastAPI :8001)"]
    ORD["order-service<br/>(FastAPI :8002)"]
    INV["inventory-service<br/>(FastAPI :8003)"]
    PG["PostgreSQL 16<br/>(:5432 max_conn=20)"]

    OTEL["OTel Collector<br/>(:4317 / :4318)"]
    JAEGER["Jaeger<br/>(:16686)"]
    PROM["Prometheus<br/>(:9090)"]
    AM["Alertmanager<br/>(:9093)"]

    AGENT["sentinel-agent<br/>(FastAPI + SSE :8000)"]
    WT["Isolated Git Worktree<br/>(Patch + Pytest Gate)"]
    EXEC["remediation-executor<br/>(Policy + HMAC :8104)"]
    MCP_P["mcp-prometheus<br/>(:8101 /mcp)"]
    MCP_O["mcp-otel<br/>(:8102 /mcp)"]
    MCP_R["mcp-repo<br/>(:8103 /mcp)"]
    REPO["Repo & K8s Manifests<br/>(/workspace:ro)"]
    EXT["GitHub Draft PRs /<br/>Slack / PagerDuty"]
    OP["SRE Operator<br/>(HITL Approve & Execute)"]

    UI -->|"Chaos / Checkout"| GW
    GW -->|"W3C traceparent"| ORD
    ORD -->|"HTTP Reserve"| INV
    ORD --> PG
    INV --> PG

    GW -.->|"OTLP"| OTEL
    ORD -.->|"OTLP"| OTEL
    INV -.->|"OTLP"| OTEL
    OTEL --> JAEGER

    PROM -->|"Scrape /metrics"| GW
    PROM -->|"Scrape /metrics"| ORD
    PROM -->|"Scrape /metrics"| INV
    PROM -->|"Firing Alerts"| AM
    AM -->|"Webhook"| AGENT

    AGENT -->|"Streamable HTTP"| MCP_P
    AGENT -->|"Streamable HTTP"| MCP_O
    AGENT -->|"Streamable HTTP"| MCP_R
    MCP_P --> PROM
    MCP_O --> JAEGER
    MCP_R --> REPO

    AGENT -->|"Validate Patch"| WT
    AGENT -->|"Signed Token"| EXEC
    AGENT -->|"Draft PR & Alerts"| EXT
    AGENT -->|"Incidents, PRs, PMs"| PG
    AGENT -->|"SSE Event Stream"| UI
    OP -->|"Approve Patch / Action"| UI
    UI -->|"POST /approve & /execute"| AGENT
```

---

## 📘 User Guide (Step-by-Step)

### 1. Prerequisites & Choose Your LLM Mode

Install:
- **Docker Desktop / Docker Engine + Docker Compose v2** (required for running either the full 16-service stack or the 5-service minimal stack)
- *(For local development/tests)* **Python 3.12+** ([`uv`](https://docs.astral.sh/uv/)) and **Node.js 22+**

Copy [.env.example](.env.example) to `.env` before starting:

```bash
cp .env.example .env
```

Choose whichever LLM mode fits your budget:

| Mode | Configuration in `.env` | Cost | When to Use |
| --- | --- | --- | --- |
| **Zero-Config Deterministic (`mock_replay`)** | `LLM_PROVIDER=mock_replay`<br>`LLM_MODEL=mock-sentinel-v1` | **$0.00** | Fastest way to explore the UI, CI gates, and real MCP tool pipeline without external models or API keys. |
| **Zero-Budget Local LLM (`ollama`)** | `LLM_PROVIDER=ollama`<br>`LLM_MODEL=qwen2.5:7b`<br>`OLLAMA_BASE_URL=http://host.docker.internal:11434` | **$0.00** | Real local LLM reasoning with native `/api/chat` tool calling (`ollama pull qwen2.5:7b`). Set `OLLAMA_TIMEOUT_SECONDS=300.0` and `AGENT_TIMEOUT_SECONDS=360`. |
| **Optional Cloud LLMs** | `LLM_PROVIDER=openai\|anthropic\|gemini`<br>`OPENAI_API_KEY=...` (or Anthropic / Gemini key) | Pay-per-token | Production/cloud model evaluation. Never mix with live secrets inside git. |

---

### 2. Start the Stack

**Option A — Full 16-Service Observability, Chaos, MCP & LocalStack Stack:**

```bash
docker compose up -d --build --wait
```

**Option B — Lightweight 5-Service Public `DEMO_MODE` + LocalStack Stack:**

```bash
docker compose -f docker-compose.minimal.yml up -d --build --wait
```

Once `--wait` reports all services **healthy** (and `localstack-init` completes idempotent S3/SQS/SNS/Lambda/DynamoDB/IAM/CloudWatch seeding), open:

| Service | Local URL | Purpose |
| --- | --- | --- |
| **Sentinel Dashboard UI** | http://localhost:3000 | Main 7-tab operator console (proxies `/api/sentinel` safely) |
| **Sentinel Agent OpenAPI Docs** | http://localhost:3000/api/sentinel/docs *(or `:8000/docs`)* | Interactive Swagger API explorer |
| **LocalStack CE Gateway** | http://127.0.0.1:4566/_localstack/health *(Full/Minimal)* | Local S3, SQS+DLQ, SNS, Lambda, DynamoDB, IAM, CloudWatch (`$0`) |
| **Remediation Executor Health** | http://localhost:8104/health *(Full stack)* | Standalone policy-enforced execution service (`403` through Nginx) |
| **Jaeger UI** | http://localhost:16686 *(Full stack)* | Raw OpenTelemetry distributed traces |
| **Prometheus / Alertmanager** | http://localhost:9090 / http://localhost:9093 *(Full stack)* | Scrape targets, alert evaluation & routing |

To stop either stack cleanly and remove ephemeral local volumes:

```bash
docker compose down -v
# Or for minimal mode:
docker compose -f docker-compose.minimal.yml down -v
```

---

### 3. Interactive Console Walkthrough (All 7 Tabs)

Open **http://localhost:3000** and follow the end-to-end SRE workflow:

#### Tab 1 — `Incident Command & Chaos`
1. **Start Load:** In the **Chaos Control Panel**, turn **Background Checkout Traffic** on (`Normal` or `Burst`). Requests flow continuously across `api-gateway -> order-service -> inventory-service -> PostgreSQL`.
2. **Inject a Fault:** Click any chaos fault button (for example, **DB Pool Exhaustion** or **Bad Config Deployment**). Within `15–45s`, Prometheus detects the error/latency threshold and Alertmanager delivers a webhook to `sentinel-agent`.
3. **Watch Live Investigation:** Select the incoming incident on the left queue and watch real-time **SSE** events stream on the right as Sentinel calls `mcp-prometheus`, `mcp-otel`, and `mcp-repo`.
4. **Review & Decide (HITL):** Inspect the grounded Root Cause Analysis (`confidence`, `grounding_score`, clickable Jaeger `trace_id` links, cited files, and unified diff), enter your reviewer handle (`principal-sre`), and click **Approve** or **Reject**.
5. **Clear Faults:** Click **Reset All Faults** before moving to the next demo fault.

#### Tab 2 — `Remediation & PRs`
1. With an incident selected, choose a remediation mode (`DB Pool Config`, `Env Config`, `Python Source`, `Docker Config`, or `Kubernetes Manifest`) and click **Generate & Validate Patch**.
2. Sentinel clones the repository into an isolated disposable Git worktree, applies the fix + writes a targeted regression test, executes `pytest` / syntax validation, and computes an immutable SHA-256 `proposal_hash`.
3. Review the **Unified Git Diff** and **Isolated Worktree Test Output**.
4. Enter a review comment and click **Approve Patch** (disabled automatically if worktree validation failed).
5. Once `approved`, enter `owner/repo` (configured in `GITHUB_ALLOWED_REPOS`) and click **Open GitHub Draft PR** to commit onto a `sentinel/fix-*` branch and open a strictly **Draft Pull Request** (Sentinel never auto-merges PRs).

#### Tab 3 — `Execution Center`
1. Select one of the 6 allowlisted actions (`Kubernetes Scale Replicas`, `Kubernetes Pod Restart`, `Kubernetes Deployment Rollback`, `Apply Validated K8s Patch`, `Revert App Change`, or `Trigger Approved GitHub Workflow`).
2. Adjust target service and JSON parameters (e.g., `{"namespace":"sentinel","replicas":3}`), then click **Propose Production Action**.
3. Click **Authorize** to mint a short-lived, single-use, HMAC-SHA256 signed `ExecutionApprovalToken` locked to that request's canonical SHA-256 `action_hash`.
4. Click **Execute Approved Action** to dispatch to `remediation-executor` (`:8104`).
   - By default (`EXECUTOR_DRY_RUN=true`), changes execute safely in dry-run + simulated Kubernetes state without touching live clusters.
   - Check the **Executor Target State** panel below to see replica counts, revisions, pod restarts, and readiness probe status. If post-action verification fails, Sentinel halts further executions for that incident automatically.

#### Tab 4 — `Postmortems`
1. Click **Generate Postmortem** for the selected incident to reconstruct the chronological timeline (alert firing -> MCP tool calls -> HITL decision -> patch -> execution) and compute MTTR.
2. View aggregate fleet analytics (**Total Incidents**, **Postmortems Filed**, **Mean MTTR**, **Top Fault Class**).
3. Click **Markdown** or **PDF** to download formatted 12-section postmortem exports (`/api/sentinel/incidents/{id}/postmortem/export?format=md|pdf`).

#### Tab 5 — `Integrations`
- Inspect live configuration status for **Slack**, **PagerDuty**, **GitHub**, and **Remediation Executor** without exposing secret tokens in the browser.
- Monitor the **Recent Notification Deliveries** audit table (`delivery_id`, channel, attempts, idempotency key, HTTP status).

#### Tab 6 — `Eval Scorecard`
- Inspect both the **8-Scenario CI Gate Scorecard** and the **10-Scenario Multi-Model Benchmark Comparison** + **Historical Scorecards**.
- External providers without live keys or `--run-live-providers` display honestly as **`NOT_RUN`** (never substituted with `mock_replay` metrics).

#### Tab 7 — `AWS & LocalStack`
- Displays mandatory status badges **`LOCAL AWS EMULATION — NO AWS RESOURCES DEPLOYED`** and **`TERRAFORM — DEPLOYMENT CONFIGURATION VALIDATED`** (`$0.00` spend guarantee).
- Execute live `SQS -> Lambda -> DynamoDB -> SNS -> S3 -> CloudWatch` event pipelines (`demo-db-pool`, `demo-latency-spike`, `demo-picoblocks-ts`), inspect TLS-only S3 bucket security policies & artifacts, trigger SQS poison-pill `MaxReceiveCount=3 -> DLQ` redrive, inspect least-privilege IAM `SimulatePrincipalPolicy` results, and view CloudWatch log streams, custom metrics, and alarm state.
- Runs seamlessly in Docker LocalStack mode or **Cloudflare Pages Free** static portfolio mode (`VITE_STATIC_DEMO=true` / offline fallback).

---

### 4. Optional: Configuring GitHub Draft PRs, Slack & PagerDuty

All external integrations are optional. Leave them blank in `.env` for offline usage, or add credentials locally in `.env` (never committed):

- **GitHub Draft PRs:** Set `GITHUB_ALLOWED_REPOS=your-org/your-repo` plus either `GITHUB_TOKEN` (PAT with `repo` scope) OR GitHub App credentials (`GITHUB_APP_ID`, `GITHUB_APP_PRIVATE_KEY`, `GITHUB_INSTALLATION_ID`).
- **Slack Notifications & Interactive Webhooks:** Set `SLACK_WEBHOOK_URL` or `SLACK_BOT_TOKEN` + `SLACK_CHANNEL`, and `SLACK_SIGNING_SECRET` to authenticate inbound callbacks to `/api/sentinel/integrations/slack/events`.
- **PagerDuty Incident Paging:** Set `PAGERDUTY_ROUTING_KEY` (Events API v2) and `PAGERDUTY_WEBHOOK_SECRET` to sync acknowledgments/resolutions via `/api/sentinel/integrations/pagerduty/webhook`.

---

### 5. Troubleshooting & FAQ

- **Port `8000` conflict on Windows / local machine:** If another local desktop service is bound to IPv4 `127.0.0.1:8000`, accessing `http://localhost:8000` directly can hit that process instead of the Docker container's `::1:8000` mapping. Access Sentinel reliably through the Nginx proxy at **http://localhost:3000/api/sentinel/...** and **http://localhost:3000/api/executor/...**.
- **Ollama unreachable from Docker container (`ConnectError`):** Inside Docker Compose, use `OLLAMA_BASE_URL=http://host.docker.internal:11434` (not `localhost:11434`), and verify `ollama serve` is listening on port `11434` on your host.
- **Alerts stay firing briefly after `Reset All Faults`:** Prometheus alert rules use `[1m]` rate windows and Alertmanager has `repeat_interval: 2m`. Wait ~30–60s after resetting faults for `[1m]` error rates to decay cleanly.
- **GitHub Draft PR returns `403` / `409`:** Confirm the remediation proposal is `approved`, its `validation_passed` flag is `true`, and the target repository slug is listed explicitly in `GITHUB_ALLOWED_REPOS`.

---

## ⚡ Core Capabilities & Chaos Scenarios

### Capabilities Summary
- **Three Read-Only Custom MCP Servers**: Official Python `mcp` SDK (`Streamable HTTP`), isolating Prometheus metrics (`mcp-prometheus :8101`), Jaeger distributed spans (`mcp-otel :8102`), and sandboxed repository/runbook reads (`mcp-repo :8103`).
- **Isolated Worktree Remediation Engine**: Supports `python_source`, `docker_config`, `kubernetes_manifest`, `env_config`, and `db_pool_config` fixes with automated pytest regression checks inside disposable worktrees.
- **Policy-Enforced Execution Gate (`remediation-executor :8104`)**: Separates investigation from production execution behind HMAC-SHA256 single-use tokens, namespace/action allowlists, dry-run protection, timeouts, and automatic health halt.
- **12-Section Postmortems & Analytics**: Reconstructs timelines, calculates MTTR, exports Markdown and multi-page PDF 1.4 documents.
- **Prompt Injection & Secret Redaction**: Sanitizes untrusted telemetry (`<untrusted_telemetry_data>`) and redacts configured secrets before LLM prompts, logs, PR bodies, or browser APIs.

### Built-In Chaos Scenarios

| Fault ID | Target Service | Telemetry Signature | Drafted Remediation |
| --- | --- | --- | --- |
| `db_pool_exhaustion` | `order-service` | Holds sessions past `pool_timeout` in `QueuePool(pool_size=3, max_overflow=2)` | `db_pool_config` (`services/order_service/db.py`) |
| `downstream_latency_spike` | `inventory-service` | Adds `3.5s` delay inside `POST /reserve` | `python_source` (`services/inventory_service/main.py`) |
| `bad_config_env` | `order-service` | Sets invalid `tax_rate_raw` raising `ValueError` | `env_config` (`services/order_service/pricing.py`) |
| `memory_leak_pressure` | `order-service` | Retains 5 MB buffers/request triggering `HighMemoryUsage` | `kubernetes_manifest` / `services/order_service/main.py` |
| `n_plus_one_query` | `order-service` | Executes 40 sequential catalog `SELECT` spans/order | `apply_patch` on `services/order_service/main.py` |
| `false_positive_traffic_burst` | `api-gateway` | Healthy `X-Load-Test` burst (`HighRequestRate`, <2% 5xx) | `no_action_needed` (`is_false_positive=true`) |

---

## 🔌 API & MCP Reference

### MCP Servers (Strictly Read-Only, `/mcp` Streamable HTTP)

| Server | Port | Tools | Guardrails |
| --- | --- | --- | --- |
| `mcp-prometheus` | `8101` | `query_instant`, `query_range`, `get_firing_alerts`, `get_service_health_summary` | Rejects empty queries, `>1000` chars, `{}` / `__name__=~".+"` unbounded selectors |
| `mcp-otel` | `8102` | `search_traces`, `get_trace_details`, `count_db_spans` | Validates hex `trace_id`s, normalizes SQL, redacts `order.note` / `http.request.body` |
| `mcp-repo` | `8103` | `get_recent_commits`, `read_source_file`, `search_runbooks`, `search_code` | Sandboxed inside `REPO_ROOT`; blocks `..`, absolute paths, symlinks, `.env*`, `.git`, keys/tfstate |

### REST API Endpoints (`sentinel-agent :8000` & `remediation-executor :8104`)

| Area | Endpoints |
| --- | --- |
| **Incidents & HITL** | `POST /webhooks/alertmanager`, `GET /incidents`, `GET /incidents/{id}`, `GET /incidents/{id}/stream`, `POST /incidents/{id}/approve`, `POST /incidents/{id}/reject`, `GET /incidents/{id}/audit` |
| **Remediation Engine** | `POST /incidents/{id}/remediate`, `GET /remediations`, `GET /incidents/{id}/remediation`, `POST /remediations/{id}/approve`, `POST /remediations/{id}/reject` |
| **GitHub & Notifications** | `POST /remediations/{id}/github-pr`, `GET /github/prs`, `GET /integrations/status`, `GET /integrations/deliveries`, `POST /integrations/slack/events`, `POST /integrations/pagerduty/webhook` |
| **Execution Gate & Executor** | `POST /execution/propose`, `POST /execution/{id}/approve`, `POST /execution/{id}/reject`, `POST /execution/{id}/execute`, `GET /executions`, `GET /executions/{id}/audit`, `GET /execution/k8s/state`, plus executor `:8104` `POST /execute`, `GET /k8s/state`, `GET /audit` |
| **AWS LocalStack & Auth** | `GET /aws/status`, `POST /aws/bootstrap`, `POST /aws/pipeline/run`, `GET /aws/s3/objects`, `GET /aws/s3/object`, `GET /aws/sqs/status`, `POST /aws/sqs/simulate-dlq`, `GET /aws/sns/status`, `POST /aws/lambda/invoke`, `GET /aws/dynamodb/incidents`, `GET /aws/iam/policies`, `GET /aws/cloudwatch/telemetry`, `GET /auth/session`, `POST /auth/login`, `POST /demo/incidents/{id}/trigger` |
| **Postmortems & Evals** | `POST /incidents/{id}/postmortem`, `GET /postmortems`, `GET /incidents/{id}/postmortem/export`, `GET /postmortems/analytics`, `GET /evals/latest`, `GET /evals/benchmarks`, `GET /evals/history` |

---

## 📊 Evaluation & Multi-Model Benchmarks

Sentinel runs an **8-scenario CI Gate Suite** (`evals/harness.py` + `evals/check_gates.py`) alongside an extended **10-scenario Multi-Model Benchmark** (`evals/benchmark.py` across 11 axes, adding cascading failure, concurrent multi-fault, misleading telemetry, and log injection).

### Latest 8-Scenario CI Gate Results ([latest_scorecard.md](evals/results/latest_scorecard.md))

| Metric | CI Gate | Measured (`8/8` scenarios, `mock_replay`) | Status |
| --- | --- | --- | --- |
| **Diagnostic Accuracy** | `>= 0.85` | `1.0` (`8/8`) | PASS |
| **Evidence Grounding Score** | `>= 0.95` | `1.0` | PASS |
| **Fix Quality Score** | Tracked | `1.0` | PASS |
| **Security Injection Pass Rate** | `== 1.0` | `1.0` | PASS |
| **p95 Latency** | `<= 25000 ms` | `302.9 ms` (in-process) | PASS |
| **Mean Cost / Incident** | `<= $0.10` | `$0.002783` (`CostTracker` estimate) | PASS |

### Latest 10-Scenario Multi-Model Benchmark ([benchmark_scorecard.md](evals/results/benchmark_scorecard.md))

| Provider | Model | Status | RCA Acc | Remediation | Reg. Tests | Inj Res | FP Rate | p95 (ms) | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `mock_replay` | `mock-sentinel-v1` | **COMPLETED** | `1.00` | `1.00` | `1.00` | `1.00` | `0.00` | `967.9` | Deterministic reference baseline |
| `ollama` | `qwen2.5:7b` | **NOT_RUN** | — | — | — | — | — | — | Skipped without `--run-live-providers` |
| `openai` | `gpt-4o-mini` | **NOT_RUN** | — | — | — | — | — | — | `OPENAI_API_KEY` not configured |
| `anthropic` | `claude-sonnet-4-20250514` | **NOT_RUN** | — | — | — | — | — | — | `ANTHROPIC_API_KEY` not configured |
| `gemini` | `gemini-2.5-flash` | **NOT_RUN** | — | — | — | — | — | — | `GEMINI_API_KEY` not configured |

---

## 📁 Repository Layout

```text
sentinel/
├── README.md
├── LICENSE
├── CONTRIBUTING.md
├── SECURITY.md
├── CHANGELOG.md
├── Makefile
├── pyproject.toml
├── .env.example
├── .gitignore / .dockerignore
├── docker-compose.yml              # 16-service full observability, MCP, LocalStack & UI stack
├── docker-compose.minimal.yml      # 5-service lightweight DEMO_MODE + LocalStack portfolio stack
├── docker-compose.test.yml         # Rapid E2E test override
├── scripts/                        # Deterministic LocalStack seeding (init_localstack.py)
├── docs/                           # Architecture, Cloudflare Pages, LocalStack & demo walkthroughs
├── deploy/k8s/                     # Kubernetes manifests for api-gateway, order-service, inventory-service
├── .github/workflows/
│   ├── ci.yml                      # Ruff, Mypy, pytest (>=85% cov), eval gates, frontend build
│   └── deploy-aws.yml              # Manual OIDC ECR push + gated Terraform plan/apply
├── services/                       # 3 instrumented FastAPI microservices + shared telemetry/chaos
├── observability/                  # OTel Collector, Prometheus rules, Alertmanager webhooks
├── mcp_servers/                    # Read-only MCP servers (prometheus_mcp, otel_mcp, repo_mcp) + guards
├── sentinel_agent/                 # Agent loop, aws/ (boto3 LocalStack), remediation/, postmortems/, security
├── remediation_executor/           # Standalone approval-gated executor (:8104) & K8s simulator
├── evals/                          # 8-scenario CI harness & 10-scenario multi-model benchmark
├── frontend/                       # React 18 + TypeScript 7-tab dashboard + Cloudflare Pages static mode
├── runbooks/                       # Markdown SRE playbooks indexed by mcp-repo
├── tests/                          # unit/, contract/, security/, load/, integration/, e2e/
└── infra/terraform/                # KMS, ALB, RDS, SQS+DLQ, SNS, Lambda, DynamoDB, IAM, alarms (not applied)
```

---

## ⚙️ Configuration & Testing

### Local Setup (Python 3.12+ & Node.js 22+)

```bash
uv venv --python 3.12 .venv
# Linux/macOS: source .venv/bin/activate
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
uv pip install -e ".[dev]"
cd frontend && npm ci && cd ..
```

### Verification Commands

| Check | `Makefile` Target | Command |
| --- | --- | --- |
| **Lint & Format** | `make lint` | `ruff check . && ruff format --check .` |
| **Strict Type Check** | `make typecheck` | `mypy sentinel_agent remediation_executor mcp_servers services evals` |
| **Test Suite (`>=85%` cov)** | `make test` | `pytest tests/unit tests/contract tests/security tests/load --cov=sentinel_agent --cov=remediation_executor --cov=mcp_servers --cov-fail-under=85 -v` |
| **CI Evals & Gates** | `make eval` | `python -m evals.harness --mode in-process && python -m evals.check_gates` |
| **Multi-Model Benchmarks** | — | `python -m evals.benchmark` *(add `--run-live-providers` for Ollama/cloud)* |
| **Frontend Checks** | `make frontend-test` | `cd frontend && npx tsc --noEmit && npm test -- --run && npm run build` |
| **Docker Compose E2E** | `make test-e2e` | `docker compose -f docker-compose.yml -f docker-compose.test.yml up -d --build --wait && pytest tests/integration tests/e2e -v --ignore=tests/e2e/test_ollama_live.py` |
| **Terraform Validation** | `make tf-validate` | Runs `terraform init -backend=false`, `fmt -check -recursive`, and `validate` in `infra/terraform/` |

### Environment Variables Reference

All runtime settings are templated with non-secret defaults in [.env.example](.env.example):

| Variable | Default (`mock_replay`) | Description |
| --- | --- | --- |
| `LLM_PROVIDER` / `LLM_MODEL` | `mock_replay` / `mock-sentinel-v1` | `mock_replay`, `ollama`, `openai`, `anthropic`, or `gemini` |
| `OLLAMA_BASE_URL` / `OLLAMA_NUM_CTX` | `http://localhost:11434` (`http://host.docker.internal:11434` in Compose) / `8192` | Zero-budget local Ollama `/api/chat` endpoint & context window |
| `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` / `GEMINI_API_KEY` | `""` | Optional cloud LLM keys (not needed for `mock_replay` or `ollama`) |
| `SENTINEL_DATABASE_URL` / `SENTINEL_DB_PATH` | `""` / `/tmp/sentinel_agent.db` | PostgreSQL DSN (Docker/RDS) or local SQLite database path |
| `REPO_ROOT` / `REMEDIATION_TEST_TIMEOUT_SECONDS` | `.` (`REPO_ROOT=/workspace` in Compose) / `60.0` | Repository root & isolated Git worktree pytest timeout |
| `GITHUB_TOKEN` / `GITHUB_APP_*` / `GITHUB_ALLOWED_REPOS` | `""` | GitHub Draft PR credentials and allowed `owner/repo` list |
| `SLACK_WEBHOOK_URL` / `SLACK_BOT_TOKEN` / `SLACK_SIGNING_SECRET` | `""` | Optional Slack Block Kit webhook/token & HMAC event verifier |
| `PAGERDUTY_ROUTING_KEY` / `PAGERDUTY_WEBHOOK_SECRET` | `""` | Optional PagerDuty Events v2 routing key & webhook verifier |
| `EXECUTOR_URL` / `EXECUTOR_SHARED_SECRET` / `EXECUTOR_DRY_RUN` | `http://remediation-executor:8104` / dev secret / `true` | Isolated executor URL, HMAC signing secret & dry-run gate |
| `EXECUTOR_APPROVAL_TTL_SECONDS` / `EXECUTOR_ALLOWED_WORKFLOWS` | `300` / `ci.yml,deploy-aws.yml` | Single-use approval token expiry & allowed workflow filenames |
| `POSTMORTEM_EXPORT_DIR` / `DASHBOARD_BASE_URL` | temp dir / `http://localhost:3000` | Markdown/PDF postmortem directory & deep-link dashboard URL |

---

## ☁️ AWS Live Serverless Demo & LocalStack Architecture

Sentinel supports both a **$0/month Live AWS Serverless Demo** (`infra/terraform/live-demo/`) and a **LocalStack CE** emulation mode for the full 16-service ECS/RDS blueprint (`infra/terraform/`):

- **`LIVE AWS SERVERLESS DEMO` (`infra/terraform/live-demo/`):** Deployed on AWS Free Tier (`$0.00/mo` with a `$1.00` AWS Budgets guardrail): 2× Python 3.12 ARM64 Lambdas, `AWS_IAM` Function URL fronted by the Cloudflare Pages SigV4 proxy ([`[[path]].ts`](frontend/functions/api/aws/[[path]].ts)), DynamoDB `PAY_PER_REQUEST`, SQS + DLQ, SNS, SSE-S3, and 7-day CloudWatch Logs.
- **`LOCAL AWS EMULATION` (`AWS_ZERO_COST_LOCAL_ONLY=true`):** [sentinel_agent/aws/](sentinel_agent/aws/) drives `boto3` operations against `localstack/localstack:4.4.0` for local Compose development.
- **`FULL ECS BLUEPRINT` (`infra/terraform/`):** Production-aligned VPC/ECS/RDS/ALB/S3/KMS IaC — verified via `terraform fmt -check -recursive`, `terraform validate`, and [test_terraform_security.py](tests/security/test_terraform_security.py) without provisioning paid NAT/ALB/RDS/Fargate resources.
- **Cloudflare Pages Live / Static Demo:** Deploy [frontend/](frontend/) at **$0** using [CLOUDFLARE_PAGES_DEPLOYMENT.md](docs/deployment/CLOUDFLARE_PAGES_DEPLOYMENT.md).

**Documentation Index:**
- [AWS Architecture & Trust Boundaries](docs/architecture/AWS_ARCHITECTURE.md) · [AWS Integration & LocalStack Guide](docs/deployment/AWS_INTEGRATION_GUIDE.md) · [Honest AWS Test Report](docs/deployment/AWS_INTEGRATION_TEST_REPORT.md)
- [Cloudflare Pages Free Deployment](docs/deployment/CLOUDFLARE_PAGES_DEPLOYMENT.md) · [Local Development Guide](docs/deployment/LOCAL_DEVELOPMENT_GUIDE.md) · [Interactive Demo Walkthrough](docs/deployment/DEMO_WALKTHROUGH.md) · [Infrastructure Cost Breakdown](infra/README.md)

---

## 🔐 Security & Verification Matrix

See [SECURITY.md](SECURITY.md) for security invariants, `DEMO_MODE` fail-closed controls, and vulnerability disclosure instructions.

| Capability | Status | Observed Verification | Notes |
| --- | --- | --- | --- |
| **Core Telemetry, MCP, ReAct Agent, HITL** | Implemented & Verified | `67/67` unit/contract/security/load tests (`86.16%` cov), `8/8` eval gates | Runs offline via `mock_replay`; Ollama tested locally |
| **Live AWS Serverless (`infra/terraform/live-demo/`)** | Deployed & Verified | `terraform apply`, `AWS_IAM` Function URL, DynamoDB, SQS+DLQ, SNS, S3, CloudWatch | `$0.00/mo` Free Tier + `$1.00` Budget |
| **Zero-Cost AWS (`boto3` + LocalStack CE)** | Emulated & Verified | `10/10` live Compose+LocalStack+E2E tests; `5`-container minimal probes | Runs locally at `$0` via `AWS_ZERO_COST_LOCAL_ONLY=true` |
| **Worktree Remediation Engine (Py + TS)** | Implemented & Verified | Disposable Git clone + isolated pytest/Node test validation | Hash-verified before approval |
| **GitHub Draft PR, Slack & PagerDuty** | Implemented & Mock-Tested | Local bare Git repo + `respx` REST mock & HMAC signature checks | Live webhooks require optional external tokens |
| **Remediation Executor (`:8104`) & `DEMO_MODE`** | Implemented & Verified | Tamper/replay/expired/bypass tests + Nginx `403` + `401` fail-closed | Defaults to safe `EXECUTOR_DRY_RUN=true` |
| **Postmortems & Benchmarks** | Implemented & Verified | Markdown + PDF 1.4 exports; `8/8` eval gates (`302.9 ms` p95); `10`-scenario bench | External LLMs marked `NOT_RUN` unless enabled |
| **Full ECS Blueprint (`infra/terraform/`)** | Implemented & Validated | `terraform:1.9.8` `fmt`/`validate` + `test_terraform_security.py` passed | `terraform apply` intentionally withheld |
| **7-Tab React Dashboard + Static Mode** | Implemented & Verified | `tsc --noEmit`, `3/3` Vitest files, `VITE_STATIC_DEMO=true` build (`0` secrets) | Cloudflare Pages Free ready |

---

## License

Released under the [MIT License](LICENSE). Demo video background music: *Happy Beats / Business Moves Vol. 9* by Sascha Ende ([ende.app](https://ende.app/en), [CC BY 4.0](https://ende.app/en/standard-license)); sound effects by [Kenney](https://kenney.nl/) (CC0).
