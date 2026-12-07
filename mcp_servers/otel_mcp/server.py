from __future__ import annotations

import json
import os
import re
import time
from typing import Any

import httpx
from mcp.server.fastmcp import FastMCP
from starlette.applications import Starlette

from mcp_servers.common.guards import (
    sanitize_untrusted_text,
    validate_service_name,
    validate_trace_id,
)
from mcp_servers.common.http_client import UpstreamHTTPError, fetch_json
from mcp_servers.common.server_utils import build_mcp_asgi_app, create_stateless_mcp

_UNTRUSTED_ATTR_KEYS = {"order.note", "http.request.body", "user.note", "x-order-note"}


def _tags_to_dict(tags: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for tag in tags:
        key = str(tag.get("key", ""))
        if key:
            out[key] = tag.get("value")
    return out


def _span_has_error(span: dict[str, Any]) -> bool:
    tags = _tags_to_dict(span.get("tags", []))
    if str(tags.get("error", "")).lower() == "true" or tags.get("error") is True:
        return True
    if str(tags.get("otel.status_code", "")).upper() == "ERROR":
        return True
    status_code = tags.get("http.status_code") or tags.get("http.response.status_code")
    if status_code is not None:
        try:
            if int(status_code) >= 500:
                return True
        except (TypeError, ValueError):
            pass
    for log_entry in span.get("logs", []):
        fields = _tags_to_dict(log_entry.get("fields", []))
        if fields.get("event") == "exception" or "exception.type" in fields:
            return True
    return False


def _normalize_sql(statement: str) -> str:
    collapsed = re.sub(r"\s+", " ", statement).strip()
    collapsed = re.sub(r"'[^']*'", "'?'", collapsed)
    collapsed = re.sub(r"\b\d+\b", "?", collapsed)
    return sanitize_untrusted_text(collapsed, max_len=200)


def create_otel_mcp(
    jaeger_url: str | None = None,
    timeout: float | None = None,
    client: httpx.AsyncClient | None = None,
) -> FastMCP:
    """Create the read-only mcp-otel FastMCP server querying Jaeger HTTP API."""
    base_url = (jaeger_url or os.environ.get("JAEGER_URL") or "http://jaeger:16686").rstrip("/")
    req_timeout = timeout or float(os.environ.get("MCP_UPSTREAM_TIMEOUT_SECONDS") or "10.0")
    mcp = create_stateless_mcp(name="mcp-otel", host="0.0.0.0", port=8102)

    @mcp.tool()
    async def search_traces(
        service: str,
        lookback_minutes: int = 15,
        only_errors: bool = True,
        min_duration_ms: int | None = None,
        limit: int = 10,
    ) -> str:
        """Search Jaeger traces for a service by error status and duration."""
        svc = validate_service_name(service)
        if lookback_minutes < 1 or lookback_minutes > 1440:
            raise ValueError("lookback_minutes must be between 1 and 1440.")
        bounded_limit = max(1, min(limit, 50))
        end_us = int(time.time() * 1_000_000)
        start_us = end_us - (lookback_minutes * 60 * 1_000_000)
        params: dict[str, Any] = {
            "service": svc,
            "start": start_us,
            "end": end_us,
            "limit": max(bounded_limit * 2, 20) if only_errors else bounded_limit,
        }
        if min_duration_ms is not None and min_duration_ms > 0:
            params["minDuration"] = f"{min_duration_ms}ms"

        try:
            payload = await fetch_json(
                f"{base_url}/api/traces",
                params=params,
                timeout=req_timeout,
                client=client,
            )
            traces = payload.get("data", [])
            summaries: list[dict[str, Any]] = []
            for trace_obj in traces:
                spans = trace_obj.get("spans", [])
                processes = trace_obj.get("processes", {})
                if not spans:
                    continue
                has_err = any(_span_has_error(s) for s in spans)
                if only_errors and not has_err:
                    continue
                min_start = min(s.get("startTime", 0) for s in spans)
                max_end = max(s.get("startTime", 0) + s.get("duration", 0) for s in spans)
                total_duration_ms = round((max_end - min_start) / 1000.0, 2)
                root_span = min(spans, key=lambda s: s.get("startTime", 0))
                services_seen = sorted(
                    {
                        str(processes.get(s.get("processID", ""), {}).get("serviceName", "unknown"))
                        for s in spans
                    }
                )
                load_test = any(
                    _tags_to_dict(s.get("tags", [])).get("load_test") is True for s in spans
                )
                summaries.append(
                    {
                        "trace_id": trace_obj.get("traceID"),
                        "root_operation": root_span.get("operationName"),
                        "start_time_us": min_start,
                        "duration_ms": total_duration_ms,
                        "span_count": len(spans),
                        "has_error": has_err,
                        "services": services_seen,
                        "load_test": load_test,
                    }
                )
            summaries.sort(key=lambda t: int(t.get("start_time_us") or 0), reverse=True)
            summaries = summaries[:bounded_limit]

            return json.dumps(
                {"status": "ok", "service": svc, "count": len(summaries), "traces": summaries}
            )
        except UpstreamHTTPError as exc:
            return json.dumps({"status": "error", "error": "upstream_error", "detail": str(exc)})

    @mcp.tool()
    async def get_trace_details(trace_id: str) -> str:
        """Fetch full span tree, slowest critical-path spans, and sanitized error details."""
        tid = validate_trace_id(trace_id)
        try:
            payload = await fetch_json(
                f"{base_url}/api/traces/{tid}",
                timeout=req_timeout,
                client=client,
            )
            data = payload.get("data", [])
            if not data:
                return json.dumps({"status": "error", "error": "not_found", "trace_id": tid})
            trace_obj = data[0]
            processes = trace_obj.get("processes", {})
            raw_spans = trace_obj.get("spans", [])

            parsed_spans: list[dict[str, Any]] = []
            exceptions: list[dict[str, Any]] = []
            load_test_tags: list[str] = []

            for sp in raw_spans:
                proc_svc = processes.get(sp.get("processID", ""), {}).get("serviceName", "unknown")
                tags = _tags_to_dict(sp.get("tags", []))
                parent_id = None
                for ref in sp.get("references", []):
                    if ref.get("refType") == "CHILD_OF":
                        parent_id = ref.get("spanID")
                        break

                if tags.get("load_test") is True:
                    load_test_tags.append(str(tags.get("load_test_tag", "true")))

                safe_tags: dict[str, Any] = {}
                for k, v in tags.items():
                    if k.lower() in _UNTRUSTED_ATTR_KEYS:
                        safe_tags[k] = "[REDACTED_UNTRUSTED_INPUT]"
                    elif isinstance(v, str):
                        safe_tags[k] = sanitize_untrusted_text(v, max_len=300)
                    else:
                        safe_tags[k] = v

                for log_entry in sp.get("logs", []):
                    fields = _tags_to_dict(log_entry.get("fields", []))
                    if fields.get("event") == "exception" or "exception.type" in fields:
                        exceptions.append(
                            {
                                "service": proc_svc,
                                "span_id": sp.get("spanID"),
                                "operation": sp.get("operationName"),
                                "exception_type": sanitize_untrusted_text(
                                    str(fields.get("exception.type", "Exception")), 120
                                ),
                                "exception_message": sanitize_untrusted_text(
                                    str(fields.get("exception.message", "")), 300
                                ),
                                "stacktrace": sanitize_untrusted_text(
                                    str(fields.get("exception.stacktrace", "")), 600
                                ),
                                "code_filepath": sanitize_untrusted_text(
                                    str(
                                        tags.get("code.filepath")
                                        or tags.get("pricing.filepath")
                                        or ""
                                    ),
                                    200,
                                ),
                                "code_lineno": tags.get("code.lineno"),
                            }
                        )

                parsed_spans.append(
                    {
                        "span_id": sp.get("spanID"),
                        "parent_span_id": parent_id,
                        "service": proc_svc,
                        "operation": sp.get("operationName"),
                        "duration_ms": round(sp.get("duration", 0) / 1000.0, 2),
                        "has_error": _span_has_error(sp),
                        "tags": safe_tags,
                    }
                )

            slowest = sorted(parsed_spans, key=lambda s: s["duration_ms"], reverse=True)[:5]
            return json.dumps(
                {
                    "status": "ok",
                    "trace_id": tid,
                    "span_count": len(parsed_spans),
                    "load_test": bool(load_test_tags),
                    "load_test_tags": sorted(set(load_test_tags)),
                    "exceptions": exceptions,
                    "slowest_spans": slowest,
                    "spans": parsed_spans[:60],
                }
            )
        except UpstreamHTTPError as exc:
            return json.dumps({"status": "error", "error": "upstream_error", "detail": str(exc)})

    @mcp.tool()
    async def count_db_spans(trace_id: str) -> str:
        """Count SQL/DB spans grouped by normalized statement to detect N+1 query regressions."""
        tid = validate_trace_id(trace_id)
        try:
            payload = await fetch_json(
                f"{base_url}/api/traces/{tid}",
                timeout=req_timeout,
                client=client,
            )
            data = payload.get("data", [])
            if not data:
                return json.dumps({"status": "error", "error": "not_found", "trace_id": tid})
            raw_spans = data[0].get("spans", [])
            counts: dict[str, int] = {}
            total_db = 0
            for sp in raw_spans:
                tags = _tags_to_dict(sp.get("tags", []))
                stmt = tags.get("db.statement") or tags.get("db.query.text")
                if stmt:
                    total_db += 1
                    norm = _normalize_sql(str(stmt))
                    counts[norm] = counts.get(norm, 0) + 1

            max_repeat = max(counts.values()) if counts else 0
            return json.dumps(
                {
                    "status": "ok",
                    "trace_id": tid,
                    "total_db_spans": total_db,
                    "max_repeated_query_count": max_repeat,
                    "is_n_plus_one": max_repeat >= 20,
                    "patterns": [
                        {"pattern": pat, "count": cnt}
                        for pat, cnt in sorted(counts.items(), key=lambda kv: kv[1], reverse=True)
                    ],
                }
            )
        except UpstreamHTTPError as exc:
            return json.dumps({"status": "error", "error": "upstream_error", "detail": str(exc)})

    return mcp


def create_app(
    jaeger_url: str | None = None,
    timeout: float | None = None,
    client: httpx.AsyncClient | None = None,
) -> Starlette:
    """Create Starlette ASGI app for mcp-otel."""
    mcp = create_otel_mcp(jaeger_url=jaeger_url, timeout=timeout, client=client)
    return build_mcp_asgi_app(mcp, "mcp-otel")


app = create_app()
