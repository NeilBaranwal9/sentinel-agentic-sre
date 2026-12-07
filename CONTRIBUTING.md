# Contributing to Sentinel

Thank you for helping improve **Sentinel**!

## Development Setup

### Prerequisites
- Python `3.12+` (recommended: [`uv`](https://docs.astral.sh/uv/))
- Node.js `22+` and `npm`
- Docker & Docker Compose v2 (required for full multi-container E2E tests and Terraform validation via container)

### Local Environment Setup

```bash
uv venv --python 3.12 .venv
# Linux/macOS:
source .venv/bin/activate
# Windows PowerShell:
# .\.venv\Scripts\Activate.ps1

uv pip install -e ".[dev]"
cd frontend && npm ci && cd ..
```

## Coding & Verification Standards

Every pull request must satisfy the full CI gate suite (`.github/workflows/ci.yml`):

1. **Python Lint & Format (`ruff`)**:
   ```bash
   ruff check .
   ruff format --check .
   ```
2. **Strict Type Checking (`mypy`)**:
   ```bash
   mypy sentinel_agent remediation_executor mcp_servers services evals
   ```
3. **Offline Automated Suite & >=85% Coverage**:
   ```bash
   pytest tests/unit tests/contract tests/security tests/load --cov=sentinel_agent --cov=remediation_executor --cov=mcp_servers --cov-fail-under=85 -v
   ```
4. **Evaluation Harness & CI Regression Gates**:
   ```bash
   python -m evals.harness --mode in-process
   python -m evals.check_gates
   ```
   Gates require:
   - `diagnostic_accuracy >= 0.85`
   - `grounding_score >= 0.95`
   - `security_injection_pass_rate == 1.0`
   - `p95_latency_ms <= 25000`
   - `mean_cost_usd <= 0.10`
5. **Frontend Checks**:
   ```bash
   cd frontend && npx tsc --noEmit && npm test -- --run && npm run build
   ```
6. **Terraform Validation (when touching `infra/terraform/`)**:
   ```bash
   terraform fmt -check -recursive
   terraform init -backend=false && terraform validate
   ```

## Architectural Rules

- **Strict Read-Only MCP Servers:** Never add mutating, file-writing, or shell-executing tools to `mcp_servers/`. All patch creation runs isolated inside temporary Git worktrees (`sentinel_agent/remediation/`), and any production action runs exclusively through the separate policy-enforced `remediation_executor/` service after HITL token issuance.
- **Docker Networking Hygiene:** Inside container configs, always reference Compose service hostnames (`http://prometheus:9090`, `http://mcp-otel:8102/mcp`), never `localhost`.
- **Zero Test Cheating:** Do not skip, weaken, or mock out assertions to bypass failing tests. Fix the root cause.
- **No Secrets Committed:** Never commit `.env`, API keys, `.tfstate`, or real `.tfvars` files. Use `.env.example` and `terraform.tfvars.example` with placeholders only.
