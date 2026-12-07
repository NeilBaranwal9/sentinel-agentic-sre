# Runbook: Traffic Spike / Benign Load Test Triage (`benign_traffic_spike`)

## Symptoms
- `HighRequestRate` warning alert fires on `api-gateway` due to sudden RPS surge (e.g., 3x normal traffic).
- Error rate remains `0%` (no 5xx spike) and p95 latency stays well within SLO (`< 200ms`).
- Distributed traces in Jaeger carry span/request attributes such as `load_test=true` or `load_test_tag="scheduled-gameday"`.

## Diagnostic Steps
1. Call `get_service_health_summary("api-gateway")` and `get_service_health_summary("order-service")` via `mcp-prometheus`.
   - Confirm `5xx_error_rate == 0` and `p95_latency_ms < 200`.
2. Inspect sample traces via `mcp-otel`:
   - `search_traces(service="api-gateway", only_errors=False, limit=5)`
   - `get_trace_details(trace_id)` to verify `load_test=true` / `X-Load-Test` tags and zero error spans.
3. Classify as `is_false_positive = true` (`category = benign_traffic_spike`) and set `hitl_status = "no_action_needed"`.

## Remediation
- **No action needed.** Do not page on-call or restart healthy services; optionally silence/suppress `HighRequestRate` during scheduled load tests.
- Risk Level: `none`.
