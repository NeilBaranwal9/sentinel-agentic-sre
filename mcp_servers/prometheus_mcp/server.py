from __future__ import annotations

import json
import os
import time
from typing import Any

import httpx
from mcp.server.fastmcp import FastMCP
from starlette.applications import Starlette

from mcp_servers.common.guards import validate_promql, validate_service_name
from mcp_servers.common.http_client import UpstreamHTTPError, fetch_json
from mcp_servers.common.server_utils import build_mcp_asgi_app, create_stateless_mcp


def _format_instant_series(result: list[dict[str, Any]], limit: int = 25) -> list[dict[str, Any]]:
    formatted: list[dict[str, Any]] = []
    for item in result[:limit]:
        metric = item.get("metric", {})
        value_pair = item.get("value", [None, None])
        formatted.append(
            {
                "metric": metric,
                "timestamp": value_pair[0] if len(value_pair) > 0 else None,
                "value": value_pair[1] if len(value_pair) > 1 else None,
            }
        )
    return formatted


def _summarize_range_series(result: list[dict[str, Any]], limit: int = 25) -> list[dict[str, Any]]:
    summaries: list[dict[str, Any]] = []
    for item in result[:limit]:
        metric = item.get("metric", {})
        values = item.get("values", [])
        nums: list[float] = []
        for pair in values:
            if len(pair) >= 2:
                try:
                    val = float(pair[1])
                    if val == val:  # filter NaN
                        nums.append(val)
                except (TypeError, ValueError):
                    continue
        if nums:
            summaries.append(
                {
                    "metric": metric,
                    "sample_count": len(nums),
                    "min": round(min(nums), 6),
                    "max": round(max(nums), 6),
                    "avg": round(sum(nums) / len(nums), 6),
                    "latest": round(nums[-1], 6),
                }
            )
        else:
            summaries.append(
                {
                    "metric": metric,
                    "sample_count": 0,
                    "min": None,
                    "max": None,
                    "avg": None,
                    "latest": None,
                }
            )
    return summaries


def create_prometheus_mcp(
    prometheus_url: str | None = None,
    timeout: float | None = None,
    client: httpx.AsyncClient | None = None,
) -> FastMCP:
    """Create the read-only mcp-prometheus FastMCP server."""
    base_url = (
        prometheus_url or os.environ.get("PROMETHEUS_URL") or "http://prometheus:9090"
    ).rstrip("/")
    req_timeout = timeout or float(os.environ.get("MCP_UPSTREAM_TIMEOUT_SECONDS") or "10.0")
    mcp = create_stateless_mcp(name="mcp-prometheus", host="0.0.0.0", port=8101)

    @mcp.tool()
    async def query_instant(promql: str) -> str:
        """Execute a validated read-only instant PromQL query against Prometheus."""
        validated = validate_promql(promql)
        try:
            payload = await fetch_json(
                f"{base_url}/api/v1/query",
                params={"query": validated},
                timeout=req_timeout,
                client=client,
            )
            data = payload.get("data", {})
            series = _format_instant_series(data.get("result", []))
            return json.dumps(
                {
                    "status": "ok",
                    "promql": validated,
                    "result_type": data.get("resultType"),
                    "series": series,
                }
            )
        except UpstreamHTTPError as exc:
            return json.dumps({"status": "error", "error": "upstream_error", "detail": str(exc)})

    @mcp.tool()
    async def query_range(promql: str, minutes_back: int = 15, step: str = "15s") -> str:
        """Execute a validated range PromQL query and return summarized min/max/avg/latest stats."""
        validated = validate_promql(promql)
        if minutes_back < 1 or minutes_back > 1440:
            raise ValueError("minutes_back must be between 1 and 1440.")
        end_ts = time.time()
        start_ts = end_ts - (minutes_back * 60)
        try:
            payload = await fetch_json(
                f"{base_url}/api/v1/query_range",
                params={
                    "query": validated,
                    "start": f"{start_ts:.0f}",
                    "end": f"{end_ts:.0f}",
                    "step": step,
                },
                timeout=req_timeout,
                client=client,
            )
            data = payload.get("data", {})
            series = _summarize_range_series(data.get("result", []))
            return json.dumps(
                {
                    "status": "ok",
                    "promql": validated,
                    "minutes_back": minutes_back,
                    "step": step,
                    "series": series,
                }
            )
        except UpstreamHTTPError as exc:
            return json.dumps({"status": "error", "error": "upstream_error", "detail": str(exc)})

    @mcp.tool()
    async def get_firing_alerts() -> str:
        """List currently firing and pending alerts from Prometheus /api/v1/alerts."""
        try:
            payload = await fetch_json(
                f"{base_url}/api/v1/alerts",
                timeout=req_timeout,
                client=client,
            )
            alerts = payload.get("data", {}).get("alerts", [])
            formatted = [
                {
                    "alertname": a.get("labels", {}).get("alertname", "unknown"),
                    "service": a.get("labels", {}).get("service", "unknown"),
                    "severity": a.get("labels", {}).get("severity", "warning"),
                    "state": a.get("state", "unknown"),
                    "summary": a.get("annotations", {}).get("summary", ""),
                    "active_at": a.get("activeAt"),
                }
                for a in alerts
            ]
            return json.dumps({"status": "ok", "count": len(formatted), "alerts": formatted})
        except UpstreamHTTPError as exc:
            return json.dumps({"status": "error", "error": "upstream_error", "detail": str(exc)})

    @mcp.tool()
    async def get_service_health_summary(service: str, minutes_back: int = 10) -> str:
        """Query RPS, 5xx error ratio, p95 latency, memory bytes, and DB pool checkout."""
        svc = validate_service_name(service)
        if minutes_back < 1 or minutes_back > 1440:
            raise ValueError("minutes_back must be between 1 and 1440.")
        window = f"{minutes_back}m"
        queries = {
            "rps": f'sum(rate(http_requests_total{{service="{svc}"}}[{window}]))',
            "error_rate_5xx": (
                f'sum(rate(http_requests_total{{service="{svc}",status=~"5.."}}[{window}]))'
                f' / clamp_min(sum(rate(http_requests_total{{service="{svc}"}}[{window}])), 0.001)'
            ),
            "p95_latency_seconds": (
                f"histogram_quantile(0.95, sum by (le) "
                f'(rate(http_request_duration_seconds_bucket{{service="{svc}"}}[{window}])))'
            ),
            "retained_memory_bytes": f'memory_leak_retained_bytes{{service="{svc}"}}',
            "resident_memory_bytes": f'process_resident_memory_bytes{{service="{svc}"}}',
            "db_pool_checked_out": f'db_pool_checked_out{{service="{svc}"}}',
        }
        metrics: dict[str, float | None] = {}
        errors: dict[str, str] = {}
        for key, promql in queries.items():
            try:
                payload = await fetch_json(
                    f"{base_url}/api/v1/query",
                    params={"query": promql},
                    timeout=req_timeout,
                    client=client,
                )
                result = payload.get("data", {}).get("result", [])
                if result and len(result[0].get("value", [])) >= 2:
                    raw_val = float(result[0]["value"][1])
                    metrics[key] = None if raw_val != raw_val else round(raw_val, 6)
                else:
                    metrics[key] = 0.0
            except UpstreamHTTPError as exc:
                errors[key] = str(exc)
                metrics[key] = None

        status = "error" if len(errors) == len(queries) else "ok"
        return json.dumps(
            {
                "status": status,
                "service": svc,
                "minutes_back": minutes_back,
                "metrics": metrics,
                "errors": errors,
            }
        )

    return mcp


def create_app(
    prometheus_url: str | None = None,
    timeout: float | None = None,
    client: httpx.AsyncClient | None = None,
) -> Starlette:
    """Create Starlette ASGI app for mcp-prometheus."""
    mcp = create_prometheus_mcp(prometheus_url=prometheus_url, timeout=timeout, client=client)
    return build_mcp_asgi_app(mcp, "mcp-prometheus")


app = create_app()
