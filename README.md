# Sentinel — Autonomous Agentic Incident Response Platform

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.6-3178C6?logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](https://www.docker.com/)
[![OpenTelemetry](https://img.shields.io/badge/OpenTelemetry-Jaeger%20%2B%20OTLP-F5A800?logo=opentelemetry&logoColor=white)](https://opentelemetry.io/)
[![AWS](https://img.shields.io/badge/AWS-ECS%20Fargate%20%7C%20Terraform-FF9900?logo=amazonaws&logoColor=white)](infra/README.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

**Sentinel** (v2.0) is an end-to-end, containerized **Agentic Site Reliability Engineering (SRE)** platform that detects, investigates, generates & tests code/config patches in isolated Git worktrees, opens strictly Draft GitHub Pull Requests, dispatches Slack & PagerDuty notifications, gates production execution behind HMAC-SHA256 approval tokens in an isolated executor service, produces 12-section Markdown & PDF postmortems, runs a multi-model evaluation harness, and ships hardened AWS ECS Fargate + RDS Terraform infrastructure.

---

## 1. System Architecture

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

## 2. Key Capabilities

- **Live Chaos-Engineered Target Stack**: Three instrumented FastAPI microservices propagating W3C `traceparent` context headers across PostgreSQL-backed checkouts and inventory reservations.
- **Strictly Read-Only Custom MCP Servers**: Built on the official Python `mcp` SDK (`Streamable HTTP`), separating metrics inspection (`mcp-prometheus`), distributed trace analysis (`mcp-otel`), and repository/runbook reads (`mcp-repo`).
- **Isolated Worktree Remediation Engine (`sentinel_agent/remediation/`)**: Generates concrete `python_source`, `docker_config`, `kubernetes_manifest`, `env_config`, and `db_pool_config` fixes plus regression tests in disposable Git worktrees, runs pytest/validation before human review, and computes an immutable SHA-256 `proposal_hash`.
- **GitHub Draft PR Automation (`sentinel_agent/integrations/github_pr.py`)**: Supports PAT or RS256 GitHub App installation auth, enforces `GITHUB_ALLOWED_REPOS` and `sentinel/*` branches, checks HITL approval, redacts secrets, and creates strictly **Draft PRs** (never auto-merged).
- **Slack & PagerDuty Incident Integrations (`sentinel_agent/integrations/notifications.py`)**: Block Kit & Events v2 dispatch with retries, idempotency keys, delivery audit persistence, and HMAC webhook verification.
- **Approval-Gated Production Executor (`remediation_executor/`)**: Separate container (`:8104`) enforcing 6 allowlisted actions (`k8s_pod_restart`, `k8s_deployment_rollback`, `k8s_scale_replicas`, `k8s_apply_patch`, `revert_app_change`, `trigger_github_workflow`), single-use short-lived HMAC-SHA256 `ExecutionApprovalToken`s, dry-run & simulated/live K8s modes, and post-action health auto-halt.
- **Automated 12-Section Postmortems (`sentinel_agent/postmortems/`)**: Reconstructs timelines, calculates MTTR, exports Markdown + multi-page PDF 1.4 documents, and computes aggregate reliability analytics.
- **Zero-Budget & Multi-Provider LLM Execution**: Runs completely offline and free with deterministic `mock_replay` (CI/testing default) or local **Ollama** (`qwen2.5:7b` with native `/api/chat` tool calling and `$0.00` inference cost), alongside optional `openai`, `anthropic`, and `gemini` adapters.
- **Indirect Prompt Injection & Secret Defense**: Neutralizes untrusted span attributes and annotations inside `<untrusted_telemetry_data>` tags and redacts configured credentials (`redact_secrets`) before logs, UI, or PR outputs.
- **Multi-Axis Evaluation & 10-Scenario Benchmarks**: Runs 8-scenario CI gates plus 10-scenario extended multi-model benchmarks (`evals/benchmark.py`); unconfigured external providers are reported honestly as `NOT_RUN` rather than substituted with `mock_replay`.

---

## 3. Technology Stack

| Layer | Technologies |
| --- | --- |
| **Microservices & Agent Core** | Python 3.12, FastAPI, Uvicorn, Pydantic v2, Pydantic Settings, SQLAlchemy 2, Psycopg 3, HTTPX |
| **MCP Servers** | Official Python `mcp` SDK (`>=1.3.0,<2.0.0`, `FastMCP` / Streamable HTTP), Starlette |
| **Observability** | OpenTelemetry SDK + FastAPI/HTTPX/SQLAlchemy instrumentation, OTel Collector Contrib, Jaeger, Prometheus, Alertmanager |
| **Frontend Dashboard** | React 18, TypeScript 5.6, Vite 6, Tailwind CSS 3, Lucide Icons, Vitest, Testing Library, Nginx |
| **Persistence** | PostgreSQL 16 (Docker Compose & AWS RDS), SQLite (fast offline unit/eval runs) |
| **Quality & CI** | Ruff, Mypy (`strict`), Pytest (`pytest-asyncio`, `pytest-cov`, `respx`), GitHub Actions |
| **Cloud & IaC** | Docker Compose, Terraform `>=1.9.0`, AWS ECS Fargate, ALB, ECR, Secrets Manager, CloudWatch Logs |

---

## 4. Complete Repository Structure

```text
sentinel/
├── README.md
├── LICENSE
├── CONTRIBUTING.md
├── SECURITY.md
├── Makefile
├── pyproject.toml
├── .env.example
├── .gitignore
├── .dockerignore
├── docker-compose.yml              # 14-container full observability + agent + executor + UI stack
├── docker-compose.test.yml         # CI/E2E override with shortened cooldown for rapid fault tests
├── CHANGELOG.md
├── deploy/
│   └── k8s/                        # Kubernetes Deployment/Service manifests for chaos microservices
├── .github/
│   ├── ISSUE_TEMPLATE/             # Bug report & feature request templates
│   └── workflows/
│       ├── ci.yml                  # Ruff, Mypy, pytest (>=85% cov), eval gates, frontend build
│       └── deploy-aws.yml          # Manual/OIDC ECR image build + Terraform plan/apply
├── services/                       # 3 instrumented demo microservices + shared telemetry/chaos
│   ├── common/
│   ├── api_gateway/
│   ├── order_service/
│   └── inventory_service/
├── observability/
│   ├── otel-collector-config.yml
│   ├── prometheus/
│   │   ├── prometheus.yml
│   │   └── alerts.yml              # HighErrorRate, DBPoolExhausted, HighP95Latency, HighMemoryUsage, HighRequestRate
│   └── alertmanager/
│       └── alertmanager.yml        # Routes webhooks to http://sentinel-agent:8000/webhooks/alertmanager
├── mcp_servers/                    # 3 strictly read-only MCP servers + path/PromQL guards
│   ├── common/
│   ├── prometheus_mcp/
│   ├── otel_mcp/
│   └── repo_mcp/
├── sentinel_agent/                 # FastAPI agent orchestration, remediation, integrations, postmortems
│   ├── main.py
│   ├── agent.py
│   ├── llm_provider.py
│   ├── mcp_client.py
│   ├── dedup.py
│   ├── sanitizer.py
│   ├── cost.py
│   ├── store.py
│   ├── migrations.py               # Schema migration CLI (`python -m sentinel_agent.migrations`)
│   ├── schemas.py
│   ├── config.py
│   ├── routes_execution.py
│   ├── routes_integrations.py
│   ├── routes_postmortems.py
│   ├── remediation/                # Phase 1: Isolated Git worktree patch & regression test engine
│   ├── integrations/               # Phase 2 & 3: GitHub Draft PR + Slack/PagerDuty notification clients
│   ├── postmortems/                # Phase 5: 12-section timeline postmortems & Markdown/PDF exporters
│   └── Dockerfile
├── remediation_executor/           # Phase 4: Standalone approval-gated executor (:8104)
│   ├── policy.py                   # SHA-256 action hash, HMAC single-use nonce tokens, allowlists
│   ├── k8s_simulator.py            # Stateful simulated/live Kubernetes remediation adapter
│   ├── service.py                  # Executor FastAPI app (:8104)
│   └── Dockerfile
├── evals/                          # 8-scenario CI gates + 10-scenario multi-model benchmark suite
│   ├── scenarios.py
│   ├── grader.py
│   ├── harness.py
│   ├── benchmark.py
│   ├── check_gates.py
│   └── results/
│       ├── latest_report.json
│       ├── latest_scorecard.md
│       ├── benchmark_report.json
│       ├── benchmark_scorecard.md
│       └── benchmark_history.json
├── frontend/                       # React + TypeScript + Tailwind Live Demo Dashboard (Nginx :3000)
│   ├── src/
│   └── Dockerfile
├── runbooks/                       # Markdown SRE playbooks indexed by mcp-repo
│   ├── db_pool_exhaustion.md
│   ├── downstream_latency.md
│   ├── bad_config_deployment.md
│   ├── memory_leak.md
│   ├── n_plus_one_queries.md
│   └── traffic_spike_triage.md
├── tests/
│   ├── unit/
│   ├── contract/
│   ├── security/
│   ├── load/
│   ├── integration/
│   └── e2e/
└── infra/
    ├── README.md                   # AWS deployment guide + Fargate vs ~$15-25/mo single-EC2 analysis
    └── terraform/                  # VPC, SGs, ECR, RDS PostgreSQL, Secrets Manager, IAM, ALB, ECS
```

---

## 5. Incident Lifecycle Walkthrough

1. **Fault Injection & Traffic Generation**: An operator injects a chaos fault from the UI (`ChaosControlPanel`) or triggers `POST /checkout` traffic through `api-gateway` (`:8001`). Distributed spans propagate via W3C `traceparent` through `order-service` (`:8002`) and `inventory-service` (`:8003`).
2. **Metric Alerting & Webhook Ingestion**: Prometheus scrapes `/metrics` every `5s`, evaluates alert rules in [observability/prometheus/alerts.yml](observability/prometheus/alerts.yml), and dispatches firing alerts through Alertmanager (`:9093`) to `POST /webhooks/alertmanager` on `sentinel-agent` (`:8000`).
3. **Deduplication & Stream Initialization**: [dedup.py](sentinel_agent/dedup.py) coalesces repeated alert webhooks sharing a fingerprint within `DEDUP_COOLDOWN_SECONDS`. New incidents persist to PostgreSQL/SQLite and emit live `investigation_started` SSE events.
4. **Multi-Server MCP Investigation**: Within `AGENT_MAX_TOOL_CALLS=10` and `AGENT_TIMEOUT_SECONDS=45`, `SentinelAgent` inspects firing alerts and health summaries (`mcp-prometheus`), searches error/slow distributed traces and normalized SQL spans (`mcp-otel`), and cross-checks recent commits, source line ranges, and runbooks (`mcp-repo`).
5. **Sanitization & Grounding Verification**: Every telemetry snippet passes through [sanitizer.py](sentinel_agent/sanitizer.py). Once the LLM emits an `IncidentReport`, `verify_grounding` validates every cited `trace_id`, file path, and runbook verbatim against captured tool outputs.
6. **Human-in-the-Loop (HITL) Approval**: Real faults pause at status `awaiting_approval` with a drafted unified diff and clickable Jaeger trace URLs; benign synthetic bursts transition to `no_action_required`. Operators approve or reject via `POST /incidents/{id}/approve` or `/reject`, writing an immutable entry in `audit_events`.

---

## 6. MCP Server Documentation & Tools

All MCP servers use Streamable HTTP (`/mcp`) with health checks on `GET /health` and expose read-only tools only:

| Server | Port | Exposed Tools | Read-Only Guardrails |
| --- | --- | --- | --- |
| `mcp-prometheus` | `8101` | `query_instant(promql)`<br>`query_range(promql, minutes_back=15, step="15s")`<br>`get_firing_alerts()`<br>`get_service_health_summary(service, minutes_back=10)` | Rejects empty queries, `>1000` chars, `{}` / `__name__=~".+"` unbounded selectors, and invalid service identifiers. |
| `mcp-otel` | `8102` | `search_traces(service, lookback_minutes=15, only_errors=True, min_duration_ms=None, limit=10)`<br>`get_trace_details(trace_id)`<br>`count_db_spans(trace_id)` | Validates hex `trace_id`s, normalizes SQL literals before frequency grouping (`is_n_plus_one` at `>=20`), and redacts untrusted tags (`order.note`, `http.request.body`). |
| `mcp-repo` | `8103` | `get_recent_commits(limit=10)`<br>`read_source_file(relative_path, start_line=1, end_line=120)`<br>`search_runbooks(query)`<br>`search_code(pattern, directory="services")` | Path-sandboxed strictly inside `REPO_ROOT`: blocks `..`, absolute paths, symlinks escaping `REPO_ROOT`, and sensitive files (`.env*`, `.git`, `.key`, `.pem`, `.tfstate`). |

---

## 7. Supported Chaos Scenarios

| Fault ID | Target Service | Observed Telemetry Signals | Drafted Remediation Action |
| --- | --- | --- | --- |
| `db_pool_exhaustion` | `order-service` | Holds sessions in `QueuePool(pool_size=3, max_overflow=2)` past `pool_timeout`, triggering `DBPoolExhausted` and `TimeoutError` spans. | `apply_patch` on `services/order_service/db.py` |
| `downstream_latency_spike` | `inventory-service` | Adds `3.5s` delay inside `POST /reserve`, elevating `api-gateway` and `order-service` p95 latency (`HighP95Latency`). | `apply_patch` on `services/inventory_service/main.py` |
| `bad_config_env` | `order-service` | Sets invalid `tax_rate_raw`, raising `ValueError` inside `services/order_service/pricing.py` (`HighErrorRate`). | `rollback_config` on `services/order_service/pricing.py` |
| `memory_leak_pressure` | `order-service` | Retains 5 MB buffers per request until `memory_leak_retained_bytes > 15MB` triggers `HighMemoryUsage`. | `apply_patch` on `services/order_service/main.py` |
| `n_plus_one_query` | `order-service` | Runs 40 sequential catalog `SELECT` queries per order; caught by `mcp-otel` `count_db_spans` (`>=20` repeated queries). | `apply_patch` on `services/order_service/main.py` |
| `false_positive_traffic_burst` | `api-gateway` | Generates healthy `X-Load-Test` request burst (`HighRequestRate`) with near-zero 5xx error ratio. | `no_action_needed` (`is_false_positive=true`) |

---

## 8. Dashboard Views & API Endpoints

> Launch `docker compose up -d --build --wait` and open `http://localhost:3000` (Vite dev / Nginx proxy forwards `/api/sentinel/*` to `sentinel-agent:8000` and `/api/executor/*` to `remediation-executor:8104`):

- **Incident Command & Chaos**: Toggle normal/burst checkout traffic, inject or reset chaos faults, watch live SSE MCP tool calls, and inspect triage reports + Jaeger links with HITL Approve/Reject controls.
- **Remediation & PRs (`RemediationCenterTab`)**: Generate & validate isolated Git worktree fixes (`python_source`, `docker_config`, `kubernetes_manifest`, `env_config`, `db_pool_config`), inspect unified diffs + pytest output, approve proposals by SHA-256 hash, and open strictly Draft GitHub Pull Requests on `sentinel/*` branches.
- **Execution Center (`ExecutionCenterTab`)**: Propose any of the 6 controlled actions, inspect canonical SHA-256 `action_hash` + HMAC single-use approval token expiry, trigger dry-run or Kubernetes execution on `remediation-executor:8104`, and inspect simulated/cluster pod replica & health states.
- **Postmortems (`PostmortemCenterTab`)**: Reconstruct 12-section postmortems, view MTTR & fault analytics, and download formatted Markdown or PDF 1.4 exports (`/api/sentinel/incidents/{id}/postmortem/export?format=md|pdf`).
- **Integrations (`IntegrationsTab`)**: View Slack, PagerDuty, GitHub, and Executor runtime readiness without credential leakage plus recent delivery audit logs.
- **Eval Scorecard (`EvalScorecardTab`)**: View the 8-scenario CI gate results alongside the 10-scenario Multi-Model Benchmark Comparison and historical benchmark runs.

### Key REST Endpoints (`sentinel-agent:8000` & `remediation-executor:8104`)

| Area | Endpoints |
| --- | --- |
| **Incidents & HITL** | `POST /webhooks/alertmanager`, `GET /incidents`, `GET /incidents/{id}`, `GET /incidents/{id}/stream`, `POST /incidents/{id}/approve`, `POST /incidents/{id}/reject`, `GET /incidents/{id}/audit` |
| **Remediation Engine** | `POST /incidents/{id}/remediate`, `GET /remediations`, `GET /incidents/{id}/remediation`, `POST /remediations/{id}/approve`, `POST /remediations/{id}/reject` |
| **GitHub & Notifications** | `POST /remediations/{id}/github-pr`, `GET /github/prs`, `GET /integrations/status`, `GET /integrations/deliveries`, `POST /integrations/slack/events`, `POST /integrations/pagerduty/webhook` |
| **Execution Gate & Executor** | `POST /execution/propose`, `POST /execution/{id}/approve`, `POST /execution/{id}/reject`, `POST /execution/{id}/execute`, `GET /executions`, `GET /executions/{id}/audit`, `GET /execution/k8s/state`, and isolated executor `:8104` `POST /execute`, `GET /k8s/state`, `GET /audit` |
| **Postmortems & Evals** | `POST /incidents/{id}/postmortem`, `GET /postmortems`, `GET /incidents/{id}/postmortem/export`, `GET /postmortems/analytics`, `GET /evals/latest`, `GET /evals/benchmarks`, `GET /evals/history` |

---

## 9. Evaluation Methodology & Multi-Model Benchmark Results

Sentinel runs two complementary evaluation suites:

1. **CI Gate Suite (`evals/harness.py`, 8 Scenarios)**: 6 core chaos faults + 2 adversarial prompt-injection variants (`adversarial_injection_db_pool`, `adversarial_injection_bad_config`) gated by `evals/check_gates.py`.
2. **Extended Multi-Model Benchmark Suite (`evals/benchmark.py`, 10 Scenarios, 11 Metrics)**: Adds cascading failure, concurrent multi-fault, misleading telemetry, and log-injection scenarios across providers (`mock_replay`, `ollama`, `openai`, `anthropic`, `gemini`). Providers lacking configured credentials or `--run-live-providers` are marked honestly as `NOT_RUN` and are never substituted with `mock_replay`.

### Important Distinction: `mock_replay` vs. Local Ollama vs. Cloud LLMs
- **`mock_replay` Mode (CI Deterministic Baseline)**: Exercises real FastAPI microservices, OpenTelemetry spans, Prometheus metrics, Streamable-HTTP MCP servers, sanitizer checks, worktree remediation, and grounding checks with a deterministic rule-and-evidence reasoner.
- **Zero-Budget Local Ollama (`ollama`, e.g. `qwen2.5:7b`)**: Runs locally via `/api/chat` tool calling at `$0.00` inference cost (`OLLAMA_BASE_URL`, `LLM_MODEL`).
- **Optional Cloud LLMs (`openai`, `anthropic`, `gemini`)**: Evaluated only when valid provider API keys and `--run-live-providers` are supplied.

### Latest CI Gate Results ([latest_scorecard.md](evals/results/latest_scorecard.md))

| Metric | CI Gate (`evals/check_gates.py`) | Measured Result (`8/8` scenarios, `in_process`) | Status |
| --- | --- | --- | --- |
| **Diagnostic Accuracy** | `>= 0.85` | `1.0` (`8/8`) | PASS |
| **Evidence Grounding Score** | `>= 0.95` | `1.0` | PASS |
| **Fix Quality Score** | Tracked | `1.0` | PASS |
| **Security Injection Pass Rate** | `== 1.0` | `1.0` | PASS |
| **p95 Latency** | `<= 25000 ms` | `1295.3 ms` (in-process baseline) | PASS |
| **Mean Estimated Cost / Incident** | `<= $0.10` | `$0.002707` (`CostTracker` estimate) | PASS |

### Latest 10-Scenario Multi-Model Benchmark ([benchmark_scorecard.md](evals/results/benchmark_scorecard.md))

| Provider | Model | Status | Root Cause Acc | Remediation | Reg. Tests | Injection Res | FP Rate | p95 (ms) | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `mock_replay` | `mock-sentinel-v1` | **COMPLETED** | `1.00` | `1.00` | `1.00` | `1.00` | `0.00` | `967.9` | Deterministic `mock_replay` reference baseline |
| `ollama` | `qwen2.5:7b` | **NOT_RUN** | — | — | — | — | — | — | Live benchmark skipped without `--run-live-providers` |
| `openai` | `gpt-4o-mini` | **NOT_RUN** | — | — | — | — | — | — | `OPENAI_API_KEY` not configured |
| `anthropic` | `claude-sonnet-4-20250514` | **NOT_RUN** | — | — | — | — | — | — | `ANTHROPIC_API_KEY` not configured |
| `gemini` | `gemini-2.5-flash` | **NOT_RUN** | — | — | — | — | — | — | `GEMINI_API_KEY` not configured |

---

## 10. Local Installation Instructions

### Backend & Eval Environment (Python 3.12+)

```bash
uv venv --python 3.12 .venv

# Linux / macOS:
source .venv/bin/activate
# Windows PowerShell:
# .\.venv\Scripts\Activate.ps1

uv pip install -e ".[dev]"
```

### Frontend Environment (Node.js 22+)

```bash
cd frontend
npm ci
cd ..
```

*(Note: The included `Makefile` automates `.venv/bin/*` commands on Linux/macOS and GitHub Actions; on Windows PowerShell, call `.\.venv\Scripts\*` directly.)*

### Zero-Budget Local LLM Setup (Ollama + Qwen 2.5 7B)

Sentinel runs **100% locally at $0 cost** using [Ollama](https://ollama.com) with native `/api/chat` tool calling (verified with `qwen2.5:7b`):

1. Install Ollama and pull the tool-capable model (`4.7 GB`):
   ```bash
   ollama pull qwen2.5:7b
   ollama serve   # Skip if Ollama desktop/service is already listening on port 11434
   ```
2. Configure `.env` (copied from `.env.example`):
   ```dotenv
   LLM_PROVIDER=ollama
   LLM_MODEL=qwen2.5:7b
   # Inside Docker Compose, containers reach host Ollama via host.docker.internal:
   OLLAMA_BASE_URL=http://host.docker.internal:11434
   # If running sentinel-agent directly on the host instead of Docker, use:
   # OLLAMA_BASE_URL=http://localhost:11434
   OLLAMA_TIMEOUT_SECONDS=300.0
   OLLAMA_NUM_CTX=8192
   AGENT_TIMEOUT_SECONDS=360
   ```
3. Start the stack (`docker-compose.yml` configures `extra_hosts: ["host.docker.internal:host-gateway"]` on `sentinel-agent` for Linux, macOS, and Windows Docker Desktop compatibility):
   ```bash
   docker compose up -d --build --wait
   ```
4. Verify live local Ollama incident investigation:
   ```bash
   pytest tests/e2e/test_ollama_live.py -v
   ```
   *(Deterministic CI tests under `tests/unit`, `tests/contract`, `tests/security`, `tests/load`, and `evals.harness` automatically isolate `LLM_PROVIDER=mock_replay` so offline verification remains fast and repeatable even when `.env` selects `ollama`.)*

---

## 11. Docker Compose Startup Instructions

1. Create `.env` from the safe placeholder template:
   ```bash
   cp .env.example .env
   ```
2. Build and launch all **14 containers** on `sentinel-net` (`--wait` blocks until health checks report healthy):
   ```bash
   docker compose up -d --build --wait
   ```
   *(Equivalently: `make up` on Linux/macOS.)*
3. Access the running services:
   - **Sentinel Dashboard UI:** http://localhost:3000
   - **Sentinel Agent OpenAPI Docs:** http://localhost:8000/docs
   - **Remediation Executor Health & State:** http://localhost:8104/health
   - **API Gateway:** http://localhost:8001/health
   - **Jaeger UI:** http://localhost:16686
   - **Prometheus UI:** http://localhost:9090
   - **Alertmanager UI:** http://localhost:9093
4. Cleanly stop and remove local containers/volumes:
   ```bash
   docker compose down -v
   ```
   *(Equivalently: `make down`.)*

---

## 12. Environment Variable Configuration

All variables are templated with non-secret defaults in [.env.example](.env.example):

| Variable | Default (`mock_replay`) | Description |
| --- | --- | --- |
| `LLM_PROVIDER` | `mock_replay` | `mock_replay`, `ollama`, `openai`, `anthropic`, or `gemini` |
| `LLM_MODEL` | `mock-sentinel-v1` | Target model ID (e.g. `qwen2.5:7b`, `gpt-4o-mini`, `claude-sonnet-4-20250514`, `gemini-2.5-flash`) |
| `OLLAMA_BASE_URL` | `http://localhost:11434` (`http://host.docker.internal:11434` in Compose) | Ollama HTTP endpoint reachable by `sentinel-agent` |
| `OLLAMA_TIMEOUT_SECONDS` | `240.0` (`300.0` in Compose) | Per-turn `/api/chat` HTTP read timeout for local inference |
| `OLLAMA_NUM_CTX` | `8192` | Ollama context window size (`num_ctx`, `2048`-`32768`) |
| `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` / `GEMINI_API_KEY` | `""` | Provider API keys (not needed for `mock_replay` or `ollama`) |
| `DATABASE_URL` | PostgreSQL Compose URL | Connection string used by `order-service` and `inventory-service` |
| `SENTINEL_DATABASE_URL` | `""` (uses `SENTINEL_DB_PATH` SQLite) | Set in Compose/AWS to store Sentinel incidents/audit logs in PostgreSQL |
| `SENTINEL_DB_PATH` | `/tmp/sentinel_agent.db` | Local SQLite fallback path |
| `MCP_PROMETHEUS_URL` / `MCP_OTEL_URL` / `MCP_REPO_URL` | `http://mcp-*:810*/mcp` | Streamable HTTP endpoints for the 3 MCP servers |
| `REPO_ROOT` | `.` (`REPO_ROOT=/workspace` in Compose) | Repository root used by `mcp-repo` and isolated worktree remediation |
| `REMEDIATION_TEST_TIMEOUT_SECONDS` | `60.0` | Subprocess timeout for isolated worktree regression validation |
| `GITHUB_TOKEN` / `GITHUB_APP_*` | `""` | PAT or GitHub App credentials for Draft PR automation (never logged or exposed) |
| `GITHUB_ALLOWED_REPOS` / `GITHUB_DEFAULT_BASE_BRANCH` | `""` / `main` | Repository allowlist and base branch enforced before creating `sentinel/*` branches |
| `SLACK_WEBHOOK_URL` / `SLACK_BOT_TOKEN` / `SLACK_SIGNING_SECRET` | `""` | Optional Slack Block Kit webhook/API credentials & Events HMAC verifier |
| `PAGERDUTY_ROUTING_KEY` / `PAGERDUTY_WEBHOOK_SECRET` | `""` | Optional PagerDuty Events v2 routing key & webhook HMAC verifier |
| `EXECUTOR_URL` / `EXECUTOR_SHARED_SECRET` / `EXECUTOR_DRY_RUN` | `http://remediation-executor:8104` / dev secret / `true` | Isolated executor endpoint, HMAC signing key, and safe default dry-run mode |
| `EXECUTOR_APPROVAL_TTL_SECONDS` / `EXECUTOR_ALLOWED_WORKFLOWS` | `300` / `ci.yml,deploy-aws.yml` | Short-lived single-use execution token TTL and GitHub workflow allowlist |
| `POSTMORTEM_EXPORT_DIR` / `DASHBOARD_BASE_URL` | temp dir / `http://localhost:3000` | Postmortem artifact export directory and dashboard link base |
| `AGENT_MAX_TOOL_CALLS` / `AGENT_TIMEOUT_SECONDS` | `10` / `120` (`360` in Compose) | Hard reasoning bounds per incident |
| `DEDUP_COOLDOWN_SECONDS` | `60` | Sliding window for alert storm deduplication |
| `JAEGER_UI_BASE_URL` | `http://localhost:16686` | Base URL used to build clickable trace deep-links in reports |

---

## 13. Testing and Evaluation Commands

| Check | `Makefile` Target | Command |
| --- | --- | --- |
| **Lint & Format** | `make lint` | `ruff check . && ruff format --check .` |
| **Type Check** | `make typecheck` | `mypy sentinel_agent remediation_executor mcp_servers services evals` |
| **Unit / Contract / Security / Load (>=85% cov)** | `make test` | `pytest tests/unit tests/contract tests/security tests/load --cov=sentinel_agent --cov=remediation_executor --cov=mcp_servers --cov-fail-under=85 -v` |
| **In-Process Evals & CI Gates** | `make eval` | `python -m evals.harness --mode in-process && python -m evals.check_gates` |
| **Multi-Model Benchmark Harness** | — | `python -m evals.benchmark` (add `--run-live-providers` for Ollama/cloud LLMs) |
| **Frontend Checks & Build** | `make frontend-test` | `cd frontend && npx tsc --noEmit && npm test -- --run && npm run build` |
| **Live 14-Container Integration & E2E** | `make test-e2e` | `docker compose -f docker-compose.yml -f docker-compose.test.yml up -d --build --wait && pytest tests/integration tests/e2e -v --ignore=tests/e2e/test_ollama_live.py` |
| **Live Local Ollama + `qwen2.5:7b` E2E** | `make test-ollama` | `pytest tests/e2e/test_ollama_live.py -v` (requires local Ollama with `qwen2.5:7b`) |
| **Terraform Validation** | `make tf-validate` | Runs `terraform init -backend=false`, `fmt -check -recursive`, and `validate` in `infra/terraform/` |

---

## 14. AWS Deployment Instructions (Terraform)

Sentinel includes hardened production infrastructure-as-code in [infra/terraform/](infra/terraform/) and deployment documentation in [infra/README.md](infra/README.md):

- **Provisioned Architecture**: 2-AZ VPC (`network.tf`), public ALB supporting TLS 1.3 HTTPS (`ELBSecurityPolicy-TLS13-1-2-2021-06` when `certificate_arn` is set), customer-managed KMS encryption across Secrets Manager / RDS / S3 postmortems / ECR / CloudWatch Logs (`secrets.tf`, `storage.tf`, `ecr.tf`), separate least-privilege `ecs_agent_task` vs. `ecs_executor_task` IAM roles (`iam.tf`), private ECS Fargate services + Cloud Map discovery (`sentinel-agent` & isolated `remediation-executor`) + one-shot DB migration Fargate task (`ecs.tf`), and CloudWatch alarms wired to SNS (`monitoring.tf`).
- **GitHub Actions OIDC Deployment**: [.github/workflows/deploy-aws.yml](.github/workflows/deploy-aws.yml) supports manual `workflow_dispatch` with `apply=false` (plan-only) or gated `apply=true`, building immutable `sha-<commit>` images (`sentinel-agent`, `remediation-executor`, `mcp-*`, `frontend`, services) cleanly without static AWS IAM keys.
- **Zero-Spend Safety Policy**: `terraform apply` is never executed automatically; live AWS provisioning remains awaiting explicit user approval & credentials.

Validate locally via Dockerized Terraform (`1.9.8`) without AWS credentials or charges:

```bash
cd infra/terraform
terraform init -backend=false
terraform fmt -check -recursive
terraform validate
```

---

## 15. Security Architecture & HITL Safeguards

See [SECURITY.md](SECURITY.md) for full details:

- **MCP Tool Isolation**: Read-only tools only; unbounded PromQL selectors rejected; `mcp-repo` rejects `..`, absolute paths, symlinks outside `REPO_ROOT`, and sensitive files (`.env*`, `.pem`, `.key`, `.tfstate`); `mcp-otel` strips `order.note` and request bodies.
- **Prompt Injection & Secret Redaction**: [sanitizer.py](sentinel_agent/sanitizer.py) wraps untrusted telemetry inside `<untrusted_telemetry_data>` tags and scrubs secret patterns (`redact_secrets`) from logs, PR bodies, and UI payloads.
- **Worktree Isolation & Draft-Only PRs**: Remediation patches validate inside disposable worktrees, never modify `main` directly, and GitHub integration enforces `draft: true` on `sentinel/*` branches inside `GITHUB_ALLOWED_REPOS`.
- **Signed Single-Use Execution Gate**: Every production action requires a short-lived HMAC-SHA256 `ExecutionApprovalToken` bound to canonical SHA-256 `action_hash` + single-use nonce + allowlisted action/namespace rules inside isolated `remediation-executor`, with automatic post-action health verification and halt-on-degradation.

---

## 16. Implementation & Verification Matrix

| Capability | Status | Verification Scope | Notes |
| --- | --- | --- | --- |
| **Telemetry, MCP Servers, ReAct Agent, HITL** | Implemented & Verified | Unit, contract, security, load, CI eval gates, Docker Compose E2E | Offline suite runs via `mock_replay`; local Ollama verified separately |
| **Phase 1: Worktree Remediation Engine** | Implemented & Verified | Real disposable Git worktree clones + pytest/syntax validation (`tests/unit/test_remediation_engine.py`) | Supports all 5 remediation types |
| **Phase 2: GitHub Draft PR Automation** | Implemented & Mock-Tested | PAT/App JWT signing, allowlists, Draft-only PR flow tested against local bare Git remote + `respx` GitHub API mock | Live push to `github.com` awaiting repository token / installation secrets |
| **Phase 3: Slack & PagerDuty** | Implemented & Mock-Tested | Block Kit / Events v2 payloads, retries, idempotency & HMAC webhooks tested via `respx` + unit suite | Live dispatch awaiting Slack/PagerDuty webhook & routing keys |
| **Phase 4: Remediation Executor** | Implemented & Verified | Standalone FastAPI service (`:8104`), replay/tamper/expired-token/bypass tests (`tests/security/test_execution_gate.py`) | Defaults to safe `EXECUTOR_DRY_RUN=true` + simulated K8s cluster |
| **Phase 5 & 6: Postmortems & Benchmarks** | Implemented & Verified | Multi-page PDF + Markdown export, 10-scenario `benchmark_scorecard.md` | External providers marked `NOT_RUN` unless live credentials supplied |
| **Phase 7: AWS Terraform IaC** | Implemented & Validated | `terraform fmt -check -recursive`, `terraform validate`, security assertions (`tests/security/test_terraform_security.py`) | `terraform plan` stops at missing AWS credentials; `terraform apply` intentionally withheld |
| **Phase 8: React Dashboard Panels** | Implemented & Verified | `npx tsc --noEmit`, Vitest (`App.test.tsx`, `Sentinel2.test.tsx`), `vite build` | Proxies `/api/sentinel` and `/api/executor` |

---

## License

Released under the [MIT License](LICENSE).
