# Security Policy

## Reporting a Vulnerability

If you discover a security vulnerability in Sentinel (such as an MCP sandbox bypass, prompt-injection escape, HITL gate bypass, or secret exposure), **please do not open a public GitHub issue with exploit details**.

Instead, report vulnerabilities privately to the repository maintainer via GitHub Security Advisories (`Security` -> `Advisories` -> `Report a vulnerability` in this repository). Include:
- Affected component (`mcp_servers/repo_mcp`, `sentinel_agent/sanitizer.py`, `infra/terraform`, etc.)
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
   - Injection attempts are recorded cleanly in immutable audit logs.
3. **Human-in-the-Loop (HITL) Gate & Immutable Audit Trail**:
   - Sentinel never auto-applies code diffs, restarts containers, or mutates infrastructure.
   - Every proposed remediation remains in `awaiting_approval` until an operator explicitly calls `/incidents/{id}/approve` or `/incidents/{id}/reject`.
   - All workflow and operator transitions are appended to an append-only `audit_events` store.
4. **Infrastructure & Secret Hygiene (`infra/terraform/`)**:
   - Secrets Manager injects credentials into ECS Fargate task `secrets` blocks rather than plaintext environment variables.
   - Least-privilege IAM roles enforce `aws:SourceAccount` and `aws:SourceArn` confused-deputy conditions.
   - RDS PostgreSQL stays private with encrypted `gp3` storage (`publicly_accessible = false`).
