# Changelog

All notable changes to **Sentinel** are documented in this file.

## [2.0.0] — Autonomous Remediation & Production Readiness Release

### Added
- **Isolated Worktree Remediation Engine (`sentinel_agent/remediation/`)**:
  - Supports `python_source`, `docker_config`, `kubernetes_manifest`, `env_config`, and `db_pool_config` patches.
  - Stages patches + generated regression tests inside disposable temporary Git worktrees (`IsolatedWorktree`), runs pytest/syntax validation before review, computes SHA-256 `proposal_hash`, and enforces risk/rollback metadata.
  - Added Kubernetes service manifests under `deploy/k8s/` (`api-gateway.yaml`, `order-service.yaml`, `inventory-service.yaml`).
- **GitHub Draft PR Automation (`sentinel_agent/integrations/github_pr.py`)**:
  - Dual authentication (PAT or RS256 GitHub App JWT installation token exchange).
  - Enforces repository allowlist (`GITHUB_ALLOWED_REPOS`), `sentinel/*` branch prefix, HITL approval gate prior to PR creation, secret redaction in PR body, and strictly `draft: true` PRs (never auto-merged).
- **Slack & PagerDuty Incident Integrations (`sentinel_agent/integrations/notifications.py`)**:
  - Slack Block Kit and PagerDuty Events API v2 clients with exponential backoff retries, idempotency keys, delivery audit logging (`notification_deliveries`), and HMAC-SHA256 webhook signature verification (`/api/sentinel/integrations/slack/events`, `/integrations/pagerduty/webhook`).
- **Approval-Gated Production Executor (`remediation_executor/`)**:
  - Standalone isolated microservice on port `8104` handling 6 controlled operations (`k8s_pod_restart`, `k8s_deployment_rollback`, `k8s_scale_replicas`, `k8s_apply_patch`, `revert_app_change`, `trigger_github_workflow`).
  - Enforces HMAC-SHA256 signed single-use `ExecutionApprovalToken` (`action_hash`, `nonce`, `expires_at`), dry-run and simulated/live Kubernetes adapters, post-action health checks with auto-halt, and immutable execution audit trails.
- **Automated 12-Section Postmortems (`sentinel_agent/postmortems/`)**:
  - Reconstructs alert -> triage -> remediation -> approval -> execution timelines, computes MTTR, renders 12-section Markdown and multi-page PDF 1.4 exports (`/incidents/{id}/postmortem/export`), and exposes analytics (`/postmortems/analytics`).
- **Extended 10-Scenario Multi-Model Benchmarking (`evals/benchmark.py`, `evals/scenarios.py`)**:
  - Adds cascading failure, concurrent multi-fault, misleading telemetry, and adversarial injection variants evaluated across 11 axes.
  - Introduces `/evals/benchmarks` and `/evals/history` APIs; reports providers without configured credentials/daemons transparently as `NOT_RUN` rather than substituting `mock_replay`.
- **Hardened AWS Production Terraform (`infra/terraform/`)**:
  - Adds KMS encryption (`secrets.tf`), HTTPS TLS 1.3 ALB listener support (`network.tf`), S3 archive bucket (`storage.tf`), distinct `ecs_agent_task` vs. `ecs_executor_task` IAM roles (`iam.tf`), one-shot DB migration Fargate task (`ecs.tf`), CloudWatch alarms & SNS alerts (`monitoring.tf`), and database schema migration CLI (`sentinel_agent/migrations.py`).
- **Sentinel 2.0 React Dashboard Panels (`frontend/src/`)**:
  - Adds Remediation & PRs tab, Execution Center tab, Postmortems & Analytics tab, Integrations & Delivery Audit tab, and Multi-Model Benchmark Comparison + Historical Scorecards in Eval Scorecard.

### Security
- Added repository secret redaction (`redact_secrets`), HMAC replay/tamper/TTL/action-hash enforcement tests (`tests/security/test_execution_gate.py`), and Terraform KMS/public-access security regression tests (`tests/security/test_terraform_security.py`).

## [1.0.0] — Initial Agentic Incident Response Release
- Instrumented microservices (`api-gateway`, `order-service`, `inventory-service`), OTel Collector + Jaeger + Prometheus + Alertmanager, 3 read-only MCP servers (`mcp-prometheus`, `mcp-otel`, `mcp-repo`), bounded ReAct `SentinelAgent`, `mock_replay`, zero-budget local `ollama` (`qwen2.5:7b`) + optional cloud LLM adapters, 8-scenario CI eval harness & gates, React + TypeScript dashboard, Docker Compose stack, and base AWS Terraform.
