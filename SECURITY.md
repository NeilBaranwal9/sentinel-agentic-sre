# Security Policy

## Reporting a Vulnerability

If you discover a security vulnerability in Sentinel (such as an MCP sandbox bypass, prompt-injection escape, HITL gate bypass, or secret exposure), **please do not open a public GitHub issue with exploit details**.

Instead, report vulnerabilities privately to the repository maintainer via GitHub Security Advisories (`Security` -> `Advisories` -> `Report a vulnerability` in this repository). Include:
- Affected component (`mcp_servers/repo_mcp`, `sentinel_agent/sanitizer.py`, `remediation_executor`, `infra/terraform`, etc.)
- Steps to reproduce or proof-of-concept test case
- Potential impact

We aim to acknowledge reports within 48 hours and coordinate a verified fix before public disclosure.

## Security Design Invariants

Sentinel is built around defense-in-depth for autonomous AI agents operating on production telemetry:

1. **Strictly Read-Only MCP Tooling**:
   - `mcp-prometheus`, `mcp-otel`, and `mcp-repo` expose read-only inspection primitives only.
   - `mcp-prometheus` rejects unbounded selectors (`{}`, `__name__=~".+"`, oversized queries).
   - `mcp-repo` blocks path traversal (`..`), absolute paths, secret/key filenames (`.env*`, `.git`, `.pem`, `.key`, `.tfstate`), and symlinks escaping `REPO_ROOT`.
   - `mcp-otel` redacts untrusted request body / note attributes (`order.note`, `http.request.body`, `x-order-note`) at the collector/MCP boundary.
2. **Indirect Prompt Injection Defense (`sentinel_agent/sanitizer.py`)**:
   - Control/ANSI sequences, instruction-override patterns, role impersonation (`system:`, `assistant:`), ChatML tokens, and XML delimiter breakouts (`</untrusted_telemetry_data>`) are neutralized and isolated inside strict boundary tags.
   - Injection attempts and detected secret patterns are stripped (`redact_secrets`) before reaching LLM prompts, logs, PR bodies, or the browser UI.
3. **Human-in-the-Loop (HITL) Gate & Immutable Audit Trail**:
   - Code and config remediations run inside disposable isolated Git worktrees (`sentinel_agent/remediation/worktree.py`), verified by pytest/validation before operator approval.
   - Sentinel never auto-applies code diffs directly to production branches, never auto-merges PRs (all automated GitHub PRs are created strictly as `draft: true` on `sentinel/*` branches within `GITHUB_ALLOWED_REPOS`), and never executes shell commands or container restarts without explicit operator authorization.
   - Production actions execute through an isolated service boundary (`remediation_executor/`), gated by single-use, short-lived, HMAC-SHA256-signed `ExecutionApprovalToken`s bound to `action_hash` + `nonce` + `expires_at`, allowlisted target namespaces (`sentinel`, `default`, `staging`) and workflows, post-action health checks with auto-halt on degradation, and append-only audit logs (`audit_events` and `execution_audit_events`).
4. **Infrastructure & Secret Hygiene (`infra/terraform/`)**:
   - Customer-managed KMS encryption protects RDS storage, Secrets Manager secrets, S3 postmortem archives, ECR images, and CloudWatch log groups.
   - Public ALB ingress enforces HTTPS TLS 1.3 (`ELBSecurityPolicy-TLS13-1-2-2021-06`) when `certificate_arn` is provided and never exposes database or executor ports publicly.
   - Least-privilege IAM separates `ecs_agent_task` from `ecs_executor_task` and enforces `aws:SourceAccount` and `aws:SourceArn` confused-deputy conditions.
   - RDS PostgreSQL stays private with encrypted `gp3` storage (`publicly_accessible = false`).

5. **Public `DEMO_MODE` & Zero-Cost LocalStack Safeguards**:
   - When `DEMO_MODE=true` is enabled for public portfolio demonstrations, mutation routes (`/execution/*`, `/incidents/*/approve`, `/incidents/*/reject`, `/incidents/*/remediate`, `/webhooks/test-failure`, `/webhooks/alertmanager`, `/incidents/simulate`, `/aws/bootstrap`, and custom un-allowlisted `/aws/pipeline/run` or `/aws/lambda/invoke` payloads) fail closed with HTTP `401` (when `OPERATOR_AUTH_TOKEN` is configured) or HTTP `403` (when unset), allowing only read-only inspection and curated predefined demo replays.
   - `sentinel_agent/aws/client_factory.py` enforces `AWS_ZERO_COST_LOCAL_ONLY=true` by default, rejecting any `*.amazonaws.com` endpoint resolution with `ZeroCostAWSViolationError` so tests and demos never call live billable AWS APIs.
   - LocalStack Community Edition (`localstack/localstack:4.4.0`) is bound strictly to `127.0.0.1:4566:4566` in Docker Compose and never exposed behind Nginx or Cloudflare Pages.
   - Static Cloudflare Pages builds (`VITE_STATIC_DEMO=true` or unreachable backend fallback) embed only pre-sanitized demonstration fixtures with zero secrets, API tokens, or credentials.
