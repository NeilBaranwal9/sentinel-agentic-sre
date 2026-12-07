# Runbook: Memory Leak & RSS Pressure (`memory_leak`)

## Symptoms
- `HighMemoryUsage` alert firing on `order-service`.
- Prometheus `process_resident_memory_bytes` climbs monotonically with request volume (for example, +5 MB per request retained in memory).
- Request latency and HTTP status codes may appear initially normal until OOM pressure or GC pauses begin.

## Diagnostic Steps
1. Query `query_range("process_resident_memory_bytes{service='order-service'}", minutes_back=15)` and `get_service_health_summary("order-service")` via `mcp-prometheus`.
2. Check `query_instant("memory_leak_retained_bytes")` or retained buffer gauges if exposed.
3. Search `services/order_service` via `mcp-repo` (`search_code` / `read_source_file`) for unbounded global caches, lists, or buffers accumulating per request.

## Remediation
- Remove unbounded global buffer retention or replace with a bounded `collections.deque(maxlen=...)` / TTL cache, then recycle affected `order-service` pods/containers after clearing retained state.
- Risk Level: `medium` (code patch + graceful rolling restart).
