# Runbook: Database Connection Pool Exhaustion (`db_pool_exhaustion`)

## Symptoms
- Sudden spike in HTTP `500` errors on `order-service` (`/orders`, `/checkout`).
- Prometheus gauge `db_pool_checked_out` saturates at pool capacity (`pool_size + max_overflow`) while `db_pool_overflow` climbs.
- OpenTelemetry error spans contain `sqlalchemy.exc.TimeoutError` (`QueuePool limit of size ... overflow ... reached, connection timed out`).

## Diagnostic Steps
1. Query Prometheus via `mcp-prometheus`:
   - `get_service_health_summary("order-service")`
   - `query_instant("db_pool_checked_out")`
2. Search Jaeger error traces via `mcp-otel`:
   - `search_traces(service="order-service", only_errors=True)`
   - Inspect `get_trace_details(trace_id)` to confirm `sqlalchemy.exc.TimeoutError`.
3. Inspect database session handling in `services/order_service/db.py` and `services/order_service/routes.py` using `mcp-repo`:
   - Verify whether sessions/connections are leaked without `close()` / context manager (`with SessionLocal() as session:`).

## Remediation
- Ensure every SQLAlchemy session and raw connection is closed via a `contextmanager` (`try ... finally: session.close()`).
- Release any leaked connections via `POST /chaos/reset` in chaos/staging environments, or roll back leaking code and recycle unhealthy workers.
- Risk Level: `medium` (requires code fix + service reload; read-only triage never modifies DB state).
