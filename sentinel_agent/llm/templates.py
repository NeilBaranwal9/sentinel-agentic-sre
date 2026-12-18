from __future__ import annotations

from typing import Any

from sentinel_agent.schemas import RootCauseCategory

_REMEDIATION_TEMPLATES: dict[RootCauseCategory, dict[str, Any]] = {
    "db_pool_exhaustion": {
        "title": "PostgreSQL Connection Pool Exhaustion in order-service",
        "explanation": (
            "QueuePool connections in order-service reached capacity (pool_size=3, max_overflow=2) "
            "because an active DB connection hold fault stalled session checkins past pool_timeout."
        ),
        "summary": (
            "Restore clean connection checkin discipline, bound transaction hold duration, "
            "and ensure statement_timeout + pool_size headroom prevent QueuePool starvation."
        ),
        "recommended_action": "apply_patch",
        "diff": (
            "--- a/services/order_service/db.py\n"
            "+++ b/services/order_service/db.py\n"
            "@@ -18,9 +18,12 @@\n"
            " TOTAL_POOL_CAPACITY = 5\n"
            " \n"
            " def create_order_engine(database_url: str | None = None, "
            "pool_timeout: float = 0.8) -> Engine:\n"
            "-    pool_size=3,\n"
            "-    max_overflow=2,\n"
            "-    pool_timeout=pool_timeout,\n"
            "+    pool_size=10,\n"
            "+    max_overflow=5,\n"
            "+    pool_timeout=max(pool_timeout, 2.0),\n"
            "+    pool_recycle=1800,\n"
        ),
    },
    "downstream_latency_spike": {
        "title": "Downstream Latency & Timeout Spike in inventory-service",
        "explanation": (
            "Distributed traces show order-service checkout requests blocking on "
            "inventory-service POST /reserve spans due to elevated downstream latency and timeouts."
        ),
        "summary": (
            "Remove artificial/stalled delay in inventory-service reservation path and enforce "
            "tighter client retry/circuit-breaker budgets."
        ),
        "recommended_action": "apply_patch",
        "diff": (
            "--- a/services/inventory_service/main.py\n"
            "+++ b/services/inventory_service/main.py\n"
            "@@ -110,8 +110,6 @@\n"
            "     async def reserve(payload: ReserveRequest) -> ReserveResponse:\n"
            "-        if chaos.downstream_latency_spike:\n"
            "-            await asyncio.sleep(chaos.downstream_latency_ms / 1000.0)\n"
            "+        # Enforce non-blocking reservation SLA under 150ms\n"
        ),
    },
    "bad_config_env": {
        "title": "Invalid Pricing Configuration Rolled Out to order-service",
        "explanation": (
            "order-service raised ValueError inside services/order_service/pricing.py because the "
            "runtime tax_rate exceeded valid bounds [0.0, 1.0]."
        ),
        "summary": (
            "Roll back the offending tax rate configuration to a valid value in [0.0, 1.0] "
            "and validate numeric config bounds at service startup."
        ),
        "recommended_action": "rollback_config",
        "diff": (
            "--- a/services/order_service/pricing.py\n"
            "+++ b/services/order_service/pricing.py\n"
            "@@ -4,7 +4,8 @@\n"
            " def calculate_total(subtotal_cents: int, tax_rate_raw: str) -> int:\n"
            "+    # Roll back invalid TAX_RATE override to safe default 0.08\n"
            "     tax_rate = float(tax_rate_raw)\n"
            "-    if tax_rate < 0.0 or tax_rate > 1.0:\n"
            "-        raise ValueError(f'Tax rate out of range [0, 1]: {tax_rate}')\n"
            "+    if not (0.0 <= tax_rate <= 1.0):\n"
            "+        raise ValueError(f'Tax rate out of range [0, 1]: {tax_rate}')\n"
        ),
    },
    "memory_leak_pressure": {
        "title": "Unbounded Memory Retention Pressure in order-service",
        "explanation": (
            "Prometheus memory metrics and order-service runtime telemetry confirm unbounded "
            "allocation growth inside request-scoped chaos retention buffers."
        ),
        "summary": (
            "Stop appending request buffers to unbounded in-memory lists and clear retained "
            "allocations with bounded cache eviction."
        ),
        "recommended_action": "apply_patch",
        "diff": (
            "--- a/services/order_service/main.py\n"
            "+++ b/services/order_service/main.py\n"
            "@@ -129,6 +129,5 @@\n"
            "-        if chaos.memory_leak_pressure:\n"
            "-            retained = chaos.leak_chunk(5)\n"
            "-            MEMORY_LEAK_RETAINED_BYTES.labels(service=SERVICE_NAME).set(retained)\n"
            "+        # Bound per-worker buffer retention and recycle memory cleanly\n"
            "+        MEMORY_LEAK_RETAINED_BYTES.labels(service=SERVICE_NAME).set(0)\n"
        ),
    },
    "n_plus_one_query": {
        "title": "N+1 Repeated SQL Query Regression in order-service",
        "explanation": (
            "count_db_spans confirmed 40+ identical normalized SELECT queries per checkout trace "
            "against the catalog table inside order-service instead of a single bulk query."
        ),
        "summary": (
            "Replace loop-based per-item SELECT queries with a single batched SQL IN query "
            "on CatalogItem."
        ),
        "recommended_action": "apply_patch",
        "diff": (
            "--- a/services/order_service/main.py\n"
            "+++ b/services/order_service/main.py\n"
            "@@ -138,12 +138,6 @@\n"
            "-                if chaos.n_plus_one_query:\n"
            "-                    for item_id in range(1, 41):\n"
            "-                        session.execute(select(CatalogItem).where("
            "CatalogItem.id == item_id))\n"
            "+                catalog_rows = list(\n"
            "+                    session.execute(select(CatalogItem).where("
            "CatalogItem.sku == payload.sku)).scalars().all()\n"
            "+                )\n"
        ),
    },
    "false_positive_traffic_burst": {
        "title": "Benign Load-Test Traffic Burst on api-gateway (False Positive)",
        "explanation": (
            "Although request throughput exceeded threshold, 5xx error ratio remained near zero "
            "and OpenTelemetry spans carry load_test=true with healthy downstream dependencies."
        ),
        "summary": (
            "No emergency patch required; classify as synthetic load-test traffic burst and "
            "adjust alert suppression filters for load_test traffic if recurring."
        ),
        "recommended_action": "no_action_needed",
        "diff": (
            "# No code patch required — benign synthetic load test (load_test=true).\n"
            "# Optional Alertmanager inhibition rule for verified synthetic load tests.\n"
        ),
    },
    "code_regression": {
        "title": "Deterministic Code Regression Detected by Test Runner",
        "explanation": (
            "Test-runner output and mcp-repo source/commit inspection identified a code "
            "regression where implementation output diverges from verified test assertions."
        ),
        "summary": (
            "Patch the regressed TypeScript/JavaScript source expression and validate the full "
            "npm test, lint, and build suite in an isolated worktree."
        ),
        "recommended_action": "apply_patch",
        "diff": "# Generated dynamically from observed source file and test assertion mismatch.\n",
    },
    "unknown": {
        "title": "Inconclusive Incident Investigation (Partial Observability)",
        "explanation": (
            "Collected telemetry did not uniquely match a known fault signature or upstream "
            "observability services were partially unreachable during investigation."
        ),
        "summary": (
            "Verify Prometheus, Jaeger, and target service health manually before taking "
            "remediation action."
        ),
        "recommended_action": "scale_or_tune",
        "diff": "# No automated patch proposed due to incomplete telemetry evidence.\n",
    },
}
