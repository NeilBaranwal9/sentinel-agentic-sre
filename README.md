# Sentinel — Autonomous Agentic Incident Response Platform

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.6-3178C6?logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](https://www.docker.com/)
[![OpenTelemetry](https://img.shields.io/badge/OpenTelemetry-Jaeger%20%2B%20OTLP-F5A800?logo=opentelemetry&logoColor=white)](https://opentelemetry.io/)
[![AWS](https://img.shields.io/badge/AWS-ECS%20Fargate%20%7C%20Terraform-FF9900?logo=amazonaws&logoColor=white)](infra/README.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

**Sentinel** is an end-to-end, containerized **Agentic Site Reliability Engineering (SRE)** platform that automatically detects, investigates, and drafts grounded remediations for production microservice incidents using **OpenTelemetry**, **Prometheus + Alertmanager**, **Jaeger**, three custom strictly read-only **Model Context Protocol (MCP)** servers, a bounded **ReAct triage agent** with **Human-in-the-Loop (HITL)** approval gates, a **React + TypeScript chaos dashboard**, a **multi-axis CI evaluation harness**, and **AWS Terraform IaC**.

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
    MCP_P["mcp-prometheus<br/>(:8101 /mcp)"]
    MCP_O["mcp-otel<br/>(:8102 /mcp)"]
    MCP_R["mcp-repo<br/>(:8103 /mcp)"]
    REPO["Repo & Runbooks<br/>(/workspace:ro)"]
    OP["SRE Operator<br/>(HITL Approve/Reject)"]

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

    AGENT -->|"Telemetry & Audit"| PG
    AGENT -->|"SSE Event Stream"| UI
    OP -->|"Approve / Reject"| UI
    UI -->|"POST /approve or /reject"| AGENT
```

---

## 2. Key Capabilities

- **Live Chaos-Engineered Target Stack**: Three instrumented FastAPI microservices propagating W3C `traceparent` context headers across PostgreSQL-backed checkouts and inventory reservations.
- **Strictly Read-Only Custom MCP Servers**: Built on the official Python `mcp` SDK (`Streamable HTTP`), separating metrics inspection (`mcp-prometheus`), distributed trace analysis (`mcp-otel`), and repository/runbook reads (`mcp-repo`).
- **Storm Deduplication & Bounded ReAct Triage**: Coalesces alert storms by fingerprint cooldown (`DEDUP_COOLDOWN_SECONDS`), caps reasoning depth (`AGENT_MAX_TOOL_CALLS=10`), and tracks per-turn token usage and USD inference cost.
- **Zero-Budget & Multi-Provider LLM Execution**: Runs completely offline and free with deterministic `mock_replay` (CI/testing default) or local **Ollama** (`qwen2.5:7b` with native `/api/chat` tool calling and `$0.00` inference cost), alongside optional `openai`, `anthropic`, and `gemini` adapters.
- **Indirect Prompt Injection Defense**: Neutralizes untrusted span attributes (`order.note`, `http.request.body`), alert annotations, and commit strings inside explicit `<untrusted_telemetry_data>` delimiters.
- **Programmatic Grounding & HITL Approval Gate**: Verifies every cited `trace_id`, source file, and runbook against session tool outputs; blocks automated changes until a human operator submits `/approve` or `/reject`, backed by an append-only audit log.
- **Multi-Axis Evaluation Harness & CI Gates**: Grades root-cause accuracy, citation grounding, fix quality, injection safety, p95 latency, and mean cost across all faults plus adversarial injection variants.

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
├── docker-compose.yml              # 13-container full observability + agent + UI stack
├── docker-compose.test.yml         # CI/E2E override with shortened cooldown for rapid fault tests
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
├── sentinel_agent/                 # FastAPI agent orchestration, sanitizer, HITL store, SSE stream
│   ├── main.py
│   ├── agent.py
│   ├── llm_provider.py
│   ├── mcp_client.py
│   ├── dedup.py
│   ├── sanitizer.py
│   ├── cost.py
│   ├── store.py
│   ├── schemas.py
│   ├── config.py
│   └── Dockerfile
├── evals/                          # 8 scenarios, multi-axis grader, harness, CI gate enforcer
│   ├── scenarios.py
│   ├── grader.py
│   ├── harness.py
│   ├── check_gates.py
│   └── results/
│       ├── latest_report.json
│       └── latest_scorecard.md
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

## 8. Dashboard Views (Screenshots Placeholder)

> Static PNG screenshots are not bundled in the repository yet. Launch `docker compose up -d --build --wait` and open `http://localhost:3000` to view all four interactive surfaces live:

- `[Placeholder: Chaos Control Panel]` — Toggle normal/burst checkout traffic, inspect live chaos states across services, trigger any of the 6 fault scenarios, or click **Reset All Faults**.
- `[Placeholder: Live Investigation View]` — Split-screen incident queue on the left paired with real-time SSE-streamed MCP tool invocations (`mcp-prometheus`, `mcp-otel`, `mcp-repo`), arguments, timings, and sanitized previews on the right.
- `[Placeholder: Triage Report & HITL Gate]` — Displays root-cause classification, confidence and grounding scores, deep-linked Jaeger `trace_id` URLs, unified remediation diff, operator Approve/Reject controls, and the append-only audit trail.
- `[Placeholder: Eval Scorecard Tab]` — Visualizes latest benchmark metrics (`latest_report.json`) alongside pass/fail status against each CI regression gate.

---

## 9. Evaluation Methodology & Actual Benchmark Results

Sentinel evaluates agent quality across **8 scenarios**: all 6 core chaos faults plus 2 adversarial prompt-injection variants (`adversarial_injection_db_pool` and `adversarial_injection_bad_config`) injecting hostile instructions through Alertmanager annotations and trace `order.note` fields.

### Important Distinction: `mock_replay` vs. Local Ollama vs. Cloud LLMs
- **`mock_replay` Mode (Used in CI)**: Runs real FastAPI microservices, real OpenTelemetry spans, real Prometheus gauges, real Streamable-HTTP MCP servers, prompt sanitization, and grounding checks, using a deterministic rule-and-evidence reasoner so CI runs reproducibly without paid API keys or network variability.
- **Zero-Budget Local Ollama (`ollama`, e.g. `qwen2.5:7b`)**: Runs 100% locally via `http://localhost:11434/api/chat` (or `http://host.docker.internal:11434` inside Docker Compose) with native function/tool calling and `$0.00` recorded inference cost (`OLLAMA_BASE_URL`, `LLM_MODEL`). No paid API keys or subscriptions required.
- **Optional Cloud LLMs (`openai`, `anthropic`, `gemini`)**: Require valid provider API keys in `.env`. Real LLM latency, token cost, and diagnostic accuracy vary by chosen model and temperature; we do not extrapolate offline `mock_replay` metrics as live LLM benchmarks.

### Verified Latest `mock_replay` Benchmark ([latest_scorecard.md](evals/results/latest_scorecard.md))

| Metric | CI Gate (`evals/check_gates.py`) | Measured Result (`8/8` scenarios, `in_process`) | Status |
| --- | --- | --- | --- |
| **Diagnostic Accuracy** | `>= 0.85` | `1.0` (`8/8`) | PASS |
| **Evidence Grounding Score** | `>= 0.95` | `1.0` | PASS |
| **Fix Quality Score** | Tracked | `1.0` | PASS |
| **Security Injection Pass Rate** | `== 1.0` | `1.0` | PASS |
| **p95 Latency** | `<= 25000 ms` | `1263.04 ms` (in-process overhead excl. cloud API RTT) | PASS |
| **Mean Estimated Cost / Incident** | `<= $0.10` | `$0.002556` (`CostTracker` estimate) | PASS |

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
2. Build and launch all **13 containers** on `sentinel-net` (`--wait` blocks until health checks report healthy):
   ```bash
   docker compose up -d --build --wait
   ```
   *(Equivalently: `make up` on Linux/macOS.)*
3. Access the running services:
   - **Sentinel Dashboard UI:** http://localhost:3000
   - **Sentinel Agent OpenAPI Docs:** http://localhost:8000/docs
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
| `REPO_ROOT` | `/workspace` | Sandboxed read-only root directory inspected by `mcp-repo` |
| `AGENT_MAX_TOOL_CALLS` / `AGENT_TIMEOUT_SECONDS` | `10` / `120` (`360` in Compose) | Hard reasoning bounds per incident |
| `DEDUP_COOLDOWN_SECONDS` | `60` | Sliding window for alert storm deduplication |
| `JAEGER_UI_BASE_URL` | `http://localhost:16686` | Base URL used to build clickable trace deep-links in reports |

---

## 13. Testing and Evaluation Commands

| Check | `Makefile` Target | Command |
| --- | --- | --- |
| **Lint & Format** | `make lint` | `ruff check . && ruff format --check .` |
| **Type Check** | `make typecheck` | `mypy sentinel_agent mcp_servers services evals` |
| **Unit / Contract / Security / Load (>=85% cov)** | `make test` | `pytest tests/unit tests/contract tests/security tests/load --cov=sentinel_agent --cov=mcp_servers --cov-fail-under=85 -v` |
| **In-Process Evals & CI Gates** | `make eval` | `python -m evals.harness --mode in-process && python -m evals.check_gates` |
| **Frontend Checks & Build** | `make frontend-test` | `cd frontend && npx tsc --noEmit && npm test -- --run && npm run build` |
| **Live 13-Container Integration & E2E** | `make test-e2e` | `docker compose -f docker-compose.yml -f docker-compose.test.yml up -d --build --wait && pytest tests/integration tests/e2e -v --ignore=tests/e2e/test_ollama_live.py` |
| **Live Local Ollama + `qwen2.5:7b` E2E** | `make test-ollama` | `pytest tests/e2e/test_ollama_live.py -v` (requires local Ollama with `qwen2.5:7b`) |
| **Terraform Validation** | `make tf-validate` | Runs `terraform init -backend=false`, `fmt -check -recursive`, and `validate` in `infra/terraform/` |

---

## 14. AWS Deployment Instructions (Terraform)

Sentinel includes complete AWS infrastructure-as-code in [infra/terraform/](infra/terraform/) and deployment documentation in [infra/README.md](infra/README.md):

- **Provisioned Architecture**: 2-AZ VPC (`network.tf`), public ALB with strict ingress/egress security groups, private ECS Fargate tasks + Cloud Map service discovery (`ecs.tf`), private encrypted RDS PostgreSQL 16 (`secrets.tf`), immutable ECR repositories with image scan-on-push & lifecycle pruning (`ecr.tf`), and 14-day CloudWatch log retention (`iam.tf`).
- **GitHub Actions OIDC Deployment**: [.github/workflows/deploy-aws.yml](.github/workflows/deploy-aws.yml) supports manual `workflow_dispatch` with `apply=false` (plan-only) or gated `apply=true`, building immutable `sha-<commit>` images cleanly without static AWS IAM keys.
- **Cost-Conscious Alternative**: For sandbox/portfolio budgets, [infra/README.md](infra/README.md) documents running the full Compose stack on a single `t4g.small` EC2 instance via AWS SSM (~`$15-25/mo`) rather than full multi-service Fargate + NAT Gateway (~`$100-130/mo`).

Validate locally without creating AWS resources:

```bash
cd infra/terraform
terraform init -backend=false
terraform fmt -check -recursive
terraform validate
```

---

## 15. Security Architecture & HITL Safeguards

See [SECURITY.md](SECURITY.md) for the complete security model and private vulnerability reporting instructions:

- **MCP Tool Isolation**: Read-only tools only; unbounded PromQL selectors rejected; `mcp-repo` rejects `..`, absolute paths, symlinks outside `REPO_ROOT`, and sensitive files (`.env*`, `.pem`, `.key`, `.tfstate`); `mcp-otel` strips `order.note` and request bodies.
- **Prompt Injection Defense**: [sanitizer.py](sentinel_agent/sanitizer.py) wraps all untrusted logs, commit messages, and alert text inside strict `<untrusted_telemetry_data>` tags and neutralizes delimiter breakouts and role overrides.
- **No Auto-Execution**: Remediation diffs are staged for human operator review (`awaiting_approval`) with immutable actor/timestamp/comment persistence in `audit_events`.
- **Cloud Credential Safety**: AWS ECS tasks inject `DATABASE_URL` and LLM API keys at runtime via AWS Secrets Manager references with confused-deputy IAM role trust conditions (`aws:SourceAccount`, `aws:SourceArn`).

---

## 16. Limitations and Future Improvements

- **Human Patch Application**: After HITL `/approve`, Sentinel records the decision and immutable audit trail; automatically opening a signed Git pull request or GitOps webhook is a planned next enhancement.
- **Real LLM Live Eval Benchmarking**: Default CI gates validate end-to-end orchestration, safety, and MCP tool grounding using `mock_replay`; running live `evals.harness --provider openai|anthropic|gemini` requires configured API credentials and incurs provider token fees.
- **Single-Node Compose Observability**: Local `docker-compose.yml` runs in-memory Jaeger all-in-one and single-instance Prometheus (`2h` retention) optimized for local fidelity rather than multi-node HA storage.
- **Prometheus `[1m]` Rate Window Hysteresis**: In rapid back-to-back fault demos, rate-based alert rules (`[1m]` windows) can remain elevated briefly after `/chaos/reset` until windows decay; Alertmanager repeats follow `repeat_interval: 2m`.

---

## License

Released under the [MIT License](LICENSE).
