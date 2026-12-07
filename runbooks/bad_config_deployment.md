# Runbook: Bad Runtime Configuration Deployment (`bad_config`)

## Symptoms
- Immediate `100%` (or near-100%) HTTP `500` error rate on `order-service` following a config or environment change.
- OpenTelemetry error spans record `ValueError` (e.g., `could not convert string to float: 'INVALID_FLOAT'`) with exact stack trace pointing to `services/order_service/pricing.py`.
- `inventory-service` remains healthy unless impacted indirectly.

## Diagnostic Steps
1. Query `get_service_health_summary("order-service")` via `mcp-prometheus` to confirm 5xx spike.
2. Fetch recent error traces via `mcp-otel` (`search_traces(service="order-service", only_errors=True)` + `get_trace_details(trace_id)`).
3. Extract the exact failing file path and line number from the span exception, then inspect `services/order_service/pricing.py` via `mcp-repo` (`read_source_file`) and check `get_recent_commits`.

## Remediation
- Revert or fix the invalid `TAX_RATE` environment/runtime value to a valid float string (e.g., `"0.08"`) and add Pydantic validation at startup/reload time so malformed config is rejected before serving traffic.
- Risk Level: `low` (safe config rollback / validation patch).
