# Sentinel × PicoBlocks Reproducible Validation Demo

This guide walks through reproducing the end-to-end **Sentinel → PicoBlocks** test-failure investigation, TypeScript remediation, isolated worktree verification, and repair branch workflow in a disposable clone.

---

## 1. Prerequisites

- Python `3.12+` with Sentinel virtual environment (`pip install -e ".[dev]"`)
- Node.js `20+` / `npm` (matching `.github/workflows/deploy.yml` Node 22)
- Git CLI
- Optional (zero-cost live LLM): [Ollama](https://ollama.com/) with `ollama pull qwen2.5:7b`
- Optional (live Draft PR REST API): `GITHUB_TOKEN` with `Pull requests: Read & write` scoped to `NeilBaranwal9/picoblocks`

---

## 2. Prepare a Disposable Target Clone & Baseline

```powershell
git clone https://github.com/NeilBaranwal9/picoblocks.git C:\temp\picoblocks-validation
cd C:\temp\picoblocks-validation
git rev-parse HEAD   # Verified baseline: 87f3cd39b4b42e77de87df78f6cddd4d51e49297

npm ci
npm test             # 8 files, 57 tests passed
npm run lint         # oxlint: 0 errors
npm run build        # tsc -b && vite build
```

Create a validation branch (never push validation changes to `main`):

```powershell
$runId = "20261207-2245"
git checkout -b "sentinel/validation/$runId"
```

Introduce a deterministic regression in `src/generators/pins.ts` (`Pin.IN` -> `Pin.OUT` inside `digital_read`) and capture the failing Vitest output:

```powershell
npx vitest run tests/generators/pins.test.ts
npm test > vitest-failure.log 2>&1
```

---

## 3. Start `mcp-repo` & Sentinel Pointed at PicoBlocks

In Terminal 1 (`mcp-repo` read-only MCP server sandboxed to PicoBlocks):

```powershell
$env:REPO_ROOT = "C:\temp\picoblocks-validation"
uvicorn mcp_servers.repo_mcp.server:create_app --factory --host 127.0.0.1 --port 8103
```

In Terminal 2 (Sentinel FastAPI service — choose `mock_replay` or live local `ollama`):

```powershell
# Deterministic mode (no LLM daemon required):
$env:LLM_PROVIDER = "mock_replay"
$env:LLM_MODEL = "mock-sentinel-v1"

# OR free local Ollama mode (verified live with qwen2.5:7b):
# $env:LLM_PROVIDER = "ollama"
# $env:LLM_MODEL = "qwen2.5:7b"
# $env:OLLAMA_BASE_URL = "http://localhost:11434"

$env:REPO_ROOT = "C:\temp\picoblocks-validation"
$env:MCP_REPO_URL = "http://127.0.0.1:8103/mcp"
$env:GITHUB_ALLOWED_REPOS = "NeilBaranwal9/picoblocks"
uvicorn sentinel_agent.main:create_app --factory --host 127.0.0.1 --port 8000
```

---

## 4. Ingest the Test Failure (`POST /webhooks/test-failure`)

Unlike Alertmanager webhooks (`/webhooks/alertmanager`), CI/test failures are ingested via `/webhooks/test-failure` with `source_type="test_runner"` and `alerts=[]`:

```powershell
$failBody = @{
  service = "picoblocks"
  title = "Vitest regression on sentinel/validation/$runId"
  severity = "high"
  failure = @{
    repo = "NeilBaranwal9/picoblocks"
    branch = "sentinel/validation/$runId"
    commit_sha = (git -C C:\temp\picoblocks-validation rev-parse HEAD)
    runner = "vitest"
    command = "npm test"
    test_file = "tests/generators/pins.test.ts"
    test_name = "reads a digital pin"
    error_message = "AssertionError: expected generated code to contain 'print(Pin(7, Pin.IN).value())'"
    raw_output = (Get-Content vitest-failure.log -Raw)
    exit_code = 1
    source_hint = ""
  }
} | ConvertTo-Json -Depth 4

$ingest = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/webhooks/test-failure" -ContentType "application/json" -Body $failBody
$incId = $ingest.incident_id
```

Poll the incident report until investigation completes (`status == "awaiting_approval"`):

```powershell
$detail = Invoke-RestMethod "http://127.0.0.1:8000/incidents/$incId"
$detail.incident.report | Select-Object root_cause_category, grounding_score, cited_files, cited_trace_ids
```

Expected highlights:
- `root_cause_category`: `code_regression`
- `grounding_score`: `1.0`
- `cited_files`: includes `tests/generators/pins.test.ts` and `src/generators/pins.ts`
- `cited_trace_ids`: `[]` (no synthetic OpenTelemetry traces invented)

---

## 5. Generate, Validate, Approve, and Apply TypeScript Remediation

Trigger Sentinel's TypeScript remediation engine inside an isolated Git worktree:

```powershell
$remBody = @{ remediation_type = "typescript_source" } | ConvertTo-Json
$proposal = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/incidents/$incId/remediate" -ContentType "application/json" -Body $remBody
$proposal | Select-Object proposal_id, validation_passed, validated_commands, proposal_hash
```

Sentinel executes **only** allowlisted validation commands (`npm test`, `npm run lint`, `npm run build` with `shell=False`) on `.ts`/`.tsx`/`.js`/`.jsx` targets and binds the verified diff to a SHA-256 `proposal_hash`.

Approve the exact proposal hash (HITL gate):

```powershell
$approveBody = @{
  actor = "validation-operator"
  comment = "Verified npm test, oxlint, and tsc/vite build passed in isolated worktree."
  expected_proposal_hash = $proposal.proposal_hash
} | ConvertTo-Json

Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/remediations/$($proposal.proposal_id)/approve" -ContentType "application/json" -Body $approveBody
```

Apply to `sentinel/repair/$runId` and verify cleanly against PicoBlocks:

```powershell
cd C:\temp\picoblocks-validation
git checkout -b "sentinel/repair/$runId"
# Write $proposal.file_changes onto working copy, then re-verify:
npm test
npm run lint
npm run build
```

---

## 6. Optional Live Draft PR Creation

When `GITHUB_TOKEN` (with `Pull requests: Read & write` + `Contents: Read`) is configured on Sentinel:

```powershell
$prBody = @{
  repo = "NeilBaranwal9/picoblocks"
  base_branch = "sentinel/validation/$runId"
  head_branch = "sentinel/repair/$runId"
  actor = "validation-operator"
} | ConvertTo-Json

Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/remediations/$($proposal.proposal_id)/github-pr" -ContentType "application/json" -Body $prBody
```

Sentinel opens PRs strictly as **Draft** (`draft: true`), rejects protected branch names (`main`, `master`, `prod`), and never merges automatically.
