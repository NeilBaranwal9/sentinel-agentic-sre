# Runbook: Downstream Latency Spike (`downstream_latency`)

## Symptoms
- `HighP95Latency` alert firing on `api-gateway` and/or `order-service`.
- Upstream error rates may remain low or show downstream timeouts while p95 request latency jumps above `1.0s` (often `> 3.0s`).
- Jaeger traces show `api-gateway` and `order-service` spans spending nearly all wall-clock time waiting on a single child span in `inventory-service` (`POST /reserve`).

## Diagnostic Steps
1. Check `get_service_health_summary` for `api-gateway`, `order-service`, and `inventory-service`.
2. Search slow traces via `mcp-otel`:
   - `search_traces(service="api-gateway", only_errors=False, min_duration_ms=1000)`
   - Call `get_trace_details(trace_id)` and inspect the critical path / slowest child span (`inventory-service`).
3. Inspect `services/inventory_service/routes.py` and `services/order_service/clients.py` via `mcp-repo` to verify timeouts and any injected delay flags.

## Remediation
- Attribute root cause to `inventory-service` (not `api-gateway` or `order-service` symptoms).
- Enforce bounded downstream HTTP timeouts + circuit breakers in `order-service` and remove/clear the blocking delay in `inventory-service`.
- Risk Level: `low` (configuration/timeout adjustment or clearing injected fault).
