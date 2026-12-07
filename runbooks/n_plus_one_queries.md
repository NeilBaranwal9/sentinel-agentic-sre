# Runbook: N+1 Database Query Regression (`n_plus_one_query`)

## Symptoms
- `HighP95Latency` alert on `order-service` (and upstream `api-gateway`) without downstream `inventory-service` slowness.
- Jaeger trace shows normal `inventory-service` duration, but `order-service` executes `40+` sequential `SELECT` SQL spans inside a single request.

## Diagnostic Steps
1. Query `get_service_health_summary("order-service")` via `mcp-prometheus` to confirm elevated latency with low 5xx rate.
2. Search traces via `mcp-otel` (`search_traces(service="order-service", only_errors=False, min_duration_ms=200)`), then call `count_db_spans(trace_id)` and `get_trace_details(trace_id)`.
3. Confirm >= 20 repeated `SELECT` spans with the same normalized SQL pattern, and inspect `services/order_service/routes.py` / `services/order_service/db.py` via `mcp-repo`.

## Remediation
- Replace the per-item `SELECT` loop with a single batched query (`WHERE id IN (...)` / SQLAlchemy `selectinload`) to reduce DB round trips from O(N) to O(1).
- Risk Level: `low` (query refactoring patch with no schema change).
