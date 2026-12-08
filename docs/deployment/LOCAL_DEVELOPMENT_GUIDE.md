# Local Development Guide (Docker Compose + LocalStack)

Run Sentinel completely locally for **$0 / ₹0** using `mock_replay` or local `ollama` (`qwen2.5:7b`) + `localstack/localstack:4.4.0`.

---

## 1. Prerequisites
- Docker Desktop / Docker Engine with Compose v2 running
- Python `3.12+` with `uv` (for running local `pytest`, `ruff`, `mypy`)
- Node.js `22+` (for running `vitest` and frontend builds)

Copy the environment template first:

```bash
cp .env.example .env
```

---

## 2. Two Startup Profiles

### Option A: Full Observability + Chaos + LocalStack Stack (15 Services + Init)

Starts `postgres`, `localstack`, `localstack-init`, `jaeger`, `otel-collector`, `prometheus`, `alertmanager`, 3 microservices (`api-gateway`, `order-service`, `inventory-service`), 3 read-only MCP servers (`mcp-prometheus`, `mcp-otel`, `mcp-repo`), `sentinel-agent`, `remediation-executor`, and `sentinel-ui`:

```bash
docker compose up -d --build --wait
```

Open **http://localhost:3000**.

### Option B: Minimal 5-Container AWS + Public Demo Profile (`~30s` Startup)

Starts ONLY `postgres`, `localstack`, `localstack-init`, `sentinel-agent` (`DEMO_MODE=true`), and `sentinel-ui`:

```bash
docker compose -f docker-compose.minimal.yml up -d --build --wait
```

Open **http://localhost:3000** to inspect the **AWS & LocalStack** tab and trigger deterministic incidents & AWS pipelines without heavy microservice builds.

---

## 3. Manual / Idempotent LocalStack Re-Initialization

`localstack-init` runs automatically during `docker compose up --wait`. You can re-run bootstrap from the host at any time:

```bash
AWS_INTEGRATION_ENABLED=true AWS_ENDPOINT_URL=http://127.0.0.1:4566 python scripts/init_localstack.py
```

---

## 4. Clean Teardown

```bash
docker compose down -v
# Or for minimal profile:
docker compose -f docker-compose.minimal.yml down -v
```
