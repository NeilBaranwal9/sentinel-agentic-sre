# Sentinel Demo Walkthrough (Recruiter & Reviewer Guide)

Follow this 5-minute walkthrough locally (`http://localhost:3000`) or in Static Cloudflare Pages mode.

---

## Step 1 — Verify Environment & Truth Badges
Notice the top banner in the Sentinel console:
- **`LOCAL AWS EMULATION — NO AWS RESOURCES DEPLOYED`**
- **`TERRAFORM — DEPLOYMENT CONFIGURATION VALIDATED`**

If deployed statically on Cloudflare Pages without an API server, a third status note appears confirming static snapshot mode (`Cloudflare Pages Static Mode`).

## Step 2 — Run the Zero-Cost AWS Event Pipeline (`AWS & LocalStack` Tab)
1. Click the **`AWS & LocalStack`** tab.
2. Select scenario **`order-service · DB Pool Exhaustion`** (or `picoblocks-ts · TypeScript Regression`).
3. Click **`Run Event Pipeline`**:
   - Observe the 6-stage execution card strip: **Amazon SQS -> AWS Lambda (`sentinel-incident-normalizer`) -> Amazon DynamoDB (`sentinel-incidents`) -> Amazon SNS (`sentinel-incident-alerts`) -> Amazon S3 (`s3://sentinel-incidents-local/incidents/.../report.json`) -> Amazon CloudWatch (`/sentinel/incidents` + `ALARM`)**.
4. Click **`Test SQS Retry → DLQ`** to verify visibility-timeout reset & dead-letter redrive (`moved_to_dlq: true`).
5. Toggle **`Force Lambda Error`** and click **`Invoke Lambda`** to inspect real `FunctionError=Unhandled` handling vs clean `statusCode: 200` normalization.
6. Inspect **Amazon S3 Artifacts** (`Inspect` button), **DynamoDB**, **CloudWatch Alarms**, and click **`View IAM Policy JSON`** on the three separated least-privilege roles (`sentinel-investigation-role`, `sentinel-storage-role`, `sentinel-remediation-role`).

## Step 3 — Investigate Chaos & Test Failures (`Incident Command & Chaos` Tab)
- In local Compose (`DEMO_MODE=false`): Toggle background traffic, click **DB Pool Exhaustion**, watch Prometheus -> Alertmanager -> Sentinel Agent SSE traces, inspect Jaeger trace links, and review grounded root causes.
- In public `DEMO_MODE=true` / Cloudflare Pages: Click **Simulate Incident** in the **Simulated Demo Incident Launcher** to step through grounded telemetry without calling paid LLMs or chaos endpoints.

## Step 4 — Worktree Remediation & Approval Gate (`Remediation & PRs` & `Execution Center`)
1. Inspect proposed unified code patches and isolated regression test outputs (`validation_passed`).
2. Confirm that **Execution Center** requires a short-lived single-use HMAC-SHA256 `ExecutionApprovalToken` bound to `action_hash`, runs safely in `EXECUTOR_DRY_RUN=true`, and rejects unapproved or tampered requests (`HTTP 403`).

## Step 5 — Postmortems & Eval Benchmarks (`Postmortems` & `Eval Scorecard`)
1. Generate 12-section SRE postmortems with computed MTTR (Markdown & PDF export locally).
2. Review the 8-scenario CI Gate Scorecard (`1.0` diagnostic accuracy, `1.0` grounding, `1.0` prompt-injection pass rate).
